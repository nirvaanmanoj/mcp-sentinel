"""Wildcard matching for tool names and paths.

Written by hand rather than translated to regular expressions, which can take exponential time on
a badly chosen pattern and so let a policy stall the gateway.
"""

from collections.abc import Callable, Sequence


def matches_name(pattern: str, name: str) -> bool:
    """Match a whole name, where * stands for any run of characters. Case-sensitive."""
    return _matches(pattern, name, "*", lambda expected, actual: expected == actual)


def matches_path(pattern: str, path: str) -> bool:
    """Match a canonical path, one segment at a time.

    * stands for any run of characters within a segment, and ** for any number of whole segments.
    "/public/**" therefore matches /public itself and everything below it, but not /public-old.
    """
    return _matches(_segments(pattern), _segments(path), "**", matches_name)


def _segments(path: str) -> list[str]:
    return [] if path == "/" else path[1:].split("/")


def _matches(
    pattern: Sequence[str],
    value: Sequence[str],
    wildcard: str,
    item_matches: Callable[[str, str], bool],
) -> bool:
    """Match greedily, and on a mismatch let the latest wildcard absorb one more item.

    Only the latest wildcard ever needs to be retried, so time is at most
    len(pattern) * len(value).
    """
    position = index = 0
    retry_position = retry_index = -1
    while index < len(value):
        if position < len(pattern) and pattern[position] == wildcard:
            retry_position, retry_index = position, index
            position += 1
        elif position < len(pattern) and item_matches(pattern[position], value[index]):
            position += 1
            index += 1
        elif retry_position >= 0:
            retry_index += 1
            position, index = retry_position + 1, retry_index
        else:
            return False
    return all(item == wildcard for item in pattern[position:])
