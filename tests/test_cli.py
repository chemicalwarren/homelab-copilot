"""CLI commands."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from homelab_copilot.cli import main
from homelab_copilot.models import Alert
from homelab_copilot.reporting import exit_code
from homelab_copilot.util import utcnow


def test_demo_check_explain_and_export(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["check", "--demo"]) == 0
    report = capsys.readouterr().out
    assert "pihole" in report
    assert "phone" in report
    assert "No critical alerts." in report

    assert main(["check", "--demo", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["demo"] is True

    assert main(["explain", "--demo", "--rule", "homebridge_node_upgrade"]) == 0
    text = capsys.readouterr().out
    assert "NODE_MODULE_VERSION" in text
    assert "offline" in text.lower() or "not sent" in text.lower() or "mock" in text.lower()

    assert main(["explain", "--demo", "--rule", "missing-rule"]) == 2
    out = tmp_path / "site"
    assert main(["export-preview", "--out", str(out)]) == 0
    page = (out / "index.html").read_text(encoding="utf-8")
    assert "Node.js 22" in page
    assert 'class="sparkline"' in page
    assert "static/app.css" in page
    assert (out / "history.html").is_file()
    assert (out / "static" / "app.js").is_file()


def test_serve_demo_does_not_bind(capsys: pytest.CaptureFixture[str]) -> None:
    calls: dict[str, object] = {}

    def fake_server(app: object, host: str, port: int, log_level: str) -> None:
        calls["host"] = host
        calls["port"] = port

    assert main(["demo", "--host", "127.0.0.1", "--port", "8799"], server=fake_server) == 0
    assert calls == {"host": "127.0.0.1", "port": 8799}
    assert (
        "Mock AI" in capsys.readouterr().out or "nothing is sent" in capsys.readouterr().out.lower()
    )


def test_missing_config_and_version(tmp_path: Path) -> None:
    missing = tmp_path / "nope.yaml"
    assert main(["check", "--config", str(missing)]) == 2
    bad = tmp_path / "bad.yaml"
    bad.write_text("- nope\n", encoding="utf-8")
    assert main(["check", "--config", str(bad)]) == 2
    with pytest.raises(SystemExit) as caught:
        main(["--version"])
    assert caught.value.code == 0


def test_critical_exit_code() -> None:
    now = utcnow()
    alert = Alert(
        fingerprint="x:host",
        rule_id="x",
        severity="critical",
        status="open",
        title="t",
        message="m",
        subject="host",
        context={},
        first_seen=now,
        last_seen=now,
        resolved_at=None,
        occurrences=1,
        last_notified=None,
    )
    assert exit_code([alert]) == 1
    alert.status = "resolved"
    assert exit_code([alert]) == 0


def test_uvicorn_runner(monkeypatch: pytest.MonkeyPatch) -> None:
    import uvicorn

    def fake_run(app: object, host: str, port: int, log_level: str) -> None:
        assert host == "127.0.0.1"
        assert port == 8787

    monkeypatch.setattr(uvicorn, "run", fake_run)
    assert main(["serve", "--demo", "--port", "8787"]) == 0
