"""Weekly markdown digest. Delivery is optional and uses the existing notifiers."""

from __future__ import annotations

from datetime import datetime, timedelta

from homelab_copilot.ai.redact import Redactor
from homelab_copilot.models import Alert
from homelab_copilot.monitor import Monitor
from homelab_copilot.util import utcnow


def weekly_digest(monitor: Monitor, *, now: datetime | None = None) -> str:
    moment = now or utcnow()
    start = moment - timedelta(days=7)
    alerts = [
        alert
        for alert in monitor.store.recent_alerts(limit=200)
        if alert.last_seen >= start
        or (alert.resolved_at is not None and alert.resolved_at >= start)
    ]
    body = _render(alerts, moment, source=monitor.ai.mode)
    if monitor.ai.mode == "grok":
        body = _grok_narrative(monitor, body)
    redacted = Redactor().redact(body)
    monitor.store.add_audit("digest", "write", redacted[:400])
    return redacted


def deliver_digest(monitor: Monitor, markdown: str) -> int:
    """Send the digest through enabled notifiers. Returns how many accepted it."""
    sent = 0
    moment = utcnow()
    from homelab_copilot.models import Alert as DigestAlert

    notice = DigestAlert(
        fingerprint="digest:week",
        rule_id="weekly_digest",
        severity="info",
        status="open",
        title="Weekly homelab digest",
        message=markdown[:1800],
        subject="digest",
        context={},
        first_seen=moment,
        last_seen=moment,
        resolved_at=None,
        occurrences=1,
        last_notified=None,
    )
    for notifier in monitor.notifiers:
        try:
            notifier.send(notice)
        except Exception:
            monitor.store.add_audit("digest", "deliver.failed", type(notifier).__name__)
            continue
        sent += 1
        monitor.store.add_audit("digest", "deliver", type(notifier).__name__)
    return sent


def _render(alerts: list[Alert], now: datetime, *, source: str) -> str:
    lines = [
        f"# Homelab digest ending {now.date().isoformat()}",
        "",
        f"Source: {source}. Identifiers below are redacted when they leave the machine.",
        "",
        f"Alerts in the last 7 days: {len(alerts)}.",
        "",
    ]
    if not alerts:
        lines.append("Nothing opened or resolved in this window.")
        return "\n".join(lines)
    for alert in alerts:
        lines.append(f"- [{alert.severity}] {alert.status} {alert.rule_id}: {alert.message}")
    lines.append("")
    lines.append("Read-only suggestion: run `homelab-copilot check` before changing any package.")
    return "\n".join(lines)


def _grok_narrative(monitor: Monitor, facts: str) -> str:
    from homelab_copilot.ai.grok import GrokClient
    from homelab_copilot.config import env_value

    client = GrokClient(monitor.settings, env_value("XAI_API_KEY") or "")
    body = client.respond(
        "Write a short weekly homelab digest in markdown from these facts. Do not invent metrics.\n"
        + facts,
        stream=True,
    )
    text = str(body.get("output_text") or "")
    return text or facts
