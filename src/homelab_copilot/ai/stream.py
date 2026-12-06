"""Parse Server-Sent Events from the Responses API stream."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any


def iter_sse_json(lines: Iterator[str]) -> Iterator[dict[str, Any]]:
    """Yield JSON objects from `data:` lines. Ignores comments and [DONE]."""
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith(":"):
            continue
        if line.startswith("data:"):
            line = line[5:].strip()
        if line == "[DONE]":
            break
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            yield payload


def deltas_and_final(events: Iterator[dict[str, Any]]) -> tuple[list[str], dict[str, Any] | None]:
    """Collect text deltas and the response object from `response.completed`."""
    pieces: list[str] = []
    final: dict[str, Any] | None = None
    for event in events:
        kind = str(event.get("type") or "")
        if kind == "response.output_text.delta":
            pieces.append(str(event.get("delta") or ""))
        elif kind in {"response.completed", "response.incomplete"}:
            response = event.get("response")
            if isinstance(response, dict):
                final = response
        choices = event.get("choices")
        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
            delta = choices[0].get("delta")
            if isinstance(delta, dict) and isinstance(delta.get("content"), str):
                pieces.append(delta["content"])
    return pieces, final
