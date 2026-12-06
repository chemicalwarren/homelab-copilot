"""v0.2 agent, triage, MCP, metrics, evals, and image diagnosis."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from homelab_copilot.agent.runner import Investigator
from homelab_copilot.agent.tools import DiagnosticTools
from homelab_copilot.ai.grok import GrokClient
from homelab_copilot.ai.stream import deltas_and_final, iter_sse_json
from homelab_copilot.app import create_app
from homelab_copilot.cli import main
from homelab_copilot.config import AISettings
from homelab_copilot.diagnose import diagnose_image
from homelab_copilot.evals import run_mock_evals
from homelab_copilot.mcp_server import handle_message
from homelab_copilot.metrics_prom import render_prometheus
from homelab_copilot.monitor import Monitor
from homelab_copilot.plugins import iter_plugin_collectors
from homelab_copilot.triage import cluster_lines, parse_journal

PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
    b"\x00\x00\x00\x03\x00\x01\x00\x05\xfe\xd4\xef\x00\x00\x00\x00IEND\xaeB`\x82"
)


def test_read_only_tools_and_refusal(demo_monitor: Monitor) -> None:
    tools = DiagnosticTools(demo_monitor)
    journal, executed = tools.call("journal_tail", {"unit": "pihole-FTL.service", "lines": 10})
    assert executed is True
    assert "192.168.1.50" in journal
    refused, ran = tools.call("restart_service", {"unit": "homebridge.service"})
    assert ran is False
    assert "refused" in refused
    bad, ran_bad = tools.call("journal_tail", {"unit": "bad unit"})
    assert ran_bad is True
    assert "invalid unit" in bad


def test_mock_investigation_redacts_and_does_not_execute(demo_monitor: Monitor) -> None:
    alert = next(
        item for item in demo_monitor.open_alerts() if item.rule_id == "pihole_gravity_stale"
    )
    runbook = Investigator(demo_monitor).investigate(alert)
    blob = json.dumps(runbook.to_dict())
    assert "192.168.1.50" not in blob
    assert runbook.tool_trace
    assert any(not step.needs_approval for step in runbook.steps)
    node = next(
        item
        for item in demo_monitor.store.recent_alerts()
        if item.rule_id == "homebridge_node_upgrade"
    )
    node_book = Investigator(demo_monitor).investigate(node)
    assert any(step.needs_approval for step in node_book.steps)
    recorded = Investigator(demo_monitor).approve(node, 2)
    assert recorded["status"] == "recorded"
    assert "NOT executed" in demo_monitor.store.audit_entries()[0]["detail"] or any(
        "NOT executed" in row["detail"] for row in demo_monitor.store.audit_entries()
    )


def test_grok_agent_stream_uses_tools_and_schema(
    monkeypatch: pytest.MonkeyPatch, demo_monitor: Monitor
) -> None:
    monkeypatch.setenv("XAI_API_KEY", "super-secret-key")
    demo_monitor.settings.ai = AISettings(enabled=True, provider="grok", model="grok-4.7")
    sse = "\n".join(
        [
            'data: {"type":"response.output_text.delta","delta":"{"}',
            "data: "
            + json.dumps(
                {
                    "type": "response.completed",
                    "response": {
                        "output_text": json.dumps(
                            {
                                "summary": "Checked the journal.",
                                "risk": "low",
                                "rollback": "No change was applied.",
                                "steps": [
                                    {
                                        "title": "Look",
                                        "detail": "Read only.",
                                        "effect": "read_only",
                                        "command": "journalctl -u pihole-FTL -n 20",
                                        "rollback": "",
                                    }
                                ],
                            }
                        ),
                        "output": [],
                    },
                }
            ),
            "",
        ]
    )
    first = json.dumps(
        {
            "output": [
                {"type": "reasoning", "encrypted_content": "enc-1"},
                {
                    "type": "function_call",
                    "name": "journal_tail",
                    "call_id": "call-1",
                    "arguments": json.dumps({"unit": "pihole-FTL.service"}),
                },
            ]
        }
    )

    def as_sse(response: dict[str, object]) -> str:
        return "data: " + json.dumps({"type": "response.completed", "response": response}) + "\n\n"

    def handler(request: httpx.Request) -> httpx.Response:
        raw = request.content.decode()
        payload = json.loads(raw)
        assert payload["stream"] is True
        assert payload["tools"][0]["type"] == "function"
        assert payload["text"]["format"]["type"] == "json_schema"
        assert payload["include"] == ["reasoning.encrypted_content"]
        assert "super-secret-key" not in raw
        if "function_call_output" in raw:
            assert "192.168.1.50" not in raw
            assert "[ip-" in raw
            assert "enc-1" in raw
            body = sse
        else:
            body = as_sse(json.loads(first))
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    grok = GrokClient(demo_monitor.settings, "super-secret-key", client=client)

    def transport(payload: dict[str, object]) -> dict[str, object]:
        return grok.respond(
            payload["input"],  # type: ignore[arg-type]
            tools=payload["tools"],  # type: ignore[arg-type]
            schema_name="runbook",
            schema=payload["schema"],  # type: ignore[arg-type]
            stream=True,
        )

    alert = next(
        item for item in demo_monitor.open_alerts() if item.rule_id == "pihole_gravity_stale"
    )
    runbook = Investigator(demo_monitor, transport=transport).investigate(alert)
    assert runbook.summary.startswith("Checked")
    assert runbook.source == "grok"


def test_sse_parser_and_image_mock(demo_monitor: Monitor) -> None:
    events = iter_sse_json(
        iter(['data: {"type":"response.output_text.delta","delta":"Hi"}', "data: [DONE]"])
    )
    pieces, final = deltas_and_final(events)
    assert pieces == ["Hi"]
    assert final is None
    result = diagnose_image(demo_monitor, PNG, suffix=".png")
    assert result["sent"] is False
    detail = " ".join(row["detail"] for row in demo_monitor.store.audit_entries())
    assert "sha256=" in detail
    assert PNG not in detail.encode()


def test_triage_clusters_and_metrics(demo_monitor: Monitor) -> None:
    rows = parse_journal(
        "\n".join(
            [
                "2026-12-06T03:00:01Z homebridge[1]: NODE_MODULE_VERSION mismatch",
                "2026-12-06T03:00:02Z homebridge[1]: NODE_MODULE_VERSION mismatch",
                "noise",
            ]
        )
    )
    clusters = cluster_lines(rows)
    assert clusters[0].count == 2
    text = render_prometheus(demo_monitor.latest, demo_monitor.open_alerts())
    assert "homelab_system_cpu_percent" in text
    assert 'homelab_open_alerts{severity="warning"}' in text


def test_mcp_and_plugins() -> None:
    from homelab_copilot.collectors.base import Collector
    from homelab_copilot.models import CollectorResult

    class Probe(Collector):
        name = "probe"

        def collect(self) -> CollectorResult:
            return CollectorResult(name=self.name, ok=True)

    class _Entry:
        name = "probe"

        @staticmethod
        def load() -> type[Probe]:
            return Probe

    import homelab_copilot.plugins as plugins

    original = plugins._group
    plugins._group = lambda: [_Entry()]  # type: ignore[method-assign]
    try:
        found = iter_plugin_collectors()
        skipped = iter_plugin_collectors(["other"])
    finally:
        plugins._group = original  # type: ignore[method-assign]
    assert [item.name for item in found] == ["probe"]
    assert skipped == []


def test_example_plugin_skips() -> None:
    import importlib.util

    path = Path("examples/room_sensor/room_sensor.py")
    spec = importlib.util.spec_from_file_location("room_sensor", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    result = module.RoomSensorCollector().collect()
    assert result.skipped


def test_evals_and_cli(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["eval", "--demo"]) == 0
    assert "PASS" in capsys.readouterr().out
    assert main(["agent", "--demo", "--rule", "homebridge_node_upgrade"]) == 0
    assert "never executed" in capsys.readouterr().out
    assert main(["triage", "--demo"]) == 0
    assert "Offline triage" in capsys.readouterr().out
    assert main(["digest", "--demo"]) == 0
    assert "Homelab digest" in capsys.readouterr().out
    assert main(["recap", "--demo", "--rule", "homebridge_node_upgrade"]) == 0
    assert "not posted" in capsys.readouterr().out
    image = Path("/tmp/homelab-shot.png")
    image.write_bytes(PNG)
    assert main(["diagnose-image", "--demo", str(image)]) == 0
    assert "sent=False" in capsys.readouterr().out


def test_routes(demo_monitor: Monitor) -> None:
    app = create_app(monitor=demo_monitor)
    with TestClient(app) as client:
        metrics = client.get("/metrics")
        assert metrics.status_code == 200
        assert "homelab_up 1" in metrics.text
        alert_id = demo_monitor.open_alerts()[0].id
        investigated = client.post(f"/partials/alerts/{alert_id}/investigate")
        assert investigated.status_code == 200
        assert "needs approval" in investigated.text or "risk" in investigated.text
        recap = client.post(f"/api/alerts/{alert_id}/recap")
        assert recap.json()["posted"] == "false"
        stream = client.get(f"/api/alerts/{alert_id}/explain/stream")
        assert stream.status_code == 200
        assert "data:" in stream.text
        assert client.get("/triage").status_code == 200
        assert client.get("/digest").status_code == 200
        assert client.get("/audit").status_code == 200
        files = {"image": ("shot.png", PNG, "image/png")}
        diagnosed = client.post("/api/diagnose", files=files)
        assert diagnosed.json()["sent"] is False
        results = run_mock_evals(demo_monitor)
        assert results and all(item.passed for item in results)


def test_more_edges(demo_monitor: Monitor, monkeypatch: pytest.MonkeyPatch) -> None:
    policy, _ = DiagnosticTools(demo_monitor).call("apt_policy", {"package": "nodejs"})
    assert "held" in policy
    status, _ = DiagnosticTools(demo_monitor).call("service_status", {"unit": "homebridge.service"})
    assert "homebridge" in status
    from io import StringIO

    from homelab_copilot.digest import deliver_digest, weekly_digest
    from homelab_copilot.mcp_server import _read_message, _write_message

    text = weekly_digest(demo_monitor)
    assert "Homelab digest" in text
    assert deliver_digest(demo_monitor, text) == 0
    resource = handle_message(
        demo_monitor,
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "resources/read",
            "params": {"uri": "homelab://alerts"},
        },
    )
    assert resource is not None
    unknown = handle_message(demo_monitor, {"jsonrpc": "2.0", "id": 5, "method": "nope"})
    assert unknown is not None and "error" in unknown
    stream = StringIO()
    _write_message(stream, {"ok": True})
    incoming = StringIO(stream.getvalue())
    assert _read_message(incoming) == {"ok": True}
    monkeypatch.setenv("XAI_API_KEY", "super-secret-key")
    demo_monitor.settings.ai = AISettings(enabled=True, provider="grok")
    demo_monitor.settings.demo = False

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        assert body["input"][-1]["content"][0]["type"] == "input_image"
        return httpx.Response(
            200,
            json={
                "output_text": json.dumps(
                    {
                        "summary": "A traceback.",
                        "likely_causes": ["plugin"],
                        "safe_checks": ["journalctl"],
                    }
                )
            },
        )

    from homelab_copilot.ai.grok import GrokClient

    grok = GrokClient(
        demo_monitor.settings,
        "super-secret-key",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    seen = grok.respond(
        "What is this?",
        image_data_url="data:image/png;base64,aaaa",
        schema_name="diagnosis",
        schema={"type": "object"},
    )
    assert "traceback" in seen["output_text"]
    chunks = list(
        GrokClient(
            demo_monitor.settings,
            "super-secret-key",
            client=httpx.Client(
                transport=httpx.MockTransport(
                    lambda request: httpx.Response(
                        200,
                        text='data: {"type":"response.output_text.delta","delta":"Hello"}\n\n',
                        headers={"content-type": "text/event-stream"},
                    )
                )
            ),
        ).stream_text("system", "user")
    )
    assert chunks == ["Hello"]


def test_stdio_loop_and_image_grok(demo_monitor: Monitor, monkeypatch: pytest.MonkeyPatch) -> None:
    from io import StringIO

    from homelab_copilot.ai.grok import GrokClient
    from homelab_copilot.diagnose import diagnose_image
    from homelab_copilot.mcp_server import serve_stdio

    def frame(payload: dict[str, object]) -> str:
        body = json.dumps(payload)
        return f"Content-Length: {len(body.encode())}\r\n\r\n{body}"

    incoming = StringIO(
        frame({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        + frame({"jsonrpc": "2.0", "id": 2, "method": "ping"})
        + frame(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "explain_alert", "arguments": {"alert_id": 1}},
            }
        )
    )
    outgoing = StringIO()
    serve_stdio(demo_monitor, incoming, outgoing)
    text = outgoing.getvalue()
    assert "homelab-copilot" in text
    assert text.count("Content-Length:") == 3
    with pytest.raises(ValueError, match="4 MB"):
        diagnose_image(demo_monitor, b"x" * 4_000_001)

    def fake_respond(self: GrokClient, *args: object, **kwargs: object) -> dict[str, str]:
        image = str(kwargs.get("image_data_url") or "")
        assert image.startswith("data:image/png;base64,")
        return {
            "output_text": json.dumps(
                {
                    "summary": "A traceback.",
                    "likely_causes": ["plugin"],
                    "safe_checks": ["journalctl"],
                }
            )
        }

    monkeypatch.setattr(GrokClient, "respond", fake_respond)
    monkeypatch.setenv("XAI_API_KEY", "super-secret-key")
    demo_monitor.settings.demo = False
    demo_monitor.settings.ai = AISettings(enabled=True, provider="grok")
    found = diagnose_image(demo_monitor, PNG, suffix=".png")
    assert found["sent"] is True
    assert found["summary"] == "A traceback."
    assert PNG not in " ".join(row["detail"] for row in demo_monitor.store.audit_entries()).encode()


def test_dashboard_streams(demo_monitor: Monitor) -> None:
    app = create_app(monitor=demo_monitor)
    with TestClient(app) as client:
        chat = client.post("/api/chat/stream", data={"message": "how is the temperature?"})
        assert chat.status_code == 200
        assert chat.text.count("data:") > 2
        alert_id = demo_monitor.open_alerts()[0].id
        streamed = client.post(f"/api/alerts/{alert_id}/investigate/stream")
        assert "event: token" in streamed.text
        assert "event: runbook" in streamed.text
        assert "not run" in streamed.text or "read_only" in streamed.text


def test_live_agent_keeps_encrypted_reasoning(
    demo_monitor: Monitor, monkeypatch: pytest.MonkeyPatch
) -> None:
    node = next(
        item
        for item in demo_monitor.store.recent_alerts()
        if item.rule_id == "homebridge_node_upgrade"
    )
    from homelab_copilot.ai.grok import GrokClient

    def fake_iter(self: GrokClient, items: list[dict[str, object]], **kwargs: object):  # type: ignore[no-untyped-def]
        del self, kwargs
        pending = not any(
            isinstance(item, dict) and item.get("type") == "function_call_output" for item in items
        )
        if pending:
            yield {"type": "response.output_text.delta", "delta": "Checking "}
            yield {
                "type": "response.completed",
                "response": {
                    "output": [
                        {"type": "reasoning", "encrypted_content": "enc-live"},
                        {
                            "type": "function_call",
                            "name": "service_status",
                            "call_id": "c-live",
                            "arguments": json.dumps({"unit": "homebridge.service"}),
                        },
                    ]
                },
            }
            return
        assert any(
            isinstance(item, dict) and item.get("encrypted_content") == "enc-live" for item in items
        )
        yield {"type": "response.output_text.delta", "delta": "Done "}
        yield {
            "type": "response.completed",
            "response": {
                "output_text": json.dumps(
                    {
                        "summary": "Service is up.",
                        "risk": "low",
                        "rollback": "No change was applied.",
                        "steps": [
                            {
                                "title": "Status",
                                "detail": "Read only.",
                                "effect": "read_only",
                                "command": "systemctl show homebridge",
                                "rollback": "",
                            }
                        ],
                    }
                ),
                "output": [],
            },
        }

    monkeypatch.setattr(GrokClient, "iter_events", fake_iter)
    monkeypatch.setenv("XAI_API_KEY", "super-secret-key")
    demo_monitor.settings.demo = False
    demo_monitor.settings.ai = AISettings(enabled=True, provider="grok")
    from homelab_copilot.agent.runner import Investigator

    events = list(Investigator(demo_monitor).iter_events(node))
    assert any(item["event"] == "tool" for item in events)
    assert events[-1]["event"] == "runbook"


def test_mcp_initialize(demo_monitor: Monitor) -> None:
    response = handle_message(
        demo_monitor,
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
    )
    assert response is not None
    assert response["result"]["serverInfo"]["name"] == "homelab-copilot"
    listed = handle_message(demo_monitor, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert listed is not None
    names = [tool["name"] for tool in listed["result"]["tools"]]
    assert "homelab_status" in names
    called = handle_message(
        demo_monitor,
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "list_alerts", "arguments": {}},
        },
    )
    assert called is not None
    assert "content" in called["result"]
    assert (
        handle_message(demo_monitor, {"jsonrpc": "2.0", "method": "notifications/initialized"})
        is None
    )
