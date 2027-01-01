"""Application entry point: uvicorn --factory sentinel.main:create_app"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta

import httpx2
from fastapi import APIRouter, FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import async_sessionmaker

from sentinel.api import api_keys, approvals, audit, auth, gateway, health, policies, users
from sentinel.auth.throttle import AttemptThrottle
from sentinel.config import Settings, get_settings
from sentinel.db.session import create_engine
from sentinel.gateway.endpoint import MCP_PATH, GatewayEndpoint
from sentinel.gateway.service import GatewayService
from sentinel.gateway.tool_server import ToolServer
from sentinel.logging import configure_logging
from sentinel.middleware import RequestContextMiddleware

logger = logging.getLogger(__name__)


async def _validation_error(_: Request, error: Exception) -> JSONResponse:
    """FastAPI's default echoes the rejected input, which could be a password. Leave it out."""
    assert isinstance(error, RequestValidationError)  # noqa: S101  # registered for this type
    detail = [{key: item[key] for key in ("type", "loc", "msg")} for item in error.errors()]
    return JSONResponse({"detail": detail}, status.HTTP_422_UNPROCESSABLE_CONTENT)


def create_app(
    settings: Settings | None = None,
    tool_server_transport: httpx2.AsyncBaseTransport | None = None,
) -> FastAPI:
    """Build the application. Tests pass a transport to reach a tool server without a network."""
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    engine = create_engine(settings.database_url.get_secret_value())
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    tool_server = ToolServer(
        str(settings.tool_server_url),
        settings.tool_server_token.get_secret_value(),
        tool_server_transport,
    )
    gateway_service = GatewayService(
        tool_server,
        session_factory,
        settings.path_arguments,
        timedelta(minutes=settings.approval_ttl_minutes),
    )
    gateway_endpoint = GatewayEndpoint(gateway_service, session_factory)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        logger.info("started", extra={"environment": settings.environment})
        async with gateway_endpoint.run():
            yield
        await engine.dispose()

    app = FastAPI(
        title="MCP Sentinel",
        version="0.1.0",
        description="Security gateway between AI agents and their MCP tools.",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.gateway_service = gateway_service
    app.state.password_throttle = AttemptThrottle()
    app.add_exception_handler(RequestValidationError, _validation_error)

    # Credentials travel in the Authorization header, not cookies, so allow_credentials stays
    # off and cross-site request forgery does not apply.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=["X-Request-ID"],
    )
    app.add_middleware(RequestContextMiddleware)

    app.include_router(health.router)
    api = APIRouter(prefix="/api/v1")
    for module in (auth, users, api_keys, policies, approvals, audit, gateway):
        api.include_router(module.router)
    app.include_router(api)
    app.add_route(MCP_PATH, gateway_endpoint.app)  # type: ignore[arg-type]  # accepts ASGI apps
    return app
