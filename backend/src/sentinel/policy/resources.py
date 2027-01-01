"""Puts a call's arguments into the one form that is judged and forwarded."""

import copy
from collections.abc import Collection
from typing import Any

MAX_PATH_LENGTH = 1024


class InvalidPathError(ValueError):
    pass


def canonical_path(path: str) -> str:
    """Resolve a path to its only spelling, so /public/../secret is judged as /secret."""
    if not path.startswith("/"):
        raise InvalidPathError("paths must be absolute, starting with /")
    if len(path) > MAX_PATH_LENGTH:
        raise InvalidPathError("path is too long")
    if "\\" in path or not path.isprintable():
        raise InvalidPathError("path contains a forbidden character")
    segments: list[str] = []
    for segment in path.split("/"):
        if segment == "..":
            if not segments:
                raise InvalidPathError("path leads above the root directory")
            segments.pop()
        elif segment not in ("", "."):
            segments.append(segment)
    return "/" + "/".join(segments)


def normalise_arguments(
    schema: dict[str, Any], arguments: dict[str, Any], path_arguments: Collection[str]
) -> dict[str, Any]:
    """Fill in the schema's defaults and make paths canonical. The input is not changed.

    Defaults matter: a call to list_files without a directory really lists "/", and must be
    judged as such. Values that are not text are left for schema validation to reject.
    """
    normalised = dict(arguments)
    for name, subschema in schema.get("properties", {}).items():
        if name not in normalised and isinstance(subschema, dict) and "default" in subschema:
            normalised[name] = copy.deepcopy(subschema["default"])
    for name in path_arguments:
        if isinstance(value := normalised.get(name), str):
            try:
                normalised[name] = canonical_path(value)
            except InvalidPathError as error:
                raise InvalidPathError(f"{name}: {error}") from error
    return normalised


def extract_paths(
    schema: dict[str, Any], arguments: dict[str, Any], path_arguments: Collection[str]
) -> list[str]:
    """Every path a normalised call refers to.

    If the tool takes a path and the call does not state one as text, nobody can tell what it
    would touch. That is an error, not "no path".
    """
    paths = []
    for name in path_arguments:
        if name in arguments or name in schema.get("properties", {}):
            value = arguments.get(name)
            if not isinstance(value, str):
                raise InvalidPathError(f"{name}: a path must be given as text")
            paths.append(value)
    return paths
