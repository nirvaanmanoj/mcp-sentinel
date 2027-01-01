"""The dashboard's types are generated from a saved API description. It must stay current."""

import json
from pathlib import Path

import pytest
from fastapi import FastAPI

pytestmark = pytest.mark.anyio

SAVED = Path(__file__).parents[2] / "frontend" / "openapi.json"


async def test_saved_description_is_current(app: FastAPI) -> None:
    current = json.loads(json.dumps(app.openapi()))
    assert json.loads(SAVED.read_text()) == current, "run scripts/export_openapi.py"
