"""Shared flight discovery & airport catalog helpers using Redis cache-aside."""

from datetime import date, datetime, time, timezone
from typing import Any
from fastapi import HTTPException, status
from sqlalchemy import func, select
from app.core.database import async_session_factory
from app.models.flight import Flight
from app.schemas.flight import FlightResponse
from app.services.cache import cache_service

AIRPORTS_METADATA: list[dict[str, str]] = [
    {"code": "JFK", "city": "New York", "name": "John F. Kennedy International Airport"},
    {"code": "LAX", "city": "Los Angeles", "name": "Los Angeles International Airport"},
    {"code": "ORD", "city": "Chicago", "name": "O'Hare International Airport"},
    {"code": "DFW", "city": "Dallas", "name": "Dallas/Fort Worth International Airport"},
    {"code": "DEN", "city": "Denver", "name": "Denver International Airport"},
    {"code": "SFO", "city": "San Francisco", "name": "San Francisco International Airport"},
    {"code": "SEA", "city": "Seattle", "name": "Seattle-Tacoma International Airport"},
    {"code": "ATL", "city": "Atlanta", "name": "Hartsfield-Jackson Atlanta International Airport"},
    {"code": "MIA", "city": "Miami", "name": "Miami International Airport"},
    {"code": "BOS", "city": "Boston", "name": "Logan International Airport"},
]

AIRPORT_CITY_MAP: dict[str, str] = {a["code"]: a["city"] for a in AIRPORTS_METADATA}


async def get_airports_cached() -> list[dict[str, str]]:
    """Return supported airports metadata via Redis cache-aside."""
    async def fetch_airports() -> list[dict[str, str]]:
        return AIRPORTS_METADATA

    return await cache_service.get_or_set("cache:meta:airports", fetch_airports, ttl=86400)


async def search_flights_cached(
    origin: str,
    destination: str,
    departure_date: date | None = None,
    min_departure_date: date | None = None,
    page: int = 1,
    page_size: int = 10,
) -> dict[str, Any]:
    """Search scheduled flights using composite covering index + Redis cache-aside."""
    origin_u = origin.strip().upper()
    dest_u = destination.strip().upper()
    if origin_u == dest_u:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": "Bad Request",
                "message": "Origin and destination airports must be different",
            },
        )

    date_str = (
        departure_date.isoformat()
        if departure_date
        else (f"from_{min_departure_date.isoformat()}" if min_departure_date else "any")
    )
    cache_key = f"cache:search:{origin_u}:{dest_u}:{date_str}:p{page}:s{page_size}"

    async def fetch_search_results() -> dict[str, Any]:
        async with async_session_factory() as session:
            conditions = [
                Flight.departure_airport == origin_u,
                Flight.arrival_airport == dest_u,
                Flight.status == "SCHEDULED",
            ]
            now_dt = datetime.now(timezone.utc)
            if departure_date:
                start_dt = datetime.combine(departure_date, time.min).replace(tzinfo=timezone.utc)
                end_dt = datetime.combine(departure_date, time.max).replace(tzinfo=timezone.utc)
                conditions.append(Flight.departure_time >= max(now_dt, start_dt))
                conditions.append(Flight.departure_time <= end_dt)
            else:
                if min_departure_date:
                    min_dt = datetime.combine(min_departure_date, time.min).replace(tzinfo=timezone.utc)
                    conditions.append(Flight.departure_time >= max(now_dt, min_dt))
                else:
                    conditions.append(Flight.departure_time >= now_dt)

            count_stmt = select(func.count(Flight.flight_id)).where(*conditions)
            total_res = await session.execute(count_stmt)
            total_count = total_res.scalar() or 0

            data_stmt = (
                select(Flight)
                .where(*conditions)
                .order_by(Flight.departure_time.asc(), Flight.flight_id.asc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
            data_res = await session.execute(data_stmt)
            flights = data_res.scalars().all()

            return {
                "total": total_count,
                "page": page,
                "page_size": page_size,
                "results": [
                    FlightResponse.model_validate(f).model_dump(mode="json")
                    for f in flights
                ],
            }

    cache_ttl = 60 if departure_date == datetime.now(timezone.utc).date() else 300
    return await cache_service.get_or_set(cache_key, fetch_search_results, ttl=cache_ttl)
