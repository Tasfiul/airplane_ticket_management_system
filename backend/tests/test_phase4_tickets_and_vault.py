import asyncio
import base64
from datetime import datetime, timezone
import io
import re
import uuid
import zlib
import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from app.core.database import async_session_factory
from app.core.redis import close_redis_pool
from app.main import app, lifespan
from app.models.customer import Customer
from app.models.flight import Flight
from app.models.flight_seat import FlightSeat
from app.models.seat import Seat
from app.models.ticket import Ticket
from app.schemas.write_event import WriteAction, WriteEvent, WriteResultStatus
from app.services.minio_storage import minio_service
from app.services.stream_worker import stream_worker


def _extract_pdf_text(data: bytes) -> str:
    """Decompresses ReportLab PDF content streams and extracts literal text operators."""
    chunks: list[str] = []
    for m in re.finditer(rb"<<(.*?)>>\s*stream\r?\n(.*?)\r?\n?endstream", data, re.S):
        hdr, body = m.group(1), m.group(2)
        raw = body
        if b"/ASCII85Decode" in hdr:
            raw = base64.a85decode(raw.split(b"~>")[0], adobe=False)
        if b"/FlateDecode" in hdr:
            raw = zlib.decompress(raw)
        txt = raw.decode("latin1", errors="replace")
        for tm in re.finditer(r"\(((?:\\.|[^\\()])*)\)", txt):
            chunks.append(
                tm.group(1).replace(r"\(", "(").replace(r"\)", ")").replace(r"\\", "\\")
            )
    return "\n".join(chunks)


@pytest.fixture(autouse=True)
async def cleanup_connections():
    yield
    await close_redis_pool()


@pytest.mark.asyncio
async def test_ticket_pdf_in_memory_rendering_and_upload():
    """Verify in-memory PDF generation, MinIO upload, and presigned URL download."""
    ticket_data = {
        "booking_code": "BK-UNITTEST",
        "ticket_id": 12345,
        "passenger_name": "Test Passenger Alpha",
        "flight_number": "FL-777",
        "departure_airport": "JFK",
        "arrival_airport": "LAX",
        "price": "249.99",
        "status": "ACTIVE",
        "seat_number": "14B",
    }

    # 1. Generate in-memory PDF
    pdf_bytes = minio_service.generate_boarding_pass_pdf(ticket_data)
    assert len(pdf_bytes) > 500, "Boarding pass PDF must have valid content"
    assert pdf_bytes.startswith(b"%PDF"), "Must be a valid PDF format"

    # 2. Upload to MinIO
    object_key = minio_service.upload_ticket_pdf("BK-UNITTEST", 12345, pdf_bytes)
    assert object_key == "tickets/BK-UNITTEST/12345.pdf"
    assert minio_service.object_exists(object_key) is True

    # 3. Generate presigned download URL
    download_url = minio_service.get_presigned_download_url(object_key, expires_seconds=300)
    assert "X-Amz-Signature" in download_url
    assert "tickets" in download_url

    # 4. Fetch bytes directly from MinIO using HTTP client
    async with httpx.AsyncClient() as client:
        resp = await client.get(download_url)
        assert resp.status_code == 200
        assert resp.headers.get("content-type") == "application/pdf"
        assert resp.content == pdf_bytes


@pytest.mark.asyncio
async def test_ticket_endpoints_and_pdf_redirect():
    """Verify GET /api/v1/tickets/{id} and GET /api/v1/tickets/{id}/pdf (307 redirect)."""
    await stream_worker.init_consumer_group()
    worker_task = asyncio.create_task(stream_worker.run_loop())

    try:
        async with lifespan(app):
            # 1. Purchase a ticket through the booking pipeline
            async with async_session_factory() as db:
                cust_res = await db.execute(select(Customer.customer_id).limit(1))
                customer_id = cust_res.scalar_one_or_none()
                assert customer_id is not None

                seat_res = await db.execute(
                    select(FlightSeat.flight_seat_id)
                    .where(FlightSeat.status == "AVAILABLE")
                    .limit(1)
                )
                flight_seat_id = seat_res.scalar_one_or_none()
                assert flight_seat_id is not None

            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                book_resp = await client.post(
                    "/api/v1/bookings",
                    json={
                        "customer_id": customer_id,
                        "tickets": [
                            {
                                "flight_seat_id": flight_seat_id,
                                "passenger_name": "Vault Test Passenger",
                                "price": "189.00",
                            }
                        ],
                    },
                )
                assert book_resp.status_code == 201, book_resp.text
                book_data = book_resp.json()
                assert len(book_data["tickets"]) == 1
                ticket_id = book_data["tickets"][0]["ticket_id"]
                booking_code = book_data["booking_code"]

                # 2. GET /api/v1/tickets/{ticket_id} (Cache-Aside)
                t_resp = await client.get(f"/api/v1/tickets/{ticket_id}")
                assert t_resp.status_code == 200, t_resp.text
                t_data = t_resp.json()
                assert t_data["ticket_id"] == ticket_id
                assert t_data["passenger_name"] == "Vault Test Passenger"
                assert t_data["status"] == "ACTIVE"

                # 3. GET non-existent ticket -> 404 Not Found
                not_found = await client.get("/api/v1/tickets/99999999")
                assert not_found.status_code == 404

                # 4. GET /api/v1/tickets/{ticket_id}/pdf?redirect=false (JSON download URL payload)
                pdf_json = await client.get(f"/api/v1/tickets/{ticket_id}/pdf?redirect=false")
                assert pdf_json.status_code == 200, pdf_json.text
                json_data = pdf_json.json()
                assert "download_url" in json_data
                assert json_data["ticket_id"] == ticket_id
                assert json_data["booking_code"] == booking_code

                # 5. GET /api/v1/tickets/{ticket_id}/pdf (307 Temporary Redirect)
                pdf_redirect = await client.get(
                    f"/api/v1/tickets/{ticket_id}/pdf",
                    follow_redirects=False,
                )
                assert pdf_redirect.status_code == 307
                location = pdf_redirect.headers.get("location")
                assert location is not None
                assert "X-Amz-Signature" in location

                # Download through the presigned URL
                async with httpx.AsyncClient() as external_client:
                    dl_resp = await external_client.get(location)
                    assert dl_resp.status_code == 200
                    assert dl_resp.content.startswith(b"%PDF")
    finally:
        stream_worker.stop()
        worker_task.cancel()
        try:
            await worker_task
        except asyncio.CancelledError:
            pass


@pytest.mark.asyncio
async def test_minio_purge_keeps_bucket_intact():
    """Verify purge_all_objects cleans up all vault objects while keeping bucket intact."""
    # Upload temporary object
    dummy_pdf = b"%PDF-1.4 dummy pdf content"
    key = minio_service.upload_ticket_pdf("PURGE-TEST", 777, dummy_pdf)
    assert minio_service.object_exists(key) is True

    # Purge objects
    purged_count = minio_service.purge_all_objects()
    assert purged_count >= 1
    assert minio_service.object_exists(key) is False

    # Bucket still exists and ready
    assert minio_service.client.bucket_exists(minio_service._bucket_name) is True


def test_boarding_pass_pdf_formatting_edge_cases():
    """Verify boarding pass PDF handles edge-case field types, None/empty values, and UTC formatting."""
    pdf_full = minio_service.generate_boarding_pass_pdf({
        "booking_code": "BK-EDGE0001",
        "ticket_id": "42",
        "passenger_name": "John Doe",
        "flight_number": "FZ4869",
        "departure_airport": "JFK ",
        "arrival_airport": " LAX",
        "departure_time": "2026-12-05T19:09:24.995978+00:00",
        "seat_number": "15A",
        "price": 150,
        "status": "active",
    })
    txt_full = _extract_pdf_text(pdf_full)
    assert "BK-EDGE0001" in txt_full
    assert "TK-00000042" in txt_full
    assert "John Doe" in txt_full
    assert "FZ4869" in txt_full
    assert "JFK" in txt_full
    assert "LAX" in txt_full
    assert "15A" in txt_full
    assert "2026-12-05 19:09 UTC" in txt_full
    assert "$150.00 USD  [ACTIVE]" in txt_full
    assert "N/A" not in txt_full

    # None / empty fields fall back safely without rendering "None"
    pdf_none = minio_service.generate_boarding_pass_pdf({
        "booking_code": None,
        "ticket_id": None,
        "passenger_name": "",
        "flight_number": None,
        "departure_airport": None,
        "arrival_airport": "",
        "departure_time": None,
        "seat_number": None,
        "flight_seat_id": None,
        "price": None,
        "status": None,
    })
    txt_none = _extract_pdf_text(pdf_none)
    assert "None" not in txt_none
    assert "Scheduled" in txt_none
    assert "$0.00 USD  [ACTIVE]" in txt_none

    # Naive datetime and non-ISO string
    pdf_naive = minio_service.generate_boarding_pass_pdf({
        "booking_code": "BK-EDGE0002",
        "ticket_id": 99,
        "passenger_name": "Naive Time",
        "flight_number": "FL001",
        "departure_airport": "ORD",
        "arrival_airport": "SFO",
        "departure_time": datetime(2026, 12, 6, 8, 30),
        "seat_number": "12C",
        "price": "200.5",
        "status": "ACTIVE",
    })
    txt_naive = _extract_pdf_text(pdf_naive)
    assert "2026-12-06 08:30" in txt_naive
    assert "$200.50 USD  [ACTIVE]" in txt_naive


@pytest.mark.asyncio
async def test_stream_worker_pdf_generation_create_confirm_legacy_and_cancel():
    """Verify StreamWorker uploads complete boarding passes on CREATE_BOOKING and CONFIRM_BOOKING,

    legacy unversioned PDFs in MinIO are regenerated on download, and CANCEL_BOOKING updates status.
    """
    created_bookings: list[tuple[int, str, int]] = []
    async with lifespan(app):
        try:
            async with async_session_factory() as db:
                cust_id = (await db.execute(select(Customer.customer_id).limit(1))).scalar_one()
                seat_rows = (
                    await db.execute(
                        select(
                            FlightSeat.flight_seat_id,
                            Seat.seat_number,
                            Seat.seat_class,
                            Flight.flight_number,
                            Flight.departure_airport,
                            Flight.arrival_airport,
                            Flight.departure_time,
                        )
                        .join(Seat, FlightSeat.seat_id == Seat.seat_id)
                        .join(Flight, FlightSeat.flight_id == Flight.flight_id)
                        .where(FlightSeat.status == "AVAILABLE")
                        .limit(2)
                    )
                ).all()
                assert len(seat_rows) >= 2

            fs1_id, seat1_num, class1, f1_num, f1_dep, f1_arr, f1_time = seat_rows[0]
            fs2_id, seat2_num, class2, f2_num, f2_dep, f2_arr, f2_time = seat_rows[1]
            expected_t1_time = f1_time.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            expected_t2_time = f2_time.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

            # 1. Direct PAID booking via StreamWorker.process_event
            ev_paid = WriteEvent(
                event_id=str(uuid.uuid4()),
                action=WriteAction.CREATE_BOOKING,
                entity="booking",
                payload={
                    "customer_id": cust_id,
                    "status": "PAID",
                    "tickets": [
                        {
                            "flight_seat_id": fs1_id,
                            "passenger_name": "Paid Stream Flyer",
                            "price": "150.00",
                        }
                    ],
                },
            )
            res_paid = await stream_worker.process_event(ev_paid)
            assert res_paid.status == WriteResultStatus.SUCCESS
            b1_id = res_paid.data["booking_id"]
            b1_code = res_paid.data["booking_code"]
            t1_id = res_paid.data["tickets"][0]["ticket_id"]
            created_bookings.append((b1_id, b1_code, t1_id))
            obj1_key = f"tickets/{b1_code}/{t1_id}.pdf"

            # Wait briefly for background asyncio.to_thread MinIO upload scheduled by StreamWorker
            meta1 = None
            for _ in range(40):
                meta1 = minio_service.get_object_metadata(obj1_key)
                if meta1 is not None:
                    break
                await asyncio.sleep(0.05)

            assert meta1 is not None, "StreamWorker must upload boarding pass PDF post-commit"
            assert meta1.get("x-amz-meta-ticket-render-version") == minio_service.BOARDING_PASS_RENDER_VERSION
            assert meta1.get("x-amz-meta-ticket-status") == "ACTIVE"

            txt1 = _extract_pdf_text(minio_service.get_object_bytes(obj1_key))
            assert b1_code in txt1
            assert f1_num in txt1
            assert f1_dep.strip() in txt1
            assert f1_arr.strip() in txt1
            assert expected_t1_time in txt1
            assert seat1_num in txt1
            assert "Paid Stream Flyer" in txt1
            assert f"TK-{t1_id:08d}" in txt1
            assert "$150.00 USD  [ACTIVE]" in txt1
            assert "N/A" not in txt1

            # 2. Legacy broken PDF without render-version metadata gets regenerated on GET /tickets/{id}/pdf
            broken_legacy_pdf = minio_service.generate_boarding_pass_pdf({
                "ticket_id": t1_id,
                "passenger_name": "Paid Stream Flyer",
                "seat_number": seat1_num,
                "price": "150.00",
                "status": "ACTIVE",
            })
            assert "N/A" in _extract_pdf_text(broken_legacy_pdf)
            minio_service.upload_ticket_pdf(b1_code, t1_id, broken_legacy_pdf)  # no metadata (legacy)

            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                regen_resp = await client.get(f"/api/v1/tickets/{t1_id}/pdf?redirect=false")
                assert regen_resp.status_code == 200
                txt1_regen = _extract_pdf_text(minio_service.get_object_bytes(obj1_key))
                assert b1_code in txt1_regen
                assert f1_num in txt1_regen
                assert f1_dep.strip() in txt1_regen
                assert f1_arr.strip() in txt1_regen
                assert expected_t1_time in txt1_regen
                assert "N/A" not in txt1_regen

                # 3. PENDING booking -> CONFIRM_BOOKING populates seat_number, cabin_class, and complete PDF
                ev_pending = WriteEvent(
                    event_id=str(uuid.uuid4()),
                    action=WriteAction.CREATE_BOOKING,
                    entity="booking",
                    payload={
                        "customer_id": cust_id,
                        "status": "PENDING",
                        "tickets": [
                            {
                                "flight_seat_id": fs2_id,
                                "passenger_name": "Confirm Flow Flyer",
                                "price": "250.00",
                            }
                        ],
                    },
                )
                res_pending = await stream_worker.process_event(ev_pending)
                assert res_pending.status == WriteResultStatus.SUCCESS
                b2_id = res_pending.data["booking_id"]
                b2_code = res_pending.data["booking_code"]
                t2_id = res_pending.data["tickets"][0]["ticket_id"]
                created_bookings.append((b2_id, b2_code, t2_id))
                obj2_key = f"tickets/{b2_code}/{t2_id}.pdf"
                assert minio_service.object_exists(obj2_key) is False

                ev_confirm = WriteEvent(
                    event_id=str(uuid.uuid4()),
                    action=WriteAction.CONFIRM_BOOKING,
                    entity="booking",
                    payload={"booking_id": b2_id},
                )
                res_confirm = await stream_worker.process_event(ev_confirm)
                assert res_confirm.status == WriteResultStatus.SUCCESS
                assert res_confirm.data["tickets"][0]["seat_number"] == seat2_num
                assert res_confirm.data["tickets"][0]["cabin_class"] == class2

                meta2 = None
                for _ in range(40):
                    meta2 = minio_service.get_object_metadata(obj2_key)
                    if meta2 is not None:
                        break
                    await asyncio.sleep(0.05)

                assert meta2 is not None, "CONFIRM_BOOKING must upload boarding pass PDF post-commit"
                txt2 = _extract_pdf_text(minio_service.get_object_bytes(obj2_key))
                assert b2_code in txt2
                assert f2_num in txt2
                assert f2_dep.strip() in txt2
                assert f2_arr.strip() in txt2
                assert expected_t2_time in txt2
                assert seat2_num in txt2
                assert "Confirm Flow Flyer" in txt2
                assert "$250.00 USD  [ACTIVE]" in txt2
                assert "N/A" not in txt2

                # 4. Cancel bookings -> stale ACTIVE PDFs invalidated and re-rendered as CANCELLED
                for bid in (b1_id, b2_id):
                    cancel_res = await stream_worker.process_event(
                        WriteEvent(
                            event_id=str(uuid.uuid4()),
                            action=WriteAction.CANCEL_BOOKING,
                            entity="booking",
                            payload={"booking_id": bid},
                        )
                    )
                    assert cancel_res.status == WriteResultStatus.SUCCESS

                for _ in range(40):
                    if not minio_service.object_exists(obj1_key):
                        break
                    await asyncio.sleep(0.05)

                cancelled_dl = await client.get(f"/api/v1/tickets/{t1_id}/pdf?redirect=false")
                assert cancelled_dl.status_code == 200
                assert cancelled_dl.headers.get("cache-control") == "no-store"
                txt1_cancelled = _extract_pdf_text(minio_service.get_object_bytes(obj1_key))
                assert "[CANCELLED]" in txt1_cancelled
                assert b1_code in txt1_cancelled
                assert f1_num in txt1_cancelled
                assert "N/A" not in txt1_cancelled
        finally:
            for bid, bcode, tid in created_bookings:
                try:
                    await stream_worker.process_event(
                        WriteEvent(
                            event_id=str(uuid.uuid4()),
                            action=WriteAction.CANCEL_BOOKING,
                            entity="booking",
                            payload={"booking_id": bid},
                        )
                    )
                except Exception:
                    pass
                await stream_worker.wait_background_tasks(timeout=5.0)
                minio_service.delete_ticket_pdf(bcode, tid)


def _extract_raw_content_streams(data: bytes) -> list[str]:
    streams: list[str] = []
    for m in re.finditer(rb"<<(.*?)>>\s*stream\r?\n(.*?)\r?\n?endstream", data, re.S):
        hdr, body = m.group(1), m.group(2)
        raw = body
        if b"/ASCII85Decode" in hdr:
            raw = base64.a85decode(raw.split(b"~>")[0], adobe=False)
        if b"/FlateDecode" in hdr:
            raw = zlib.decompress(raw)
        streams.append(raw.decode("latin1", errors="replace"))
    return streams


def test_boarding_pass_pdf_long_names_and_unicode_safety():
    """Verify long 100-char names wrap without colliding with PNR and Unicode avoids ZapfDingbats boxes."""
    from reportlab.pdfbase import pdfmetrics

    long_name = "Alexandria Montgomery-Fitzwilliam III of North America & International Flyers"
    pdf_long = minio_service.generate_boarding_pass_pdf({
        "booking_code": "BK-LONG0001",
        "ticket_id": 5001,
        "passenger_name": long_name,
        "flight_number": "FZ4869",
        "departure_airport": "JFK",
        "arrival_airport": "LAX",
        "departure_time": "2026-12-05T19:09:00+00:00",
        "seat_number": "15A",
        "price": "1000000.00",
        "status": "CANCELLED",
    })
    txt_long = _extract_pdf_text(pdf_long)
    assert "BK-LONG0001" in txt_long
    assert "Alexandria Montgomery-Fitzwilliam" in txt_long
    assert "International Flyers" in txt_long
    assert "$1000000.00 USD  [CANCELLED]" in txt_long

    # Verify the two wrapped passenger name lines stay strictly within x=55..364 (before PNR at x=380)
    page_stream = _extract_raw_content_streams(pdf_long)[-1]
    name_lines = re.findall(r"BT 1 0 0 1 55 (?:638|626) Tm \((.*?)\) Tj", page_stream)
    assert len(name_lines) == 2
    for line in name_lines:
        assert 55 + pdfmetrics.stringWidth(line, "Helvetica", 10.0) < 380.0

    # Verify 100 consecutive wide characters fit across 2 lines without colliding with PNR
    pdf_100a = minio_service.generate_boarding_pass_pdf({
        "booking_code": "BK-LONG0002",
        "ticket_id": 5002,
        "passenger_name": "A" * 100,
        "flight_number": "FZ4869",
        "departure_airport": "JFK",
        "arrival_airport": "LAX",
        "departure_time": "2026-12-05T19:09:00+00:00",
        "seat_number": "15A",
        "price": "150.00",
        "status": "ACTIVE",
    })
    stream_100a = _extract_raw_content_streams(pdf_100a)[-1]
    lines_100a = re.findall(r"BT 1 0 0 1 55 (?:638|626) Tm \((.*?)\) Tj", stream_100a)
    assert len(lines_100a) == 2
    assert "".join(lines_100a) == "A" * 100

    # Non-WinAnsi Unicode name must NOT fall back to ZapfDingbats '/F3 ... (n)' square placeholders
    pdf_uni = minio_service.generate_boarding_pass_pdf({
        "booking_code": "BK-UNI00001",
        "ticket_id": 5003,
        "passenger_name": "Łukasz Żółć / José García",
        "flight_number": "FZ4869",
        "departure_airport": "JFK",
        "arrival_airport": "LAX",
        "departure_time": "2026-12-05T19:09:00+00:00",
        "seat_number": "15A",
        "price": "150.00",
        "status": "ACTIVE",
    })
    all_streams_uni = "\n".join(_extract_raw_content_streams(pdf_uni))
    assert "/F3 14 Tf" not in all_streams_uni  # ZapfDingbats only used for airplane glyph in ROUTE
    assert "<0141>" in all_streams_uni  # Ł mapped via ToUnicode CMap
    assert "<0142>" in all_streams_uni  # ł mapped via ToUnicode CMap
    assert "<0107>" in all_streams_uni  # ć mapped via ToUnicode CMap


@pytest.mark.asyncio
async def test_cancel_pdf_race_protection_and_http_confirm_end_to_end():
    """Verify:
    1. Rapid CREATE_BOOKING followed immediately by CANCEL_BOOKING does not leave an ACTIVE PDF in MinIO.
    2. delete_ticket_pdf(skip_if_status='CANCELLED') never wipes out a freshly regenerated CANCELLED PDF.
    3. HTTP POST /bookings (PENDING) -> POST /bookings/{id}/confirm -> GET /tickets/{id}/pdf -> CANCEL works end-to-end.
    """
    await stream_worker.init_consumer_group()
    worker_task = asyncio.create_task(stream_worker.run_loop())
    created_bookings: list[tuple[int, str, int]] = []

    try:
        async with lifespan(app):
            async with async_session_factory() as db:
                cust_id = (await db.execute(select(Customer.customer_id).limit(1))).scalar_one()
                seat_rows = (
                    await db.execute(
                        select(
                            FlightSeat.flight_seat_id,
                            Seat.seat_number,
                            Seat.seat_class,
                            Flight.flight_number,
                            Flight.departure_airport,
                            Flight.arrival_airport,
                        )
                        .join(Seat, FlightSeat.seat_id == Seat.seat_id)
                        .join(Flight, FlightSeat.flight_id == Flight.flight_id)
                        .where(FlightSeat.status == "AVAILABLE")
                        .limit(2)
                    )
                ).all()
                assert len(seat_rows) >= 2

            fs1_id, s1_num, c1_cls, f1_num, f1_dep, f1_arr = seat_rows[0]
            fs2_id, s2_num, c2_cls, f2_num, f2_dep, f2_arr = seat_rows[1]

            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                # 1. Deterministic rapid CREATE + immediate CANCEL race protection (in-process worker)
                ev_create = WriteEvent(
                    event_id=str(uuid.uuid4()),
                    action=WriteAction.CREATE_BOOKING,
                    entity="booking",
                    payload={
                        "customer_id": cust_id,
                        "status": "PAID",
                        "tickets": [
                            {
                                "flight_seat_id": fs1_id,
                                "passenger_name": "Rapid Cancel Tester",
                                "price": "150.00",
                            }
                        ],
                    },
                )
                r_create = await stream_worker.process_event(ev_create)
                assert r_create.status == WriteResultStatus.SUCCESS
                b1 = r_create.data
                b1_id = b1["booking_id"]
                b1_code = b1["booking_code"]
                t1_id = b1["tickets"][0]["ticket_id"]
                created_bookings.append((b1_id, b1_code, t1_id))

                r_cancel1 = await stream_worker.process_event(
                    WriteEvent(
                        event_id=str(uuid.uuid4()),
                        action=WriteAction.CANCEL_BOOKING,
                        entity="booking",
                        payload={"booking_id": b1_id},
                    )
                )
                assert r_cancel1.status == WriteResultStatus.SUCCESS
                await stream_worker.wait_background_tasks(timeout=5.0)
                obj1_key = f"tickets/{b1_code}/{t1_id}.pdf"
                meta_after_cancel = minio_service.get_object_metadata(obj1_key)
                assert meta_after_cancel is None

                # Simulate GET /pdf uploading [CANCELLED] before delayed delete runs
                r_pdf1 = await client.get(f"/api/v1/tickets/{t1_id}/pdf", follow_redirects=False)
                assert r_pdf1.status_code == 307
                assert r_pdf1.headers.get("cache-control") == "no-store"
                minio_service.delete_ticket_pdf(b1_code, t1_id, skip_if_status="CANCELLED")
                assert minio_service.object_exists(obj1_key) is True
                assert "[CANCELLED]" in _extract_pdf_text(minio_service.get_object_bytes(obj1_key))

                # 2. HTTP PENDING -> CONFIRM -> PDF -> CANCEL (may be processed by Docker or in-process worker)
                r_pend = await client.post(
                    "/api/v1/bookings",
                    json={
                        "customer_id": cust_id,
                        "status": "PENDING",
                        "tickets": [
                            {
                                "flight_seat_id": fs2_id,
                                "passenger_name": "HTTP Confirm Tester",
                                "price": "225.00",
                            }
                        ],
                    },
                )
                assert r_pend.status_code == 201
                b2 = r_pend.json()
                b2_id = b2["booking_id"]
                b2_code = b2["booking_code"]
                t2_id = b2["tickets"][0]["ticket_id"]
                created_bookings.append((b2_id, b2_code, t2_id))

                r_conf = await client.post(
                    f"/api/v1/bookings/{b2_id}/confirm",
                    json={"payment_method": "CREDIT_CARD"},
                )
                assert r_conf.status_code == 201
                conf_data = r_conf.json()
                assert conf_data["tickets"][0]["seat_number"] == s2_num
                assert conf_data["tickets"][0]["cabin_class"] == c2_cls

                obj2_key = f"tickets/{b2_code}/{t2_id}.pdf"
                for _ in range(40):
                    if minio_service.object_exists(obj2_key):
                        break
                    await asyncio.sleep(0.05)
                assert minio_service.object_exists(obj2_key) is True
                txt2 = _extract_pdf_text(minio_service.get_object_bytes(obj2_key))
                assert b2_code in txt2
                assert f2_num in txt2
                assert f2_dep.strip() in txt2
                assert f2_arr.strip() in txt2
                assert "N/A" not in txt2

                # Cancel via HTTP and immediately request PDF
                r_cancel2 = await client.post(f"/api/v1/bookings/{b2_id}/cancel")
                assert r_cancel2.status_code == 200
                r_pdf2 = await client.get(f"/api/v1/tickets/{t2_id}/pdf?redirect=false")
                assert r_pdf2.status_code == 200
                assert r_pdf2.headers.get("cache-control") == "no-store"
                await asyncio.sleep(0.2)
                assert "[CANCELLED]" in _extract_pdf_text(minio_service.get_object_bytes(obj2_key))
    finally:
        for bid, bcode, tid in created_bookings:
            try:
                await stream_worker.process_event(
                    WriteEvent(
                        event_id=str(uuid.uuid4()),
                        action=WriteAction.CANCEL_BOOKING,
                        entity="booking",
                        payload={"booking_id": bid},
                    )
                )
            except Exception:
                pass
            await stream_worker.wait_background_tasks(timeout=5.0)
            minio_service.delete_ticket_pdf(bcode, tid)
        stream_worker.stop()
        worker_task.cancel()
        try:
            await worker_task
        except asyncio.CancelledError:
            pass
