"""Write the API description that the dashboard's types are generated from.

Run from backend/: uv run python scripts/export_openapi.py
"""

import json
from pathlib import Path

from sentinel.config import Settings
from sentinel.main import create_app

TARGET = Path(__file__).parents[2] / "frontend" / "openapi.json"

if __name__ == "__main__":
    # Nothing connects to these. The description does not depend on settings.
    settings = Settings(
        _env_file=None,
        database_url="postgresql://unused",
        tool_server_url="http://unused/mcp",
        tool_server_token="unused-" * 5,
    )
    TARGET.write_text(json.dumps(create_app(settings).openapi(), indent=2) + "\n")
