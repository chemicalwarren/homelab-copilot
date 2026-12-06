"""Mock provider, redacted Grok calls, and the response cache."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
import respx

from homelab_copilot.ai.grok import GrokClient
from homelab_copilot.ai.parsing import extract_json, extract_provider_text, parse_explanation
from homelab_copilot.ai.prompts import build_context
from homelab_copilot.ai.service import CopilotAI
from homelab_copilot.config import AISettings, DatabaseSettings, Settings
from homelab_copilot.models import Alert
from homelab_copilot.store import Store
from homelab_copilot.util import utcnow


def _alert() -> Alert:
    now = utcnow()
    return Alert(
        id=1,
        fingerprint="pihole_gravity_stale:host",
        rule_id="pihole_gravity_stale",
        severity="warning",
        status="open",
        title="Pi-hole gravity is stale",
        message="The Pi-hole gravity list is 218.4 hours old at 192.168.1.50",
        subject="host",
        context={},
        first_seen=now,
        last_seen=now,
        resolved_at=None,
        occurrences=1,
        last_notified=now,
    )


def test_parsers_accept_responses_and_chat_shapes() -> None:
    assert extract_provider_text({"output_text": "hello"}) == "hello"
    text = extract_provider_text(
        {"output": [{"content": [{"type": "output_text", "text": '{"summary": "ok"}'}]}]}
    )
    assert "ok" in text
    chat = extract_provider_text({"choices": [{"message": {"content": "chat"}}]})
    assert chat == "chat"
    with pytest.raises(ValueError):
        extract_provider_text({})
    assert extract_json('```json\n{"summary": "x"}\n```') == {"summary": "x"}
    assert extract_json("no json") is None
    loose = parse_explanation(
        "plain text", source="grok", model="grok-4.7", cached=False, notice=""
    )
    assert loose.summary == "plain text"
    empty = parse_explanation("   ", source="mock", model="mock", cached=False, notice="n")
    assert empty.summary.startswith("The model returned")


def test_mock_explain_and_chat_are_deterministic(tmp_path: Path) -> None:
    store = Store(str(tmp_path / "ai.db"))
    settings = Settings(ai=AISettings(enabled=False))
    ai = CopilotAI(settings, store)
    metrics = {
        "system.cpu_percent": 18.2,
        "system.primary_ip": "192.168.1.10",
        "tailscale.dns_name": "pi.example-tailnet.ts.net",
        "tailscale.offline_peers": ["phone"],
    }
    first = ai.explain(_alert(), metrics, [_alert()])
    second = ai.explain(_alert(), metrics, [_alert()])
    assert first.source == "mock"
    assert first.cached is False
    assert second.cached is True
    assert "gravity" in first.summary.lower() or "blocklist" in first.summary.lower()
    assert "192.168.1.10" not in first.summary
    node = ai.chat("what happened to homebridge after the node upgrade?", metrics, [])
    assert "20.18.1" in node
    assert "192.168.1.10" not in node
    assert "pi.example-tailnet.ts.net" not in node
    generic = ai.chat("status please", metrics, [_alert()])
    assert "Offline reading" in generic
    assert ai.badge == "AI off"
    store.close()


def test_context_rounds_volatile_metrics_and_truncates() -> None:
    text = build_context(
        {"system.cpu_percent": 18.8, "system.note": None, "labels": ["a", "b"]}, []
    )
    assert "system.cpu_percent=19" in text
    assert "system.note" not in text
    huge = build_context({f"k{i}": "x" * 50 for i in range(400)}, [])
    assert huge.endswith("[truncated]")


def test_grok_redacts_before_the_request_and_caches(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("XAI_API_KEY", "super-secret-key")
    store = Store(str(tmp_path / "grok.db"))
    settings = Settings(
        database=DatabaseSettings(path=str(tmp_path / "grok.db")),
        ai=AISettings(enabled=True, provider="grok", api="responses", model="grok-4.7"),
    )
    body = {
        "output_text": json.dumps(
            {"summary": "Gravity is old.", "likely_causes": ["cron"], "steps": ["pihole -g"]}
        )
    }
    with respx.mock:
        route = respx.post("https://api.x.ai/v1/responses").mock(
            return_value=httpx.Response(200, json=body)
        )
        ai = CopilotAI(settings, store, client=httpx.Client())
        metrics = {"tailscale.self_ip": "100.64.0.9", "system.cpu_percent": 10}
        explanation = ai.explain(_alert(), metrics, [])
        assert explanation.source == "grok"
        assert explanation.cached is False
        sent = route.calls[0].request.content.decode()
        assert "192.168.1.50" not in sent
        assert "100.64.0.9" not in sent
        assert "super-secret-key" not in sent
        assert "[ip-" in sent
        assert route.calls[0].request.headers["authorization"] == "Bearer super-secret-key"
        cached = ai.explain(_alert(), metrics, [])
        assert cached.cached is True
        assert len(route.calls) == 1
    assert ai.badge.startswith("Grok")
    store.close()


def test_missing_key_never_calls_the_network(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    store = Store(str(tmp_path / "offline.db"))
    settings = Settings(ai=AISettings(enabled=True, provider="grok"))
    with respx.mock:
        route = respx.post("https://api.x.ai/v1/responses").mock(
            return_value=httpx.Response(200, json={"output_text": "{}"})
        )
        ai = CopilotAI(settings, store, client=httpx.Client())
        explanation = ai.explain(_alert(), {}, [])
        assert explanation.source == "mock"
        assert route.called is False
        assert "not set" in explanation.notice
    store.close()


def test_grok_http_error_is_not_cached(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("XAI_API_KEY", "super-secret-key")
    store = Store(str(tmp_path / "err.db"))
    settings = Settings(ai=AISettings(enabled=True, provider="grok", api="chat"))
    with respx.mock:
        route = respx.post("https://api.x.ai/v1/chat/completions").mock(
            return_value=httpx.Response(401, json={"error": "nope"})
        )
        ai = CopilotAI(settings, store, client=httpx.Client())
        failed = ai.explain(_alert(), {"system.cpu_percent": 1}, [])
        assert "could not be reached" in failed.summary
        ai.explain(_alert(), {"system.cpu_percent": 1}, [])
        assert len(route.calls) == 2
        chat = ai.chat("hello", {"system.cpu_percent": 1}, [])
        assert "could not be reached" in chat
    direct = GrokClient(settings, "super-secret-key", client=httpx.Client())
    with respx.mock:
        respx.post("https://api.x.ai/v1/chat/completions").mock(
            return_value=httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})
        )
        assert direct.complete("system", "user") == "ok"
    store.close()


def test_enabled_mock_badge(tmp_path: Path) -> None:
    store = Store(str(tmp_path / "mock.db"))
    ai = CopilotAI(Settings(ai=AISettings(enabled=True, provider="mock")), store)
    assert ai.badge == "Mock AI"
    assert "Mock provider" in ai.notice
    reply = ai.chat("is the temperature ok?", {"system.temperature_c": 51.8}, [])
    assert "threshold" in reply.lower() or "throttl" in reply.lower()
    store.close()
