"""Alembic environment. The database URL comes from application settings, never this repo."""

from alembic import context
from sqlalchemy import create_engine, pool

from sentinel.config import get_settings
from sentinel.db.models import Base

if context.is_offline_mode():
    raise SystemExit("Offline migrations are not supported")

# Tests pass a URL explicitly; everything else uses DATABASE_URL.
url = context.config.attributes.get("database_url")
engine = create_engine(
    url or get_settings().database_url.get_secret_value(), poolclass=pool.NullPool
)
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
