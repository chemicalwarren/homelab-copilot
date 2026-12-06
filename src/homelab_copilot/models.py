"""Shared data records."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from homelab_copilot.util import isoformat, utcnow


@dataclass
class CollectorResult:
    name: str
    ok: bool
    data: dict[str, Any] = field(default_factory=dict)
    skipped: bool = False
    skip_reason: str | None = None
    error: str | None = None
    collected_at: datetime = field(default_factory=utcnow)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "ok": self.ok,
            "skipped": self.skipped,
            "skip_reason": self.skip_reason,
            "error": self.error,
            "data": self.data,
            "collected_at": isoformat(self.collected_at),
        }


@dataclass
class Snapshot:
    collected_at: datetime
    results: dict[str, CollectorResult]
    metrics: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "collected_at": isoformat(self.collected_at),
            "metrics": self.metrics,
            "collectors": {name: result.to_dict() for name, result in self.results.items()},
        }


@dataclass
class RuleMatch:
    rule_id: str
    fingerprint: str
    severity: str
    title: str
    message: str
    subject: str
    context: dict[str, Any]
    cooldown_seconds: int


@dataclass
class Alert:
    fingerprint: str
    rule_id: str
    severity: str
    status: str
    title: str
    message: str
    subject: str
    context: dict[str, Any]
    first_seen: datetime
    last_seen: datetime
    resolved_at: datetime | None
    occurrences: int
    last_notified: datetime | None
    cooldown_seconds: int = 900
    id: int | None = None


@dataclass
class AlertEvent:
    alert_id: int
    fingerprint: str
    kind: str
    at: datetime
    message: str
    id: int | None = None


@dataclass
class Explanation:
    summary: str
    likely_causes: list[str]
    steps: list[str]
    source: str
    model: str
    cached: bool
    notice: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "summary": self.summary,
            "likely_causes": self.likely_causes,
            "steps": self.steps,
            "source": self.source,
            "model": self.model,
            "cached": self.cached,
            "notice": self.notice,
        }
