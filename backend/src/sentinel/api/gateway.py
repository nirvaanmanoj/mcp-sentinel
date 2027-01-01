"""Endpoints authenticated with an agent's API key rather than a dashboard session."""

from fastapi import APIRouter

from sentinel.api.dependencies import AgentDep
from sentinel.api.schemas import AgentIdentityOut

router = APIRouter(prefix="/gateway", tags=["gateway"])


@router.get("/identity")
async def identity(agent: AgentDep) -> AgentIdentityOut:
    """Check an API key: shows who the gateway considers its holder to be."""
    return AgentIdentityOut.model_validate(agent)
