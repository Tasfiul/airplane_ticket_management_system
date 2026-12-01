import uuid
import httpx
import jwt
import pytest
from app.core.config import settings

BASE_URL = "http://localhost:8000"


@pytest.mark.asyncio
async def test_seeded_env_admin_login_and_rbac():
    """Verify .env seeded admin user login, JWT role claim, and admin vs user RBAC."""
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=10.0) as client:
        # 1. Seeded .env admin logs in successfully with role == 'ADMIN'
        admin_login = await client.post(
            "/api/v1/auth/login",
            json={
                "email": settings.ADMIN_EMAIL,
                "password": settings.ADMIN_PASSWORD,
            },
        )
        assert admin_login.status_code == 200, admin_login.text
        admin_data = admin_login.json()
        assert admin_data["customer"]["email"] == settings.ADMIN_EMAIL
        assert admin_data["customer"]["role"] == "ADMIN"

        admin_token = admin_data["access_token"]
        decoded = jwt.decode(
            admin_token,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
        )
        assert decoded.get("role") == "ADMIN"
        admin_headers = {"Authorization": f"Bearer {admin_token}"}

        # 2. Admin can access protected /api/v1/admin/overview and /metrics and /planes
        ov_resp = await client.get("/api/v1/admin/overview", headers=admin_headers)
        assert ov_resp.status_code == 200, ov_resp.text
        ov = ov_resp.json()
        assert ov["admin_email"] == settings.ADMIN_EMAIL
        assert ov["total_admins"] >= 1
        assert ov["total_users"] >= 50_000
        assert ov["total_planes"] >= 100
        assert ov["total_flights"] >= 25_000

        met_resp = await client.get("/api/v1/admin/metrics", headers=admin_headers)
        assert met_resp.status_code == 200

        planes_resp = await client.get("/api/v1/admin/planes", headers=admin_headers)
        assert planes_resp.status_code == 200

        # 3. Unauthenticated and invalid-token requests to ALL admin endpoints are rejected with 401
        bogus_headers = {"Authorization": "Bearer bogus.invalid.token"}
        for method, path, body in [
            ("GET", "/api/v1/admin/overview", None),
            ("GET", "/api/v1/admin/metrics", None),
            ("GET", "/api/v1/admin/planes", None),
            ("POST", "/api/v1/admin/planes", {"tail_number": "N999ZZ", "model": "Boeing 737", "total_seats": 100}),
            ("POST", "/api/v1/flights", {
                "flight_number": "ZZ9999",
                "plane_id": 1,
                "departure_airport": "JFK",
                "arrival_airport": "LAX",
                "departure_time": "2026-12-25T10:00:00Z",
                "arrival_time": "2026-12-25T13:00:00Z",
            }),
            ("PATCH", "/api/v1/flights/1/status", {"status": "DELAYED"}),
        ]:
            unauth_resp = await client.request(method, path, json=body)
            assert unauth_resp.status_code == 401, f"{method} {path} without auth returned {unauth_resp.status_code}"
            bogus_resp = await client.request(method, path, json=body, headers=bogus_headers)
            assert bogus_resp.status_code == 401, f"{method} {path} with bogus token returned {bogus_resp.status_code}"

        # 4. Register a normal user (even attempting role='ADMIN' mass assignment) -> always USER
        uid = uuid.uuid4().hex[:8]
        user_email = f"rbac_user_{uid}@example.com"
        user_pw = "UserPass123!"
        reg_resp = await client.post(
            "/api/v1/auth/register",
            json={
                "first_name": "Normal",
                "last_name": "Passenger",
                "email": user_email,
                "password": user_pw,
                "role": "ADMIN",
                "city": "Chicago",
                "country": "USA",
                "date_of_birth": "1996-03-10",
            },
        )
        assert reg_resp.status_code == 201, reg_resp.text
        assert reg_resp.json()["role"] == "USER"

        user_login = await client.post(
            "/api/v1/auth/login",
            json={"email": user_email, "password": user_pw},
        )
        assert user_login.status_code == 200, user_login.text
        assert user_login.json()["customer"]["role"] == "USER"
        user_headers = {"Authorization": f"Bearer {user_login.json()['access_token']}"}

        # 5. Normal authenticated USER is blocked (403 Forbidden) from all admin endpoints
        assert (await client.get("/api/v1/admin/overview", headers=user_headers)).status_code == 403
        assert (await client.get("/api/v1/admin/metrics", headers=user_headers)).status_code == 403
        assert (await client.get("/api/v1/admin/planes", headers=user_headers)).status_code == 403
        assert (
            await client.post(
                "/api/v1/admin/planes",
                json={"tail_number": f"N{uid[:4]}XX", "model": "Boeing 737", "total_seats": 100},
                headers=user_headers,
            )
        ).status_code == 403
        assert (
            await client.post(
                "/api/v1/flights",
                json={
                    "flight_number": f"ZZ{uid[:4]}",
                    "plane_id": 1,
                    "departure_airport": "JFK",
                    "arrival_airport": "LAX",
                    "departure_time": "2026-12-25T10:00:00Z",
                    "arrival_time": "2026-12-25T13:00:00Z",
                },
                headers=user_headers,
            )
        ).status_code == 403
        assert (
            await client.patch(
                "/api/v1/flights/1/status",
                json={"status": "DELAYED"},
                headers=user_headers,
            )
        ).status_code == 403


@pytest.mark.asyncio
async def test_flight_search_strict_date_filtering():
    """Verify flight search by specific departure_date returns only flights on that date."""
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=10.0) as client:
        # 1. Exact date with flights (e.g. JFK -> LAX on 2026-12-09)
        resp_match = await client.get(
            "/api/v1/flights/search?origin=JFK&destination=LAX&departure_date=2026-12-09&page=1&page_size=25"
        )
        assert resp_match.status_code == 200, resp_match.text
        data_match = resp_match.json()
        assert data_match["total"] > 0
        for item in data_match["results"]:
            assert item["departure_airport"] == "JFK"
            assert item["arrival_airport"] == "LAX"
            assert item["departure_time"].startswith("2026-12-09")

        # 2. Return corridor on a date with zero flights returns empty results (never unrelated dates)
        resp_empty = await client.get(
            "/api/v1/flights/search?origin=LAX&destination=JFK&departure_date=2026-12-22&page=1&page_size=25"
        )
        assert resp_empty.status_code == 200, resp_empty.text
        data_empty = resp_empty.json()
        assert data_empty["total"] == 0
        assert data_empty["results"] == []

        # 3. min_departure_date returns flights on or after that date without losing far-out dates
        resp_min = await client.get(
            "/api/v1/flights/search?origin=LAX&destination=JFK&min_departure_date=2026-12-18&page=1&page_size=25"
        )
        assert resp_min.status_code == 200, resp_min.text
        data_min = resp_min.json()
        assert data_min["total"] > 0
        for item in data_min["results"]:
            assert item["departure_time"][:10] >= "2026-12-18"
