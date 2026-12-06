"""Collector that returns a fixed payload. Used by demo mode and tests."""

from __future__ import annotations

from typing import Any

from homelab_copilot.collectors.base import Collector, failed, skipped
from homelab_copilot.models import CollectorResult


class StaticCollector(Collector):
    def __init__(
        self,
        name: str,
        data: dict[str, Any] | None = None,
        *,
        skipped_reason: str | None = None,
        error: str | None = None,
    ) -> None:
        self.name = name
        self._data = data or {}
        self._skipped_reason = skipped_reason
        self._error = error

    def collect(self) -> CollectorResult:
        if self._error:
            return failed(self.name, self._error, self._data)
        if self._skipped_reason:
            return skipped(self.name, self._skipped_reason)
        return CollectorResult(name=self.name, ok=True, data=dict(self._data))
