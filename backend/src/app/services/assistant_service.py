"""Stateful Redis-backed orchestration service for the Gemini Ticket Booking Assistant."""

from datetime import datetime, timezone
import re
from typing import Any
import uuid
from fastapi import HTTPException, status
import orjson
from app.core.config import settings
from app.core.redis import get_redis_client
from app.schemas.assistant import (
    AssistantChatResponse,
    AssistantHistoryItem,
    AssistantSessionResponse,
    AssistantSessionState,
)
from app.schemas.booking import BookingResponse, SeatReleaseResponse
from app.schemas.customer import CustomerResponse
from app.services.assistant_tools import (
    AssistantTurnContext,
    dispatch_tool_call,
    execute_confirmed_purchase,
    get_gemini_function_declarations,
    release_draft_holds,
)
from app.services.flight_search import AIRPORTS_METADATA
from app.services.gemini_client import gemini_client


_CONFIRM_PHRASES = frozenset(
    {
        "yes",
        "yes please",
        "confirm",
        "confirm it",
        "confirm booking",
        "confirm purchase",
        "confirm and buy",
        "confirm and buy it",
        "yes confirm",
        "yes confirm and buy it",
        "buy",
        "buy it",
        "book it",
        "proceed",
        "ok confirm",
        "go ahead",
    }
)
_CANCEL_HOLD_PHRASES = frozenset(
    {
        "cancel",
        "cancel hold",
        "cancel it",
        "cancel reservation",
        "release hold",
        "release seats",
        "nevermind",
        "never mind",
    }
)


class AssistantService:
    """Coordinates Gemini tool calling, Redis session storage, and two-step ticket checkout."""

    def _session_key(self, customer_id: int, session_id: str) -> str:
        return f"assistant:session:{customer_id}:{session_id}"

    async def load_session(
        self,
        customer_id: int,
        session_id: str,
    ) -> AssistantSessionState | None:
        redis = get_redis_client()
        raw = await redis.get(self._session_key(customer_id, session_id))
        if not raw:
            return None
        data = orjson.loads(raw)
        state = AssistantSessionState.model_validate(data)
        self._refresh_draft_expiry(state)
        return state

    async def save_session(self, state: AssistantSessionState) -> None:
        redis = get_redis_client()
        max_msgs = max(2, settings.ASSISTANT_MAX_HISTORY_MESSAGES)
        if len(state.messages) > max_msgs:
            state.messages = state.messages[-max_msgs:]
        await redis.set(
            self._session_key(state.customer_id, state.session_id),
            orjson.dumps(state.model_dump(mode="json")).decode("utf-8"),
            ex=settings.ASSISTANT_SESSION_TTL_SECONDS,
        )

    async def delete_session(self, customer_id: int, session_id: str) -> bool:
        state = await self.load_session(customer_id, session_id)
        if state and state.pending_purchase:
            await release_draft_holds(state.pending_purchase)
        redis = get_redis_client()
        deleted = await redis.delete(self._session_key(customer_id, session_id))
        return deleted > 0

    def _refresh_draft_expiry(self, state: AssistantSessionState) -> None:
        draft = state.pending_purchase
        if draft and draft.status == "AWAITING_CONFIRMATION":
            if draft.expires_at <= datetime.now(timezone.utc):
                draft.status = "EXPIRED"

    def _build_system_instruction(
        self,
        customer: CustomerResponse,
        state: AssistantSessionState,
    ) -> str:
        now_utc = datetime.now(timezone.utc)
        airports_line = ", ".join(f"{a['code']} ({a['city']})" for a in AIRPORTS_METADATA)

        known_flights_section = "Known flights from earlier turns in this session: None."
        if state.recent_flights:
            flight_lines: list[str] = []
            for f in state.recent_flights[:10]:
                cabins = state.recent_flight_cabins.get(str(f.flight_id))
                cabin_str = ""
                if cabins:
                    cabin_str = (
                        f" | avail(E:{cabins.get('ECONOMY', '?')},"
                        f"PE:{cabins.get('PREMIUM_ECONOMY', '?')},"
                        f"B:{cabins.get('BUSINESS', '?')},"
                        f"F:{cabins.get('FIRST', '?')})"
                    )
                flight_lines.append(
                    f"- flight_id={f.flight_id} | {f.flight_number} | "
                    f"{f.departure_airport}->{f.arrival_airport} | "
                    f"dep={f.departure_time.strftime('%Y-%m-%d %H:%M UTC')} | "
                    f"{f.status}{cabin_str}"
                )
            known_flights_section = (
                "Known flights from earlier turns in this session (earliest departure first within each search):\n"
                + "\n".join(flight_lines)
                + "\nIf the user refers to one of these flights (e.g. 'the earliest one', 'the first one', or flight number), "
                  "use its flight_id directly in prepare_ticket_purchase WITHOUT calling search_flights or get_flight_seats_summary again."
            )

        draft_section = "Active pending reservation: None."
        if state.pending_purchase and state.pending_purchase.status == "AWAITING_CONFIRMATION":
            draft_json = orjson.dumps(
                state.pending_purchase.to_public().model_dump(mode="json")
            ).decode("utf-8")
            draft_section = (
                "Active pending reservation awaiting user confirmation:\n"
                f"{draft_json}\n"
                "If the user clearly confirms purchasing this reservation (e.g., 'yes', 'confirm', 'buy it'), "
                "call confirm_pending_purchase with this confirmation_id. "
                "If the user wants to cancel or change seats/flights, call cancel_pending_hold or prepare_ticket_purchase."
            )

        return (
            "You are SkyPal Booking Assistant, a concise, accurate airline ticketing assistant.\n"
            f"Current UTC date and time: {now_utc.strftime('%Y-%m-%d %H:%M UTC')} ({now_utc.strftime('%A')}).\n"
            f"Signed-in customer: {customer.first_name} {customer.last_name} (email: {customer.email}, customer_id: {customer.customer_id}).\n"
            f"Supported airports: {airports_line}.\n"
            "Authoritative cabin fares per seat: ECONOMY $150.00, PREMIUM_ECONOMY $200.00, BUSINESS $250.00, FIRST $350.00.\n\n"
            "Rules:\n"
            "1. Never invent flights, flight IDs, seat numbers, prices, or PNR booking codes. Always use tools.\n"
            "2. Minimize API/tool calls. For solo booking without an explicit passenger name or trip type, default directly to "
            f"1 passenger ('{customer.first_name} {customer.last_name}') and one-way when calling prepare_ticket_purchase. "
            "Only ask clarifying questions if route or travel date is missing and not already resolved by known session flights.\n"
            "3. Reuse known flight_id(s) from this session directly. Only call search_flights when the requested route/date is not yet known; "
            "never probe dates day-by-day (search_flights already returns earliest upcoming flights when an exact date has none). "
            "Batch independent searches (e.g. round-trip outbound + return) in a single step.\n"
            "4. Skip get_flight_seats_summary unless the user explicitly asks to browse seats or select a specific seat number; "
            "call prepare_ticket_purchase directly with seat_class and optional seat_preference.\n"
            "5. NEVER call confirm_pending_purchase in the same turn as prepare_ticket_purchase. After prepare_ticket_purchase succeeds, "
            "summarize flight number, route, departure time, seat(s), passenger(s), hold expiry, and total price, and ask the user to confirm.\n"
            "6. After confirm_pending_purchase succeeds, provide the PNR booking_code, ticket IDs, seat assignment, total paid, "
            "and boarding pass PDF path (/api/v1/tickets/{ticket_id}/pdf).\n\n"
            f"{known_flights_section}\n\n"
            f"{draft_section}"
        )

    def _build_gemini_contents(
        self,
        state: AssistantSessionState,
        user_message: str,
    ) -> list[dict[str, Any]]:
        contents: list[dict[str, Any]] = []
        for item in state.messages:
            role = "user" if item.role == "user" else "model"
            contents.append({"role": role, "parts": [{"text": item.content}]})
        contents.append({"role": "user", "parts": [{"text": user_message}]})
        return contents

    @staticmethod
    def _extract_parts(candidate: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
        content = candidate.get("content") or {}
        parts = content.get("parts") or []
        function_calls: list[dict[str, Any]] = []
        text_chunks: list[str] = []

        for part in parts:
            if "functionCall" in part and isinstance(part["functionCall"], dict):
                function_calls.append(part["functionCall"])
            elif part.get("text") and not part.get("thought"):
                text_chunks.append(str(part["text"]))

        return function_calls, "\n".join(text_chunks).strip()

    async def chat(
        self,
        *,
        customer: CustomerResponse,
        message: str,
        session_id: str | None = None,
    ) -> AssistantChatResponse:
        if not (settings.GEMINI_API_KEY or "").strip():
            raise HTTPException(
                status_code=status.HTTP_424_FAILED_DEPENDENCY,
                detail={
                    "error": "Assistant Not Configured",
                    "message": "GEMINI_API_KEY is not configured in backend/.env.",
                },
            )

        sid = session_id or f"sess-{uuid.uuid4().hex[:12]}"
        state = await self.load_session(customer.customer_id, sid)
        if state is None:
            state = AssistantSessionState(
                session_id=sid,
                customer_id=customer.customer_id,
            )

        turn_id = uuid.uuid4().hex
        ctx = AssistantTurnContext(
            customer=customer,
            session_state=state,
            turn_id=turn_id,
        )

        contents = self._build_gemini_contents(state, message)
        declarations = get_gemini_function_declarations()
        final_reply = ""
        consecutive_duplicate_iters = 0

        norm_msg = " ".join(re.sub(r"[^\w\s]", " ", message.lower()).split())
        fast_handled = False
        draft = state.pending_purchase
        if draft and draft.status == "AWAITING_CONFIRMATION":
            if norm_msg in _CONFIRM_PHRASES:
                tool_out = await dispatch_tool_call(
                    "confirm_pending_purchase",
                    {"confirmation_id": draft.confirmation_id},
                    ctx,
                )
                if ctx.confirmed_booking:
                    b = ctx.confirmed_booking
                    ticket_lines = ", ".join(
                        f"#{t.ticket_id} (Seat {t.seat_number}, {t.passenger_name}, /api/v1/tickets/{t.ticket_id}/pdf)"
                        for t in b.tickets
                    )
                    final_reply = (
                        f"Booking confirmed! PNR Reference: {b.booking_code}. "
                        f"Total paid: ${b.total_amount}. Tickets: {ticket_lines}."
                    )
                else:
                    final_reply = str(
                        tool_out.get("error") or "Could not confirm your reservation. Please try again."
                    )
                fast_handled = True
            elif norm_msg in _CANCEL_HOLD_PHRASES:
                tool_out = await dispatch_tool_call(
                    "cancel_pending_hold",
                    {"confirmation_id": draft.confirmation_id},
                    ctx,
                )
                final_reply = str(
                    tool_out.get("message") or "Released held seats back to available inventory."
                )
                fast_handled = True
        elif draft and draft.status == "EXPIRED" and norm_msg in _CONFIRM_PHRASES:
            final_reply = "Your temporary seat hold has expired. Please ask me to search or hold seats again."
            fast_handled = True

        if not fast_handled:
            for _ in range(max(1, settings.ASSISTANT_MAX_TOOL_ITERATIONS)):
                system_instruction = self._build_system_instruction(customer, state)
                candidate = await gemini_client.generate_content(
                    system_instruction=system_instruction,
                    contents=contents,
                    function_declarations=declarations,
                )

                function_calls, reply_text = self._extract_parts(candidate)
                if not function_calls:
                    final_reply = reply_text
                    break

                # Preserve the exact model content (including thoughtSignature if present)
                raw_content = candidate.get("content") or {"role": "model", "parts": []}
                contents.append(raw_content)

                response_parts: list[dict[str, Any]] = []
                all_duplicates = True
                for fc in function_calls:
                    fn_name = str(fc.get("name") or "")
                    fn_args = fc.get("args") if isinstance(fc.get("args"), dict) else {}
                    tool_output = await dispatch_tool_call(fn_name, fn_args, ctx)
                    if not ctx.last_call_was_cached_duplicate:
                        all_duplicates = False
                    fn_resp_payload: dict[str, Any] = {
                        "name": fn_name,
                        "response": {"result": tool_output},
                    }
                    if fc.get("id"):
                        fn_resp_payload["id"] = fc["id"]
                    response_parts.append({"functionResponse": fn_resp_payload})
                contents.append({"role": "user", "parts": response_parts})

                if all_duplicates:
                    consecutive_duplicate_iters += 1
                    if consecutive_duplicate_iters >= 2:
                        break
                else:
                    consecutive_duplicate_iters = 0

        if not final_reply:
            if ctx.confirmed_booking:
                final_reply = (
                    f"Your booking is confirmed! PNR: {ctx.confirmed_booking.booking_code} "
                    f"(Total: ${ctx.confirmed_booking.total_amount})."
                )
            elif (
                ctx.pending_purchase_staged
                and state.pending_purchase
                and state.pending_purchase.status == "AWAITING_CONFIRMATION"
            ):
                final_reply = (
                    f"I have placed a temporary hold on your selected seats (Confirmation ID: "
                    f"{state.pending_purchase.confirmation_id}, Total: ${state.pending_purchase.total_amount}). "
                    "Please confirm if you would like me to complete this ticket purchase."
                )
            elif ctx.flights_suggested:
                lines = [
                    f"- {f.flight_number} (ID #{f.flight_id}): {f.departure_airport} -> {f.arrival_airport} "
                    f"on {f.departure_time.strftime('%Y-%m-%d %H:%M UTC')}"
                    for f in ctx.flights_suggested[:5]
                ]
                final_reply = "Here are the earliest available flights:\n" + "\n".join(lines)
            else:
                final_reply = "I completed checking those details. How would you like to proceed?"

        if ctx.flights_suggested:
            new_ids = {f.flight_id for f in ctx.flights_suggested}
            merged = [
                *ctx.flights_suggested,
                *[f for f in state.recent_flights if f.flight_id not in new_ids],
            ]
            state.recent_flights = merged[:10]
        if ctx.flight_cabins:
            state.recent_flight_cabins.update(ctx.flight_cabins)
            keep_ids = {str(f.flight_id) for f in state.recent_flights}
            state.recent_flight_cabins = {
                k: v for k, v in state.recent_flight_cabins.items() if k in keep_ids
            }

        now_utc = datetime.now(timezone.utc)
        state.messages.append(
            AssistantHistoryItem(role="user", content=message, created_at=now_utc)
        )
        state.messages.append(
            AssistantHistoryItem(role="assistant", content=final_reply, created_at=now_utc)
        )
        await self.save_session(state)

        pending_public = (
            state.pending_purchase.to_public()
            if state.pending_purchase and state.pending_purchase.status == "AWAITING_CONFIRMATION"
            else None
        )

        return AssistantChatResponse(
            session_id=sid,
            reply=final_reply,
            tool_calls_executed=ctx.tool_calls_executed,
            pending_purchase=pending_public,
            confirmed_booking=ctx.confirmed_booking,
            flights_suggested=ctx.flights_suggested,
        )

    async def get_session_view(
        self,
        customer: CustomerResponse,
        session_id: str,
    ) -> AssistantSessionResponse:
        state = await self.load_session(customer.customer_id, session_id)
        if state is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "error": "Session Not Found",
                    "message": f"Assistant session '{session_id}' not found or expired.",
                },
            )
        pending_public = (
            state.pending_purchase.to_public()
            if state.pending_purchase and state.pending_purchase.status == "AWAITING_CONFIRMATION"
            else None
        )
        return AssistantSessionResponse(
            session_id=state.session_id,
            messages=state.messages,
            pending_purchase=pending_public,
            last_confirmed_booking=state.last_confirmed_booking,
            flights_suggested=state.recent_flights,
        )

    async def confirm_purchase(
        self,
        *,
        customer: CustomerResponse,
        session_id: str,
        confirmation_id: str,
    ) -> BookingResponse:
        state = await self.load_session(customer.customer_id, session_id)
        if state is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "error": "Session Not Found",
                    "message": f"Assistant session '{session_id}' not found or expired.",
                },
            )

        try:
            booking = await execute_confirmed_purchase(
                customer=customer,
                session_state=state,
                confirmation_id=confirmation_id,
            )
        except HTTPException:
            await self.save_session(state)
            raise

        state.messages.append(
            AssistantHistoryItem(
                role="assistant",
                content=(
                    f"Booking confirmed! PNR Reference: {booking.booking_code}. "
                    f"Total paid: ${booking.total_amount}."
                ),
                created_at=datetime.now(timezone.utc),
            )
        )
        await self.save_session(state)
        return booking

    async def cancel_hold(
        self,
        *,
        customer: CustomerResponse,
        session_id: str,
        confirmation_id: str | None = None,
    ) -> SeatReleaseResponse:
        state = await self.load_session(customer.customer_id, session_id)
        if state is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "error": "Session Not Found",
                    "message": f"Assistant session '{session_id}' not found or expired.",
                },
            )

        draft = state.pending_purchase
        if not draft or draft.status != "AWAITING_CONFIRMATION":
            return SeatReleaseResponse(
                released=False,
                message="No active seat hold found for this session.",
            )

        if confirmation_id and draft.confirmation_id != confirmation_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "error": "Confirmation Not Found",
                    "message": "Confirmation ID does not match active seat hold.",
                },
            )

        await release_draft_holds(draft)
        draft.status = "CANCELLED"
        state.messages.append(
            AssistantHistoryItem(
                role="assistant",
                content="Released held seats back to available inventory.",
                created_at=datetime.now(timezone.utc),
            )
        )
        await self.save_session(state)
        return SeatReleaseResponse(
            released=True,
            message="Held seats released successfully.",
        )


assistant_service = AssistantService()
