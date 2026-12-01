from datetime import date
import logging
import asyncpg
from sqlalchemy import select
from app.core.config import settings
from app.core.database import async_session_factory
from app.core.redis import get_redis_client
from app.core.security import async_hash_password, async_verify_password, hash_password
from app.models.customer import Customer
from app.models.enums import CustomerRole

logger = logging.getLogger("admin_seed")


async def ensure_admin_user_asyncpg(conn: asyncpg.Connection) -> int | None:
    """Idempotently seed or update the configured .env admin user via asyncpg."""
    admin_email = (settings.ADMIN_EMAIL or "").strip()
    admin_password = settings.ADMIN_PASSWORD or ""
    if not admin_email or not admin_password:
        logger.warning("ADMIN_EMAIL or ADMIN_PASSWORD not configured; skipping admin seed.")
        return None

    first_name = (settings.ADMIN_FIRST_NAME or "System").strip()[:50]
    last_name = (settings.ADMIN_LAST_NAME or "Admin").strip()[:50]
    pw_hash = hash_password(admin_password)

    # Ensure sequence is ahead of any explicitly inserted customer IDs before UPSERT
    await conn.execute(
        """
        SELECT setval(
            'customer_customer_id_seq',
            GREATEST(COALESCE((SELECT MAX(customer_id) FROM customer), 1), 1),
            EXISTS (SELECT 1 FROM customer)
        );
        """
    )

    admin_id = await conn.fetchval(
        """
        INSERT INTO customer (
            first_name, last_name, email, password_hash, role,
            city, country, date_of_birth
        )
        VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
        ON CONFLICT (email) DO UPDATE
        SET
            first_name = EXCLUDED.first_name,
            last_name = EXCLUDED.last_name,
            password_hash = EXCLUDED.password_hash,
            role = EXCLUDED.role
        RETURNING customer_id;
        """,
        first_name,
        last_name,
        admin_email,
        pw_hash,
        CustomerRole.ADMIN,
        "New York",
        "United States",
        date(1990, 1, 1),
    )

    await conn.execute(
        "SELECT setval('customer_customer_id_seq', (SELECT COALESCE(MAX(customer_id), 1) FROM customer));"
    )
    try:
        redis = get_redis_client()
        await redis.delete(
            f"cache:customer:auth:{admin_email}",
            f"cache:customer:email:{admin_email}",
            f"cache:customer:{admin_id}",
        )
    except Exception:
        pass
    return admin_id


async def ensure_admin_user_startup() -> int | None:
    """Idempotently ensure the .env admin user exists during FastAPI startup."""
    admin_email = (settings.ADMIN_EMAIL or "").strip()
    admin_password = settings.ADMIN_PASSWORD or ""
    if not admin_email or not admin_password:
        return None

    first_name = (settings.ADMIN_FIRST_NAME or "System").strip()[:50]
    last_name = (settings.ADMIN_LAST_NAME or "Admin").strip()[:50]

    try:
        async with async_session_factory() as session:
            async with session.begin():
                res = await session.execute(
                    select(Customer).where(Customer.email == admin_email)
                )
                existing = res.scalar_one_or_none()
                if existing:
                    pw_ok = await async_verify_password(admin_password, existing.password_hash)
                    if (
                        existing.role == CustomerRole.ADMIN
                        and existing.first_name == first_name
                        and existing.last_name == last_name
                        and pw_ok
                    ):
                        return existing.customer_id

                    existing.first_name = first_name
                    existing.last_name = last_name
                    existing.role = CustomerRole.ADMIN
                    if not pw_ok:
                        existing.password_hash = await async_hash_password(admin_password)
                    await session.flush()
                    admin_id = existing.customer_id
                else:
                    pw_hash = await async_hash_password(admin_password)
                    admin_cust = Customer(
                        first_name=first_name,
                        last_name=last_name,
                        email=admin_email,
                        password_hash=pw_hash,
                        role=CustomerRole.ADMIN,
                        city="New York",
                        country="United States",
                        date_of_birth=date(1990, 1, 1),
                    )
                    session.add(admin_cust)
                    await session.flush()
                    admin_id = admin_cust.customer_id

        try:
            redis = get_redis_client()
            await redis.delete(
                f"cache:customer:auth:{admin_email}",
                f"cache:customer:email:{admin_email}",
                f"cache:customer:{admin_id}",
            )
        except Exception:
            pass

        return admin_id
    except Exception as e:
        logger.warning(f"Startup admin seed skipped or failed: {e}")
        return None
