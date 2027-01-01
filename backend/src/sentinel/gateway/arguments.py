"""Checks tool arguments against the tool's JSON Schema.

MCP SDK v2 advertises schemas but does not enforce them, so the gateway does.
"""

from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError, best_match
from jsonschema.validators import validator_for
from referencing import Registry

# A schema using one of these says for itself which extra properties are acceptable.
_KEYWORDS_ALLOWING_OTHER_PROPERTIES = frozenset(
    {
        "$ref",
        "$dynamicRef",
        "additionalProperties",
        "unevaluatedProperties",
        "patternProperties",
        "allOf",
        "anyOf",
        "oneOf",
        "if",
        "dependentSchemas",
    }
)


def find_problem(schema: dict[str, Any], arguments: dict[str, Any]) -> str | None:
    """Explain what is wrong with the arguments, or return None if they are valid.

    Any failure to evaluate the schema is itself a problem, so a broken schema blocks the tool
    instead of switching validation off.
    """
    try:
        validator_class = validator_for(schema, default=Draft202012Validator)
        validator_class.check_schema(schema)
        # An empty registry: the library's default would fetch remote $ref URLs, letting a tool
        # server make the gateway send requests to addresses of its choosing.
        validator = validator_class(schema, registry=Registry())
        error = best_match(validator.iter_errors(arguments))
    except Exception:  # many error types, one safe answer
        return "the tool's input schema cannot be evaluated"
    if error is not None:
        location = ".".join(str(part) for part in error.absolute_path)
        problem = _describe(error)
        return f"{location}: {problem}" if location else problem

    # JSON Schema permits undeclared properties by default. Refuse them: a tool might act on an
    # argument that no one reviewing the policy knows about.
    if not _KEYWORDS_ALLOWING_OTHER_PROPERTIES & schema.keys():
        unknown = sorted(arguments.keys() - schema.get("properties", {}).keys())
        if unknown:
            return f"unexpected argument: {unknown[0]!r}"
    return None


def _describe(error: ValidationError) -> str:
    """Say what was expected. The library's messages quote the value, which may be a secret and
    would end up in the audit log.
    """
    if error.validator == "required":
        return error.message  # names the missing argument, and quotes no value
    return f"must satisfy {error.validator}: {str(error.validator_value)[:100]}"
