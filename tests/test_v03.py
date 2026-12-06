"""Coverage for streaming, the stdio loop, and the non-demo tool paths."""

from __future__ import annotations

import json
from subprocess import CompletedProcess

import pytest
from fastapi.testclient import TestClient

from homelab_copilot.agent.tools import DiagnosticTools
from homelab_copilot.ai.grok import GrokClient
from homelab_copilot.ai.stream import deltas_and_final, iter_sse_json
from homelab_copilot.app import create_app
from homelab_copilot.config import AISettings
from homelab_copilot.digest import deliver_digest, weekly_digest
from homelab_copilot.mcp_server import _read_message, handle_message
from homelab_copilot.monitor import Monitor
from homelab_copilot.plugins import _instantiate
from homelab_copilot.triage import triage


def test_pages_and_stream_edges(demo_monitor: Monitor, monkeypatch: pytest.MonkeyPatch) -> None:
    app = create_app(monitor=demo_monitor)
    with TestClient(app) as client:
        assert client.get("/partials/alerts").status_code == 200
        alert_id = demo_monitor.open_alerts()[0].id
        recap = client.post(f"/partials/alerts/{alert_id}/recap")
        assert recap.status_code == 200
        assert "not posted" in recap.text
        assert client.post("/api/chat/stream", data={"message": ""}).text.startswith("data:")
        missing = client.post("/api/alerts/99999/investigate/stream")
        assert "alert not found" in missing.text
        assert client.get("/api/alerts/99999/explain/stream").text.startswith("data:")
        assert client.post("/api/diagnose", data={"note": "no"}).status_code == 400
        approved = client.post(f"/api/alerts/{alert_id}/approve", json={"step": 99})
        assert approved.status_code == 404

        def events(self: GrokClient, items: list[object], **kwargs: object):  # type: ignore[no-untyped-def]
            del self, kwargs
            yield {"type": "response.output_text.delta", "delta": "token "}
            yield {
                "type": "response.completed",
                "response": {
                    "output": [{"type": "reasoning", "encrypted_content": "enc-chat"}],
                    "output_text": "token ",
                },
            }

        monkeypatch.setattr(GrokClient, "iter_events", events)
        monkeypatch.setattr(GrokClient, "stream_text", lambda self, system, user: iter(["live"]))
        monkeypatch.setenv("XAI_API_KEY", "super-secret-key")
        demo_monitor.settings.demo = False
        demo_monitor.settings.ai = AISettings(enabled=True, provider="grok")
        streamed = client.post("/api/chat/stream", data={"message": "status of [ip-1]?"})
        assert "token" in streamed.text
        assert any(
            isinstance(item, dict) and item.get("encrypted_content") == "enc-chat"
            for item in demo_monitor.transcript
        )
        explained = client.get(f"/api/alerts/{alert_id}/explain/stream")
        assert "live" in explained.text


def test_host_tools_and_offline_summaries(
    demo_monitor: Monitor, monkeypatch: pytest.MonkeyPatch
) -> None:
    canned = DiagnosticTools(demo_monitor)
    assert "no error lines" in canned.call("journal_tail", {"unit": "cron.service"})[0]
    assert "Installed: (none)" in canned.call("apt_policy", {"package": "curl"})[0]
    assert "not in the demo sample" in canned.call("service_status", {"unit": "cron.service"})[0]
    assert canned.call("alerts", {})[1] is True
    assert "invalid package" in canned.call("apt_policy", {"package": "bad name"})[0]
    demo_monitor.settings.demo = False

    def ok(argv: list[str], timeout: float) -> CompletedProcess[str]:
        del timeout
        return CompletedProcess(argv, 0, stdout="host-ok", stderr="")

    tools = DiagnosticTools(demo_monitor, runner=ok)
    assert tools.call("snapshot", {})[0]
    journal, ran = tools.call("journal_tail", {"unit": "homebridge.service", "lines": 5})
    assert ran and journal == "host-ok"
    status, _ = tools.call("service_status", {"unit": "nginx.service"})
    assert status == "host-ok"
    policy, _ = tools.call("apt_policy", {"package": "curl"})
    assert policy == "host-ok"
    demo_monitor.latest = None
    assert "null" in tools.call("snapshot", {})[0]

    def missing(argv: list[str], timeout: float) -> None:
        del argv, timeout
        return None

    absent = DiagnosticTools(demo_monitor, runner=missing)
    assert "not found" in absent.call("journal_tail", {"unit": "homebridge.service"})[0]
    assert "not found" in absent.call("service_status", {"unit": "homebridge.service"})[0]
    assert "not found" in absent.call("apt_policy", {"package": "curl"})[0]

    def failed(argv: list[str], timeout: float) -> CompletedProcess[str]:
        del timeout
        return CompletedProcess(argv, 1, stdout="", stderr="journalctl failed")

    assert (
        "failed"
        in DiagnosticTools(demo_monitor, runner=failed).call(
            "journal_tail", {"unit": "homebridge.service"}
        )[0]
    )

    def journal(argv: list[str], timeout: float) -> CompletedProcess[str]:
        del timeout
        if argv[0] == "journalctl":
            return CompletedProcess(
                argv,
                0,
                stdout="2026-12-06T03:00:01Z homebridge[1]: NODE_MODULE_VERSION boom\n",
                stderr="",
            )
        return CompletedProcess(argv, 1, stdout="", stderr="")

    monkeypatch.setattr("homelab_copilot.collectors.base.run_command", journal)
    report = triage(demo_monitor)
    assert report["source"] == "mock"
    monkeypatch.setattr(
        GrokClient,
        "respond",
        lambda self, *args, **kwargs: {"output_text": "Clustered by Grok."},
    )
    monkeypatch.setenv("XAI_API_KEY", "super-secret-key")
    demo_monitor.settings.ai = AISettings(enabled=True, provider="grok")
    grok_report = triage(demo_monitor)
    assert "Grok" in str(grok_report["summary"])
    narrative = weekly_digest(demo_monitor)
    assert "Grok" in narrative or "digest" in narrative.lower()

    class Boom:
        def send(self, alert: object) -> None:
            del alert
            raise RuntimeError("down")

    demo_monitor.notifiers = [Boom()]  # type: ignore[list-item]
    assert deliver_digest(demo_monitor, narrative) == 0


def test_mcp_edges_and_sse() -> None:
    from io import StringIO

    note = handle_message(Monitor.__new__(Monitor), {"method": "notifications/initialized"})
    assert note is None
    empty = StringIO("Content-Length: 0\r\n\r\n")
    assert _read_message(empty) is None
    bad = StringIO("Content-Length: 2\r\n\r\n[]")
    assert _read_message(bad) is None
    events = list(
        iter_sse_json(iter(["", ": ping", "not-json", "data: [DONE]", '{"type":"ignored"}']))
    )
    assert events == []
    pieces, final = deltas_and_final(
        iter(
            [
                {"choices": [{"delta": {"content": "hi"}}]},
                {"type": "response.incomplete", "response": {"output_text": ""}},
            ]
        )
    )
    assert pieces == ["hi"]
    assert final == {"output_text": ""}

    def factory() -> object:
        return {"not": "a collector"}

    assert _instantiate(factory) == {"not": "a collector"}
    assert _instantiate("plain") == "plain"


def test_unknown_resource(demo_monitor: Monitor) -> None:
    body = handle_message(
        demo_monitor,
        {
            "jsonrpc": "2.0",
            "id": 9,
            "method": "resources/read",
            "params": {"uri": "homelab://nope"},
        },
    )
    assert body is not None
    assert "not found" in json.dumps(body)
    listed = handle_message(demo_monitor, {"jsonrpc": "2.0", "id": 8, "method": "resources/list"})
    assert listed is not None
    called = handle_message(
        demo_monitor,
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {"name": "nope", "arguments": {}},
        },
    )
    assert called is not None
