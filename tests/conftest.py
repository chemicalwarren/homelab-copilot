"""Shared fixtures."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from homelab_copilot.config import AISettings, DatabaseSettings, Settings
from homelab_copilot.monitor import Monitor, build_monitor


@pytest.fixture
def demo_settings(tmp_path: Path) -> Settings:
    path = tmp_path / "demo.db"
    return Settings(
        demo=True,
        poll_interval_seconds=0,
        database=DatabaseSettings(path=str(path)),
        ai=AISettings(enabled=False, provider="mock"),
    )


@pytest.fixture
def demo_monitor(demo_settings: Settings) -> Iterator[Monitor]:
    monitor = build_monitor(demo_settings)
    monitor.collect_once()
    try:
        yield monitor
    finally:
        monitor.store.close()
