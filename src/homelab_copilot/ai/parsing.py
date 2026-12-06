"""Parse model output into an explanation."""

from __future__ import annotations

import json
import re
from typing import Any

from homelab_copilot.models import Explanation

_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def parse_explanation(
    raw: str, *, source: str, model: str, cached: bool, notice: str
) -> Explanation:
    data = extract_json(raw)
    if data is None:
        summary = raw.strip()[:1200] or "The model returned an empty response."
        return Explanation(
            summary=summary,
            likely_causes=[],
            steps=[],
            source=source,
            model=model,
            cached=cached,
            notice=notice,
        )
    causes = data.get("likely_causes") or []
    steps = data.get("steps") or []
    if not isinstance(causes, list):
        causes = [str(causes)]
    if not isinstance(steps, list):
        steps = [str(steps)]
    summary = str(data.get("summary") or "").strip() or "No summary was returned."
    return Explanation(
        summary=summary,
        likely_causes=[str(item).strip() for item in causes if str(item).strip()],
        steps=[str(item).strip() for item in steps if str(item).strip()],
        source=source,
        model=model,
        cached=cached,
        notice=notice,
    )


def extract_json(raw: str) -> dict[str, Any] | None:
    text = raw.strip()
    if text.startswith("```"):
        text = _FENCE.sub("", text).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        loaded = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    if isinstance(loaded, dict):
        return loaded
    return None


def extract_provider_text(body: dict[str, Any]) -> str:
    output_text = body.get("output_text")
    if isinstance(output_text, str) and output_text.strip():
        return output_text
    chunks: list[str] = []
    output = body.get("output")
    if isinstance(output, list):
        for item in output:
            if not isinstance(item, dict):
                continue
            content = item.get("content")
            if isinstance(content, str):
                chunks.append(content)
            elif isinstance(content, list):
                for part in content:
                    if isinstance(part, dict) and part.get("type") in {"output_text", "text"}:
                        chunks.append(str(part.get("text") or ""))
                    elif isinstance(part, str):
                        chunks.append(part)
    if chunks:
        return "".join(chunks)
    choices = body.get("choices")
    if isinstance(choices, list) and choices:
        first = choices[0]
        if isinstance(first, dict):
            message = first.get("message")
            if isinstance(message, dict) and isinstance(message.get("content"), str):
                return str(message["content"])
            if isinstance(first.get("text"), str):
                return str(first["text"])
    raise ValueError("provider response did not include text")
