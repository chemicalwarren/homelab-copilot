"""JSON schemas sent to Grok as structured outputs.

The shapes follow the subset documented at
https://docs.x.ai/developers/model-capabilities/text/structured-outputs
"""

from __future__ import annotations

from typing import Any

RUNBOOK_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "summary": {"type": "string"},
        "risk": {"type": "string", "enum": ["low", "medium", "high"]},
        "steps": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "title": {"type": "string"},
                    "detail": {"type": "string"},
                    "effect": {"type": "string", "enum": ["read_only", "mutating"]},
                    "command": {"type": "string"},
                    "rollback": {"type": "string"},
                },
                "required": ["title", "detail", "effect", "command", "rollback"],
            },
        },
        "rollback": {"type": "string"},
    },
    "required": ["summary", "risk", "steps", "rollback"],
}

TRIAGE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "summary": {"type": "string"},
        "clusters": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "service": {"type": "string"},
                    "count": {"type": "integer"},
                    "meaning": {"type": "string"},
                },
                "required": ["service", "count", "meaning"],
            },
        },
    },
    "required": ["summary", "clusters"],
}

DIAGNOSIS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "summary": {"type": "string"},
        "likely_causes": {"type": "array", "items": {"type": "string"}},
        "safe_checks": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["summary", "likely_causes", "safe_checks"],
}


def text_format(name: str, schema: dict[str, Any]) -> dict[str, Any]:
    """Responses API `text.format` object. `strict` asks the API to guarantee the schema."""
    return {
        "type": "json_schema",
        "name": name,
        "strict": True,
        "schema": schema,
    }
