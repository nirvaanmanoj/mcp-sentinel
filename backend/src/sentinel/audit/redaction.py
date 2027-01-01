"""Decides what part of a call's arguments may be kept in the audit log.

It keeps only what is known to be safe. Searching for things that look like secrets instead would
miss every secret nobody thought of.
"""

import re
from collections.abc import Collection
from typing import Any

MAX_TEXT = 300
_MAX_NAME = 128
_MAX_ARGUMENTS = 50
# Even a number is worth hiding under a name like these, for example a PIN.
_SENSITIVE_NAME = re.compile(r"pass|secret|token|key|auth|cred|pin\b|otp|cvv|ssn", re.IGNORECASE)


def clean_text(text: str, limit: int = MAX_TEXT) -> str:
    """Make outside text safe to store and show: one line, no control characters, bounded."""
    shortened = text if len(text) <= limit else text[: limit - 1] + "…"
    return "".join(char if char.isprintable() else "\ufffd" for char in shortened)


def redact_arguments(arguments: dict[str, Any], path_arguments: Collection[str]) -> dict[str, Any]:
    """Keep paths, numbers and flags. Describe everything else without showing it."""
    redacted = {
        clean_text(name, _MAX_NAME): _redact(name, value, name in path_arguments)
        for name, value in list(arguments.items())[:_MAX_ARGUMENTS]
    }
    if len(arguments) > _MAX_ARGUMENTS:
        redacted["…"] = f"[{len(arguments) - _MAX_ARGUMENTS} more]"
    return redacted


def _redact(name: str, value: Any, is_path: bool) -> Any:
    if isinstance(value, str):
        return clean_text(value) if is_path else f"[text, {len(value)} characters]"
    if isinstance(value, list):
        return f"[list, {len(value)} items]"
    if isinstance(value, dict):
        return f"[object, {len(value)} fields]"
    if value is not None and not isinstance(value, bool) and _SENSITIVE_NAME.search(name):
        return "[redacted]"
    return value
