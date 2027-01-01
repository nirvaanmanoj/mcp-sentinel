"""What a policy is."""

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StringConstraints,
)

from sentinel.db.models import Role
from sentinel.policy.resources import InvalidPathError, canonical_path


class Effect(StrEnum):
    ALLOW = "allow"
    DENY = "deny"
    REQUIRE_APPROVAL = "require_approval"


def _check_path_pattern(pattern: str) -> str:
    """A pattern that is not in canonical form could never match, which would hide a mistake."""
    try:
        canonical = canonical_path(pattern)
    except InvalidPathError as error:
        raise ValueError(str(error)) from error
    if canonical != pattern:
        raise ValueError(f"write this path as {canonical}")
    if any("**" in segment and segment != "**" for segment in pattern.split("/")):
        raise ValueError("** must be a whole path segment, as in /public/**")
    return pattern


def _unique[T](items: list[T]) -> list[T]:
    return list(dict.fromkeys(items))


_TEXT = r"^[^\x00-\x1f\x7f]+$"
PolicyName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100, pattern=_TEXT)
]
Explanation = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300, pattern=_TEXT)
]
ToolPattern = Annotated[
    str, StringConstraints(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.*/-]+$")
]
PathPattern = Annotated[str, Field(max_length=255), AfterValidator(_check_path_pattern)]
ArgumentName = Annotated[str, StringConstraints(min_length=1, max_length=128, pattern=_TEXT)]


class _Condition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    argument: ArgumentName


class EqualsCondition(_Condition):
    operator: Literal["equals"] = "equals"
    value: (
        StrictBool
        | StrictInt
        | StrictFloat
        | Annotated[str, StringConstraints(max_length=1000, pattern=r"^[^\x00]*$")]
    )


class ContainsCondition(_Condition):
    """The argument is text that contains the value, ignoring case."""

    operator: Literal["contains"] = "contains"
    value: Annotated[str, StringConstraints(min_length=1, max_length=1000, pattern=r"^[^\x00]*$")]


class LongerThanCondition(_Condition):
    """The argument is text with more characters than the value."""

    operator: Literal["longer_than"] = "longer_than"
    value: Annotated[StrictInt, Field(ge=0, le=10_000_000)]


Condition = Annotated[
    EqualsCondition | ContainsCondition | LongerThanCondition, Field(discriminator="operator")
]


class PolicyDefinition(BaseModel):
    """Applies to a call when the role, a tool pattern, the paths and every condition match."""

    model_config = ConfigDict(extra="forbid", from_attributes=True)

    name: PolicyName
    explanation: Explanation = Field(
        description="Why the policy exists. Shown to agents and reviewers with each decision."
    )
    effect: Effect
    roles: Annotated[list[Role], Field(min_length=1), AfterValidator(_unique)]
    tools: Annotated[
        list[ToolPattern], Field(min_length=1, max_length=50), AfterValidator(_unique)
    ] = Field(description="Tool names. * matches any run of characters.")
    paths: Annotated[list[PathPattern], Field(max_length=50), AfterValidator(_unique)] = Field(
        default=[],
        description="Path patterns such as /public/**. Empty: applies whatever the path.",
    )
    conditions: list[Condition] = Field(
        default=[], max_length=20, description="Conditions on arguments. All must hold."
    )
    enabled: bool = True
