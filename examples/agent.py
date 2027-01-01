"""A minimal MCP client that works through the gateway.

    cd backend
    SENTINEL_API_KEY=mcps_... uv run python ../examples/agent.py

Any MCP client works the same way: give it the URL and the key.
"""

import asyncio
import os

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

URL = os.environ.get("SENTINEL_URL", "http://localhost:8000/mcp")
CALLS = [
    ("read_file", {"path": "/public/welcome.txt"}),
    ("read_file", {"path": "/public/../restricted/credentials.txt"}),
    ("delete_file", {"path": "/restricted/credentials.txt"}),
    ("delete_file", {"path": "/protected/financial-report.txt"}),
    ("read_file", {"path": "/public/welcome.txt", "as_root": True}),
    ("format_disk", {}),
]


async def main() -> None:
    headers = {"Authorization": f"Bearer {os.environ['SENTINEL_API_KEY']}"}
    async with (
        httpx2.AsyncClient(headers=headers, timeout=60) as http_client,
        Client(streamable_http_client(URL, http_client=http_client)) as agent,
    ):
        print("Tools:", ", ".join(tool.name for tool in (await agent.list_tools()).tools))
        for name, arguments in CALLS:
            result = await agent.call_tool(name, arguments)
            print(f"\n{name} {arguments}\n  {'REFUSED' if result.is_error else 'OK'}:", end=" ")
            print(*(block.text.strip() for block in result.content if block.type == "text"))


if __name__ == "__main__":
    asyncio.run(main())
