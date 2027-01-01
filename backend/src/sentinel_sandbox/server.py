"""The sandbox's MCP interface: uvicorn --factory sentinel_sandbox.server:create_app"""

import hmac
import os
from collections.abc import Callable

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send

from sentinel_sandbox.filesystem import FileError, VirtualFilesystem

MIN_TOKEN_LENGTH = 32


def build_server(files: VirtualFilesystem) -> MCPServer:
    server = MCPServer("Sentinel Sandbox")

    def run[T](operation: Callable[[], T]) -> T:
        try:
            return operation()
        except FileError as error:
            raise ToolError(str(error)) from error

    # The tools are async so they run one at a time on the event loop, never in parallel threads.
    @server.tool(annotations=ToolAnnotations(read_only_hint=True))
    async def list_files(directory: str = "/") -> list[str]:
        """List the files and subdirectories in a directory."""
        return run(lambda: files.list(directory))

    @server.tool(annotations=ToolAnnotations(read_only_hint=True))
    async def read_file(path: str) -> str:
        """Read a text file."""
        return run(lambda: files.read(path))

    @server.tool(annotations=ToolAnnotations(destructive_hint=True, idempotent_hint=True))
    async def write_file(path: str, content: str) -> str:
        """Create a text file, or replace its contents."""
        run(lambda: files.write(path, content))
        return f"Wrote {path}"

    @server.tool(annotations=ToolAnnotations(destructive_hint=True))
    async def delete_file(path: str) -> str:
        """Permanently delete a file."""
        run(lambda: files.delete(path))
        return f"Deleted {path}"

    @server.custom_route("/health/live", methods=["GET"])  # type: ignore[untyped-decorator]
    async def live(_: Request) -> Response:
        return JSONResponse({"status": "ok"})

    return server


class RequireToken:
    """Admits only the gateway, so that nobody can go around it."""

    def __init__(self, app: ASGIApp, token: str) -> None:
        self.app = app
        self._expected = f"Bearer {token}".encode()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"] != "/health/live":
            supplied = dict(scope["headers"]).get(b"authorization", b"")
            if not hmac.compare_digest(supplied, self._expected):
                await JSONResponse({"error": "unauthorized"}, 401)(scope, receive, send)
                return
        await self.app(scope, receive, send)


def create_app(token: str | None = None, files: VirtualFilesystem | None = None) -> Starlette:
    token = token or os.environ.get("TOOL_SERVER_TOKEN", "")
    if len(token) < MIN_TOKEN_LENGTH:
        raise RuntimeError(f"TOOL_SERVER_TOKEN must have at least {MIN_TOKEN_LENGTH} characters")
    app = build_server(files or VirtualFilesystem()).streamable_http_app(
        stateless_http=True,
        json_response=True,
        # Host checking defends servers that accept anonymous requests. This one never does.
        transport_security=TransportSecuritySettings(validate_host=False),
    )
    app.add_middleware(RequireToken, token=token)
    return app
