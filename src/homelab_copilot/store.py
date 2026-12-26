"""SQLite storage for snapshots, alerts, history, and AI cache."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from homelab_copilot.models import Alert, AlertEvent, RuleMatch, Snapshot
from homelab_copilot.util import isoformat, json_dumps, parse_iso, utcnow

SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY,
    collected_at TEXT NOT NULL,
    payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY,
    fingerprint TEXT NOT NULL UNIQUE,
    rule_id TEXT NOT NULL,
    severity TEXT NOT NULL,
    status TEXT NOT NULL,
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    subject TEXT NOT NULL,
    context_json TEXT NOT NULL,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    resolved_at TEXT,
    occurrences INTEGER NOT NULL,
    last_notified TEXT,
    cooldown_seconds INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS alert_events (
    id INTEGER PRIMARY KEY,
    alert_id INTEGER NOT NULL,
    fingerprint TEXT NOT NULL,
    kind TEXT NOT NULL,
    at TEXT NOT NULL,
    message TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_cache (
    cache_key TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    detail TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_alerts_status ON alerts(status);
CREATE INDEX IF NOT EXISTS idx_events_at ON alert_events(at);
CREATE INDEX IF NOT EXISTS idx_audit_at ON audit_log(at);
"""


class Store:
    def __init__(self, path: str) -> None:
        self.path = path
        if path != ":memory:":
            parent = Path(path).expanduser().parent
            if str(parent) not in {"", "."}:
                parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._closed = False
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._conn.close()
            self._closed = True

    def save_snapshot(self, snapshot: Snapshot) -> None:
        payload = json_dumps(snapshot.to_dict())
        with self._lock:
            self._conn.execute(
                "INSERT INTO snapshots (collected_at, payload) VALUES (?, ?)",
                (isoformat(snapshot.collected_at), payload),
            )
            self._conn.commit()

    def latest_snapshot_payload(self) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM snapshots ORDER BY id DESC LIMIT 1"
            ).fetchone()
        if row is None:
            return None
        loaded = json.loads(str(row["payload"]))
        if isinstance(loaded, dict):
            return loaded
        return None

    def snapshots_since(self, since: datetime) -> list[tuple[datetime, dict[str, Any]]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT collected_at, payload FROM snapshots
                WHERE collected_at >= ?
                ORDER BY collected_at ASC, id ASC
                """,
                (isoformat(since),),
            ).fetchall()
        history: list[tuple[datetime, dict[str, Any]]] = []
        for row in rows:
            loaded = json.loads(str(row["payload"]))
            metrics = loaded.get("metrics") if isinstance(loaded, dict) else None
            if not isinstance(metrics, dict):
                metrics = {}
            history.append((parse_iso(str(row["collected_at"])), metrics))
        return history

    def metric_series(self, metric: str, since: datetime, *, limit: int = 180) -> list[float]:
        points: list[float] = []
        for _at, metrics in self.snapshots_since(since):
            value = metrics.get(metric)
            if isinstance(value, bool) or value is None:
                continue
            if isinstance(value, (int, float)):
                points.append(float(value))
        if limit > 0 and len(points) > limit:
            return points[-limit:]
        return points

    def sync_alerts(
        self,
        matches: list[RuleMatch],
        evaluated: set[str],
        now: datetime,
        hold: set[str] | None = None,
    ) -> list[Alert]:
        """Upsert matches, resolve cleared rules, and return alerts that should notify."""
        notify: list[Alert] = []
        seen: set[str] = set(hold or ())
        with self._lock:
            try:
                for match in matches:
                    seen.add(match.fingerprint)
                    existing = self._find_fingerprint(match.fingerprint)
                    if existing is None:
                        alert = self._insert_match(match, now)
                        self._event(alert, "opened", now, match.message)
                        self._event(alert, "notified", now, match.message)
                        notify.append(alert)
                        continue
                    if existing.status == "open":
                        self._touch(existing, match, now)
                        continue
                    within = _within_cooldown(existing, now)
                    alert = self._reopen(existing, match, now, notify=not within)
                    self._event(alert, "opened", now, match.message)
                    if not within:
                        self._event(alert, "notified", now, match.message)
                        notify.append(alert)
                for alert in self._open_alerts():
                    if alert.rule_id in evaluated and alert.fingerprint not in seen:
                        self._resolve(alert, now)
                        self._event(alert, "resolved", now, alert.message)
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
        return notify

    def open_alerts(self) -> list[Alert]:
        with self._lock:
            return self._open_alerts()

    def recent_alerts(self, limit: int = 50) -> list[Alert]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM alerts
                ORDER BY CASE status WHEN 'open' THEN 0 ELSE 1 END,
                         CASE severity WHEN 'critical' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END,
                         last_seen DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [_alert(row) for row in rows]

    def get_alert(self, alert_id: int) -> Alert | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM alerts WHERE id = ?", (alert_id,)).fetchone()
        if row is None:
            return None
        return _alert(row)

    def fingerprint_exists(self, fingerprint: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM alerts WHERE fingerprint = ?",
                (fingerprint,),
            ).fetchone()
        return row is not None

    def find_open_rule(self, rule_id: str) -> Alert | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM alerts WHERE rule_id = ? AND status = 'open' ORDER BY id LIMIT 1",
                (rule_id,),
            ).fetchone()
        if row is None:
            return None
        return _alert(row)

    def events(self, limit: int = 80) -> list[AlertEvent]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM alert_events ORDER BY at DESC, id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            AlertEvent(
                id=int(row["id"]),
                alert_id=int(row["alert_id"]),
                fingerprint=str(row["fingerprint"]),
                kind=str(row["kind"]),
                at=parse_iso(str(row["at"])),
                message=str(row["message"]),
            )
            for row in rows
        ]

    def add_audit(self, actor: str, action: str, detail: str, at: datetime | None = None) -> int:
        moment = at or utcnow()
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO audit_log (at, actor, action, detail) VALUES (?, ?, ?, ?)",
                (isoformat(moment), actor, action, detail),
            )
            self._conn.commit()
            return int(cur.lastrowid or 0)

    def audit_entries(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            {
                "id": int(row["id"]),
                "at": str(row["at"]),
                "actor": str(row["actor"]),
                "action": str(row["action"]),
                "detail": str(row["detail"]),
            }
            for row in rows
        ]

    def insert_history(self, alert: Alert, events: list[tuple[str, datetime, str]]) -> Alert:
        """Insert a pre-resolved or open alert plus explicit history events."""
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO alerts (
                    fingerprint, rule_id, severity, status, title, message, subject,
                    context_json, first_seen, last_seen, resolved_at, occurrences,
                    last_notified, cooldown_seconds
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                _alert_params(alert),
            )
            alert.id = int(cur.lastrowid or 0)
            for kind, at, message in events:
                self._event(alert, kind, at, message)
            self._conn.commit()
        return alert

    def get_cache(self, key: str, ttl_seconds: int, now: datetime) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload, created_at FROM ai_cache WHERE cache_key = ?",
                (key,),
            ).fetchone()
        if row is None:
            return None
        created = parse_iso(str(row["created_at"]))
        if (now - created).total_seconds() > ttl_seconds:
            return None
        loaded = json.loads(str(row["payload"]))
        if isinstance(loaded, dict):
            return loaded
        return None

    def put_cache(self, key: str, kind: str, payload: dict[str, Any], now: datetime) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO ai_cache (cache_key, kind, payload, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    kind = excluded.kind,
                    payload = excluded.payload,
                    created_at = excluded.created_at
                """,
                (key, kind, json_dumps(payload), isoformat(now)),
            )
            self._conn.commit()

    def prune(self, retention_days: int, now: datetime) -> None:
        cutoff = isoformat(now - timedelta(days=retention_days))
        with self._lock:
            self._conn.execute(
                """
                DELETE FROM alert_events
                WHERE alert_id IN (
                    SELECT id FROM alerts WHERE status = 'resolved' AND resolved_at < ?
                )
                """,
                (cutoff,),
            )
            self._conn.execute(
                "DELETE FROM alerts WHERE status = 'resolved' AND resolved_at < ?",
                (cutoff,),
            )
            self._conn.execute("DELETE FROM snapshots WHERE collected_at < ?", (cutoff,))
            self._conn.execute("DELETE FROM ai_cache WHERE created_at < ?", (cutoff,))
            self._conn.commit()

    def _find_fingerprint(self, fingerprint: str) -> Alert | None:
        row = self._conn.execute(
            "SELECT * FROM alerts WHERE fingerprint = ?",
            (fingerprint,),
        ).fetchone()
        if row is None:
            return None
        return _alert(row)

    def _open_alerts(self) -> list[Alert]:
        rows = self._conn.execute(
            """
            SELECT * FROM alerts WHERE status = 'open'
            ORDER BY CASE severity WHEN 'critical' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END,
                     last_seen DESC
            """
        ).fetchall()
        return [_alert(row) for row in rows]

    def _insert_match(self, match: RuleMatch, now: datetime) -> Alert:
        alert = Alert(
            fingerprint=match.fingerprint,
            rule_id=match.rule_id,
            severity=match.severity,
            status="open",
            title=match.title,
            message=match.message,
            subject=match.subject,
            context=match.context,
            first_seen=now,
            last_seen=now,
            resolved_at=None,
            occurrences=1,
            last_notified=now,
            cooldown_seconds=match.cooldown_seconds,
        )
        cur = self._conn.execute(
            """
            INSERT INTO alerts (
                fingerprint, rule_id, severity, status, title, message, subject,
                context_json, first_seen, last_seen, resolved_at, occurrences,
                last_notified, cooldown_seconds
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            _alert_params(alert),
        )
        alert.id = int(cur.lastrowid or 0)
        return alert

    def _touch(self, alert: Alert, match: RuleMatch, now: datetime) -> None:
        self._conn.execute(
            """
            UPDATE alerts
            SET last_seen = ?, message = ?, title = ?, context_json = ?,
                severity = ?, occurrences = occurrences + 1, cooldown_seconds = ?
            WHERE id = ?
            """,
            (
                isoformat(now),
                match.message,
                match.title,
                json_dumps(match.context),
                match.severity,
                match.cooldown_seconds,
                alert.id,
            ),
        )

    def _reopen(self, alert: Alert, match: RuleMatch, now: datetime, *, notify: bool) -> Alert:
        last_notified = now if notify else alert.last_notified
        self._conn.execute(
            """
            UPDATE alerts
            SET status = 'open', last_seen = ?, message = ?, title = ?, context_json = ?,
                severity = ?, occurrences = occurrences + 1, resolved_at = NULL,
                last_notified = ?, cooldown_seconds = ?
            WHERE id = ?
            """,
            (
                isoformat(now),
                match.message,
                match.title,
                json_dumps(match.context),
                match.severity,
                isoformat(last_notified) if last_notified else None,
                match.cooldown_seconds,
                alert.id,
            ),
        )
        alert.status = "open"
        alert.last_seen = now
        alert.message = match.message
        alert.title = match.title
        alert.context = match.context
        alert.severity = match.severity
        alert.occurrences += 1
        alert.resolved_at = None
        alert.last_notified = last_notified
        alert.cooldown_seconds = match.cooldown_seconds
        return alert

    def _resolve(self, alert: Alert, now: datetime) -> None:
        self._conn.execute(
            "UPDATE alerts SET status = 'resolved', resolved_at = ? WHERE id = ?",
            (isoformat(now), alert.id),
        )
        alert.status = "resolved"
        alert.resolved_at = now

    def _event(self, alert: Alert, kind: str, now: datetime, message: str) -> None:
        self._conn.execute(
            """
            INSERT INTO alert_events (alert_id, fingerprint, kind, at, message)
            VALUES (?, ?, ?, ?, ?)
            """,
            (alert.id, alert.fingerprint, kind, isoformat(now), message),
        )


def _within_cooldown(alert: Alert, now: datetime) -> bool:
    if alert.last_notified is None:
        return False
    elapsed = (now - alert.last_notified).total_seconds()
    return elapsed < alert.cooldown_seconds


def _alert(row: sqlite3.Row) -> Alert:
    context = json.loads(str(row["context_json"]))
    if not isinstance(context, dict):
        context = {}
    resolved = row["resolved_at"]
    notified = row["last_notified"]
    return Alert(
        id=int(row["id"]),
        fingerprint=str(row["fingerprint"]),
        rule_id=str(row["rule_id"]),
        severity=str(row["severity"]),
        status=str(row["status"]),
        title=str(row["title"]),
        message=str(row["message"]),
        subject=str(row["subject"]),
        context=context,
        first_seen=parse_iso(str(row["first_seen"])),
        last_seen=parse_iso(str(row["last_seen"])),
        resolved_at=parse_iso(str(resolved)) if resolved else None,
        occurrences=int(row["occurrences"]),
        last_notified=parse_iso(str(notified)) if notified else None,
        cooldown_seconds=int(row["cooldown_seconds"]),
    )


def _alert_params(alert: Alert) -> tuple[Any, ...]:
    return (
        alert.fingerprint,
        alert.rule_id,
        alert.severity,
        alert.status,
        alert.title,
        alert.message,
        alert.subject,
        json_dumps(alert.context),
        isoformat(alert.first_seen),
        isoformat(alert.last_seen),
        isoformat(alert.resolved_at) if alert.resolved_at else None,
        alert.occurrences,
        isoformat(alert.last_notified) if alert.last_notified else None,
        alert.cooldown_seconds,
    )
