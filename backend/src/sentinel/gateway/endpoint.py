"""The MCP endpoint that agents connect to."""

from contextlib import AbstractAsyncContextManager
from typing import Any

from mcp import MCPError
from mcp.server import Server, ServerRequestContext
from mcp.server.auth.middleware.auth_context import AuthContextMiddleware, get_access_token
from mcp.server.auth.middleware.bearer_auth import BearerAuthBackend, RequireAuthMiddleware
from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import (
    INTERNAL_ERROR,
    CallToolRequestParams,
    CallToolResult,
    ListToolsResult,
    PaginatedRequestParams,
)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.middleware.authentication import AuthenticationMiddleware
from starlette.types import ASGIApp

from sentinel.auth.service import AgentIdentity, authenticate_api_key
from sentinel.gateway.service import GatewayService
from sentinel.gateway.tool_server import ToolServerError

MCP_PATH = "/mcp"
_MAX_REQUEST_BYTES = 1024 * 1024


class AgentToken(AccessToken):
    """The SDK's token type, carrying Sentinel's own identity object."""

    identity: AgentIdentity


class ApiKeyVerifier(TokenVerifier):
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def verify_token(self, token: str) -> AccessToken | None:
        async with self._session_factory() as db:
            identity = await authenticate_api_key(db, token)
        if identity is None:
            return None
        return AgentToken(
            token=token, client_id=str(identity.api_key_id), scopes=[], identity=identity
        )


def _current_agent() -> AgentIdentity:
    token = get_access_token()
    if not isinstance(token, AgentToken):
        raise RuntimeError("reached an MCP handler without authentication")
    return token.identity


class GatewayEndpoint:
    """Builds the MCP server and its HTTP application."""

    def __init__(
        self, service: GatewayService, session_factory: async_sessionmaker[AsyncSession]
    ) -> None:
        async def on_list_tools(
            _: ServerRequestContext[Any], __: PaginatedRequestParams | None
        ) -> ListToolsResult:
            try:
                tools = await service.list_tools()
            except ToolServerError as error:
                raise MCPError(INTERNAL_ERROR, "The tool server is unavailable") from error
            return ListToolsResult(tools=list(tools.values()))

        async def on_call_tool(
            _: ServerRequestContext[Any], params: CallToolRequestParams
        ) -> CallToolResult:
            return await service.call_tool(_current_agent(), params.name, params.arguments or {})

        self._server: Server[Any] = Server(
            "MCP Sentinel", on_list_tools=on_list_tools, on_call_tool=on_call_tool
        )
        app: ASGIApp = self._server.streamable_http_app(
            streamable_http_path=MCP_PATH,
            # No sessions to lose on restart, and no streams: the gateway never pushes messages.
            stateless_http=True,
            json_response=True,
            max_request_body_size=_MAX_REQUEST_BYTES,
            # Host checking defends servers that accept anonymous requests; this one requires a
            # key first. Browser origins are still refused, as agents do not send one.
            transport_security=TransportSecuritySettings(validate_host=False),
        )
        # Assembled here because the SDK's shortcut requires an OAuth issuer, and there is none.
        app = RequireAuthMiddleware(app, required_scopes=[])
        app = AuthContextMiddleware(app)
        self.app: ASGIApp = AuthenticationMiddleware(
            app, backend=BearerAuthBackend(ApiKeyVerifier(session_factory))
        )

    def run(self) -> AbstractAsyncContextManager[None]:
        """Must be active while serving. A mounted application's own lifespan never runs."""
        return self._server.session_manager.run()
