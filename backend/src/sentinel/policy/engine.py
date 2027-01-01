"""Decides whether a tool call may proceed."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from sentinel.db.models import Role
from sentinel.policy.matching import matches_name, matches_path
from sentinel.policy.model import (
    Condition,
    ContainsCondition,
    Effect,
    EqualsCondition,
    PolicyDefinition,
)

# Lower is stricter. Policies have no order or priority, so adding one that allows something can
# never cancel one that denies it.
_STRICTNESS = {Effect.DENY: 0, Effect.REQUIRE_APPROVAL: 1, Effect.ALLOW: 2}


@dataclass(frozen=True)
class ToolRequest:
    """A validated call, with canonical paths."""

    role: Role
    tool: str
    arguments: dict[str, Any]
    paths: Sequence[str]


@dataclass(frozen=True)
class Decision:
    effect: Effect
    reason: str
    # None when no policy decided: nothing matched, or the call was invalid.
    policy: str | None = None


def evaluate(policies: Iterable[PolicyDefinition], request: ToolRequest) -> Decision:
    """Apply the strictest matching policy. Whatever no policy covers is denied.

    Each path is judged on its own and the strictest result stands, so permission for one path
    never carries another along with it.
    """
    # Everything except the path is the same for the whole call.
    candidates = [policy for policy in policies if policy.enabled and _applies(policy, request)]
    paths: Sequence[str | None] = request.paths or [None]
    decisions = [_decide(candidates, path) for path in paths]
    # Among equals, prefer one made by a policy: it explains more than "nothing matched".
    return min(
        decisions, key=lambda decision: (_STRICTNESS[decision.effect], decision.policy is None)
    )


def _decide(candidates: list[PolicyDefinition], path: str | None) -> Decision:
    matching = [policy for policy in candidates if _covers(policy, path)]
    if not matching:
        return Decision(Effect.DENY, "No policy allows this call.")
    # The name breaks ties, so that the same call always gets the same explanation.
    policy = min(matching, key=lambda policy: (_STRICTNESS[policy.effect], policy.name))
    return Decision(policy.effect, policy.explanation, policy.name)


def _applies(policy: PolicyDefinition, request: ToolRequest) -> bool:
    return (
        request.role in policy.roles
        and any(matches_name(pattern, request.tool) for pattern in policy.tools)
        and all(_holds(condition, request.arguments) for condition in policy.conditions)
    )


def _covers(policy: PolicyDefinition, path: str | None) -> bool:
    if not policy.paths:
        return True
    return path is not None and any(matches_path(pattern, path) for pattern in policy.paths)


def _holds(condition: Condition, arguments: dict[str, Any]) -> bool:
    if condition.argument not in arguments:
        return False
    actual = arguments[condition.argument]
    if isinstance(condition, EqualsCondition):
        # In Python True == 1, which would let a rule about a flag match a number.
        same_kind = isinstance(actual, bool) == isinstance(condition.value, bool)
        return same_kind and bool(actual == condition.value)
    if not isinstance(actual, str):
        return False
    if isinstance(condition, ContainsCondition):
        return condition.value.casefold() in actual.casefold()
    return len(actual) > condition.value
