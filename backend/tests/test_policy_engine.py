"""The policy engine on its own. No database, no network."""

import re
from itertools import product
from typing import Any

import pytest
from pydantic import ValidationError

from sentinel.db.models import Role
from sentinel.policy.engine import Decision, ToolRequest, evaluate
from sentinel.policy.matching import matches_name, matches_path
from sentinel.policy.model import Effect, PolicyDefinition
from sentinel.policy.resources import (
    InvalidPathError,
    canonical_path,
    extract_paths,
    normalise_arguments,
)

ALLOW, DENY, APPROVAL = Effect.ALLOW, Effect.DENY, Effect.REQUIRE_APPROVAL


def policy(effect: Effect, **values: Any) -> PolicyDefinition:
    defaults = {"name": effect, "explanation": "because", "roles": list(Role), "tools": ["*"]}
    return PolicyDefinition(**(defaults | {"effect": effect} | values))


def decide(
    policies: list[PolicyDefinition],
    *paths: str,
    role: Role = Role.DEVELOPER,
    tool: str = "read_file",
    **arguments: Any,
) -> Decision:
    return evaluate(policies, ToolRequest(role, tool, arguments, paths))


# --- Choosing between policies


def test_nothing_is_allowed_by_default() -> None:
    assert decide([]) == Decision(DENY, "No policy allows this call.", None)


@pytest.mark.parametrize(
    ("effects", "expected"),
    [
        ([ALLOW], ALLOW),
        ([ALLOW, APPROVAL], APPROVAL),
        ([ALLOW, DENY], DENY),
        ([APPROVAL, DENY], DENY),
        ([ALLOW, APPROVAL, DENY], DENY),
    ],
)
def test_strictest_policy_wins_in_any_order(effects: list[Effect], expected: Effect) -> None:
    policies = [policy(effect) for effect in effects]
    assert decide(policies).effect is expected
    assert decide(policies[::-1]).effect is expected


def test_decision_names_and_explains_the_policy() -> None:
    policies = [policy(DENY, name=name, explanation=f"reason {name}") for name in ("b", "a")]
    assert decide(policies) == Decision(DENY, "reason a", "a")
    assert decide(policies[::-1]) == Decision(DENY, "reason a", "a")


def test_role_tool_and_enabled_must_match() -> None:
    allow = policy(ALLOW, roles=[Role.ADMIN], tools=["read_*"])
    assert decide([allow], role=Role.ADMIN).effect is ALLOW
    assert decide([allow], role=Role.DEVELOPER).effect is DENY
    assert decide([allow], role=Role.ADMIN, tool="delete_file").effect is DENY
    assert decide([policy(ALLOW, enabled=False)]).effect is DENY
    assert decide([policy(ALLOW), policy(DENY, enabled=False)]).effect is ALLOW


# --- Paths


def test_path_policies_do_not_apply_to_calls_without_paths() -> None:
    assert decide([policy(ALLOW, paths=["/**"])]).effect is DENY


@pytest.mark.parametrize(
    ("paths", "expected"),
    [
        (["/open/a"], ALLOW),
        (["/open/a", "/open/b"], ALLOW),
        (["/open/a", "/shared/b"], ALLOW),
        (["/open/a", "/careful/b"], APPROVAL),
        (["/open/a", "/secret/b"], DENY),
        (["/careful/a", "/secret/b"], DENY),
        # Nothing covers /elsewhere, so the other path's permission must not carry it along.
        (["/open/a", "/elsewhere"], DENY),
        (["/careful/a", "/elsewhere"], DENY),
    ],
)
def test_every_path_in_a_call_is_judged(paths: list[str], expected: Effect) -> None:
    policies = [
        policy(ALLOW, paths=["/open/**"]),
        policy(ALLOW, name="shared", paths=["/shared/**"]),
        policy(APPROVAL, paths=["/careful/**"]),
        policy(DENY, paths=["/secret/**"]),
    ]
    assert decide(policies, *paths).effect is expected
    assert decide(policies, *reversed(paths)).effect is expected


# --- Conditions


@pytest.mark.parametrize(
    ("condition", "value", "holds"),
    [
        ({"operator": "equals", "value": "x"}, "x", True),
        ({"operator": "equals", "value": "x"}, "X", False),
        ({"operator": "equals", "value": 1}, 1, True),
        ({"operator": "equals", "value": 1}, True, False),
        ({"operator": "equals", "value": True}, 1, False),
        ({"operator": "equals", "value": "1"}, 1, False),
        ({"operator": "contains", "value": "Secret"}, "top SECRET file", True),
        ({"operator": "contains", "value": "secret"}, ["secret"], False),
        ({"operator": "longer_than", "value": 3}, "abcd", True),
        ({"operator": "longer_than", "value": 3}, "abc", False),
        ({"operator": "longer_than", "value": 3}, 12345, False),
    ],
)
def test_conditions(condition: dict[str, Any], value: Any, holds: bool) -> None:
    allow = policy(ALLOW, conditions=[{"argument": "a", **condition}])
    assert (decide([allow], a=value).effect is ALLOW) is holds
    assert decide([allow], other=value).effect is DENY


def test_all_conditions_must_hold() -> None:
    allow = policy(
        ALLOW,
        conditions=[
            {"argument": "a", "operator": "equals", "value": 1},
            {"argument": "b", "operator": "equals", "value": 2},
        ],
    )
    assert decide([allow], a=1, b=2).effect is ALLOW
    assert decide([allow], a=1, b=3).effect is DENY


# --- Matching


@pytest.mark.parametrize(
    ("pattern", "path", "expected"),
    [
        ("/", "/", True),
        ("/", "/a", False),
        ("/**", "/", True),
        ("/**", "/a/b", True),
        ("/public/**", "/public", True),
        ("/public/**", "/public/a/b", True),
        ("/public/**", "/public-old/a", False),
        ("/public/**", "/Public/a", False),
        ("/public/*", "/public/a", True),
        ("/public/*", "/public/a/b", False),
        ("/public/*", "/public", False),
        ("/**/*.key", "/a/b/c.key", True),
        ("/**/*.key", "/c.key", True),
        ("/a/**/z", "/a/z", True),
        ("/a/**/z", "/a/b/c/z", True),
        ("/a/**/z", "/a/b/c", False),
        ("/a.b", "/aXb", False),
    ],
)
def test_path_patterns(pattern: str, path: str, expected: bool) -> None:
    assert matches_path(pattern, path) is expected


def test_wildcards_agree_with_regular_expressions() -> None:
    """Check every short pattern against every short name, using re as the reference."""
    names = ["".join(chars) for size in range(6) for chars in product("ab", repeat=size)]
    patterns = ["".join(chars) for size in range(5) for chars in product("ab*", repeat=size)]
    for pattern in patterns:
        reference = re.compile(pattern.replace("*", ".*"))
        for name in names:
            assert matches_name(pattern, name) is bool(reference.fullmatch(name)), (pattern, name)


def test_hostile_pattern_is_fast() -> None:
    # As a backtracking regular expression this would effectively never finish.
    assert not matches_name("*a" * 60 + "b", "a" * 1000)


# --- Canonical paths


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/", "/"),
        ("/a/b", "/a/b"),
        ("/a/", "/a"),
        ("//a///b", "/a/b"),
        ("/a/./b", "/a/b"),
        ("/public/../restricted/x", "/restricted/x"),
        ("/a/b/../..", "/"),
        ("/...", "/..."),
    ],
)
def test_paths_become_canonical(path: str, expected: str) -> None:
    assert canonical_path(path) == expected


@pytest.mark.parametrize(
    "path",
    ["", "a", "../a", "/..", "/a/../../b", "\\a", "/a\\..\\b", "/a\x00", "/a\n", "/a\u202eb"],
)
def test_untrustworthy_paths_are_refused(path: str) -> None:
    with pytest.raises(InvalidPathError):
        canonical_path(path)


def test_defaults_are_filled_in_and_input_is_untouched() -> None:
    schema: dict[str, Any] = {
        "properties": {"directory": {"default": "/"}, "tags": {"default": []}}
    }
    given: dict[str, Any] = {}
    normalised = normalise_arguments(schema, given, ["directory"])
    assert normalised == {"directory": "/", "tags": []}
    assert given == {}
    normalised["tags"].append("x")
    assert schema["properties"]["tags"]["default"] == []


@pytest.mark.parametrize("arguments", [{}, {"path": None}, {"path": ["/a"]}])
def test_a_path_that_is_not_stated_is_an_error(arguments: dict[str, Any]) -> None:
    with pytest.raises(InvalidPathError):
        extract_paths({"properties": {"path": {}}}, arguments, ["path"])


# --- Policy validation


@pytest.mark.parametrize(
    "values",
    [
        {"roles": []},
        {"roles": ["root"]},
        {"tools": []},
        {"tools": ["read file"]},
        {"paths": ["public/**"]},
        {"paths": ["/public/"]},
        {"paths": ["/public/../x"]},
        {"paths": ["/public**"]},
        {"explanation": " "},
        {"priority": 1},
        {"conditions": [{"argument": "a", "operator": "matches", "value": "x"}]},
        {"conditions": [{"argument": "a", "operator": "longer_than", "value": "3"}]},
    ],
)
def test_malformed_policies_are_refused(values: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        policy(ALLOW, **values)
