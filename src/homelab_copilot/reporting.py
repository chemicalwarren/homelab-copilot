"""Text and JSON reports for the CLI."""

from __future__ import annotations

import json
from typing import Any

from homelab_copilot import __version__
from homelab_copilot.models import Alert, CollectorResult, Explanation, Snapshot


def exit_code(alerts: list[Alert]) -> int:
    if any(alert.severity == "critical" and alert.status == "open" for alert in alerts):
        return 1
    return 0


def render_report(snapshot: Snapshot, alerts: list[Alert], *, badge: str, demo: bool) -> str:
    lines = [f"Homelab Copilot {__version__}", f"mode {'demo' if demo else 'live'} · {badge}", ""]
    lines.append("Collectors")
    if not snapshot.results:
        lines.append("  (none)")
    for name, result in snapshot.results.items():
        lines.append(f"  {name:<12} {_collector_state(result):<10} {_collector_detail(result)}")
    lines.append("")
    open_alerts = [alert for alert in alerts if alert.status == "open"]
    lines.append(f"Open alerts ({len(open_alerts)})")
    if not open_alerts:
        lines.append("  none")
    for alert in open_alerts:
        lines.append(f"  {alert.severity:<10} {alert.rule_id:<28} {alert.message}")
    lines.append("")
    if any(alert.severity == "critical" for alert in open_alerts):
        lines.append("Critical alerts are open.")
    else:
        lines.append("No critical alerts.")
    return "\n".join(lines)


def report_payload(
    snapshot: Snapshot, alerts: list[Alert], *, badge: str, demo: bool
) -> dict[str, Any]:
    return {
        "version": __version__,
        "demo": demo,
        "ai": badge,
        "snapshot": snapshot.to_dict(),
        "alerts": [_alert_dict(alert) for alert in alerts if alert.status == "open"],
        "ok": exit_code(alerts) == 0,
    }


def render_json(snapshot: Snapshot, alerts: list[Alert], *, badge: str, demo: bool) -> str:
    return json.dumps(
        report_payload(snapshot, alerts, badge=badge, demo=demo), indent=2, default=str
    )


def render_explanation(alert: Alert, explanation: Explanation) -> str:
    lines = [
        f"{alert.severity}  {alert.rule_id}",
        alert.message,
        "",
        explanation.summary,
        "",
    ]
    if explanation.likely_causes:
        lines.append("Likely causes")
        lines.extend(f"  - {cause}" for cause in explanation.likely_causes)
        lines.append("")
    if explanation.steps:
        lines.append("What to try")
        lines.extend(f"  {index}. {step}" for index, step in enumerate(explanation.steps, start=1))
        lines.append("")
    cached = " · cached" if explanation.cached else ""
    lines.append(f"[{explanation.source} · {explanation.model}{cached}]")
    if explanation.notice:
        lines.append(explanation.notice)
    return "\n".join(lines)


def _collector_state(result: CollectorResult) -> str:
    if result.skipped:
        return "skipped"
    if result.ok:
        return "ok"
    return "error"


def _collector_detail(result: CollectorResult) -> str:
    if result.skipped:
        return result.skip_reason or "skipped"
    if not result.ok:
        return result.error or "failed"
    data = result.data
    if result.name == "system":
        temp = data.get("temperature_c")
        temp_text = f"{temp}°C" if temp is not None else "no temp"
        return (
            f"cpu {data.get('cpu_percent')}%  mem {data.get('memory_percent')}%  "
            f"disk {data.get('disk_percent')}%  temp {temp_text}"
        )
    if result.name == "systemd":
        return f"{data.get('active_count')}/{data.get('installed_count')} active"
    if result.name == "apt":
        return f"{data.get('pending_count')} pending, {data.get('held_count')} held"
    if result.name == "pihole":
        return (
            f"{'blocking' if data.get('blocking') else 'not blocking'}, "
            f"{data.get('blocked_percent')}% blocked, gravity {data.get('gravity_age_hours')}h"
        )
    if result.name == "homebridge":
        return f"{data.get('status') or 'unknown'}, node {data.get('node_version') or 'unknown'}"
    if result.name == "tailscale":
        return f"{data.get('peers_online')}/{data.get('peer_count')} peers online"
    if result.name == "docker":
        return f"{data.get('running_count')} running, {data.get('unhealthy_count')} unhealthy"
    return "ok"


def _alert_dict(alert: Alert) -> dict[str, Any]:
    return {
        "id": alert.id,
        "rule_id": alert.rule_id,
        "severity": alert.severity,
        "title": alert.title,
        "message": alert.message,
        "subject": alert.subject,
    }
