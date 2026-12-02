"""Deterministic checks for annotated agent turns."""

from collections.abc import Sequence


def tool_sequence_matches(expected: Sequence[str], observed: Sequence[str]) -> bool:
    """Check the recorded tool names and order, including repeated calls."""
    return list(expected) == list(observed)
