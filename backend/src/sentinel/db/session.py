"""Database engine construction."""

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine


def create_engine(database_url: str) -> AsyncEngine:
    return create_async_engine(
        database_url,
        # Error messages would otherwise quote the values being written, and so put them in the log.
        hide_parameters=True,
        pool_size=5,
        max_overflow=5,
        # Neon suspends idle databases and drops their connections; test before reuse.
        pool_pre_ping=True,
        pool_recycle=300,
        connect_args={
            "connect_timeout": 10,
            # Neon's pooler is PgBouncer in transaction mode, where server-side prepared
            # statements can land on a different backend connection.
            "prepare_threshold": None,
        },
    )
