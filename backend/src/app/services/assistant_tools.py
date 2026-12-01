"""Domain tool declarations and handlers for the AI Ticket Booking Assistant."""

import asyncio
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import re
from typing import Any
import uuid
from fastapi import HTTPException, status
import orjson
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from app.core.config import settings
from app.core.database import async_session_factory
from app.models.booking import Booking
from app.models.flight import Flight
from app.models.flight_seat import FlightSeat
from app.models.ticket import Ticket
from app.schemas.assistant import (
    AssistantSessionState,
    PendingPurchaseDraft,
    PendingSeatItem,
    PendingTicketLegSummary,
)
from app.schemas.booking import BookingCreate, BookingResponse, TicketItemCreate
from app.schemas.customer import CustomerResponse
from app.schemas.flight import FlightResponse
from app.schemas.write_event import WriteAction
from app.services.cache import cache_service
from app.services.flight_search import (
    AIRPORTS_METADATA,
    get_airports_cached,
    search_flights_cached,
)
from app.services.pricing import get_seat_price
from app.services.seat_inventory import seat_inventory
from app.services.write_stream import write_stream_service

WINDOW_LETTERS = {"A", "F"}
AISLE_LETTERS = {"C", "D"}
MIDDLE_LETTERS = {"B", "E"}
SEAT_NUMBER_RE = re.compile(r"^(\d+)([A-Za-z]+)$")

CITY_TO_CODE: dict[str, str] = {a["city"].lower(): a["code"] for a in AIRPORTS_METADATA}
CODE_SET: set[str] = {a["code"] for a in AIRPORTS_METADATA}


READ_ONLY_TOOLS = {"list_airports", "search_flights", "get_flight_seats_summary", "get_my_bookings"}


@dataclass
class AssistantTurnContext:
    """Mutable per-turn state passed through tool executions."""

    customer: CustomerResponse
    session_state: AssistantSessionState
    turn_id: str
    tool_calls_executed: list[str] = field(default_factory=list)
    flights_suggested: list[FlightResponse] = field(default_factory=list)
    confirmed_booking: BookingResponse | None = None
    flight_cabins: dict[str, dict[str, int]] = field(default_factory=dict)
    read_tool_cache: dict[str, dict[str, Any]] = field(default_factory=dict)
    empty_route_windows: dict[tuple[str, str], tuple[str, str, dict[str, Any]]] = field(default_factory=dict)
    last_call_was_cached_duplicate: bool = False
    pending_purchase_staged: bool = False


def resolve_airport_code(value: str) -> str | None:
    """Resolve a 3-letter IATA airport code or supported city name."""
    cleaned = value.strip()
    upper = cleaned.upper()
    if upper in CODE_SET:
        return upper
    lower = cleaned.lower()
    if lower in CITY_TO_CODE:
        return CITY_TO_CODE[lower]
    for city, code in CITY_TO_CODE.items():
        if lower in city or city in lower:
            return code
    if re.fullmatch(r"[A-Za-z]{3}", cleaned):
        return upper
    return None


def _parse_seat_sort_key(seat_number: str | None) -> tuple[int, str]:
    if not seat_number:
        return (9999, "")
    match = SEAT_NUMBER_RE.match(seat_number.strip().upper())
    if not match:
        return (9999, seat_number)
    return (int(match.group(1)), match.group(2))


def _matches_seat_preference(seat_number: str | None, preference: str | None) -> bool:
    if not preference or preference.upper() == "ANY" or not seat_number:
        return True
    letter = seat_number.strip().upper()[-1]
    pref = preference.strip().upper()
    if pref == "WINDOW":
        return letter in WINDOW_LETTERS
    if pref == "AISLE":
        return letter in AISLE_LETTERS
    if pref == "MIDDLE":
        return letter in MIDDLE_LETTERS
    return True


def _pick_seats_for_leg(
    available_seats: list[dict[str, Any]],
    count: int,
    seat_numbers: list[str] | None,
    seat_class: str | None,
    seat_preference: str | None,
) -> tuple[list[dict[str, Any]] | None, str | None]:
    """Select exact requested seats or best matching seats deterministically."""
    if seat_numbers:
        normalized_requested = [raw_num.strip().upper() for raw_num in seat_numbers]
        if len(set(normalized_requested)) != len(normalized_requested):
            return None, "Duplicate seat numbers requested. Each passenger must be assigned a unique seat."
        by_num = {
            str(s.get("seat_number", "")).upper(): s
            for s in available_seats
        }
        chosen: list[dict[str, Any]] = []
        missing_or_taken: list[str] = []
        for norm in normalized_requested:
            seat_obj = by_num.get(norm)
            if not seat_obj:
                missing_or_taken.append(norm)
            else:
                chosen.append(seat_obj)
        if missing_or_taken:
            sample = [s["seat_number"] for s in sorted(available_seats, key=lambda x: _parse_seat_sort_key(x.get("seat_number")))[:8]]
            return None, f"Requested seat(s) {', '.join(missing_or_taken)} are unavailable. Available examples: {', '.join(sample)}."
        return chosen, None

    target_class = (seat_class or "ECONOMY").strip().upper()
    class_seats = [
        s for s in available_seats
        if str(s.get("seat_class", "ECONOMY")).upper() == target_class
    ]
    if len(class_seats) < count:
        return None, f"Only {len(class_seats)} {target_class} seats available on this flight (need {count})."

    sorted_seats = sorted(class_seats, key=lambda s: _parse_seat_sort_key(s.get("seat_number")))

    if count == 1:
        preferred = [s for s in sorted_seats if _matches_seat_preference(s.get("seat_number"), seat_preference)]
        if preferred:
            return [preferred[0]], None
        return [sorted_seats[0]], None

    # For multiple passengers, try finding N available seats in the same row first
    rows: dict[int, list[dict[str, Any]]] = {}
    for s in sorted_seats:
        row_num, _ = _parse_seat_sort_key(s.get("seat_number"))
        rows.setdefault(row_num, []).append(s)

    for row_num in sorted(rows.keys()):
        row_seats = rows[row_num]
        if len(row_seats) >= count:
            if seat_preference and seat_preference.upper() != "ANY":
                pref_idx = next(
                    (
                        i
                        for i, s in enumerate(row_seats)
                        if _matches_seat_preference(s.get("seat_number"), seat_preference)
                    ),
                    None,
                )
                if pref_idx is not None:
                    start = max(0, min(pref_idx, len(row_seats) - count))
                    return row_seats[start : start + count], None
            return row_seats[:count], None

    return sorted_seats[:count], None


async def _get_flight_cached(flight_id: int) -> dict[str, Any] | None:
    cache_key = f"cache:flight:{flight_id}"

    async def fetch_from_db() -> dict[str, Any] | None:
        async with async_session_factory() as session:
            result = await session.execute(select(Flight).where(Flight.flight_id == flight_id))
            flight = result.scalar_one_or_none()
            if not flight:
                return None
            return FlightResponse.model_validate(flight).model_dump(mode="json")

    return await cache_service.get_or_set(cache_key, fetch_from_db, ttl=1800)


async def release_draft_holds(draft: PendingPurchaseDraft | None) -> None:
    """Release any active Redis seat holds associated with a pending draft."""
    if not draft or draft.status != "AWAITING_CONFIRMATION":
        return
    for leg in draft.legs:
        if leg.hold_token:
            await seat_inventory.release_hold_atomic(leg.hold_token)


async def execute_confirmed_purchase(
    customer: CustomerResponse,
    session_state: AssistantSessionState,
    confirmation_id: str,
) -> BookingResponse:
    """Validate draft & hold ownership, enforce server pricing, and commit booking via Redis Stream."""
    draft = session_state.pending_purchase
    if not draft or draft.confirmation_id != confirmation_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error": "Confirmation Not Found",
                "message": "No matching pending ticket purchase found in this session.",
            },
        )

    if draft.customer_id != customer.customer_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error": "Forbidden",
                "message": "You are not authorized to confirm this ticket reservation.",
            },
        )

    if draft.status == "CONFIRMED" and session_state.last_confirmed_booking:
        return session_state.last_confirmed_booking

    if draft.status != "AWAITING_CONFIRMATION":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": "Invalid Draft State",
                "message": f"Reservation cannot be confirmed because its status is {draft.status}.",
            },
        )

    now_utc = datetime.now(timezone.utc)
    if draft.expires_at <= now_utc:
        draft.status = "EXPIRED"
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": "Hold Expired",
                "message": "Your temporary seat hold has expired. Ask the assistant to hold seats again.",
            },
        )

    hold_tokens: list[str] = []
    ticket_items: list[TicketItemCreate] = []

    for leg in draft.legs:
        hold_details = await seat_inventory.get_hold_details(leg.hold_token)
        if not hold_details:
            draft.status = "EXPIRED"
            for tok in hold_tokens:
                await seat_inventory.release_hold_atomic(tok)
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "error": "Hold Expired",
                    "message": f"Seat hold for flight {leg.flight_number} has expired.",
                },
            )

        if int(hold_details.get("customer_id", -1)) != customer.customer_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "error": "Forbidden",
                    "message": "Hold token ownership verification failed.",
                },
            )

        held_ids = {int(sid) for sid in hold_details.get("flight_seat_ids", [])}
        expected_ids = {int(s.flight_seat_id) for s in leg.seats}
        if held_ids != expected_ids:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "error": "Seat Mismatch",
                    "message": "Held seat allocation changed. Please prepare the reservation again.",
                },
            )

        hold_tokens.append(leg.hold_token)
        for seat_item in leg.seats:
            authoritative_price = get_seat_price(seat_item.cabin_class)
            ticket_items.append(
                TicketItemCreate(
                    flight_seat_id=seat_item.flight_seat_id,
                    passenger_name=seat_item.passenger_name,
                    price=authoritative_price,
                )
            )

    booking_payload = BookingCreate(
        customer_id=customer.customer_id,
        hold_token=",".join(hold_tokens),
        status="PAID",
        tickets=ticket_items,
    )
    result = await write_stream_service.dispatch_and_wait(
        action=WriteAction.CREATE_BOOKING,
        entity="booking",
        payload=booking_payload.model_dump(mode="json"),
    )
    booking = BookingResponse.model_validate(result)
    draft.status = "CONFIRMED"
    session_state.last_confirmed_booking = booking
    return booking


def get_gemini_function_declarations() -> list[dict[str, Any]]:
    """Return Gemini tool declarations for flight discovery, seat holding, and purchase."""
    return [
        {
            "name": "list_airports",
            "description": (
                "List all supported airports with full official airport names "
                "(note: all 10 IATA codes and city names are already in the system prompt)."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
        {
            "name": "search_flights",
            "description": (
                "Search scheduled flights between two airports with cabin seat counts. "
                "When departure_date has no flights, automatically returns the earliest upcoming flights on the route; "
                "NEVER probe dates day-by-day. Skip if matching flights are already in session context."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "origin": {
                        "type": "string",
                        "description": "Departure 3-letter IATA airport code or city name (e.g. JFK or New York).",
                    },
                    "destination": {
                        "type": "string",
                        "description": "Arrival 3-letter IATA airport code or city name (e.g. LAX or Los Angeles).",
                    },
                    "departure_date": {
                        "type": "string",
                        "description": "Optional exact departure date in YYYY-MM-DD format.",
                    },
                    "min_departure_date": {
                        "type": "string",
                        "description": "Optional earliest departure date in YYYY-MM-DD format if exact date is flexible.",
                    },
                    "page": {"type": "integer", "description": "1-based page number (default 1)."},
                    "page_size": {"type": "integer", "description": "Results per page, max 10 (default 5)."},
                },
                "required": ["origin", "destination"],
            },
        },
        {
            "name": "get_flight_seats_summary",
            "description": (
                "Inspect individual seat numbers and cabin availability for a specific flight. "
                "Call ONLY when the user explicitly asks to see available seat numbers/map or choose a specific seat code. "
                "Do NOT call before prepare_ticket_purchase for cabin/window/aisle requests."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "flight_id": {"type": "integer", "description": "Target Flight ID."},
                    "seat_class": {
                        "type": "string",
                        "enum": ["ECONOMY", "PREMIUM_ECONOMY", "BUSINESS", "FIRST"],
                        "description": "Optional cabin class filter.",
                    },
                    "seat_preference": {
                        "type": "string",
                        "enum": ["WINDOW", "AISLE", "MIDDLE", "ANY"],
                        "description": "Optional seat position preference.",
                    },
                },
                "required": ["flight_id"],
            },
        },
        {
            "name": "prepare_ticket_purchase",
            "description": (
                "Atomically place a temporary seat hold and stage a purchase confirmation draft. "
                "Automatically selects the best available seat(s) for seat_class and seat_preference unless exact seat_numbers are specified. "
                "Call directly once flight_id(s) are known (no prior get_flight_seats_summary needed). "
                "Present the held summary and wait for user confirmation on a separate turn before calling confirm_pending_purchase."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "legs": {
                        "type": "array",
                        "description": "1 leg for one-way, or 2 legs [outbound, return] for round-trip.",
                        "items": {
                            "type": "object",
                            "properties": {
                                "flight_id": {"type": "integer", "description": "Flight ID to hold seats on."},
                                "passenger_names": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                    "description": "Full name for each passenger ticket on this leg.",
                                },
                                "seat_numbers": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                    "description": "Optional specific seat codes (e.g. ['15A']). Length must match passenger_names if provided.",
                                },
                                "seat_class": {
                                    "type": "string",
                                    "enum": ["ECONOMY", "PREMIUM_ECONOMY", "BUSINESS", "FIRST"],
                                    "description": "Cabin class to pick when seat_numbers is omitted (default ECONOMY).",
                                },
                                "seat_preference": {
                                    "type": "string",
                                    "enum": ["WINDOW", "AISLE", "MIDDLE", "ANY"],
                                    "description": "Position preference when seat_numbers is omitted.",
                                },
                            },
                            "required": ["flight_id", "passenger_names"],
                        },
                    }
                },
                "required": ["legs"],
            },
        },
        {
            "name": "confirm_pending_purchase",
            "description": (
                "Finalize and buy the staged ticket reservation ONLY after the user has explicitly confirmed "
                "the held flight, seat, and price summary from a previous turn."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "confirmation_id": {
                        "type": "string",
                        "description": "Confirmation ID of the active pending purchase draft.",
                    }
                },
                "required": ["confirmation_id"],
            },
        },
        {
            "name": "cancel_pending_hold",
            "description": "Release the currently held seats in this assistant session back to available inventory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "confirmation_id": {
                        "type": "string",
                        "description": "Optional confirmation ID to cancel.",
                    }
                },
            },
        },
        {
            "name": "get_my_bookings",
            "description": "Retrieve recent bookings, PNR codes, and ticket PDF download paths for the signed-in customer.",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "description": "Maximum recent bookings to return (default 5, max 10)."},
                },
            },
        },
    ]


def _canonical_tool_cache_key(name: str, args: dict[str, Any]) -> str:
    if name == "search_flights":
        orig = resolve_airport_code(str(args.get("origin", "")))
        dest = resolve_airport_code(str(args.get("destination", "")))
        if orig and dest:
            try:
                raw_dep = args.get("departure_date")
                raw_min = args.get("min_departure_date")
                dep_iso = date.fromisoformat(str(raw_dep)[:10]).isoformat() if raw_dep else None
                min_iso = date.fromisoformat(str(raw_min)[:10]).isoformat() if raw_min else None
                page = max(1, int(args.get("page") or 1))
                page_size = min(10, max(1, int(args.get("page_size") or 5)))
                normalized_args = {
                    "origin": orig,
                    "destination": dest,
                    "departure_date": dep_iso,
                    "min_departure_date": min_iso,
                    "page": page,
                    "page_size": page_size,
                }
                return f"{name}:{orjson.dumps(normalized_args, option=orjson.OPT_SORT_KEYS).decode('utf-8')}"
            except (TypeError, ValueError):
                pass
    return f"{name}:{orjson.dumps(args, option=orjson.OPT_SORT_KEYS).decode('utf-8')}"


def _summarize_available_cabins(seat_map: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for cls_name in ("ECONOMY", "PREMIUM_ECONOMY", "BUSINESS", "FIRST"):
        counts[cls_name] = sum(
            1
            for s in seat_map
            if str(s.get("status")) == "AVAILABLE"
            and str(s.get("seat_class", "ECONOMY")).upper() == cls_name
        )
    return counts


async def _load_cabin_counts_for_flights(flight_ids: list[int]) -> dict[int, dict[str, int]]:
    unique_ids = list(dict.fromkeys(int(fid) for fid in flight_ids))
    if not unique_ids:
        return {}
    results = await asyncio.gather(
        *(seat_inventory.get_or_load_seat_map(fid, ttl=1800) for fid in unique_ids),
        return_exceptions=True,
    )
    cabin_map: dict[int, dict[str, int]] = {}
    for fid, seat_map in zip(unique_ids, results):
        if isinstance(seat_map, list) and seat_map:
            cabin_map[fid] = _summarize_available_cabins(seat_map)
    return cabin_map


def _format_flight_for_llm(row: dict[str, Any], cabin_counts: dict[int, dict[str, int]]) -> dict[str, Any]:
    fid = int(row["flight_id"])
    item: dict[str, Any] = {
        "flight_id": fid,
        "flight_number": row["flight_number"],
        "departure_airport": row["departure_airport"],
        "arrival_airport": row["arrival_airport"],
        "departure_time": row["departure_time"],
        "arrival_time": row["arrival_time"],
        "status": row["status"],
    }
    if fid in cabin_counts:
        item["available_cabins"] = cabin_counts[fid]
    return item


def _record_suggested_flights(
    rows: list[dict[str, Any]],
    cabin_counts: dict[int, dict[str, int]],
    ctx: AssistantTurnContext,
) -> list[dict[str, Any]]:
    existing_ids = {f.flight_id for f in ctx.flights_suggested}
    formatted: list[dict[str, Any]] = []
    for row in rows:
        flight_obj = FlightResponse.model_validate(row)
        if flight_obj.flight_id not in existing_ids:
            ctx.flights_suggested.append(flight_obj)
            existing_ids.add(flight_obj.flight_id)
        if flight_obj.flight_id in cabin_counts:
            ctx.flight_cabins[str(flight_obj.flight_id)] = cabin_counts[flight_obj.flight_id]
        formatted.append(_format_flight_for_llm(row, cabin_counts))
    return formatted


async def dispatch_tool_call(
    name: str,
    args: dict[str, Any],
    ctx: AssistantTurnContext,
) -> dict[str, Any]:
    """Execute a Gemini tool call safely and return JSON-serializable tool output."""
    ctx.tool_calls_executed.append(name)
    ctx.last_call_was_cached_duplicate = False

    cache_key: str | None = None
    if name in READ_ONLY_TOOLS:
        cache_key = _canonical_tool_cache_key(name, args)
        if cache_key in ctx.read_tool_cache:
            ctx.last_call_was_cached_duplicate = True
            cached_out = dict(ctx.read_tool_cache[cache_key])
            cached_out["duplicate_call_avoided"] = True
            cached_out["note"] = (
                "Identical tool call already executed in this turn. "
                "Use this result and respond directly to the user."
            )
            return cached_out

    try:
        output: dict[str, Any]
        if name == "list_airports":
            output = {"airports": await get_airports_cached()}
        elif name == "search_flights":
            output = await _tool_search_flights(args, ctx)
        elif name == "get_flight_seats_summary":
            output = await _tool_get_flight_seats_summary(args, ctx)
        elif name == "prepare_ticket_purchase":
            output = await _tool_prepare_ticket_purchase(args, ctx)
            # Invalidate per-turn seat summary cache after modifying holds
            for k in list(ctx.read_tool_cache.keys()):
                if k.startswith("get_flight_seats_summary:"):
                    ctx.read_tool_cache.pop(k, None)
        elif name == "confirm_pending_purchase":
            output = await _tool_confirm_pending_purchase(args, ctx)
        elif name == "cancel_pending_hold":
            output = await _tool_cancel_pending_hold(args, ctx)
            for k in list(ctx.read_tool_cache.keys()):
                if k.startswith("get_flight_seats_summary:"):
                    ctx.read_tool_cache.pop(k, None)
        elif name == "get_my_bookings":
            output = await _tool_get_my_bookings(args, ctx)
        else:
            return {"error": f"Unknown tool '{name}'"}

        if cache_key is not None and "error" not in output:
            ctx.read_tool_cache[cache_key] = dict(output)
        return output
    except HTTPException as exc:
        detail = exc.detail if isinstance(exc.detail, dict) else {"message": str(exc.detail)}
        err_payload: dict[str, Any] = {
            "error": detail.get("message") or str(exc.detail),
            "status_code": exc.status_code,
        }
        for k, v in detail.items():
            if k not in ("error", "message"):
                err_payload[k] = v
        return err_payload
    except Exception as exc:
        return {"error": f"Tool '{name}' failed: {exc}"}


async def _tool_search_flights(args: dict[str, Any], ctx: AssistantTurnContext) -> dict[str, Any]:
    orig = resolve_airport_code(str(args.get("origin", "")))
    dest = resolve_airport_code(str(args.get("destination", "")))
    if not orig or not dest:
        return {
            "error": "Could not resolve origin or destination airport code. Call list_airports to see valid airports.",
        }
    if orig == dest:
        return {"error": "Origin and destination airports must be different."}

    dep_date: date | None = None
    min_dep_date: date | None = None
    raw_dep = args.get("departure_date")
    raw_min = args.get("min_departure_date")
    try:
        if raw_dep:
            dep_date = date.fromisoformat(str(raw_dep)[:10])
        if raw_min:
            min_dep_date = date.fromisoformat(str(raw_min)[:10])
    except ValueError:
        return {"error": "Dates must be formatted as YYYY-MM-DD."}

    page = max(1, int(args.get("page") or 1))
    page_size = min(10, max(1, int(args.get("page_size") or 5)))

    # Prevent redundant day-by-day probing within an already-verified empty date window
    route_key = (orig, dest)
    if page == 1 and route_key in ctx.empty_route_windows:
        searched_from_iso, earliest_bound, prev_payload = ctx.empty_route_windows[route_key]
        probe_date_iso = (dep_date or min_dep_date).isoformat() if (dep_date or min_dep_date) else None
        if probe_date_iso and probe_date_iso >= searched_from_iso:
            if earliest_bound == "NONE_AFTER" or probe_date_iso < earliest_bound:
                ctx.last_call_was_cached_duplicate = True
                return {
                    **prev_payload,
                    "duplicate_call_avoided": True,
                    "note": (
                        f"Already verified no flights on {orig}->{dest} for {probe_date_iso}. "
                        "Use earliest_upcoming_flights directly without calling search_flights again."
                    ),
                }

    res = await search_flights_cached(
        origin=orig,
        destination=dest,
        departure_date=dep_date,
        min_departure_date=min_dep_date,
        page=page,
        page_size=page_size,
    )

    rows = res.get("results", [])
    if rows:
        cabin_counts = await _load_cabin_counts_for_flights([int(r["flight_id"]) for r in rows])
        formatted_results = _record_suggested_flights(rows, cabin_counts, ctx)
        return {
            "origin": orig,
            "destination": dest,
            "total": res.get("total", 0),
            "results": formatted_results,
        }

    # Exact or minimum date had 0 flights on page 1 -> automatically look up earliest upcoming flights once
    if page == 1:
        upcoming_res: dict[str, Any] = {"total": 0, "results": []}
        earliest_bound = "NONE_AFTER"

        if dep_date is not None:
            upcoming_res = await search_flights_cached(
                origin=orig,
                destination=dest,
                departure_date=None,
                min_departure_date=dep_date + timedelta(days=1),
                page=1,
                page_size=page_size,
            )
            if upcoming_res.get("results"):
                earliest_bound = str(upcoming_res["results"][0]["departure_time"])[:10]
            else:
                upcoming_res = await search_flights_cached(
                    origin=orig,
                    destination=dest,
                    departure_date=None,
                    min_departure_date=None,
                    page=1,
                    page_size=page_size,
                )
        elif min_dep_date is not None:
            upcoming_res = await search_flights_cached(
                origin=orig,
                destination=dest,
                departure_date=None,
                min_departure_date=None,
                page=1,
                page_size=page_size,
            )

        upcoming_rows = upcoming_res.get("results", [])
        cabin_counts = await _load_cabin_counts_for_flights([int(r["flight_id"]) for r in upcoming_rows])
        formatted_upcoming = _record_suggested_flights(upcoming_rows, cabin_counts, ctx)

        requested_str = (dep_date or min_dep_date).isoformat() if (dep_date or min_dep_date) else None
        note = (
            f"No scheduled flights on {requested_str}."
            if requested_str
            else "No matching scheduled flights found."
        )
        if formatted_upcoming:
            note += (
                f" Showing the {len(formatted_upcoming)} earliest upcoming flights on {orig}->{dest} "
                "(with available_cabins). Do NOT call search_flights again for nearby dates."
            )
        else:
            note += f" No upcoming scheduled flights exist on {orig}->{dest}."

        payload: dict[str, Any] = {
            "origin": orig,
            "destination": dest,
            "departure_date": dep_date.isoformat() if dep_date else None,
            "total": 0,
            "results": [],
            "upcoming_total": upcoming_res.get("total", 0),
            "earliest_upcoming_flights": formatted_upcoming,
            "note": note,
        }
        if requested_str:
            ctx.empty_route_windows[route_key] = (requested_str, earliest_bound, payload)
        return payload

    return {
        "origin": orig,
        "destination": dest,
        "total": res.get("total", 0),
        "results": [],
    }


async def _tool_get_flight_seats_summary(args: dict[str, Any], ctx: AssistantTurnContext) -> dict[str, Any]:
    try:
        flight_id = int(args["flight_id"])
    except (KeyError, TypeError, ValueError):
        return {"error": "Valid integer flight_id is required."}

    flight_data = await _get_flight_cached(flight_id)
    if not flight_data:
        return {"error": f"Flight {flight_id} not found."}

    seat_map = await seat_inventory.get_or_load_seat_map(flight_id, ttl=1800)
    available = [s for s in seat_map if str(s.get("status")) == "AVAILABLE"]

    class_filter = str(args["seat_class"]).upper() if args.get("seat_class") else None
    pref_filter = str(args["seat_preference"]).upper() if args.get("seat_preference") else None

    counts_by_class: dict[str, dict[str, Any]] = {}
    simple_cabins: dict[str, int] = {}
    for cls_name in ("ECONOMY", "PREMIUM_ECONOMY", "BUSINESS", "FIRST"):
        cls_avail = [s for s in available if str(s.get("seat_class", "ECONOMY")).upper() == cls_name]
        counts_by_class[cls_name] = {
            "available_count": len(cls_avail),
            "price_usd": str(get_seat_price(cls_name)),
        }
        simple_cabins[cls_name] = len(cls_avail)

    _record_suggested_flights([flight_data], {flight_id: simple_cabins}, ctx)

    filtered = [
        s for s in available
        if (not class_filter or str(s.get("seat_class", "")).upper() == class_filter)
        and _matches_seat_preference(s.get("seat_number"), pref_filter)
    ]
    filtered_sorted = sorted(filtered, key=lambda s: _parse_seat_sort_key(s.get("seat_number")))
    sample_seats = [
        {
            "flight_seat_id": s["flight_seat_id"],
            "seat_number": s["seat_number"],
            "seat_class": s["seat_class"],
            "price_usd": str(get_seat_price(s.get("seat_class"))),
        }
        for s in filtered_sorted[:12]
    ]

    return {
        "flight": flight_data,
        "total_available_seats": len(available),
        "cabins": counts_by_class,
        "recommended_seats": sample_seats,
    }


async def _tool_prepare_ticket_purchase(args: dict[str, Any], ctx: AssistantTurnContext) -> dict[str, Any]:
    raw_legs = args.get("legs") or []
    if not isinstance(raw_legs, list) or not (1 <= len(raw_legs) <= 2):
        return {"error": "Provide 1 leg (one-way) or 2 legs (round-trip)."}

    parsed_legs: list[tuple[int, list[str], list[str] | None, Any, Any]] = []
    for leg_idx, leg_input in enumerate(raw_legs):
        if not isinstance(leg_input, dict):
            raise HTTPException(
                status_code=400,
                detail=f"Leg {leg_idx + 1} must be an object.",
            )
        try:
            flight_id = int(leg_input["flight_id"])
        except (KeyError, TypeError, ValueError):
            raise HTTPException(
                status_code=400,
                detail=f"Leg {leg_idx + 1} requires a valid flight_id.",
            )

        passenger_names = [
            str(n).strip()
            for n in (leg_input.get("passenger_names") or [])
            if str(n).strip()
        ]
        if not passenger_names or len(passenger_names) > 8:
            raise HTTPException(
                status_code=400,
                detail=f"Leg {leg_idx + 1} requires 1 to 8 passenger names.",
            )

        seat_numbers = leg_input.get("seat_numbers")
        if seat_numbers is not None:
            if not isinstance(seat_numbers, list) or len(seat_numbers) != len(passenger_names):
                raise HTTPException(
                    status_code=400,
                    detail=f"Leg {leg_idx + 1}: number of seat_numbers must match passenger_names ({len(passenger_names)}).",
                )
            norm_seats = [str(s).strip().upper() for s in seat_numbers]
            if len(set(norm_seats)) != len(norm_seats):
                raise HTTPException(
                    status_code=400,
                    detail=f"Leg {leg_idx + 1}: duplicate seat_numbers are not allowed.",
                )

        parsed_legs.append(
            (
                flight_id,
                passenger_names,
                seat_numbers,
                leg_input.get("seat_class"),
                leg_input.get("seat_preference"),
            )
        )

    # Release any previous unconfirmed holds held by this assistant session
    if ctx.session_state.pending_purchase and ctx.session_state.pending_purchase.status == "AWAITING_CONFIRMATION":
        await release_draft_holds(ctx.session_state.pending_purchase)
        ctx.session_state.pending_purchase = None

    ttl_seconds = settings.ASSISTANT_HOLD_DURATION_SECONDS
    staged_legs: list[PendingTicketLegSummary] = []
    acquired_tokens: list[str] = []
    total_amount = Decimal("0.00")

    try:
        for flight_id, passenger_names, seat_numbers, seat_class, seat_preference in parsed_legs:
            flight_data = await _get_flight_cached(flight_id)
            if not flight_data:
                raise HTTPException(status_code=404, detail=f"Flight {flight_id} not found.")
            if flight_data.get("status") != "SCHEDULED":
                raise HTTPException(
                    status_code=409,
                    detail=f"Flight {flight_data.get('flight_number')} is {flight_data.get('status')} and cannot be booked.",
                )

            seat_map = await seat_inventory.get_or_load_seat_map(flight_id, ttl=1800)
            available = [s for s in seat_map if str(s.get("status")) == "AVAILABLE"]
            chosen_seats, pick_err = _pick_seats_for_leg(
                available_seats=available,
                count=len(passenger_names),
                seat_numbers=seat_numbers,
                seat_class=seat_class,
                seat_preference=seat_preference,
            )
            if pick_err or not chosen_seats:
                cabins = _summarize_available_cabins(seat_map)
                ctx.flight_cabins[str(flight_id)] = cabins
                raise HTTPException(
                    status_code=409,
                    detail={
                        "message": pick_err or "Could not assign requested seats.",
                        "flight_id": flight_id,
                        "flight_number": flight_data.get("flight_number"),
                        "available_cabins": cabins,
                    },
                )

            seat_ids = [int(s["flight_seat_id"]) for s in chosen_seats]
            ok, hold_token, expires_at = await seat_inventory.hold_seats_atomic(
                flight_id=flight_id,
                flight_seat_ids=seat_ids,
                customer_id=ctx.customer.customer_id,
                ttl_seconds=ttl_seconds,
            )
            if not ok or not hold_token:
                raise HTTPException(
                    status_code=409,
                    detail=f"Selected seats on flight {flight_data.get('flight_number')} were just taken. Please pick another seat.",
                )
            acquired_tokens.append(hold_token)

            pending_seats: list[PendingSeatItem] = []
            for p_name, seat_obj in zip(passenger_names, chosen_seats):
                cabin = str(seat_obj.get("seat_class") or "ECONOMY").upper()
                price = get_seat_price(cabin)
                total_amount += price
                pending_seats.append(
                    PendingSeatItem(
                        flight_seat_id=int(seat_obj["flight_seat_id"]),
                        seat_number=str(seat_obj["seat_number"]),
                        cabin_class=cabin,
                        passenger_name=p_name,
                        price=price,
                    )
                )

            staged_legs.append(
                PendingTicketLegSummary(
                    flight_id=flight_id,
                    flight_number=str(flight_data["flight_number"]),
                    departure_airport=str(flight_data["departure_airport"]),
                    arrival_airport=str(flight_data["arrival_airport"]),
                    departure_time=datetime.fromisoformat(str(flight_data["departure_time"])),
                    arrival_time=datetime.fromisoformat(str(flight_data["arrival_time"])),
                    hold_token=hold_token,
                    seats=pending_seats,
                )
            )
    except Exception:
        for tok in acquired_tokens:
            await seat_inventory.release_hold_atomic(tok)
        raise

    confirmation_id = f"CNF-{uuid.uuid4().hex[:10].upper()}"
    expires_at_dt = datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds)
    draft = PendingPurchaseDraft(
        confirmation_id=confirmation_id,
        customer_id=ctx.customer.customer_id,
        created_in_turn_id=ctx.turn_id,
        expires_at=expires_at_dt,
        total_amount=total_amount,
        status="AWAITING_CONFIRMATION",
        legs=staged_legs,
    )
    ctx.session_state.pending_purchase = draft
    ctx.pending_purchase_staged = True
    return {
        "status": "AWAITING_CONFIRMATION",
        "pending_purchase": draft.to_public().model_dump(mode="json"),
        "instruction": "Summarize these exact flight, seat, passenger, hold expiry, and total price details and ask the user for explicit confirmation before purchasing.",
    }


async def _tool_confirm_pending_purchase(args: dict[str, Any], ctx: AssistantTurnContext) -> dict[str, Any]:
    confirmation_id = str(args.get("confirmation_id") or "").strip()
    draft = ctx.session_state.pending_purchase
    if not draft:
        return {"error": "There is no pending seat reservation to confirm."}
    if not confirmation_id:
        confirmation_id = draft.confirmation_id

    if draft.created_in_turn_id == ctx.turn_id:
        return {
            "error": "Explicit confirmation from the user is required in a separate turn before completing the purchase.",
        }

    booking = await execute_confirmed_purchase(
        customer=ctx.customer,
        session_state=ctx.session_state,
        confirmation_id=confirmation_id,
    )
    ctx.confirmed_booking = booking
    return {
        "status": "CONFIRMED",
        "booking": booking.model_dump(mode="json"),
    }


async def _tool_cancel_pending_hold(args: dict[str, Any], ctx: AssistantTurnContext) -> dict[str, Any]:
    draft = ctx.session_state.pending_purchase
    if not draft or draft.status != "AWAITING_CONFIRMATION":
        return {"released": False, "message": "No active seat hold to release."}

    requested_id = str(args.get("confirmation_id") or "").strip()
    if requested_id and requested_id != draft.confirmation_id:
        return {"released": False, "message": "Confirmation ID does not match active hold."}

    await release_draft_holds(draft)
    draft.status = "CANCELLED"
    return {"released": True, "message": "Held seats released back to available inventory."}


async def _tool_get_my_bookings(args: dict[str, Any], ctx: AssistantTurnContext) -> dict[str, Any]:
    limit = min(10, max(1, int(args.get("limit") or 5)))
    async with async_session_factory() as session:
        stmt = (
            select(Booking)
            .where(Booking.customer_id == ctx.customer.customer_id)
            .order_by(Booking.created_at.desc())
            .limit(limit)
            .options(
                selectinload(Booking.tickets)
                .selectinload(Ticket.flight_seat)
                .selectinload(FlightSeat.seat)
            )
        )
        res = await session.execute(stmt)
        bookings = res.scalars().all()
        return {
            "bookings": [
                BookingResponse.model_validate(b).model_dump(mode="json")
                for b in bookings
            ]
        }
