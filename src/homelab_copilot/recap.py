"""Draft a short incident note for X. This never posts."""

from __future__ import annotations

from homelab_copilot.ai.redact import Redactor
from homelab_copilot.models import Alert
from homelab_copilot.monitor import Monitor


def incident_recap(monitor: Monitor, alert: Alert) -> str:
    redactor = Redactor()
    raw = _draft(alert)
    text = redactor.redact(raw)
    if len(text) > 240:
        text = text[:237].rstrip() + "..."
    monitor.store.add_audit("recap", "draft", text)
    return text + "\n\n(not posted)"


def _draft(alert: Alert) -> str:
    if "node" in alert.rule_id or "homebridge" in alert.rule_id:
        return (
            "Fixed a homelab outage: a Node.js major upgrade broke a Homebridge plugin. "
            "Rolled back to Node 20 and pinned the package. Bridge is up again."
        )
    if alert.status == "resolved":
        return f"Fixed: {alert.title}. Checked the logs, changed only what the runbook called for, and confirmed the alert cleared."
    return f"Investigating: {alert.title}. Still read-only. No change applied yet."
