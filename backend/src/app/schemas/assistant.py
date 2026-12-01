from datetime import datetime
from decimal import Decimal
from typing import Literal
from pydantic import BaseModel, Field, field_validator
from app.schemas.booking import BookingResponse
from app.schemas.flight import FlightResponse

ID_PATTERN = r"^[A-Za-z0-9\-_]+$"


class AssistantChatRequest(BaseModel):
    session_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=64,
        pattern=ID_PATTERN,
        examples=["sess-123456"],
    )
    message: str = Field(
        ...,
        min_length=1,
        max_length=2000,
        pattern=r"^[^\x00]+$",
        examples=["Book a window economy seat from JFK to LAX tomorrow for John Doe"],
    )

    @field_validator("message")
    @classmethod
    def validate_non_blank_message(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Message cannot be empty or whitespace only")
        return stripped


class AssistantConfirmRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=64, pattern=ID_PATTERN)
    confirmation_id: str = Field(..., min_length=1, max_length=64, pattern=ID_PATTERN)


class AssistantCancelHoldRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=64, pattern=ID_PATTERN)
    confirmation_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=64,
        pattern=ID_PATTERN,
    )


class PendingSeatItem(BaseModel):
    flight_seat_id: int = Field(..., ge=1)
    seat_number: str
    cabin_class: str
    passenger_name: str
    price: Decimal


class PendingTicketLegSummary(BaseModel):
    flight_id: int = Field(..., ge=1)
    flight_number: str
    departure_airport: str
    arrival_airport: str
    departure_time: datetime
    arrival_time: datetime
    hold_token: str
    seats: list[PendingSeatItem]


class PendingPurchasePublic(BaseModel):
    confirmation_id: str
    customer_id: int = Field(..., ge=1)
    expires_at: datetime
    total_amount: Decimal
    status: Literal["AWAITING_CONFIRMATION", "CONFIRMED", "CANCELLED", "EXPIRED"]
    legs: list[PendingTicketLegSummary]


class PendingPurchaseDraft(PendingPurchasePublic):
    created_in_turn_id: str

    def to_public(self) -> PendingPurchasePublic:
        return PendingPurchasePublic(
            confirmation_id=self.confirmation_id,
            customer_id=self.customer_id,
            expires_at=self.expires_at,
            total_amount=self.total_amount,
            status=self.status,
            legs=self.legs,
        )


class AssistantHistoryItem(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    created_at: datetime


class AssistantSessionState(BaseModel):
    session_id: str
    customer_id: int
    messages: list[AssistantHistoryItem] = []
    pending_purchase: PendingPurchaseDraft | None = None
    last_confirmed_booking: BookingResponse | None = None
    recent_flights: list[FlightResponse] = []
    recent_flight_cabins: dict[str, dict[str, int]] = {}


class AssistantChatResponse(BaseModel):
    session_id: str
    reply: str
    tool_calls_executed: list[str] = []
    pending_purchase: PendingPurchasePublic | None = None
    confirmed_booking: BookingResponse | None = None
    flights_suggested: list[FlightResponse] = []


class AssistantSessionResponse(BaseModel):
    session_id: str
    messages: list[AssistantHistoryItem] = []
    pending_purchase: PendingPurchasePublic | None = None
    last_confirmed_booking: BookingResponse | None = None
    flights_suggested: list[FlightResponse] = []
