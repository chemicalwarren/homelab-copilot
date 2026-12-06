"""Prometheus text exposition for the latest snapshot."""

from __future__ import annotations

from homelab_copilot.models import Alert, Snapshot

_GAUGES = (
    "system.cpu_percent",
    "system.memory_percent",
    "system.disk_percent",
    "system.temperature_c",
    "system.load_1",
    "pihole.blocked_percent",
    "pihole.gravity_age_hours",
    "apt.pending_count",
    "docker.unhealthy_count",
)


def render_prometheus(snapshot: Snapshot | None, alerts: list[Alert]) -> str:
    lines = [
        "# HELP homelab_up 1 when a snapshot has been collected.",
        "# TYPE homelab_up gauge",
        f"homelab_up {1 if snapshot is not None else 0}",
    ]
    metrics = snapshot.metrics if snapshot is not None else {}
    for name in _GAUGES:
        value = metrics.get(name)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        prom = "homelab_" + name.replace(".", "_")
        lines.append(f"# TYPE {prom} gauge")
        lines.append(f"{prom} {value}")
    counts = {"info": 0, "warning": 0, "critical": 0}
    for alert in alerts:
        if alert.status == "open" and alert.severity in counts:
            counts[alert.severity] += 1
    lines.append("# TYPE homelab_open_alerts gauge")
    for severity, count in counts.items():
        lines.append(f'homelab_open_alerts{{severity="{severity}"}} {count}')
    lines.append("")
    return "\n".join(lines)
