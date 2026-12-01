"""Unit and end-to-end integration tests for the Gemini AI Ticket Booking Assistant."""

import asyncio
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
import uuid
from fastapi import HTTPException
import httpx
import pytest
from sqlalchemy import select
from app.core.config import Settings, settings
from app.core.database import async_session_factory
from app.core.redis import close_redis_pool, get_redis_client
from app.core.security import create_access_token
from app.main import app, lifespan
from app.models.customer import Customer
from app.models.flight import Flight
from app.models.flight_seat import FlightSeat
from app.models.seat import Seat
from app.schemas.assistant import AssistantSessionState
from app.schemas.customer import CustomerResponse
from app.services.assistant_service import assistant_service
from app.services.assistant_tools import (
    AssistantTurnContext,
    dispatch_tool_call,
    resolve_airport_code,
)
from app.services.gemini_client import gemini_client
from app.services.pricing import get_seat_price
from app.services.seat_inventory import seat_inventory
from app.services.stream_worker import stream_worker


@pytest.fixture(autouse=True)
async def cleanup_connections():
    yield
    await gemini_client.close()
    await close_redis_pool()


def test_pricing_table_authoritative():
    """Verify deterministic server-side cabin pricing table."""
    assert get_seat_price("ECONOMY") == Decimal("150.00")
    assert get_seat_price("PREMIUM_ECONOMY") == Decimal("200.00")
    assert get_seat_price("BUSINESS") == Decimal("250.00")
    assert get_seat_price("FIRST") == Decimal("350.00")
    assert get_seat_price("unknown") == Decimal("150.00")
    assert get_seat_price(None) == Decimal("150.00")


def test_resolve_airport_code_mappings():
    """Verify IATA code and city name resolution."""
    assert resolve_airport_code("jfk") == "JFK"
    assert resolve_airport_code("New York") == "JFK"
    assert resolve_airport_code("los angeles") == "LAX"
    assert resolve_airport_code("Chicago") == "ORD"
    assert resolve_airport_code("invalid_city_xyz") is None


def test_gemini_settings_from_env_and_aliases(tmp_path):
    """Verify GEMINI_API_KEY is loaded from .env and supports blank/alias normalization."""
    env_file = tmp_path / ".env"
    env_file.write_text("GEMINI_API_KEY=env-file-secret-key\nGEMINI_MODEL=gemini-3-flash-preview\n", encoding="utf-8")
    loaded = Settings(_env_file=env_file)
    assert loaded.GEMINI_API_KEY == "env-file-secret-key"
    assert loaded.GEMINI_MODEL == "gemini-3-flash-preview"

    blank_env = tmp_path / ".env.blank"
    blank_env.write_text("GEMINI_API_KEY=\n", encoding="utf-8")
    blank_loaded = Settings(_env_file=blank_env)
    assert blank_loaded.GEMINI_API_KEY is None

    alias_loaded = Settings(_env_file=None, GOOGLE_API_KEY="alias-key")
    assert alias_loaded.GEMINI_API_KEY == "alias-key"


@pytest.mark.asyncio
async def test_gemini_client_http_transport_and_errors(monkeypatch):
    """Verify Gemini REST client headers, fallback on 503/404, and non-500 error handling."""
    captured = {"urls": []}

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        captured["urls"].append(url)
        captured["api_key"] = request.headers.get("x-goog-api-key")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        if captured["api_key"] == "bad-key":
            return httpx.Response(403, json={"error": {"message": "API key not valid"}})
        if captured["api_key"] == "rate-key":
            return httpx.Response(429, json={"error": {"message": "Quota exceeded"}})
        if captured["api_key"] == "fallback-key" and "gemini-3-flash-preview" in url:
            return httpx.Response(503, json={"error": {"message": "High demand"}})
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "role": "model",
                            "parts": [{"text": "Hello from Gemini"}],
                        }
                    }
                ]
            },
        )

    mock_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(gemini_client, "_get_http_client", lambda: mock_http)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "valid-test-key")
    monkeypatch.setattr(settings, "GEMINI_MODEL", "gemini-3-flash-preview")
    monkeypatch.setattr(settings, "GEMINI_FALLBACK_MODELS", "gemini-3.1-flash-lite")

    redis = get_redis_client()
    test_keys_to_clean: list[str] = []
    for k_prefix in ("valid-test-key", "fallback-key", "bad-key", "rate-key"):
        test_keys_to_clean.extend([
            gemini_client._active_model_cache_key(k_prefix),
            gemini_client._cooldown_cache_key(k_prefix, "gemini-3-flash-preview"),
            gemini_client._cooldown_cache_key(k_prefix, "gemini-3.1-flash-lite"),
        ])
    test_keys_to_clean.extend([
        gemini_client._no_thinking_cache_key("gemini-3-flash-preview"),
        gemini_client._no_thinking_cache_key("gemini-3.1-flash-lite"),
    ])
    await redis.delete(*test_keys_to_clean)

    try:
        res = await gemini_client.generate_content(
            system_instruction="Be helpful",
            contents=[{"role": "user", "parts": [{"text": "Hi"}]}],
            function_declarations=[],
        )
        assert captured["api_key"] == "valid-test-key"
        assert "models/gemini-3-flash-preview:generateContent" in captured["urls"][-1]
        assert res["content"]["parts"][0]["text"] == "Hello from Gemini"

        captured["urls"].clear()
        monkeypatch.setattr(settings, "GEMINI_API_KEY", "fallback-key")
        res_fb = await gemini_client.generate_content(
            system_instruction="Be helpful",
            contents=[{"role": "user", "parts": [{"text": "Hi"}]}],
            function_declarations=[],
        )
        assert len(captured["urls"]) == 2
        assert "gemini-3-flash-preview" in captured["urls"][0]
        assert "gemini-3.1-flash-lite" in captured["urls"][1]
        assert res_fb["content"]["parts"][0]["text"] == "Hello from Gemini"

        monkeypatch.setattr(settings, "GEMINI_API_KEY", "bad-key")
        with pytest.raises(HTTPException) as exc_bad:
            await gemini_client.generate_content(
                system_instruction="Be helpful",
                contents=[{"role": "user", "parts": [{"text": "Hi"}]}],
                function_declarations=[],
            )
        assert exc_bad.value.status_code == 424

        monkeypatch.setattr(settings, "GEMINI_API_KEY", "rate-key")
        with pytest.raises(HTTPException) as exc_rate:
            await gemini_client.generate_content(
                system_instruction="Be helpful",
                contents=[{"role": "user", "parts": [{"text": "Hi"}]}],
                function_declarations=[],
            )
        assert exc_rate.value.status_code == 429
    finally:
        await redis.delete(*test_keys_to_clean)
        await mock_http.aclose()


@pytest.mark.asyncio
async def test_assistant_requires_auth_and_api_key(monkeypatch):
    """Unauthenticated requests return 401; missing GEMINI_API_KEY returns 424 cleanly."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        unauth_resp = await client.post(
            "/api/v1/assistant/chat",
            json={"message": "Search JFK to LAX"},
        )
        assert unauth_resp.status_code == 401

        monkeypatch.setattr(settings, "GEMINI_API_KEY", None)
        token = create_access_token(subject=1)
        no_key_resp = await client.post(
            "/api/v1/assistant/chat",
            headers={"Authorization": f"Bearer {token}"},
            json={"message": "Search JFK to LAX"},
        )
        assert no_key_resp.status_code == 424
        assert "GEMINI_API_KEY" in no_key_resp.json()["message"]


@pytest.mark.asyncio
async def test_assistant_end_to_end_hold_and_confirm_flow(monkeypatch):
    """Test full two-step conversational ticket purchase:

    1. Multi-turn Gemini tool calls: search_flights -> get_flight_seats_summary -> prepare_ticket_purchase.
    2. Verifies Redis atomic hold is placed and same-turn self-confirmation is blocked.
    3. Verifies cross-customer access to session/confirmation fails with 404.
    4. Verifies deterministic POST /api/v1/assistant/confirm commits booking via Redis Stream
       with authoritative server pricing, BOOKED seat status, and MinIO PDF endpoint.
    """
    await stream_worker.init_consumer_group()
    worker_task = asyncio.create_task(stream_worker.run_loop())

    try:
        async with lifespan(app):
            async with async_session_factory() as db:
                cust_rows = (
                    await db.execute(
                        select(Customer.customer_id, Customer.first_name, Customer.last_name)
                        .order_by(Customer.customer_id.asc())
                        .limit(2)
                    )
                ).all()
                assert len(cust_rows) >= 2, "At least two seeded customers required"
                cust1_id = cust_rows[0][0]
                cust2_id = cust_rows[1][0]

                # Pick a future scheduled flight with available ECONOMY window seat
                now_utc = datetime.now(timezone.utc)
                flight_row = (
                    await db.execute(
                        select(Flight)
                        .join(FlightSeat, Flight.flight_id == FlightSeat.flight_id)
                        .join(Seat, FlightSeat.seat_id == Seat.seat_id)
                        .where(
                            Flight.status == "SCHEDULED",
                            Flight.departure_time > now_utc + timedelta(hours=1),
                            FlightSeat.status == "AVAILABLE",
                            Seat.seat_class == "ECONOMY",
                        )
                        .limit(1)
                    )
                ).scalar_one_or_none()
                assert flight_row is not None, "Scheduled flight with available economy seat required"

                target_origin = flight_row.departure_airport
                target_dest = flight_row.arrival_airport
                target_date = flight_row.departure_time.date().isoformat()
                target_flight_id = flight_row.flight_id

                # Ensure Redis hash is initialized cleanly for target flight
                await seat_inventory.get_or_load_seat_map(target_flight_id, db_session_or_conn=db)

            monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-gemini-key")

            # Simulate Gemini multi-step tool loop for Turn 1
            turn_calls: list[int] = []

            async def fake_generate_content(
                *,
                system_instruction: str,
                contents: list,
                function_declarations: list,
                temperature: float = 0.2,
            ):
                step = len(turn_calls)
                turn_calls.append(step)
                if step == 0:
                    return {
                        "content": {
                            "role": "model",
                            "parts": [
                                {
                                    "functionCall": {
                                        "name": "search_flights",
                                        "args": {
                                            "origin": target_origin,
                                            "destination": target_dest,
                                            "departure_date": target_date,
                                        },
                                    }
                                }
                            ],
                        }
                    }
                if step == 1:
                    return {
                        "content": {
                            "role": "model",
                            "parts": [
                                {
                                    "functionCall": {
                                        "name": "get_flight_seats_summary",
                                        "args": {
                                            "flight_id": target_flight_id,
                                            "seat_class": "ECONOMY",
                                            "seat_preference": "WINDOW",
                                        },
                                    }
                                }
                            ],
                        }
                    }
                if step == 2:
                    return {
                        "content": {
                            "role": "model",
                            "parts": [
                                {
                                    "functionCall": {
                                        "name": "prepare_ticket_purchase",
                                        "args": {
                                            "legs": [
                                                {
                                                    "flight_id": target_flight_id,
                                                    "passenger_names": ["Elena Vance"],
                                                    "seat_class": "ECONOMY",
                                                    "seat_preference": "WINDOW",
                                                }
                                            ]
                                        },
                                    }
                                }
                            ],
                        }
                    }
                if step == 3:
                    # Attempt forbidden same-turn self-confirmation (must be blocked by backend!)
                    return {
                        "content": {
                            "role": "model",
                            "parts": [
                                {
                                    "functionCall": {
                                        "name": "confirm_pending_purchase",
                                        "args": {"confirmation_id": ""},
                                    }
                                }
                            ],
                        }
                    }
                return {
                    "content": {
                        "role": "model",
                        "parts": [
                            {
                                "text": "I have held an Economy window seat for Elena Vance. Please confirm to purchase."
                            }
                        ],
                    }
                }

            monkeypatch.setattr(gemini_client, "generate_content", fake_generate_content)

            token1 = create_access_token(subject=cust1_id)
            token2 = create_access_token(subject=cust2_id)
            headers1 = {"Authorization": f"Bearer {token1}"}
            headers2 = {"Authorization": f"Bearer {token2}"}

            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                chat_resp = await client.post(
                    "/api/v1/assistant/chat",
                    headers=headers1,
                    json={
                        "message": f"Book 1 economy window seat from {target_origin} to {target_dest} on {target_date} for Elena Vance"
                    },
                )
                assert chat_resp.status_code == 200, chat_resp.text
                chat_data = chat_resp.json()

                session_id = chat_data["session_id"]
                assert chat_data["confirmed_booking"] is None, "Same-turn self-confirmation MUST be blocked"
                assert chat_data["tool_calls_executed"] == [
                    "search_flights",
                    "get_flight_seats_summary",
                    "prepare_ticket_purchase",
                    "confirm_pending_purchase",
                ]

                pending = chat_data["pending_purchase"]
                assert pending is not None
                assert pending["status"] == "AWAITING_CONFIRMATION"
                assert Decimal(str(pending["total_amount"])) == Decimal("150.00")
                assert len(pending["legs"]) == 1

                leg = pending["legs"][0]
                hold_token = leg["hold_token"]
                held_seat_id = leg["seats"][0]["flight_seat_id"]
                held_seat_number = leg["seats"][0]["seat_number"]
                assert held_seat_number[-1] in ("A", "F")

                # Verify Redis seat hold state
                redis = get_redis_client()
                assert await redis.hget(f"flight:{target_flight_id}:seats", str(held_seat_id)) == "HELD"

                # Cross-customer isolation check
                other_session_resp = await client.get(
                    f"/api/v1/assistant/sessions/{session_id}",
                    headers=headers2,
                )
                assert other_session_resp.status_code == 404

                other_confirm_resp = await client.post(
                    "/api/v1/assistant/confirm",
                    headers=headers2,
                    json={
                        "session_id": session_id,
                        "confirmation_id": pending["confirmation_id"],
                    },
                )
                assert other_confirm_resp.status_code == 404

                # Deterministic confirmation by owning customer
                confirm_resp = await client.post(
                    "/api/v1/assistant/confirm",
                    headers=headers1,
                    json={
                        "session_id": session_id,
                        "confirmation_id": pending["confirmation_id"],
                    },
                )
                assert confirm_resp.status_code == 201, confirm_resp.text
                booking_data = confirm_resp.json()
                assert booking_data["status"] == "PAID"
                assert booking_data["customer_id"] == cust1_id
                assert Decimal(str(booking_data["total_amount"])) == Decimal("150.00")
                assert len(booking_data["tickets"]) == 1
                ticket = booking_data["tickets"][0]
                assert ticket["passenger_name"] == "Elena Vance"
                assert ticket["flight_seat_id"] == held_seat_id

                # Verify Redis seat map transitioned to BOOKED and hold key removed
                assert await redis.hget(f"flight:{target_flight_id}:seats", str(held_seat_id)) == "BOOKED"
                assert await redis.get(f"seat_hold:{hold_token}") is None

                # Verify ticket PDF vault endpoint works
                pdf_resp = await client.get(f"/api/v1/tickets/{ticket['ticket_id']}/pdf?redirect=false")
                assert pdf_resp.status_code == 200
                assert "download_url" in pdf_resp.json()

                # Clean up test booking so seeded inventory returns to AVAILABLE
                cancel_resp = await client.post(f"/api/v1/bookings/{booking_data['booking_id']}/cancel")
                assert cancel_resp.status_code == 200
    finally:
        stream_worker.stop()
        worker_task.cancel()
        try:
            await worker_task
        except asyncio.CancelledError:
            pass


@pytest.mark.asyncio
async def test_assistant_next_turn_conversational_confirm_and_cancel_hold(monkeypatch):
    """Test Turn 1 hold -> Turn 2 conversational confirm, plus cancel-hold & round-trip rollback."""
    await stream_worker.init_consumer_group()
    worker_task = asyncio.create_task(stream_worker.run_loop())

    try:
        async with lifespan(app):
            async with async_session_factory() as db:
                cust_id = (
                    await db.execute(select(Customer.customer_id).limit(1))
                ).scalar_one()

                now_utc = datetime.now(timezone.utc)
                flights = (
                    await db.execute(
                        select(Flight)
                        .join(FlightSeat, Flight.flight_id == FlightSeat.flight_id)
                        .where(
                            Flight.status == "SCHEDULED",
                            Flight.departure_time > now_utc + timedelta(hours=1),
                            FlightSeat.status == "AVAILABLE",
                        )
                        .distinct()
                        .limit(2)
                    )
                ).scalars().all()
                assert len(flights) >= 2
                f1_id = flights[0].flight_id
                f2_id = flights[1].flight_id

                await seat_inventory.get_or_load_seat_map(f1_id, db_session_or_conn=db)
                f2_seats = await seat_inventory.get_or_load_seat_map(f2_id, db_session_or_conn=db)
                avail_f2 = [s for s in f2_seats if s["status"] == "AVAILABLE"]
                assert avail_f2
                blocked_seat = avail_f2[0]

            monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-gemini-key")

            # Hold blocked_seat on flight 2 externally to test leg-1 rollback during round-trip failure
            ok_block, blocker_tok, _ = await seat_inventory.hold_seats_atomic(
                flight_id=f2_id,
                flight_seat_ids=[blocked_seat["flight_seat_id"]],
                customer_id=999999,
                ttl_seconds=120,
            )
            assert ok_block

            mode = {"phase": "hold_fail_rollback"}

            async def fake_gemini(**kwargs):
                p = mode["phase"]
                if p == "hold_fail_rollback":
                    mode["phase"] = "hold_fail_done"
                    return {
                        "content": {
                            "role": "model",
                            "parts": [
                                {
                                    "functionCall": {
                                        "name": "prepare_ticket_purchase",
                                        "args": {
                                            "legs": [
                                                {
                                                    "flight_id": f1_id,
                                                    "passenger_names": ["Round Trip Tester"],
                                                    "seat_class": "BUSINESS",
                                                },
                                                {
                                                    "flight_id": f2_id,
                                                    "passenger_names": ["Round Trip Tester"],
                                                    "seat_numbers": [blocked_seat["seat_number"]],
                                                },
                                            ]
                                        },
                                    }
                                }
                            ],
                        }
                    }
                if p == "hold_fail_done":
                    return {
                        "content": {
                            "role": "model",
                            "parts": [{"text": "That return seat is unavailable; nothing was held."}],
                        }
                    }
                if p == "hold_ok":
                    mode["phase"] = "hold_ok_done"
                    return {
                        "content": {
                            "role": "model",
                            "parts": [
                                {
                                    "functionCall": {
                                        "name": "prepare_ticket_purchase",
                                        "args": {
                                            "legs": [
                                                {
                                                    "flight_id": f1_id,
                                                    "passenger_names": ["Business Flyer"],
                                                    "seat_class": "BUSINESS",
                                                }
                                            ]
                                        },
                                    }
                                }
                            ],
                        }
                    }
                if p == "hold_ok_done":
                    return {
                        "content": {
                            "role": "model",
                            "parts": [{"text": "Held Business seat. Reply confirm to buy."}],
                        }
                    }
                if p == "confirm_next_turn":
                    mode["phase"] = "confirm_done"
                    # Extract confirmation_id from system instruction JSON
                    sys_text = kwargs["system_instruction"]
                    cid_match = sys_text.split('"confirmation_id":"')[1].split('"')[0]
                    return {
                        "content": {
                            "role": "model",
                            "parts": [
                                {
                                    "functionCall": {
                                        "name": "confirm_pending_purchase",
                                        "args": {"confirmation_id": cid_match},
                                    }
                                }
                            ],
                        }
                    }
                return {
                    "content": {
                        "role": "model",
                        "parts": [{"text": "Purchased successfully!"}],
                    }
                }

            monkeypatch.setattr(gemini_client, "generate_content", fake_gemini)

            token = create_access_token(subject=cust_id)
            headers = {"Authorization": f"Bearer {token}"}
            transport = httpx.ASGITransport(app=app)

            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                # 1. Round-trip leg 2 failure must roll back leg 1 hold
                resp_rb = await client.post(
                    "/api/v1/assistant/chat",
                    headers=headers,
                    json={"message": "Hold round-trip business"},
                )
                assert resp_rb.status_code == 200
                assert resp_rb.json()["pending_purchase"] is None
                f1_map_after = await seat_inventory.get_or_load_seat_map(f1_id)
                assert all(s["status"] != "HELD" for s in f1_map_after), "Leg 1 hold must be rolled back"

                # Release blocker hold
                await seat_inventory.release_hold_atomic(blocker_tok)

                # 2. Hold Business seat then cancel via /cancel-hold
                mode["phase"] = "hold_ok"
                resp_hold = await client.post(
                    "/api/v1/assistant/chat",
                    headers=headers,
                    json={"message": "Hold business on outbound"},
                )
                assert resp_hold.status_code == 200
                sid = resp_hold.json()["session_id"]
                pending = resp_hold.json()["pending_purchase"]
                assert pending is not None
                assert Decimal(str(pending["total_amount"])) == Decimal("250.00")
                held_seat_id = pending["legs"][0]["seats"][0]["flight_seat_id"]

                cancel_hold_resp = await client.post(
                    "/api/v1/assistant/cancel-hold",
                    headers=headers,
                    json={"session_id": sid, "confirmation_id": pending["confirmation_id"]},
                )
                assert cancel_hold_resp.status_code == 200
                assert cancel_hold_resp.json()["released"] is True
                redis = get_redis_client()
                assert await redis.hget(f"flight:{f1_id}:seats", str(held_seat_id)) == "AVAILABLE"

                # 3. Hold again, then confirm conversationally in Turn 2
                mode["phase"] = "hold_ok"
                resp_hold2 = await client.post(
                    "/api/v1/assistant/chat",
                    headers=headers,
                    json={"session_id": sid, "message": "Hold business again"},
                )
                assert resp_hold2.status_code == 200
                assert resp_hold2.json()["pending_purchase"] is not None

                mode["phase"] = "confirm_next_turn"
                resp_conf = await client.post(
                    "/api/v1/assistant/chat",
                    headers=headers,
                    json={"session_id": sid, "message": "Yes, confirm and buy it"},
                )
                assert resp_conf.status_code == 200, resp_conf.text
                conf_data = resp_conf.json()
                assert conf_data["confirmed_booking"] is not None
                assert conf_data["confirmed_booking"]["status"] == "PAID"
                assert Decimal(str(conf_data["confirmed_booking"]["total_amount"])) == Decimal("250.00")

                # Clean up booking
                bid = conf_data["confirmed_booking"]["booking_id"]
                await client.post(f"/api/v1/bookings/{bid}/cancel")
                await client.delete(f"/api/v1/assistant/sessions/{sid}", headers=headers)
    finally:
        stream_worker.stop()
        worker_task.cancel()
        try:
            await worker_task
        except asyncio.CancelledError:
            pass


@pytest.mark.asyncio
async def test_gemini_client_429_fallback_cooldown_and_400_recovery(monkeypatch):
    """Verify 429 triggers fallback model + Redis cooldown, 400 strips incompatible thinking/signature, and mixed 429/404 preserves 429."""
    test_key = f"test-429-fallback-{uuid.uuid4().hex}"
    mixed_key = f"test-429-mixed-{uuid.uuid4().hex}"
    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        body = json.loads(request.content.decode("utf-8"))
        api_key = request.headers.get("x-goog-api-key")
        calls.append({"url": url, "body": body, "api_key": api_key})

        if api_key == mixed_key:
            if "gemini-3-flash-preview" in url:
                return httpx.Response(
                    429,
                    json={
                        "error": {
                            "message": "Quota exceeded. Please retry in 7.2s.",
                            "details": [{"retryDelay": "7.2s"}],
                        }
                    },
                )
            return httpx.Response(404, json={"error": {"message": "Model not found"}})

        if "gemini-3-flash-preview" in url:
            return httpx.Response(
                429,
                json={
                    "error": {
                        "message": "Too many requests",
                        "details": [{"retryDelay": "12s"}],
                    }
                },
            )

        # Fallback model receives 400 on first call if thinkingConfig is sent, then 400 if thoughtSignature sent
        gen_cfg = body.get("generationConfig") or {}
        if "thinkingConfig" in gen_cfg:
            return httpx.Response(
                400,
                json={"error": {"message": "Unknown name 'thinkingLevel' in thinkingConfig"}},
            )
        has_sig = any(
            isinstance(part, dict) and "thoughtSignature" in part
            for item in body.get("contents") or []
            for part in item.get("parts") or []
        )
        if has_sig:
            return httpx.Response(
                400,
                json={"error": {"message": "Invalid thoughtSignature from prior model"}},
            )

        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "role": "model",
                            "parts": [{"text": "Recovered via fallback model"}],
                        }
                    }
                ]
            },
        )

    mock_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(gemini_client, "_get_http_client", lambda: mock_http)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", test_key)
    monkeypatch.setattr(settings, "GEMINI_MODEL", "gemini-3-flash-preview")
    monkeypatch.setattr(settings, "GEMINI_FALLBACK_MODELS", "gemini-3.1-flash-lite")

    redis = get_redis_client()
    try:
        # 1. Primary hits 429 -> falls back to gemini-3.1-flash-lite -> strips thinkingConfig + thoughtSignature -> 200
        res1 = await gemini_client.generate_content(
            system_instruction="Be concise",
            contents=[
                {
                    "role": "model",
                    "parts": [{"functionCall": {"name": "search_flights", "args": {}}, "thoughtSignature": "sig-123"}],
                }
            ],
            function_declarations=[],
        )
        assert res1["content"]["parts"][0]["text"] == "Recovered via fallback model"
        assert "gemini-3-flash-preview" in calls[0]["url"]
        assert "gemini-3.1-flash-lite" in calls[-1]["url"]

        # Verify cooldown key was recorded for primary and sticky active model was set to fallback
        assert await redis.exists(gemini_client._cooldown_cache_key(test_key, "gemini-3-flash-preview")) == 1
        assert await redis.get(gemini_client._active_model_cache_key(test_key)) == "gemini-3.1-flash-lite"

        # 2. Next call skips primary (in cooldown + non-sticky) and hits gemini-3.1-flash-lite directly first
        calls.clear()
        res2 = await gemini_client.generate_content(
            system_instruction="Be concise",
            contents=[{"role": "user", "parts": [{"text": "Next turn"}]}],
            function_declarations=[],
        )
        assert res2["content"]["parts"][0]["text"] == "Recovered via fallback model"
        assert all("gemini-3.1-flash-lite" in c["url"] for c in calls)
        assert not any("gemini-3-flash-preview" in c["url"] for c in calls)

        # 3. Mixed 429 then 404 preserves HTTP 429 with parsed Retry-After (ceil(7.2) == 8)
        monkeypatch.setattr(settings, "GEMINI_API_KEY", mixed_key)
        with pytest.raises(HTTPException) as exc_429:
            await gemini_client.generate_content(
                system_instruction="Be concise",
                contents=[{"role": "user", "parts": [{"text": "Hi"}]}],
                function_declarations=[],
            )
        assert exc_429.value.status_code == 429
        assert exc_429.value.headers["Retry-After"] == "8"
    finally:
        for k_prefix in (test_key, mixed_key):
            await redis.delete(
                gemini_client._active_model_cache_key(k_prefix),
                gemini_client._cooldown_cache_key(k_prefix, "gemini-3-flash-preview"),
                gemini_client._cooldown_cache_key(k_prefix, "gemini-3.1-flash-lite"),
            )
        await redis.delete(
            gemini_client._no_thinking_cache_key("gemini-3-flash-preview"),
            gemini_client._no_thinking_cache_key("gemini-3.1-flash-lite"),
        )
        await mock_http.aclose()


@pytest.mark.asyncio
async def test_search_flights_empty_date_returns_upcoming_and_blocks_day_probing():
    """Verify empty exact-date search returns upcoming flights + cabins in 1 call and blocks day-by-day probing."""
    async with lifespan(app):
        async with async_session_factory() as db:
            now_utc = datetime.now(timezone.utc)
            # Find a route with a future flight at least 4 days out so we have an empty >=2-day gap before it
            future_flight = (
                await db.execute(
                    select(Flight)
                    .where(
                        Flight.status == "SCHEDULED",
                        Flight.departure_time > now_utc + timedelta(days=4),
                    )
                    .order_by(Flight.departure_time.asc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            assert future_flight is not None, "Need a future flight at least 4 days out"

            orig = future_flight.departure_airport
            dest = future_flight.arrival_airport

            # Find the very first upcoming flight on (orig, dest) starting tomorrow
            earliest_on_route = (
                await db.execute(
                    select(Flight)
                    .where(
                        Flight.departure_airport == orig,
                        Flight.arrival_airport == dest,
                        Flight.status == "SCHEDULED",
                        Flight.departure_time >= datetime.combine(now_utc.date() + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc),
                    )
                    .order_by(Flight.departure_time.asc())
                    .limit(1)
                )
            ).scalar_one()
            first_dep_date = earliest_on_route.departure_time.date()
            probe_date = now_utc.date() + timedelta(days=1)

            if (first_dep_date - probe_date).days < 2:
                # Pick a guaranteed empty gap well after all flights (tests both empty window and far-future fallback)
                probe_date = date(2032, 1, 1)

            cust_row = (
                await db.execute(select(Customer).order_by(Customer.customer_id.asc()).limit(1))
            ).scalar_one()

        cust = CustomerResponse.model_validate(cust_row)
        state = AssistantSessionState(session_id="sess-test-search", customer_id=cust.customer_id)
        ctx = AssistantTurnContext(customer=cust, session_state=state, turn_id="turn-1")

        # 1. Search on empty date automatically returns earliest_upcoming_flights + available_cabins
        out1 = await dispatch_tool_call(
            "search_flights",
            {"origin": orig, "destination": dest, "departure_date": probe_date.isoformat()},
            ctx,
        )
        assert out1["total"] == 0
        assert len(out1["earliest_upcoming_flights"]) >= 1
        assert len(ctx.flights_suggested) >= 1
        first_upcoming = out1["earliest_upcoming_flights"][0]
        assert "available_cabins" in first_upcoming
        assert "ECONOMY" in first_upcoming["available_cabins"]
        assert "plane_id" not in first_upcoming

        # 2. Probing next day inside the verified empty window must short-circuit without new DB search
        next_day = (probe_date + timedelta(days=1)).isoformat()
        out2 = await dispatch_tool_call(
            "search_flights",
            {"origin": orig, "destination": dest, "departure_date": next_day},
            ctx,
        )
        assert out2.get("duplicate_call_avoided") is True
        assert ctx.last_call_was_cached_duplicate is True
        assert out2["earliest_upcoming_flights"] == out1["earliest_upcoming_flights"]

        # 3. Searching directly on the actual earliest flight date is NOT falsely blocked
        actual_first_date = str(first_upcoming["departure_time"])[:10]
        out_actual = await dispatch_tool_call(
            "search_flights",
            {"origin": orig, "destination": dest, "departure_date": actual_first_date},
            ctx,
        )
        assert out_actual.get("duplicate_call_avoided") is not True
        assert out_actual["total"] >= 1

        # 4. Far-future date beyond schedule horizon still falls back to earliest upcoming scheduled flights
        ctx_far = AssistantTurnContext(customer=cust, session_state=state, turn_id="turn-2")
        out_far = await dispatch_tool_call(
            "search_flights",
            {"origin": orig, "destination": dest, "departure_date": "2035-06-15"},
            ctx_far,
        )
        assert out_far["total"] == 0
        assert len(out_far["earliest_upcoming_flights"]) >= 1


@pytest.mark.asyncio
async def test_assistant_session_persists_recent_flights_and_direct_hold(monkeypatch):
    """Verify Turn 1 discovered flights persist in session state and Turn 2 books directly without re-searching."""
    async with lifespan(app):
        async with async_session_factory() as db:
            cust_row = (
                await db.execute(select(Customer).order_by(Customer.customer_id.asc()).limit(1))
            ).scalar_one()
            now_utc = datetime.now(timezone.utc)
            flight_row = (
                await db.execute(
                    select(Flight)
                    .join(FlightSeat, Flight.flight_id == FlightSeat.flight_id)
                    .join(Seat, FlightSeat.seat_id == Seat.seat_id)
                    .where(
                        Flight.status == "SCHEDULED",
                        Flight.departure_time > now_utc + timedelta(hours=1),
                        FlightSeat.status == "AVAILABLE",
                        Seat.seat_class == "ECONOMY",
                    )
                    .order_by(Flight.departure_time.asc(), Flight.flight_id.asc())
                    .limit(1)
                )
            ).scalar_one()
            await seat_inventory.get_or_load_seat_map(flight_row.flight_id, db_session_or_conn=db)
            await get_redis_client().delete(
                f"cache:search:{flight_row.departure_airport}:{flight_row.arrival_airport}:{flight_row.departure_time.date().isoformat()}:p1:s5"
            )

        monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-session-flights-key")
        captured_turn2_sys: list[str] = []
        turn_phase = {"turn": 1, "step": 0}

        async def fake_gemini(**kwargs):
            step = turn_phase["step"]
            turn_phase["step"] += 1

            if turn_phase["turn"] == 1:
                if step == 0:
                    return {
                        "content": {
                            "role": "model",
                            "parts": [
                                {
                                    "functionCall": {
                                        "name": "search_flights",
                                        "args": {
                                            "origin": flight_row.departure_airport,
                                            "destination": flight_row.arrival_airport,
                                            "departure_date": flight_row.departure_time.date().isoformat(),
                                        },
                                    }
                                }
                            ],
                        }
                    }
                return {
                    "content": {
                        "role": "model",
                        "parts": [{"text": f"Found {flight_row.flight_number} (ID #{flight_row.flight_id})."}],
                    }
                }

            # Turn 2: inspect system_instruction and call prepare_ticket_purchase directly (0 search / 0 seat summary calls)
            captured_turn2_sys.append(kwargs["system_instruction"])
            if step == 0:
                return {
                    "content": {
                        "role": "model",
                        "parts": [
                            {
                                "functionCall": {
                                    "name": "prepare_ticket_purchase",
                                    "args": {
                                        "legs": [
                                            {
                                                "flight_id": flight_row.flight_id,
                                                "passenger_names": [f"{cust_row.first_name} {cust_row.last_name}"],
                                                "seat_class": "ECONOMY",
                                            }
                                        ]
                                    },
                                }
                            }
                        ],
                    }
                }
            return {
                "content": {
                    "role": "model",
                    "parts": [{"text": "Held your Economy seat on the earliest flight. Please confirm."}],
                }
            }

        monkeypatch.setattr(gemini_client, "generate_content", fake_gemini)

        token = create_access_token(subject=cust_row.customer_id)
        headers = {"Authorization": f"Bearer {token}"}
        transport = httpx.ASGITransport(app=app)

        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r1 = await client.post(
                "/api/v1/assistant/chat",
                headers=headers,
                json={"message": f"Flights from {flight_row.departure_airport} to {flight_row.arrival_airport}"},
            )
            assert r1.status_code == 200
            sid = r1.json()["session_id"]
            assert r1.json()["tool_calls_executed"] == ["search_flights"]
            assert len(r1.json()["flights_suggested"]) >= 1

            # Verify session endpoint returns persisted flights_suggested
            sess_resp = await client.get(f"/api/v1/assistant/sessions/{sid}", headers=headers)
            assert sess_resp.status_code == 200
            assert any(f["flight_id"] == flight_row.flight_id for f in sess_resp.json()["flights_suggested"])

            # Turn 2: verify Turn 1 flight_id & cabin availability are injected into system_instruction
            turn_phase["turn"] = 2
            turn_phase["step"] = 0
            r2 = await client.post(
                "/api/v1/assistant/chat",
                headers=headers,
                json={"session_id": sid, "message": "book the earliest one in economy class"},
            )
            assert r2.status_code == 200
            d2 = r2.json()
            assert d2["tool_calls_executed"] == ["prepare_ticket_purchase"]
            assert d2["pending_purchase"] is not None
            assert f"flight_id={flight_row.flight_id}" in captured_turn2_sys[0]
            assert "avail(E:" in captured_turn2_sys[0]

            # Clean up hold & session
            await client.delete(f"/api/v1/assistant/sessions/{sid}", headers=headers)


@pytest.mark.asyncio
async def test_assistant_duplicate_loop_breaker_and_cabin_error_details(monkeypatch):
    """Verify duplicate read-only tool loop breaks cleanly and failed seat pick includes cabin availability."""
    async with lifespan(app):
        async with async_session_factory() as db:
            cust_row = (
                await db.execute(select(Customer).order_by(Customer.customer_id.asc()).limit(1))
            ).scalar_one()
            flight_row = (
                await db.execute(
                    select(Flight).where(Flight.status == "SCHEDULED").limit(1)
                )
            ).scalar_one()
            await seat_inventory.get_or_load_seat_map(flight_row.flight_id, db_session_or_conn=db)

        # 1. Verify prepare_ticket_purchase failure returns available_cabins directly
        cust = CustomerResponse.model_validate(cust_row)
        state = AssistantSessionState(session_id="sess-err", customer_id=cust.customer_id)
        ctx = AssistantTurnContext(customer=cust, session_state=state, turn_id="t-err")
        err_out = await dispatch_tool_call(
            "prepare_ticket_purchase",
            {
                "legs": [
                    {
                        "flight_id": flight_row.flight_id,
                        "passenger_names": [f"{cust.first_name} {cust.last_name}"],
                        "seat_numbers": ["999Z"],
                    }
                ]
            },
            ctx,
        )
        assert err_out["status_code"] == 409
        assert "available_cabins" in err_out

        # 2. Verify assistant_service breaks out early if model loops on identical list_airports calls
        monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-dup-loop-key")
        monkeypatch.setattr(settings, "ASSISTANT_MAX_TOOL_ITERATIONS", 6)
        call_count = {"n": 0}

        async def infinite_duplicate_gemini(**kwargs):
            call_count["n"] += 1
            return {
                "content": {
                    "role": "model",
                    "parts": [{"functionCall": {"name": "list_airports", "args": {}}}],
                }
            }

        monkeypatch.setattr(gemini_client, "generate_content", infinite_duplicate_gemini)
        resp = await assistant_service.chat(customer=cust, message="List airports")
        # 1st call executes, 2nd call (dup #1) warns, 3rd call (dup #2) breaks -> 3 calls instead of 6
        assert call_count["n"] == 3
        assert len(resp.tool_calls_executed) == 3
        await assistant_service.delete_session(cust.customer_id, resp.session_id)


@pytest.mark.asyncio
async def test_gemini_client_skips_cooldown_recovers_503_and_handles_reverse_400_and_timeout(monkeypatch):
    """Verify cooldown models are skipped, transient 503 retries once cleanly, reverse-order 400s recover, and 400-retry timeouts do not 500."""
    key_503 = f"test-503-{uuid.uuid4().hex}"
    key_rev400 = f"test-rev400-{uuid.uuid4().hex}"
    key_timeout400 = f"test-to400-{uuid.uuid4().hex}"
    calls: list[dict] = []
    state_flags = {"lite_503_count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        body = json.loads(request.content.decode("utf-8"))
        api_key = request.headers.get("x-goog-api-key")
        calls.append({"url": url, "body": body, "api_key": api_key})

        if api_key == key_503:
            if "gemini-3-flash-preview" in url:
                return httpx.Response(
                    429,
                    json={"error": {"message": "Quota exceeded for metric: generate_content_free_tier_requests, limit: 20"}},
                )
            if "gemini-3.1-flash-lite" in url:
                state_flags["lite_503_count"] += 1
                if state_flags["lite_503_count"] == 1:
                    return httpx.Response(503, json={"error": {"message": "High demand"}})
                return httpx.Response(
                    200,
                    json={"candidates": [{"content": {"role": "model", "parts": [{"text": "Recovered from 503"}]}}]},
                )

        if api_key == key_rev400:
            # Reject thoughtSignature FIRST, then reject thinkingConfig SECOND
            has_sig = any(
                isinstance(part, dict) and "thoughtSignature" in part
                for item in body.get("contents") or []
                for part in item.get("parts") or []
            )
            if has_sig:
                return httpx.Response(400, json={"error": {"message": "Invalid thoughtSignature"}})
            if "thinkingConfig" in (body.get("generationConfig") or {}):
                return httpx.Response(400, json={"error": {"message": "Unknown field thinkingConfig"}})
            return httpx.Response(
                200,
                json={"candidates": [{"content": {"role": "model", "parts": [{"text": "Reverse 400 OK"}]}}]},
            )

        if api_key == key_timeout400:
            if "gemini-3-flash-preview" in url:
                if "thinkingConfig" in (body.get("generationConfig") or {}):
                    return httpx.Response(400, json={"error": {"message": "Unknown field thinkingConfig"}})
                raise httpx.ReadTimeout("Timed out on 400 retry", request=request)
            return httpx.Response(
                200,
                json={"candidates": [{"content": {"role": "model", "parts": [{"text": "Fallback after timeout"}]}}]},
            )

        return httpx.Response(500, json={"error": {"message": "Unexpected"}})

    mock_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(gemini_client, "_get_http_client", lambda: mock_http)
    monkeypatch.setattr(settings, "GEMINI_MODEL", "gemini-3-flash-preview")
    monkeypatch.setattr(settings, "GEMINI_FALLBACK_MODELS", "gemini-3.1-flash-lite")

    redis = get_redis_client()
    try:
        # 1. Primary already in cooldown; fallback returns 503 once then 200 on brief retry without calling primary
        await gemini_client._mark_model_cooldown(key_503, "gemini-3-flash-preview", 60, is_daily_quota=True)
        monkeypatch.setattr(settings, "GEMINI_API_KEY", key_503)
        res_503 = await gemini_client.generate_content(
            system_instruction="Be concise",
            contents=[{"role": "user", "parts": [{"text": "Hi"}]}],
            function_declarations=[],
        )
        assert res_503["content"]["parts"][0]["text"] == "Recovered from 503"
        assert all("gemini-3.1-flash-lite" in c["url"] for c in calls)
        assert not any("gemini-3-flash-preview" in c["url"] for c in calls)

        # 2. If ALL models are in cooldown, fast-fail 429 without sending any HTTP request
        calls.clear()
        await gemini_client._mark_model_cooldown(key_503, "gemini-3.1-flash-lite", 15)
        with pytest.raises(HTTPException) as exc_cd:
            await gemini_client.generate_content(
                system_instruction="Be concise",
                contents=[{"role": "user", "parts": [{"text": "Hi"}]}],
                function_declarations=[],
            )
        assert exc_cd.value.status_code == 429
        assert calls == []

        # 3. Reverse-order 400 (thoughtSignature rejected first, then thinkingConfig rejected second)
        calls.clear()
        monkeypatch.setattr(settings, "GEMINI_API_KEY", key_rev400)
        monkeypatch.setattr(settings, "GEMINI_FALLBACK_MODELS", "")
        res_rev = await gemini_client.generate_content(
            system_instruction="Be concise",
            contents=[{"role": "model", "parts": [{"text": "prev", "thoughtSignature": "sig-x"}]}],
            function_declarations=[],
        )
        assert res_rev["content"]["parts"][0]["text"] == "Reverse 400 OK"
        assert len(calls) == 3

        # 4. Timeout inside a 400 retry must fall back cleanly instead of raising unhandled ReadTimeout
        await redis.delete(gemini_client._no_thinking_cache_key("gemini-3-flash-preview"))
        calls.clear()
        monkeypatch.setattr(settings, "GEMINI_API_KEY", key_timeout400)
        monkeypatch.setattr(settings, "GEMINI_FALLBACK_MODELS", "gemini-3.1-flash-lite")
        res_to = await gemini_client.generate_content(
            system_instruction="Be concise",
            contents=[{"role": "user", "parts": [{"text": "Hi"}]}],
            function_declarations=[],
        )
        assert res_to["content"]["parts"][0]["text"] == "Fallback after timeout"
    finally:
        for k_prefix in (key_503, key_rev400, key_timeout400):
            await redis.delete(
                gemini_client._active_model_cache_key(k_prefix),
                gemini_client._cooldown_cache_key(k_prefix, "gemini-3-flash-preview"),
                gemini_client._cooldown_cache_key(k_prefix, "gemini-3.1-flash-lite"),
            )
        await redis.delete(
            gemini_client._no_thinking_cache_key("gemini-3-flash-preview"),
            gemini_client._no_thinking_cache_key("gemini-3.1-flash-lite"),
        )
        await mock_http.aclose()


@pytest.mark.asyncio
async def test_assistant_tools_normalization_duplicate_seats_and_hold_preservation():
    """Verify normalized search deduplication, seat summary persistence, duplicate seat rejection, and hold preservation on bad input."""
    async with lifespan(app):
        async with async_session_factory() as db:
            cust_row = (
                await db.execute(select(Customer).order_by(Customer.customer_id.asc()).limit(1))
            ).scalar_one()
            now_utc = datetime.now(timezone.utc)
            flight_row = (
                await db.execute(
                    select(Flight)
                    .join(FlightSeat, Flight.flight_id == FlightSeat.flight_id)
                    .join(Seat, FlightSeat.seat_id == Seat.seat_id)
                    .where(
                        Flight.status == "SCHEDULED",
                        Flight.departure_time > now_utc + timedelta(hours=1),
                        FlightSeat.status == "AVAILABLE",
                        Seat.seat_class == "ECONOMY",
                    )
                    .order_by(Flight.departure_time.asc(), Flight.flight_id.asc())
                    .limit(1)
                )
            ).scalar_one()
            await seat_inventory.get_or_load_seat_map(flight_row.flight_id, db_session_or_conn=db)
            await get_redis_client().delete(
                f"cache:search:{flight_row.departure_airport}:{flight_row.arrival_airport}:{flight_row.departure_time.date().isoformat()}:p1:s5"
            )

        cust = CustomerResponse.model_validate(cust_row)
        state = AssistantSessionState(session_id="sess-norm", customer_id=cust.customer_id)
        ctx = AssistantTurnContext(customer=cust, session_state=state, turn_id="t-norm")

        # 1. Normalized search cache deduplicates city name vs IATA code & default pagination
        dep_iso = flight_row.departure_time.date().isoformat()
        s1 = await dispatch_tool_call(
            "search_flights",
            {"origin": flight_row.departure_airport, "destination": flight_row.arrival_airport, "departure_date": dep_iso},
            ctx,
        )
        assert s1["total"] >= 1
        s2 = await dispatch_tool_call(
            "search_flights",
            {"origin": flight_row.departure_airport.lower(), "destination": flight_row.arrival_airport.lower(), "departure_date": dep_iso, "page": 1, "page_size": 5},
            ctx,
        )
        assert s2.get("duplicate_call_avoided") is True
        assert ctx.last_call_was_cached_duplicate is True

        # 2. get_flight_seats_summary records inspected flight in ctx.flights_suggested & ctx.flight_cabins
        ctx_seats = AssistantTurnContext(customer=cust, session_state=state, turn_id="t-seats")
        sum_out = await dispatch_tool_call("get_flight_seats_summary", {"flight_id": flight_row.flight_id}, ctx_seats)
        assert "cabins" in sum_out
        assert any(f.flight_id == flight_row.flight_id for f in ctx_seats.flights_suggested)
        assert str(flight_row.flight_id) in ctx_seats.flight_cabins

        # 3. Stage a valid hold, then test that invalid leg input preserves the active hold
        ok_hold = await dispatch_tool_call(
            "prepare_ticket_purchase",
            {
                "legs": [
                    {
                        "flight_id": flight_row.flight_id,
                        "passenger_names": ["Valid Flyer"],
                        "seat_class": "ECONOMY",
                    }
                ]
            },
            ctx,
        )
        assert ok_hold["status"] == "AWAITING_CONFIRMATION"
        active_conf_id = ok_hold["pending_purchase"]["confirmation_id"]
        active_hold_tok = ok_hold["pending_purchase"]["legs"][0]["hold_token"]

        bad_dup = await dispatch_tool_call(
            "prepare_ticket_purchase",
            {
                "legs": [
                    {
                        "flight_id": flight_row.flight_id,
                        "passenger_names": ["Alice", "Bob"],
                        "seat_numbers": ["15A", "15a"],
                    }
                ]
            },
            ctx,
        )
        assert bad_dup["status_code"] == 400
        assert "duplicate" in bad_dup["error"].lower()
        assert state.pending_purchase is not None
        assert state.pending_purchase.confirmation_id == active_conf_id
        assert await seat_inventory.get_hold_details(active_hold_tok) is not None

        # Clean up active hold
        await dispatch_tool_call("cancel_pending_hold", {"confirmation_id": active_conf_id}, ctx)


@pytest.mark.asyncio
async def test_assistant_confirm_and_cancel_fast_path_zero_gemini_calls(monkeypatch):
    """Verify unambiguous confirm/cancel replies execute in 0 Gemini API calls while compound messages still call Gemini."""
    await stream_worker.init_consumer_group()
    worker_task = asyncio.create_task(stream_worker.run_loop())

    try:
        async with lifespan(app):
            async with async_session_factory() as db:
                cust_row = (
                    await db.execute(select(Customer).order_by(Customer.customer_id.asc()).limit(1))
                ).scalar_one()
                now_utc = datetime.now(timezone.utc)
                flight_row = (
                    await db.execute(
                        select(Flight)
                        .join(FlightSeat, Flight.flight_id == FlightSeat.flight_id)
                        .join(Seat, FlightSeat.seat_id == Seat.seat_id)
                        .where(
                            Flight.status == "SCHEDULED",
                            Flight.departure_time > now_utc + timedelta(hours=1),
                            FlightSeat.status == "AVAILABLE",
                            Seat.seat_class == "ECONOMY",
                        )
                        .order_by(Flight.departure_time.asc(), Flight.flight_id.asc())
                        .limit(1)
                    )
                ).scalar_one()
                await seat_inventory.get_or_load_seat_map(flight_row.flight_id, db_session_or_conn=db)

            cust = CustomerResponse.model_validate(cust_row)
            monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-fast-path-key")
            gemini_call_count = {"n": 0, "mode": "hold"}

            async def fake_gemini(**kwargs):
                gemini_call_count["n"] += 1
                if gemini_call_count["mode"] == "hold" and gemini_call_count["n"] == 1:
                    return {
                        "content": {
                            "role": "model",
                            "parts": [
                                {
                                    "functionCall": {
                                        "name": "prepare_ticket_purchase",
                                        "args": {
                                            "legs": [
                                                {
                                                    "flight_id": flight_row.flight_id,
                                                    "passenger_names": [f"{cust.first_name} {cust.last_name}"],
                                                    "seat_class": "ECONOMY",
                                                }
                                            ]
                                        },
                                    }
                                }
                            ],
                        }
                    }
                return {
                    "content": {
                        "role": "model",
                        "parts": [{"text": "Staged hold or answered compound query."}],
                    }
                }

            monkeypatch.setattr(gemini_client, "generate_content", fake_gemini)
            token = create_access_token(subject=cust.customer_id)
            headers = {"Authorization": f"Bearer {token}"}

            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                # 1. Stage hold -> 2 Gemini calls
                gemini_call_count["mode"] = "hold"
                r1 = await client.post(
                    "/api/v1/assistant/chat",
                    headers=headers,
                    json={"message": f"Hold economy on flight {flight_row.flight_id}"},
                )
                assert r1.status_code == 200
                sid = r1.json()["session_id"]
                assert r1.json()["pending_purchase"] is not None
                assert gemini_call_count["n"] == 2

                # 2. Compound message ("yes confirm, and also show my bookings") still invokes Gemini
                gemini_call_count["n"] = 0
                gemini_call_count["mode"] = "reply"
                r_compound = await client.post(
                    "/api/v1/assistant/chat",
                    headers=headers,
                    json={"session_id": sid, "message": "yes confirm, and also show my bookings"},
                )
                assert r_compound.status_code == 200
                assert gemini_call_count["n"] == 1

                # 3. Unambiguous cancel ("cancel hold") uses 0 Gemini calls
                gemini_call_count["n"] = 0
                r_cancel = await client.post(
                    "/api/v1/assistant/chat",
                    headers=headers,
                    json={"session_id": sid, "message": "cancel hold"},
                )
                assert r_cancel.status_code == 200
                assert r_cancel.json()["pending_purchase"] is None
                assert r_cancel.json()["tool_calls_executed"] == ["cancel_pending_hold"]
                assert gemini_call_count["n"] == 0

                # 4. Stage another hold, then confirm with "yes confirm" using 0 Gemini calls
                gemini_call_count["n"] = 0
                gemini_call_count["mode"] = "hold"
                r2 = await client.post(
                    "/api/v1/assistant/chat",
                    headers=headers,
                    json={"session_id": sid, "message": f"Hold economy on flight {flight_row.flight_id}"},
                )
                assert r2.status_code == 200
                assert r2.json()["pending_purchase"] is not None
                assert gemini_call_count["n"] == 2

                gemini_call_count["n"] = 0
                r_confirm = await client.post(
                    "/api/v1/assistant/chat",
                    headers=headers,
                    json={"session_id": sid, "message": "Yes, confirm!"},
                )
                assert r_confirm.status_code == 200
                d_conf = r_confirm.json()
                assert d_conf["confirmed_booking"] is not None
                assert d_conf["confirmed_booking"]["status"] == "PAID"
                assert d_conf["tool_calls_executed"] == ["confirm_pending_purchase"]
                assert gemini_call_count["n"] == 0

                # Clean up booking and session
                bid = d_conf["confirmed_booking"]["booking_id"]
                await client.post(f"/api/v1/bookings/{bid}/cancel")
                await client.delete(f"/api/v1/assistant/sessions/{sid}", headers=headers)
    finally:
        stream_worker.stop()
        worker_task.cancel()
        try:
            await worker_task
        except asyncio.CancelledError:
            pass
