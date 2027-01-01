"""Loads policies for the engine. The package's only contact with the database."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sentinel.db.models import Policy
from sentinel.policy.model import PolicyDefinition


async def load_enabled_policies(db: AsyncSession) -> list[PolicyDefinition]:
    """Read on every call, so a change takes effect immediately.

    Each row is validated again. One that cannot be understood raises, which blocks the call:
    skipping it could silently drop a DENY.
    """
    rows = await db.scalars(select(Policy).where(Policy.enabled))
    return [to_definition(row) for row in rows]


def to_definition(row: Policy) -> PolicyDefinition:
    return PolicyDefinition.model_validate(
        {name: getattr(row, name) for name in PolicyDefinition.model_fields}
    )
