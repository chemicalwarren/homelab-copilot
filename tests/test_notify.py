"""Notifications are best-effort and redacted."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import httpx
import pytest
import respx

from homelab_copilot.ai.service import CopilotAI
from homelab_copilot.collectors.base import CollectorResult
from homelab_copilot.collectors.static import StaticCollector
from homelab_copilot.config import NotifySettings, Settings, WebhookSettings
from homelab_copilot.models import Snapshot
from homelab_copilot.monitor import Monitor
from homelab_copilot.notify.ntfy import NtfyNotifier
from homelab_copilot.notify.webhook import WebhookNotifier
from homelab_copilot.rules.loader import load_rules
from homelab_copilot.store import Store
from homelab_copilot.util import utcnow


class _Boom:
    def send(self, alert: object) -> None:
        raise RuntimeError("down")


def test_webhook_and_ntfy_redact(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("NTFY_TOKEN", "ntfy-secret")
    monkeypatch.setenv("HOMELAB_WEBHOOK_TOKEN", "hook-secret")
    settings = Settings(
        notify=NotifySettings(
            ntfy=Settings().notify.ntfy.model_copy(update={"enabled": True, "topic": "homelab"}),
            webhook=WebhookSettings(enabled=True, url="https://hooks.example.test/alert"),
        ),
        server=Settings().server.model_copy(update={"public_url": "http://127.0.0.1:8787"}),
    )
    store = Store(str(tmp_path / "n.db"))
    now = utcnow()
    for minutes in (5, 4, 3, 2, 1):
        at = now - timedelta(minutes=minutes)
        store.save_snapshot(
            Snapshot(
                collected_at=at,
                results={
                    "system": CollectorResult(
                        name="system",
                        ok=True,
                        data={"cpu_percent": 99, "memory_percent": 10, "disk_percent": 10},
                        collected_at=at,
                    )
                },
                metrics={
                    "system.cpu_percent": 99,
                    "system.memory_percent": 10,
                    "system.disk_percent": 10,
                },
            )
        )
    monitor = Monitor(
        settings=settings,
        collectors=[
            StaticCollector("system", {"cpu_percent": 99, "memory_percent": 10, "disk_percent": 10})
        ],
        rules=[rule for rule in load_rules() if rule.id == "cpu_high"],
        store=store,
        ai=CopilotAI(settings, store),
        notifiers=[
            NtfyNotifier(settings, client=httpx.Client()),
            WebhookNotifier(settings, client=httpx.Client()),
            _Boom(),
        ],
    )
    with respx.mock:
        ntfy = respx.post("https://ntfy.sh/homelab").mock(return_value=httpx.Response(200))
        hook = respx.post("https://hooks.example.test/alert").mock(return_value=httpx.Response(204))
        monitor.collect_once()
        assert ntfy.called
        assert hook.called
        assert "ntfy-secret" not in (
            ntfy.calls[0].request.content.decode() if ntfy.calls[0].request.content else ""
        )
        assert ntfy.calls[0].request.headers["authorization"] == "Bearer ntfy-secret"
        body = hook.calls[0].request.content.decode()
        assert "cpu" in body.lower() or "CPU" in body
        assert hook.calls[0].request.headers["authorization"] == "Bearer hook-secret"
    assert monitor.open_alerts()
    monitor.store.close()


def test_disabled_notifiers() -> None:
    from homelab_copilot.notify.dispatch import build_notifiers

    assert build_notifiers(Settings()) == []
