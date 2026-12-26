"""Sustained rules, quiet hours, and dashboard sparklines."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from homelab_copilot.ai.service import CopilotAI
from homelab_copilot.app import create_app
from homelab_copilot.collectors.base import CollectorResult
from homelab_copilot.collectors.static import StaticCollector
from homelab_copilot.config import NotifySettings, QuietHoursSettings, Settings
from homelab_copilot.models import Alert, Snapshot
from homelab_copilot.monitor import Monitor
from homelab_copilot.notify.quiet import in_quiet_hours, parse_hhmm, should_suppress
from homelab_copilot.rules.duration import parse_duration
from homelab_copilot.rules.loader import load_rules
from homelab_copilot.rules.pending import apply_for_windows
from homelab_copilot.store import Store
from homelab_copilot.util import utcnow
from homelab_copilot.web.sparkline import sparkline_svg
from homelab_copilot.web.view import present


def _cpu_rule():
    return next(rule for rule in load_rules() if rule.id == "cpu_high")


def _snapshot(store: Store, at: datetime, cpu: float | None) -> None:
    metrics: dict[str, float] = {}
    data: dict[str, float] = {}
    if cpu is not None:
        metrics["system.cpu_percent"] = cpu
        data["cpu_percent"] = cpu
    store.save_snapshot(
        Snapshot(
            collected_at=at,
            results={"system": CollectorResult(name="system", ok=True, data=data, collected_at=at)},
            metrics=metrics,
        )
    )


def test_parse_duration_units() -> None:
    assert parse_duration(None) == 0
    assert parse_duration("") == 0
    assert parse_duration(90) == 90
    assert parse_duration(90.0) == 90
    assert parse_duration("45") == 45
    assert parse_duration("30s") == 30
    assert parse_duration("5m") == 300
    assert parse_duration("1h") == 3600
    assert parse_duration("1h30m") == 5400
    with pytest.raises(ValueError):
        parse_duration(True)
    with pytest.raises(ValueError):
        parse_duration(-1)
    with pytest.raises(ValueError):
        parse_duration("soon")
    with pytest.raises(ValueError):
        parse_duration(1.5)


def test_invalid_for_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "rules.yaml"
    path.write_text(
        "rules:\n  - id: x\n    severity: warning\n    metric: a\n    operator: gt\n"
        "    threshold: 1\n    for: later\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="invalid for"):
        load_rules(path=path)


def test_spike_does_not_open_until_the_window_holds(tmp_path: Path) -> None:
    store = Store(str(tmp_path / "for.db"))
    rule = _cpu_rule()
    assert rule.for_seconds == 300
    now = utcnow()
    _snapshot(store, now, 99)
    from homelab_copilot.rules.engine import evaluate

    matches, evaluated = evaluate([rule], {"system.cpu_percent": 99})
    ready, kept, hold = apply_for_windows(
        [rule], matches, evaluated, store.snapshots_since(now - timedelta(minutes=7)), now
    )
    assert ready == []
    assert "cpu_high" not in kept
    assert hold == {"cpu_high:host"}

    for minutes in (5, 4, 3, 2, 1):
        _snapshot(store, now - timedelta(minutes=minutes), 95)
    _snapshot(store, now, 99)
    history = store.snapshots_since(now - timedelta(minutes=7))
    ready, kept, hold = apply_for_windows([rule], matches, evaluated, history, now)
    assert [match.rule_id for match in ready] == ["cpu_high"]
    assert kept == {"cpu_high"}
    assert hold == set()
    store.close()


def test_missing_sample_resets_the_for_window(tmp_path: Path) -> None:
    store = Store(str(tmp_path / "gap.db"))
    rule = _cpu_rule()
    now = utcnow()
    _snapshot(store, now - timedelta(minutes=5), 99)
    _snapshot(store, now - timedelta(minutes=3), None)
    _snapshot(store, now, 99)
    from homelab_copilot.rules.engine import evaluate

    matches, evaluated = evaluate([rule], {"system.cpu_percent": 99})
    ready, _kept, hold = apply_for_windows(
        [rule],
        matches,
        evaluated,
        store.snapshots_since(now - timedelta(minutes=7)),
        now,
    )
    assert ready == []
    assert hold == {"cpu_high:host"}
    store.close()


def test_collect_once_waits_for_sustained_cpu(tmp_path: Path) -> None:
    settings = Settings(
        database=Settings().database.model_copy(update={"path": str(tmp_path / "m.db")})
    )
    store = Store(settings.database.path)
    monitor = Monitor(
        settings=settings,
        collectors=[
            StaticCollector("system", {"cpu_percent": 99, "memory_percent": 10, "disk_percent": 10})
        ],
        rules=[_cpu_rule()],
        store=store,
        ai=CopilotAI(settings, store),
        notifiers=[],
    )
    monitor.collect_once()
    assert monitor.open_alerts() == []
    now = utcnow()
    for minutes in (6, 5, 4, 3, 2, 1):
        _snapshot(store, now - timedelta(minutes=minutes), 97)
    monitor.collect_once()
    assert [alert.rule_id for alert in monitor.open_alerts()] == ["cpu_high"]
    store.close()


def test_quiet_hours_cross_midnight_and_respect_timezone() -> None:
    quiet = QuietHoursSettings(enabled=True, start="22:00", end="07:00", timezone="UTC")
    night = datetime(2026, 12, 26, 3, 0, tzinfo=UTC)
    day = datetime(2026, 12, 26, 15, 0, tzinfo=UTC)
    assert in_quiet_hours(quiet, night)
    assert not in_quiet_hours(quiet, day)
    east = QuietHoursSettings(enabled=True, start="22:00", end="07:00", timezone="America/New_York")
    # 03:00 UTC is 22:00 the previous evening in New York during standard time.
    assert in_quiet_hours(east, night)
    disabled = QuietHoursSettings(enabled=False, start="00:00", end="00:00")
    assert not in_quiet_hours(disabled, night)
    same = QuietHoursSettings(enabled=True, start="08:00", end="08:00", timezone="UTC")
    assert in_quiet_hours(same, day)
    daytime = QuietHoursSettings(enabled=True, start="09:00", end="17:00", timezone="UTC")
    assert in_quiet_hours(daytime, datetime(2026, 12, 26, 10, 0, tzinfo=UTC))
    assert not in_quiet_hours(daytime, datetime(2026, 12, 26, 18, 0, tzinfo=UTC))
    with pytest.raises(ValueError):
        parse_hhmm("25:00")
    with pytest.raises(ValueError):
        parse_hhmm("noon")
    with pytest.raises(ValueError):
        parse_hhmm("aa:00")
    with pytest.raises(ValueError):
        QuietHoursSettings(timezone="Not/AZone")
    with pytest.raises(ValueError):
        QuietHoursSettings(start="9")
    with pytest.raises(ValueError):
        QuietHoursSettings(start="24:00")
    broken = QuietHoursSettings.model_construct(
        enabled=True, start="22:00", end="07:00", timezone="Not/AZone", allow_critical=True
    )
    assert not in_quiet_hours(broken, night)


class _Recorder:
    def __init__(self) -> None:
        self.sent: list[str] = []

    def send(self, alert: Alert) -> None:
        self.sent.append(alert.fingerprint)


def _alert(severity: str) -> Alert:
    now = utcnow()
    return Alert(
        fingerprint=f"{severity}:host",
        rule_id=severity,
        severity=severity,
        status="open",
        title=severity,
        message=severity,
        subject="host",
        context={},
        first_seen=now,
        last_seen=now,
        resolved_at=None,
        occurrences=1,
        last_notified=now,
    )


def test_quiet_hours_suppress_warnings_but_can_keep_critical(tmp_path: Path) -> None:
    quiet = QuietHoursSettings(enabled=True, start="00:00", end="00:00", timezone="UTC")
    warning = _alert("warning")
    critical = _alert("critical")
    now = utcnow()
    assert should_suppress(quiet, warning, now)
    assert not should_suppress(quiet, critical, now)
    quiet_all = quiet.model_copy(update={"allow_critical": False})
    assert should_suppress(quiet_all, critical, now)

    settings = Settings(
        notify=NotifySettings(quiet_hours=quiet),
        database=Settings().database.model_copy(update={"path": str(tmp_path / "q.db")}),
    )
    store = Store(settings.database.path)
    recorder = _Recorder()
    monitor = Monitor(
        settings=settings,
        collectors=[
            StaticCollector(
                "system",
                {"cpu_percent": 10, "memory_percent": 10, "disk_percent": 96},
            )
        ],
        rules=[rule for rule in load_rules() if rule.id == "disk_high"],
        store=store,
        ai=CopilotAI(settings, store),
        notifiers=[recorder],
    )
    monitor.collect_once()
    assert recorder.sent == []
    assert monitor.open_alerts()
    actions = [row["action"] for row in store.audit_entries()]
    assert "notify.suppressed" in actions
    store.close()


def test_sparkline_svg_and_dashboard(demo_monitor: Monitor) -> None:
    assert sparkline_svg([1.0]) == ""
    svg = sparkline_svg([1.0, 3.0, 2.0], label='CPU <host> & "load"')
    assert "<svg" in svg
    assert "polyline" in svg
    assert "&lt;host&gt;" in svg
    view = present(demo_monitor)
    sparks = [gauge["sparkline"] for gauge in view["gauges"]]
    assert all("sparkline" in str(item) for item in sparks)
    series = demo_monitor.store.metric_series("system.cpu_percent", utcnow() - timedelta(hours=3))
    assert len(series) >= 2
    app = create_app(monitor=demo_monitor)
    with TestClient(app) as client:
        page = client.get("/")
        assert page.status_code == 200
        assert page.text.count('class="sparkline"') >= 4
        status = client.get("/partials/status")
        assert 'class="sparkline"' in status.text


def test_hold_keeps_an_open_alert(tmp_path: Path) -> None:
    from homelab_copilot.models import RuleMatch

    store = Store(str(tmp_path / "hold.db"))
    now = utcnow()
    match = RuleMatch(
        rule_id="cpu_high",
        fingerprint="cpu_high:host",
        severity="warning",
        title="High CPU",
        message="CPU usage is 95%",
        subject="host",
        context={"value": 95},
        cooldown_seconds=600,
    )
    store.sync_alerts([match], {"cpu_high"}, now)
    store.sync_alerts([], {"cpu_high"}, now + timedelta(minutes=1), hold={"cpu_high:host"})
    assert store.open_alerts()[0].status == "open"
    store.close()


def test_metric_series_skips_missing_and_limits(tmp_path: Path) -> None:
    store = Store(str(tmp_path / "series.db"))
    now = utcnow()
    _snapshot(store, now - timedelta(minutes=2), 10)
    _snapshot(store, now - timedelta(minutes=1), None)
    _snapshot(store, now, 20)
    series = store.metric_series("system.cpu_percent", now - timedelta(hours=1), limit=1)
    assert series == [20.0]
    store.close()
