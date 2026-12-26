"""Parse rule `for` durations such as 5m or 90s."""

from __future__ import annotations

import re

_TOKEN = re.compile(r"(\d+)([smh])")
_COMPACT = re.compile(r"^(?:\d+[smh])+$")


def parse_duration(value: object) -> int:
    """Return a duration in seconds. Integers are already seconds."""
    if value is None or value == "":
        return 0
    if isinstance(value, bool):
        raise ValueError(f"invalid duration {value!r}")
    if isinstance(value, int):
        if value < 0:
            raise ValueError(f"invalid duration {value!r}")
        return value
    if isinstance(value, float):
        if value < 0 or not value.is_integer():
            raise ValueError(f"invalid duration {value!r}")
        return int(value)
    text = str(value).strip().lower()
    if not text:
        return 0
    if text.isdigit():
        return int(text)
    if not _COMPACT.fullmatch(text):
        raise ValueError(f"invalid duration {value!r}")
    total = 0
    for amount, unit in _TOKEN.findall(text):
        scale = {"s": 1, "m": 60, "h": 3600}[unit]
        total += int(amount) * scale
    return total
