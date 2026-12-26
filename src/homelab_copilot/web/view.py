"""Turn a monitor snapshot into template-friendly data."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from markupsafe import Markup

from homelab_copilot import __version__
from homelab_copilot.demo.fixture import story as demo_story
from homelab_copilot.models import Alert, CollectorResult
from homelab_copilot.monitor import Monitor
from homelab_copilot.util import utcnow
from homelab_copilot.web.sparkline import sparkline_svg

SPARK_WINDOW = timedelta(hours=3)
SPARK_METRICS = {
    "CPU": "system.cpu_percent",
    "Memory": "system.memory_percent",
    "Disk": "system.disk_percent",
    "Temp": "system.temperature_c",
}


def human_duration(seconds: float | int | None) -> str:
    if seconds is None:
        return "n/a"
    total = int(seconds)
    if total < 0:
        return "n/a"
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, _ = divmod(rem, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    if minutes:
        return f"{minutes}m"
    return f"{total}s"


def human_ago(then: datetime, now: datetime) -> str:
    seconds = int((now - then).total_seconds())
    if seconds < 10:
        return "just now"
    if seconds < 60:
        return f"{seconds}s ago"
    return human_duration(seconds) + " ago"


def present(monitor: Monitor, *, now: datetime | None = None) -> dict[str, Any]:
    moment = now or utcnow()
    snapshot = monitor.latest
    results = snapshot.results if snapshot else {}
    collected = snapshot.collected_at if snapshot else None
    system = _data(results.get("system"))
    host_name = str(system.get("hostname") or "this host")
    model = str(system.get("model") or "")
    os_name = str(system.get("os_name") or "")
    identity = " · ".join(part for part in (host_name, model or None, os_name or None) if part)
    return {
        "version": __version__,
        "demo": monitor.settings.demo,
        "badge": monitor.ai.badge,
        "notice": monitor.ai.notice,
        "mode": "live",
        "static_base": "/static",
        "nav_dashboard": "/",
        "nav_history": "/history",
        "nav_triage": "/triage",
        "nav_digest": "/digest",
        "nav_audit": "/audit",
        "identity": identity or "Waiting for the first sample",
        "kernel": str(system.get("kernel") or ""),
        "arch": str(system.get("arch") or ""),
        "address": str(system.get("primary_ip") or ""),
        "collected_label": human_ago(collected, moment) if collected else "not yet",
        "gauges": _gauges(system, monitor, moment),
        "facts": _facts(system),
        "cards": _cards(results),
        "units": _units(results.get("systemd")),
        "apt": _apt(results.get("apt")),
        "alerts": [_alert_view(alert, moment) for alert in monitor.open_alerts()],
        "history": [_alert_view(alert, moment) for alert in monitor.store.recent_alerts()],
        "events": [
            {
                "kind": event.kind,
                "when": human_ago(event.at, moment),
                "message": event.message,
                "fingerprint": event.fingerprint,
            }
            for event in monitor.store.events()
        ],
        "story": _story(monitor, moment) if monitor.settings.demo else None,
        "explanations": {},
        "static_replies_json": "",
    }


def _data(result: CollectorResult | None) -> dict[str, Any]:
    if result is None or not result.ok or result.skipped:
        return {}
    return result.data


def _gauges(system: dict[str, Any], monitor: Monitor, now: datetime) -> list[dict[str, Any]]:
    cpu = _float(system.get("cpu_percent"))
    memory = _float(system.get("memory_percent"))
    disk = _float(system.get("disk_percent"))
    temp = _float(system.get("temperature_c"))
    since = now - SPARK_WINDOW
    return [
        _gauge(
            "CPU",
            cpu,
            "%",
            cpu,
            90,
            None,
            f"load {system.get('load_1', 'n/a')}",
            _spark(monitor, "CPU", since),
        ),
        _gauge(
            "Memory",
            memory,
            "%",
            memory,
            90,
            None,
            _mem_detail(system),
            _spark(monitor, "Memory", since),
        ),
        _gauge(
            "Disk",
            disk,
            "%",
            disk,
            85,
            None,
            str(system.get("disk_path") or "/"),
            _spark(monitor, "Disk", since),
        ),
        _gauge(
            "Temp",
            temp,
            "°C",
            None if temp is None else min(100.0, temp / 90 * 100),
            70,
            80,
            str(system.get("temperature_source") or "no sensor"),
            _spark(monitor, "Temp", since),
        ),
    ]


def _spark(monitor: Monitor, label: str, since: datetime) -> Markup:
    metric = SPARK_METRICS[label]
    values = monitor.store.metric_series(metric, since)
    svg = sparkline_svg(values, label=f"{label} over the last 3 hours")
    return Markup(svg)


def _gauge(
    label: str,
    raw: float | None,
    unit: str,
    percent: float | None,
    warn: float,
    crit: float | None,
    detail: str,
    sparkline: Markup | None = None,
) -> dict[str, Any]:
    if raw is None:
        value = "n/a"
        tone = "idle"
        width = 0.0
    else:
        value = f"{raw:.1f}{unit}"
        tone = _tone(raw, warn, crit)
        width = 0.0 if percent is None else max(0.0, min(100.0, percent))
    return {
        "label": label,
        "value": value,
        "detail": detail,
        "tone": tone,
        "width": round(width, 1),
        "sparkline": sparkline or Markup(""),
    }


def _facts(system: dict[str, Any]) -> list[dict[str, str]]:
    throttled = system.get("throttled")
    if throttled is True:
        throttle = "throttled"
    elif throttled is False:
        throttle = "not throttled"
    else:
        throttle = "unknown"
    flags = system.get("throttle_flags") or []
    flag_text = ", ".join(str(flag) for flag in flags) if flags else "none"
    return [
        {"label": "Uptime", "value": human_duration(_float(system.get("uptime_seconds")))},
        {"label": "Load", "value": _load(system)},
        {"label": "Throttle", "value": throttle},
        {"label": "Flags", "value": flag_text},
    ]


def _cards(results: dict[str, CollectorResult]) -> list[dict[str, Any]]:
    return [
        _pihole(results.get("pihole")),
        _homebridge(results.get("homebridge")),
        _tailscale(results.get("tailscale")),
        _docker(results.get("docker")),
    ]


def _pihole(result: CollectorResult | None) -> dict[str, Any]:
    base = _card_shell("Pi-hole", result)
    if base.get("skipped") or base.get("error") or result is None:
        return base
    data = result.data
    blocking = data.get("blocking")
    state = "blocking" if blocking is True else "not blocking" if blocking is False else "unknown"
    age = data.get("gravity_age_hours")
    base.update(
        {
            "state": state,
            "tone": "ok" if blocking is True else "crit" if blocking is False else "idle",
            "rows": [
                ("Blocked", _percent(data.get("blocked_percent"))),
                ("Queries", _int_label(data.get("queries_total"))),
                ("Gravity", human_duration(None if age is None else float(age) * 3600)),
                ("Clients", _int_label(data.get("clients_active"))),
            ],
        }
    )
    return base


def _homebridge(result: CollectorResult | None) -> dict[str, Any]:
    base = _card_shell("Homebridge", result)
    if base.get("skipped") or base.get("error") or result is None:
        return base
    data = result.data
    running = data.get("running")
    incompatible = bool(data.get("incompatible"))
    if incompatible:
        tone = "crit"
        state = "unsupported node"
    elif running is True:
        tone = "ok"
        state = "up"
    elif running is False:
        tone = "crit"
        state = "down"
    else:
        tone = "idle"
        state = str(data.get("status") or "unknown")
    updates = data.get("plugin_update_count") or 0
    base.update(
        {
            "state": state,
            "tone": tone,
            "rows": [
                ("Version", str(data.get("version") or "n/a")),
                ("Node", str(data.get("node_version") or "n/a")),
                (
                    "Plugins",
                    str(
                        data.get("plugin_count") if data.get("plugin_count") is not None else "n/a"
                    ),
                ),
                ("Updates", str(updates)),
            ],
        }
    )
    return base


def _tailscale(result: CollectorResult | None) -> dict[str, Any]:
    base = _card_shell("Tailscale", result)
    if base.get("skipped") or base.get("error") or result is None:
        return base
    data = result.data
    running = data.get("backend_state") == "Running"
    offline = data.get("offline_peers") or []
    expiry = data.get("key_expiry_days")
    expiry_label = "no expiry" if expiry is None else f"{expiry}d"
    base.update(
        {
            "state": "running" if running else str(data.get("backend_state") or "down"),
            "tone": "warn" if offline else "ok" if running else "crit",
            "rows": [
                ("Peers", f"{data.get('peers_online', 0)}/{data.get('peer_count', 0)} online"),
                ("Offline", ", ".join(str(name) for name in offline) or "none"),
                ("Key", expiry_label),
                ("Address", str(data.get("self_ip") or "n/a")),
            ],
        }
    )
    return base


def _docker(result: CollectorResult | None) -> dict[str, Any]:
    base = _card_shell("Docker", result)
    if result is None:
        base["reason"] = "collector not enabled"
        base["skipped"] = True
        base["state"] = "skipped"
        return base
    if base.get("skipped") or base.get("error"):
        return base
    data = result.data
    unhealthy = int(data.get("unhealthy_count") or 0)
    base.update(
        {
            "state": "unhealthy" if unhealthy else "ok",
            "tone": "warn" if unhealthy else "ok",
            "rows": [
                ("Running", str(data.get("running_count", 0))),
                ("Stopped", str(data.get("stopped_count", 0))),
                ("Unhealthy", str(unhealthy)),
                ("Total", str(data.get("total_count", 0))),
            ],
        }
    )
    return base


def _card_shell(name: str, result: CollectorResult | None) -> dict[str, Any]:
    if result is None:
        return {
            "name": name,
            "state": "not collected",
            "tone": "idle",
            "skipped": True,
            "error": False,
            "reason": "collector not enabled",
            "rows": [],
        }
    if result.skipped:
        return {
            "name": name,
            "state": "skipped",
            "tone": "idle",
            "skipped": True,
            "error": False,
            "reason": result.skip_reason or "skipped",
            "rows": [],
        }
    if not result.ok:
        return {
            "name": name,
            "state": "error",
            "tone": "crit",
            "skipped": False,
            "error": True,
            "reason": result.error or "failed",
            "rows": [],
        }
    return {
        "name": name,
        "skipped": False,
        "error": False,
        "reason": "",
        "rows": [],
        "state": "ok",
        "tone": "ok",
    }


def _units(result: CollectorResult | None) -> list[dict[str, str]]:
    if result is None or not result.ok or result.skipped:
        return []
    units = result.data.get("units") or []
    rows = []
    for unit in units:
        if not isinstance(unit, dict):
            continue
        rows.append(
            {
                "id": str(unit.get("id") or ""),
                "state": str(unit.get("active_state") or ""),
                "sub": str(unit.get("sub_state") or ""),
                "tone": "ok"
                if unit.get("active")
                else "idle"
                if not unit.get("installed")
                else "crit",
            }
        )
    return rows


def _apt(result: CollectorResult | None) -> dict[str, Any]:
    if result is None or not result.ok or result.skipped:
        reason = "not collected"
        if result is not None and result.skipped:
            reason = result.skip_reason or "skipped"
        if result is not None and not result.ok:
            reason = result.error or "failed"
        return {"available": False, "reason": reason, "pending": [], "held": [], "pending_count": 0}
    data = result.data
    pending = [str(item) for item in data.get("pending") or []]
    held = [str(item) for item in data.get("held") or []]
    return {
        "available": True,
        "reason": "",
        "pending": pending[:8],
        "pending_more": max(0, len(pending) - 8),
        "held": held,
        "pending_count": int(data.get("pending_count") or len(pending)),
    }


def _alert_view(alert: Alert, now: datetime) -> dict[str, Any]:
    return {
        "id": alert.id,
        "severity": alert.severity,
        "status": alert.status,
        "title": alert.title,
        "message": alert.message,
        "rule_id": alert.rule_id,
        "subject": alert.subject,
        "since": human_ago(alert.first_seen, now),
        "resolved": human_ago(alert.resolved_at, now) if alert.resolved_at else "",
        "occurrences": alert.occurrences,
    }


def _story(monitor: Monitor, now: datetime) -> dict[str, Any]:
    raw = demo_story(now)
    return {
        "kicker": raw["kicker"],
        "title": raw["title"],
        "summary": raw["summary"],
        "timeline": [
            {
                "when": str(item.get("when") or human_ago(item["at"], now)),
                "label": item["label"],
            }
            for item in raw["timeline"]
        ],
    }


def _tone(value: float, warn: float, crit: float | None) -> str:
    if crit is not None and value >= crit:
        return "crit"
    if value >= warn:
        return "warn"
    return "ok"


def _float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _percent(value: Any) -> str:
    number = _float(value)
    if number is None:
        return "n/a"
    return f"{number:.1f}%"


def _int_label(value: Any) -> str:
    number = _float(value)
    if number is None:
        return "n/a"
    return f"{int(number):,}"


def _mem_detail(system: dict[str, Any]) -> str:
    used = system.get("memory_used_mb")
    total = system.get("memory_total_mb")
    if used is None or total is None:
        return "memory"
    return f"{used:.0f} / {total:.0f} MB"


def _load(system: dict[str, Any]) -> str:
    numbers: list[float] = []
    for key in ("load_1", "load_5", "load_15"):
        value = _float(system.get(key))
        if value is None:
            return "n/a"
        numbers.append(value)
    return " / ".join(f"{part:.2f}" for part in numbers)
