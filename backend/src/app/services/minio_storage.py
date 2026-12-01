"""MinIO Document Vault Service.

Provides asynchronous/thread-safe in-memory PDF generation via ReportLab,
object storage in MinIO, and presigned download URL generation.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import io
import logging
import os
import random
import threading
from typing import Any
import unicodedata
from minio import Minio
from minio.deleteobjects import DeleteObject
import reportlab
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from app.core.config import settings

logger = logging.getLogger(__name__)

_FONT_INIT_LOCK = threading.Lock()
_UNICODE_FONT_REGULAR_NAME = "BoardingPassUnicode"
_UNICODE_FONT_BOLD_NAME = "BoardingPassUnicode-Bold"
_UNICODE_FONTS_INITIALIZED = False
_UNICODE_CMAPS: dict[str, set[int]] = {}


def _ensure_unicode_fonts() -> tuple[str | None, str | None]:
    """Lazily registers bundled/system Unicode TrueType fonts once in a thread-safe manner."""
    global _UNICODE_FONTS_INITIALIZED
    if _UNICODE_FONTS_INITIALIZED:
        reg = _UNICODE_FONT_REGULAR_NAME if _UNICODE_FONT_REGULAR_NAME in _UNICODE_CMAPS else None
        bold = _UNICODE_FONT_BOLD_NAME if _UNICODE_FONT_BOLD_NAME in _UNICODE_CMAPS else reg
        return reg, bold

    with _FONT_INIT_LOCK:
        if not _UNICODE_FONTS_INITIALIZED:
            rl_fonts_dir = os.path.join(os.path.dirname(reportlab.__file__), "fonts")
            regular_candidates = [
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                os.path.join(rl_fonts_dir, "Vera.ttf"),
            ]
            bold_candidates = [
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                os.path.join(rl_fonts_dir, "VeraBd.ttf"),
            ]
            for path in regular_candidates:
                if os.path.isfile(path):
                    try:
                        font = TTFont(_UNICODE_FONT_REGULAR_NAME, path)
                        pdfmetrics.registerFont(font)
                        _UNICODE_CMAPS[_UNICODE_FONT_REGULAR_NAME] = set(font.face.charToGlyph.keys())
                        break
                    except Exception as e:
                        logger.debug(f"Could not register regular Unicode font {path}: {e}")

            for path in bold_candidates:
                if os.path.isfile(path):
                    try:
                        font = TTFont(_UNICODE_FONT_BOLD_NAME, path)
                        pdfmetrics.registerFont(font)
                        _UNICODE_CMAPS[_UNICODE_FONT_BOLD_NAME] = set(font.face.charToGlyph.keys())
                        break
                    except Exception as e:
                        logger.debug(f"Could not register bold Unicode font {path}: {e}")

            _UNICODE_FONTS_INITIALIZED = True

    reg = _UNICODE_FONT_REGULAR_NAME if _UNICODE_FONT_REGULAR_NAME in _UNICODE_CMAPS else None
    bold = _UNICODE_FONT_BOLD_NAME if _UNICODE_FONT_BOLD_NAME in _UNICODE_CMAPS else reg
    return reg, bold


def _is_cp1252(text: str) -> bool:
    try:
        str(text).encode("cp1252")
        return True
    except UnicodeEncodeError:
        return False


def _prepare_font_and_text(text: str, *, bold: bool = False) -> tuple[str, str]:
    """Selects Helvetica for WinAnsi (cp1252) text, or a Unicode TTFont when non-WinAnsi glyphs appear."""
    type1_font = "Helvetica-Bold" if bold else "Helvetica"
    cleaned = "".join(ch if ch >= " " else " " for ch in str(text))
    try:
        cleaned.encode("cp1252")
        return type1_font, cleaned
    except UnicodeEncodeError:
        pass

    reg_name, bold_name = _ensure_unicode_fonts()
    tt_name = bold_name if bold else reg_name
    if not tt_name or tt_name not in _UNICODE_CMAPS:
        ascii_fallback = (
            unicodedata.normalize("NFKD", cleaned).encode("ascii", "replace").decode("ascii")
        )
        return type1_font, ascii_fallback

    cmap = _UNICODE_CMAPS[tt_name]
    out_chars: list[str] = []
    for ch in cleaned:
        if ord(ch) in cmap:
            out_chars.append(ch)
        else:
            decomposed = [c for c in unicodedata.normalize("NFKD", ch) if ord(c) in cmap and not unicodedata.combining(c)]
            if decomposed:
                out_chars.extend(decomposed)
            else:
                out_chars.append("?")
    return tt_name, "".join(out_chars)


def _fit_font_size(text: str, font_name: str, max_width: float, max_size: float, min_size: float = 8.5) -> float:
    """Computes largest font size in [min_size, max_size] fitting text within max_width."""
    size = max_size
    while size > min_size and pdfmetrics.stringWidth(text, font_name, size) > max_width:
        size -= 0.5
    return max(size, min_size)


def _truncate_to_width(text: str, font_name: str, font_size: float, max_width: float) -> str:
    """Truncates text with '...' so it fits strictly inside max_width."""
    if pdfmetrics.stringWidth(text, font_name, font_size) <= max_width:
        return text
    ellipsis = "..."
    target = text
    while target and pdfmetrics.stringWidth(target + ellipsis, font_name, font_size) > max_width:
        target = target[:-1]
    return (target.rstrip() + ellipsis) if target else ellipsis


def _wrap_text_lines(
    text: str, font_name: str, font_size: float, max_width: float, max_lines: int = 2
) -> list[str]:
    """Wraps text into up to max_lines lines within max_width, breaking long words when needed."""
    if not text:
        return [""]
    words = text.split(" ")
    lines: list[str] = []
    current = ""

    def push_token(tok: str) -> None:
        nonlocal current
        if not current:
            if pdfmetrics.stringWidth(tok, font_name, font_size) <= max_width:
                current = tok
                return
            # Break single overly-long token across character boundaries
            chunk = ""
            for ch in tok:
                if pdfmetrics.stringWidth(chunk + ch, font_name, font_size) <= max_width:
                    chunk += ch
                else:
                    if chunk:
                        lines.append(chunk)
                    chunk = ch
            current = chunk
            return

        candidate = f"{current} {tok}"
        if pdfmetrics.stringWidth(candidate, font_name, font_size) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = ""
            push_token(tok)

    for w in words:
        push_token(w)
    if current:
        lines.append(current)

    if len(lines) <= max_lines:
        return lines

    kept = lines[: max_lines - 1]
    remainder = " ".join(lines[max_lines - 1 :])
    kept.append(_truncate_to_width(remainder, font_name, font_size, max_width))
    return kept


def _draw_fitted_string(
    c: canvas.Canvas,
    x: float,
    y: float,
    text: str,
    max_width: float,
    max_size: float,
    *,
    bold: bool = False,
    min_size: float = 8.5,
) -> None:
    font_name, render_text = _prepare_font_and_text(text, bold=bold)
    size = _fit_font_size(render_text, font_name, max_width, max_size, min_size=min_size)
    final_text = _truncate_to_width(render_text, font_name, size, max_width)
    c.setFont(font_name, size)
    c.drawString(x, y, final_text)


def _format_price(value: Any) -> str:
    if value is None or value == "":
        return "0.00"
    try:
        return f"{Decimal(str(value).strip()):.2f}"
    except (InvalidOperation, ValueError):
        return str(value).strip() or "0.00"


def _format_departure_time(value: Any, *, key_present: bool) -> str:
    if not key_present:
        return "N/A"
    if value is None or value == "":
        return "Scheduled"
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return "Scheduled"
        if stripped.upper() == "N/A":
            return "N/A"
        try:
            dt = datetime.fromisoformat(stripped.replace("Z", "+00:00"))
        except ValueError:
            return stripped[:24]
    else:
        return str(value)[:24]

    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc)
        return dt.strftime("%Y-%m-%d %H:%M UTC")
    return dt.strftime("%Y-%m-%d %H:%M")


class MinioStorageService:
    """Manages document storage in MinIO and in-memory boarding pass PDF rendering."""

    BOARDING_PASS_RENDER_VERSION = "3"

    def __init__(self) -> None:
        self._client: Minio | None = None
        self._signing_client: Minio | None = None
        self._bucket_name: str = settings.MINIO_BUCKET_NAME

    @property
    def client(self) -> Minio:
        if self._client is None:
            self._client = Minio(
                endpoint=settings.minio_endpoint,
                access_key=settings.MINIO_ROOT_USER,
                secret_key=settings.MINIO_ROOT_PASSWORD,
                secure=settings.MINIO_SECURE,
            )
        return self._client

    @property
    def signing_client(self) -> Minio:
        """MinIO client configured with the public-facing endpoint for URL presigning.

        AWS SigV4 presigned URLs calculate the HMAC signature over the exact 'host' header.
        If an internal Docker container name like 'minio:9000' is signed and later replaced
        with 'localhost:9000', MinIO fails signature verification with SignatureDoesNotMatch.
        Specifying region='us-east-1' allows the SDK to sign URLs entirely offline without
        making network calls to the public host.
        """
        if self._signing_client is None:
            if settings.MINIO_PUBLIC_URL:
                public_host = settings.MINIO_PUBLIC_URL.replace("http://", "").replace("https://", "").rstrip("/")
                is_secure = settings.MINIO_PUBLIC_URL.startswith("https://")
            elif settings.MINIO_HOST not in ("minio",):
                public_host = f"{settings.MINIO_HOST}:{settings.MINIO_PORT}"
                is_secure = settings.MINIO_SECURE
            else:
                public_host = f"localhost:{settings.MINIO_PORT}"
                is_secure = settings.MINIO_SECURE

            self._signing_client = Minio(
                endpoint=public_host,
                access_key=settings.MINIO_ROOT_USER,
                secret_key=settings.MINIO_ROOT_PASSWORD,
                secure=is_secure,
                region="us-east-1",
            )
        return self._signing_client

    def ensure_bucket_exists(self) -> None:
        """Verifies or creates the default empty document vault bucket."""
        try:
            if not self.client.bucket_exists(self._bucket_name):
                self.client.make_bucket(self._bucket_name)
                logger.info(f"Initialized MinIO bucket '{self._bucket_name}'.")
        except Exception as e:
            logger.warning(f"Could not verify/create MinIO bucket: {e}")

    def build_ticket_pdf_metadata(self, ticket_status: str | None) -> dict[str, str]:
        """Builds S3 metadata headers used to verify render version and ticket status."""
        normalized_status = str(ticket_status).strip().upper() if ticket_status else "ACTIVE"
        return {
            "x-amz-meta-ticket-render-version": self.BOARDING_PASS_RENDER_VERSION,
            "x-amz-meta-ticket-status": normalized_status,
        }

    def generate_boarding_pass_pdf(self, ticket_data: dict[str, Any]) -> bytes:
        """Renders an airline boarding pass PDF entirely in memory (io.BytesIO).

        Never writes temporary files to disk.
        """
        buffer = io.BytesIO()
        c = canvas.Canvas(buffer, pagesize=letter)
        width, height = letter

        # Background Header Banner
        c.setFillColor(colors.HexColor("#1A365D"))  # Deep Navy
        c.rect(0, height - 100, width, 100, fill=1, stroke=0)

        # Header Text
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 24)
        c.drawString(40, height - 55, "AIRPLANE TICKET & BOARDING PASS")
        c.setFont("Helvetica", 11)
        c.drawString(40, height - 78, "High-Concurrency Cloud Document Vault")

        # Accent Bar
        c.setFillColor(colors.HexColor("#2B6CB0"))
        c.rect(0, height - 105, width, 5, fill=1, stroke=0)

        # Passenger & Flight Details Box
        c.setStrokeColor(colors.HexColor("#CBD5E0"))
        c.setFillColor(colors.HexColor("#F7FAFC"))
        c.roundRect(35, height - 360, width - 70, 240, 8, fill=1, stroke=1)

        # Data Fields
        c.setFillColor(colors.HexColor("#2D3748"))
        c.setFont("Helvetica-Bold", 12)

        raw_booking_code = ticket_data.get("booking_code")
        booking_code = str(raw_booking_code).strip() if raw_booking_code else "N/A"
        raw_ticket_id = ticket_data.get("ticket_id")
        ticket_id = raw_ticket_id if raw_ticket_id is not None and str(raw_ticket_id).strip() else "N/A"
        raw_passenger_name = ticket_data.get("passenger_name")
        passenger_name = str(raw_passenger_name).strip() if raw_passenger_name else "N/A"
        raw_flight_number = ticket_data.get("flight_number")
        flight_number = str(raw_flight_number).strip() if raw_flight_number else "N/A"
        raw_origin = ticket_data.get("departure_airport")
        origin = str(raw_origin).strip() if raw_origin else "N/A"
        raw_destination = ticket_data.get("arrival_airport")
        destination = str(raw_destination).strip() if raw_destination else "N/A"
        departure_time = _format_departure_time(
            ticket_data.get("departure_time"),
            key_present="departure_time" in ticket_data,
        )
        raw_seat = ticket_data.get("seat_number")
        if raw_seat is None or not str(raw_seat).strip():
            raw_seat = ticket_data.get("flight_seat_id")
        seat = str(raw_seat).strip() if raw_seat is not None and str(raw_seat).strip() else "N/A"
        price = _format_price(ticket_data.get("price"))
        raw_status = ticket_data.get("status")
        status = str(raw_status).strip().upper() if raw_status else "ACTIVE"

        if isinstance(ticket_id, int) and not isinstance(ticket_id, bool):
            ticket_num_str = f"TK-{ticket_id:08d}"
        elif isinstance(ticket_id, str) and ticket_id.isdigit():
            ticket_num_str = f"TK-{int(ticket_id):08d}"
        else:
            ticket_num_str = str(ticket_id)

        # Row 1: Passenger & Booking Code
        c.drawString(55, height - 140, "PASSENGER NAME")
        name_max_width = 309.0  # Keeps >=16pt gutter before PNR column at x=380
        name_font, render_name = _prepare_font_and_text(passenger_name, bold=False)
        if pdfmetrics.stringWidth(render_name, name_font, 14) <= name_max_width:
            c.setFont(name_font, 14)
            c.drawString(55, height - 160, render_name)
        else:
            single_size = _fit_font_size(render_name, name_font, name_max_width, 13.5, min_size=10.5)
            if pdfmetrics.stringWidth(render_name, name_font, single_size) <= name_max_width:
                c.setFont(name_font, single_size)
                c.drawString(55, height - 159, render_name)
            else:
                wrap_size = 10.0
                if len(_wrap_text_lines(render_name, name_font, wrap_size, name_max_width, max_lines=99)) > 2:
                    wrap_size = 8.5
                lines = _wrap_text_lines(render_name, name_font, wrap_size, name_max_width, max_lines=2)
                c.setFont(name_font, wrap_size)
                c.drawString(55, height - 154, lines[0])
                if len(lines) > 1:
                    c.drawString(55, height - 166, lines[1])

        c.setFont("Helvetica-Bold", 12)
        c.drawString(380, height - 140, "BOOKING REFERENCE (PNR)")
        c.setFillColor(colors.HexColor("#2B6CB0"))
        _draw_fitted_string(c, 380, height - 162, str(booking_code), max_width=177.0, max_size=16.0, bold=True)

        # Divider
        c.setStrokeColor(colors.HexColor("#E2E8F0"))
        c.line(55, height - 180, width - 55, height - 180)

        # Row 2: Route & Flight
        c.setFillColor(colors.HexColor("#2D3748"))
        c.setFont("Helvetica-Bold", 11)
        c.drawString(55, height - 205, "FLIGHT")
        _draw_fitted_string(c, 55, height - 225, str(flight_number), max_width=115.0, max_size=14.0, bold=True)

        c.setFont("Helvetica-Bold", 11)
        c.drawString(180, height - 205, "ROUTE")
        o_font, o_txt = _prepare_font_and_text(origin, bold=True)
        d_font, d_txt = _prepare_font_and_text(destination, bold=True)
        if o_font == "Helvetica-Bold" and d_font == "Helvetica-Bold":
            route_text = f"{o_txt}  ✈  {d_txt}"
            route_size = _fit_font_size(route_text, "Helvetica-Bold", 190.0, 14.0, min_size=9.5)
            c.setFont("Helvetica-Bold", route_size)
            c.drawString(180, height - 225, route_text)
        else:
            sep = "  ✈  "
            route_size = 14.0
            while route_size > 9.5:
                total_w = (
                    pdfmetrics.stringWidth(o_txt, o_font, route_size)
                    + pdfmetrics.stringWidth(sep, "Helvetica-Bold", route_size)
                    + pdfmetrics.stringWidth(d_txt, d_font, route_size)
                )
                if total_w <= 190.0:
                    break
                route_size -= 0.5
            rx = 180.0
            c.setFont(o_font, route_size)
            c.drawString(rx, height - 225, o_txt)
            rx += pdfmetrics.stringWidth(o_txt, o_font, route_size)
            c.setFont("Helvetica-Bold", route_size)
            c.drawString(rx, height - 225, sep)
            rx += pdfmetrics.stringWidth(sep, "Helvetica-Bold", route_size)
            c.setFont(d_font, route_size)
            c.drawString(rx, height - 225, d_txt)

        c.setFont("Helvetica-Bold", 11)
        c.drawString(380, height - 205, "SEAT")
        c.setFillColor(colors.HexColor("#C53030"))
        _draw_fitted_string(c, 380, height - 225, str(seat), max_width=177.0, max_size=18.0, bold=True)

        # Row 3: Ticket ID & Departure
        c.setFillColor(colors.HexColor("#2D3748"))
        c.setFont("Helvetica-Bold", 11)
        c.drawString(55, height - 265, "TICKET NUMBER")
        _draw_fitted_string(c, 55, height - 285, ticket_num_str, max_width=115.0, max_size=12.0, bold=False)

        c.setFont("Helvetica-Bold", 11)
        c.drawString(180, height - 265, "DEPARTURE TIME")
        _draw_fitted_string(c, 180, height - 285, departure_time, max_width=190.0, max_size=12.0, bold=False)

        c.setFont("Helvetica-Bold", 11)
        c.drawString(380, height - 265, "PRICE & STATUS")
        _draw_fitted_string(c, 380, height - 285, f"${price} USD  [{status}]", max_width=177.0, max_size=12.0, bold=False)

        # Barcode Simulation & Footer
        c.setStrokeColor(colors.HexColor("#A0AEC0"))
        c.setLineWidth(1)
        # Barcode lines
        seed_val = int.from_bytes(hashlib.sha256(str(ticket_id).encode("utf-8")).digest()[:8], "big")
        rng = random.Random(seed_val)
        x = 55
        for _ in range(70):
            bar_w = rng.choice([1, 2, 3])
            c.setLineWidth(bar_w)
            c.line(x, height - 340, x, height - 310)
            x += bar_w + rng.choice([1, 2])

        c.setFont("Helvetica-Oblique", 9)
        c.setFillColor(colors.HexColor("#718096"))
        now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        c.drawString(55, height - 355, f"Generated dynamically on purchase: {now_str}")

        c.save()
        buffer.seek(0)
        return buffer.getvalue()

    def upload_ticket_pdf(
        self,
        booking_code: str,
        ticket_id: int,
        pdf_bytes: bytes,
        metadata: dict[str, str] | None = None,
    ) -> str:
        """Uploads in-memory PDF bytes to MinIO. Returns the S3 object key."""
        object_key = f"tickets/{booking_code}/{ticket_id}.pdf"
        data_stream = io.BytesIO(pdf_bytes)
        self.ensure_bucket_exists()

        self.client.put_object(
            bucket_name=self._bucket_name,
            object_name=object_key,
            data=data_stream,
            length=len(pdf_bytes),
            content_type="application/pdf",
            metadata=metadata,
        )
        return object_key

    def get_presigned_download_url(
        self,
        object_key: str,
        expires_seconds: int = 900,
    ) -> str:
        """Generates a presigned GET download URL (default 15 minutes / 900s)."""
        return self.signing_client.get_presigned_url(
            method="GET",
            bucket_name=self._bucket_name,
            object_name=object_key,
            expires=timedelta(seconds=expires_seconds),
        )

    def object_exists(self, object_key: str) -> bool:
        """Checks if an object exists in the document vault."""
        try:
            self.client.stat_object(self._bucket_name, object_key)
            return True
        except Exception:
            return False

    def get_object_metadata(self, object_key: str) -> dict[str, str] | None:
        """Returns lowercased object metadata headers if the object exists, else None."""
        try:
            stat = self.client.stat_object(self._bucket_name, object_key)
            raw_meta = getattr(stat, "metadata", None) or {}
            return {str(k).lower(): str(v) for k, v in raw_meta.items()}
        except Exception:
            return None

    def delete_ticket_pdf(
        self,
        booking_code: str,
        ticket_id: int,
        *,
        skip_if_status: str | None = None,
    ) -> None:
        """Deletes a ticket PDF object from MinIO if present and not already at skip_if_status."""
        object_key = f"tickets/{booking_code}/{ticket_id}.pdf"
        try:
            if skip_if_status:
                meta = self.get_object_metadata(object_key)
                if meta is None:
                    return
                normalized_skip = str(skip_if_status).strip().upper()
                if (
                    meta.get("x-amz-meta-ticket-status") == normalized_skip
                    and meta.get("x-amz-meta-ticket-render-version") == self.BOARDING_PASS_RENDER_VERSION
                ):
                    return
            self.client.remove_object(self._bucket_name, object_key)
        except Exception as e:
            logger.debug(f"Could not delete MinIO object '{object_key}': {e}")

    def get_object_bytes(self, object_key: str) -> bytes:
        """Retrieves object content bytes directly from MinIO."""
        response = self.client.get_object(self._bucket_name, object_key)
        try:
            return response.read()
        finally:
            response.close()
            response.release_conn()

    def purge_all_objects(self) -> int:
        """Purges all stored objects inside the bucket while keeping the bucket intact."""
        try:
            if not self.client.bucket_exists(self._bucket_name):
                return 0
            objects = self.client.list_objects(self._bucket_name, recursive=True)
            delete_list = [DeleteObject(obj.object_name) for obj in objects]
            if not delete_list:
                return 0
            errors = list(self.client.remove_objects(self._bucket_name, delete_list))
            if errors:
                logger.warning(f"Errors occurred while purging MinIO objects: {errors}")
            return len(delete_list)
        except Exception as e:
            logger.warning(f"Error purging MinIO bucket: {e}")
            return 0


minio_service = MinioStorageService()
