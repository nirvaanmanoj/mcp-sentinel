"""Creates the first administrator. Run after migrations: python -m sentinel.bootstrap

Hosting platforms may not offer a shell, so the first account comes from environment variables.
It does nothing once any administrator exists, so it is safe to run on every start and cannot be
used to reset a password.
"""

import asyncio
import logging

from pydantic import TypeAdapter
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sentinel.api.schemas import Email, Password
from sentinel.audit.recorder import SYSTEM, record
from sentinel.auth.credentials import hash_password
from sentinel.config import Settings, get_settings
from sentinel.db.models import Role, User
from sentinel.db.session import create_engine
from sentinel.logging import configure_logging

logger = logging.getLogger(__name__)


async def ensure_admin(db: AsyncSession, settings: Settings) -> bool:
    """Create the configured administrator if there is none. Returns whether it did."""
    if await db.scalar(select(User.id).where(User.role == Role.ADMIN).limit(1)):
        logger.info("bootstrap skipped: an administrator already exists")
        return False
    if settings.bootstrap_admin_email is None or settings.bootstrap_admin_password is None:
        logger.warning("no administrator exists and BOOTSTRAP_ADMIN_* is not set")
        return False

    email: str = TypeAdapter(Email).validate_python(settings.bootstrap_admin_email)
    password = TypeAdapter(Password).validate_python(
        settings.bootstrap_admin_password.get_secret_value()
    )
    db.add(
        User(
            email=email,
            display_name="Administrator",
            password_hash=await hash_password(password.get_secret_value()),
            role=Role.ADMIN,
        )
    )
    record(db, SYSTEM, "user.created", resource=email, details={"role": Role.ADMIN})
    await db.commit()
    logger.info("administrator created")
    return True


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    engine = create_engine(settings.database_url.get_secret_value())
    try:
        async with AsyncSession(engine) as db:
            await ensure_admin(db, settings)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
