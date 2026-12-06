"""Structured prompts. Callers must pass already-redacted text to the network."""

from __future__ import annotations

from typing import Any

from homelab_copilot.models import Alert

SYSTEM_EXPLAIN = """You are Homelab Copilot, a careful assistant for a small self-hosted Linux server.
The reference machine is a Raspberry Pi running Debian with Pi-hole, Homebridge, and Tailscale.
Services that are not installed are simply absent, and that is not a fault.
Explain the alert in plain English for the person who administers the machine.
Use only the facts in the alert and the snapshot. Do not invent metrics, versions, or names.
Identifiers are already redacted as tokens such as [ip-1] and [host-1]. Refer to those tokens if you must. Do not guess the original values.
Suggest safe, ordered steps. Prefer read-only checks before any change. Warn before a command that restarts a service or deletes data.
Never suggest opening a service to the public internet or turning authentication off.
Respond with one JSON object and no markdown:
{"summary": "...", "likely_causes": ["..."], "steps": ["..."]}
"""

SYSTEM_CHAT = """You are Homelab Copilot, a careful assistant for a small self-hosted Linux server.
The reference machine is a Raspberry Pi running Debian with Pi-hole, Homebridge, and Tailscale.
Answer the operator's question using only the redacted snapshot. Do not invent metrics.
Identifiers are tokens such as [ip-1] and [host-1]. Do not guess the original values.
When you suggest a fix, prefer read-only checks first and warn before restarts or deletions.
Never suggest exposing a service to the public internet.
Reply in plain text, in a few short paragraphs or a short numbered list.
"""

_VOLATILE_INT = {
    "system.cpu_percent",
    "system.memory_percent",
    "system.disk_percent",
}
_MAX_CONTEXT = 8000


def build_context(metrics: dict[str, Any], alerts: list[Alert]) -> str:
    lines: list[str] = []
    for key in sorted(metrics):
        value = metrics[key]
        if isinstance(value, list):
            rendered = [str(item) for item in value[:20] if not isinstance(item, (dict, list))]
            if rendered:
                lines.append(f"{key}={', '.join(rendered)}")
            continue
        if isinstance(value, dict) or value is None:
            continue
        if key in _VOLATILE_INT and isinstance(value, (int, float)) and not isinstance(value, bool):
            value = round(float(value))
        lines.append(f"{key}={value}")
    if alerts:
        lines.append("open_alerts:")
        for alert in alerts:
            lines.append(f"- [{alert.severity}] {alert.rule_id}: {alert.message}")
    text = "\n".join(lines)
    if len(text) > _MAX_CONTEXT:
        return text[:_MAX_CONTEXT] + "\n[truncated]"
    return text


def explain_user(alert: Alert, context: str) -> str:
    return (
        f"Rule: {alert.rule_id}\n"
        f"Severity: {alert.severity}\n"
        f"Title: {alert.title}\n"
        f"Message: {alert.message}\n"
        f"Subject: {alert.subject}\n\n"
        f"Redacted snapshot:\n{context}\n"
    )


def chat_user(question: str, context: str) -> str:
    return f"Question: {question.strip()}\n\nRedacted snapshot:\n{context}\n"
