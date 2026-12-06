"""Alert dedup, cooldown, and retention."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from homelab_copilot.models import Alert, CollectorResult, RuleMatch, Snapshot
from homelab_copilot.store import Store
from homelab_copilot.util import utcnow


def _match(value: float = 95) -> RuleMatch:
    return RuleMatch(
        rule_id="cpu_high",
        fingerprint="cpu_high:host",
        severity="warning",
        title="High CPU",
        message=f"CPU usage is {value}%",
        subject="host",
        context={"value": value},
        cooldown_seconds=600,
    )


def test_dedup_resolve_and_cooldown(tmp_path: Path) -> None:
    store = Store(str(tmp_path / "alerts.db"))
    now = utcnow()
    first = store.sync_alerts([_match()], {"cpu_high"}, now)
    assert len(first) == 1
    assert first[0].id == 1
    again = store.sync_alerts([_match(96)], {"cpu_high"}, now + timedelta(minutes=1))
    assert again == []
    open_alert = store.open_alerts()[0]
    assert open_alert.occurrences == 2
    assert "96" in open_alert.message

    store.sync_alerts([], {"cpu_high"}, now + timedelta(minutes=2))
    assert store.open_alerts() == []
    resolved = store.recent_alerts()[0]
    assert resolved.status == "resolved"

    quiet = store.sync_alerts([_match()], {"cpu_high"}, now + timedelta(minutes=3))
    assert quiet == []
    assert store.open_alerts()[0].status == "open"
    store.sync_alerts([], {"cpu_high"}, now + timedelta(minutes=4))

    loud = store.sync_alerts([_match()], {"cpu_high"}, now + timedelta(hours=2))
    assert len(loud) == 1
    kinds = [event.kind for event in store.events()]
    assert "notified" in kinds
    assert "resolved" in kinds
    store.close()


def test_skipped_rule_does_not_resolve_existing_alert(tmp_path: Path) -> None:
    store = Store(str(tmp_path / "keep.db"))
    now = utcnow()
    store.sync_alerts([_match()], {"cpu_high"}, now)
    store.sync_alerts([], set(), now + timedelta(minutes=1))
    assert len(store.open_alerts()) == 1
    store.close()


def test_prune_and_cache(tmp_path: Path) -> None:
    store = Store(str(tmp_path / "nested" / "db.sqlite"))
    now = utcnow()
    old = now - timedelta(days=30)
    alert = Alert(
        fingerprint="old:host",
        rule_id="old",
        severity="info",
        status="resolved",
        title="Old",
        message="old",
        subject="host",
        context={},
        first_seen=old,
        last_seen=old,
        resolved_at=old,
        occurrences=1,
        last_notified=old,
    )
    store.insert_history(alert, [("resolved", old, "done")])
    snapshot = Snapshot(
        collected_at=old,
        results={"system": CollectorResult(name="system", ok=True, data={"cpu_percent": 1})},
        metrics={"system.cpu_percent": 1},
    )
    store.save_snapshot(snapshot)
    store.put_cache("k", "explain", {"text": "cached"}, old)
    assert store.latest_snapshot_payload() is not None
    assert store.get_cache("k", 10, now) is None
    assert store.get_cache("missing", 10, now) is None
    store.prune(14, now)
    assert store.recent_alerts() == []
    assert store.latest_snapshot_payload() is None
    store.close()


def test_fingerprint_exists(tmp_path: Path) -> None:
    store = Store(":memory:")
    assert store.fingerprint_exists("nope") is False
    store.close()
