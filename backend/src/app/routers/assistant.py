from fastapi import APIRouter, Depends, Path, status
from app.core.security import get_current_customer
from app.schemas.assistant import (
    AssistantCancelHoldRequest,
    AssistantChatRequest,
    AssistantChatResponse,
    AssistantConfirmRequest,
    AssistantSessionResponse,
)
from app.schemas.booking import BookingResponse, SeatReleaseResponse
from app.schemas.customer import CustomerResponse
from app.services.assistant_service import assistant_service

router = APIRouter(prefix="/assistant", tags=["AI Assistant"])


@router.post(
    "/chat",
    response_model=AssistantChatResponse,
    operation_id="assistant_chat",
    responses={
        200: {"model": AssistantChatResponse, "description": "Assistant turn completed"},
        400: {"description": "Bad Request"},
        401: {"description": "Authentication required"},
        424: {"description": "GEMINI_API_KEY missing or rejected"},
        429: {"description": "Rate limit exceeded"},
        502: {"description": "Gemini upstream error"},
        504: {"description": "Gemini request timed out"},
    },
    summary="Converse with Gemini AI Ticket Booking Assistant (JWT Authenticated)",
)
async def assistant_chat(
    payload: AssistantChatRequest,
    current_customer: CustomerResponse = Depends(get_current_customer),
) -> AssistantChatResponse:
    """Process a natural-language booking message and stage seat holds before confirmation."""
    return await assistant_service.chat(
        customer=current_customer,
        message=payload.message,
        session_id=payload.session_id,
    )


@router.get(
    "/sessions/{session_id}",
    response_model=AssistantSessionResponse,
    operation_id="get_assistant_session",
    responses={
        200: {"model": AssistantSessionResponse, "description": "Session transcript and draft"},
        401: {"description": "Authentication required"},
        404: {"description": "Session not found"},
    },
    summary="Retrieve active assistant conversation session and staged hold draft",
)
async def get_assistant_session(
    session_id: str = Path(..., min_length=1, max_length=64, pattern=r"^[A-Za-z0-9\-_]+$"),
    current_customer: CustomerResponse = Depends(get_current_customer),
) -> AssistantSessionResponse:
    """Return Redis-backed assistant conversation history and pending draft for current customer."""
    return await assistant_service.get_session_view(
        customer=current_customer,
        session_id=session_id,
    )


@router.delete(
    "/sessions/{session_id}",
    operation_id="delete_assistant_session",
    responses={
        200: {"description": "Session cleared and any held seats released"},
        401: {"description": "Authentication required"},
    },
    summary="Clear assistant session and release any held seats",
)
async def delete_assistant_session(
    session_id: str = Path(..., min_length=1, max_length=64, pattern=r"^[A-Za-z0-9\-_]+$"),
    current_customer: CustomerResponse = Depends(get_current_customer),
) -> dict[str, bool | str]:
    """Delete an assistant session from Redis and release any active seat holds."""
    deleted = await assistant_service.delete_session(
        customer_id=current_customer.customer_id,
        session_id=session_id,
    )
    return {"deleted": deleted, "session_id": session_id}


@router.post(
    "/confirm",
    response_model=BookingResponse,
    status_code=status.HTTP_201_CREATED,
    operation_id="confirm_assistant_purchase",
    responses={
        201: {"model": BookingResponse, "description": "Ticket purchase confirmed and issued"},
        401: {"description": "Authentication required"},
        403: {"description": "Not authorized for this reservation"},
        404: {"description": "Session or confirmation draft not found"},
        409: {"description": "Hold expired or seat mismatch"},
    },
    summary="Confirm and purchase a staged AI assistant ticket reservation (via Redis Stream)",
)
async def confirm_assistant_purchase(
    payload: AssistantConfirmRequest,
    current_customer: CustomerResponse = Depends(get_current_customer),
) -> BookingResponse:
    """Deterministically finalize a held reservation through Redis Stream with server-side pricing."""
    return await assistant_service.confirm_purchase(
        customer=current_customer,
        session_id=payload.session_id,
        confirmation_id=payload.confirmation_id,
    )


@router.post(
    "/cancel-hold",
    response_model=SeatReleaseResponse,
    operation_id="cancel_assistant_hold",
    responses={
        200: {"model": SeatReleaseResponse, "description": "Held seats released"},
        401: {"description": "Authentication required"},
        404: {"description": "Session or confirmation draft not found"},
    },
    summary="Release held seats staged by the AI assistant",
)
async def cancel_assistant_hold(
    payload: AssistantCancelHoldRequest,
    current_customer: CustomerResponse = Depends(get_current_customer),
) -> SeatReleaseResponse:
    """Release any active Redis seat hold attached to the assistant session."""
    return await assistant_service.cancel_hold(
        customer=current_customer,
        session_id=payload.session_id,
        confirmation_id=payload.confirmation_id,
    )
