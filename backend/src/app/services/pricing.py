"""Authoritative server-side cabin pricing table for ticket purchases."""

from decimal import Decimal

CABIN_PRICE_MAP: dict[str, Decimal] = {
    "FIRST": Decimal("350.00"),
    "BUSINESS": Decimal("250.00"),
    "PREMIUM_ECONOMY": Decimal("200.00"),
    "ECONOMY": Decimal("150.00"),
}
DEFAULT_SEAT_PRICE = Decimal("150.00")


def get_seat_price(seat_class: str | None) -> Decimal:
    """Return authoritative ticket price for the given aircraft cabin class."""
    if not seat_class:
        return DEFAULT_SEAT_PRICE
    return CABIN_PRICE_MAP.get(seat_class.strip().upper(), DEFAULT_SEAT_PRICE)
