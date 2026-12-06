"""Configuration, the reference demo, and repository privacy."""

from __future__ import annotations

import ipaddress
import re
from pathlib import Path

import pytest

from homelab_copilot.config import discover_config, load_settings
from homelab_copilot.demo.fixture import demo_payloads
from homelab_copilot.monitor import Monitor, build_monitor
from homelab_copilot.util import utcnow
from homelab_copilot.web.view import human_duration

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".mypy_cache",
    ".ruff_cache",
    ".pytest_cache",
    "site",
    "htmlcov",
}
_TEXT_SUFFIXES = {
    ".py",
    ".yml",
    ".yaml",
    ".md",
    ".toml",
    ".html",
    ".css",
    ".js",
    ".svg",
    ".service",
    ".sh",
    ".txt",
    ".cfg",
    ".ini",
    ".json",
}


def test_load_settings_and_discovery(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = tmp_path / "config.yaml"
    config.write_text("poll_interval_seconds: 30\nserver:\n  port: 9000\n", encoding="utf-8")
    monkeypatch.setenv("HOMELAB_HOST", "0.0.0.0")
    monkeypatch.setenv("HOMELAB_PORT", "8788")
    monkeypatch.setenv("HOMELAB_DB", str(tmp_path / "data" / "lab.db"))
    settings = load_settings(config)
    assert settings.poll_interval_seconds == 30
    assert settings.server.host == "0.0.0.0"
    assert settings.server.port == 8788
    assert settings.database.path.endswith("lab.db")
    monkeypatch.setenv("HOMELAB_CONFIG", str(config))
    assert discover_config() == config
    monkeypatch.setenv("HOMELAB_PORT", "nope")
    with pytest.raises(ValueError):
        load_settings(config)
    empty = tmp_path / "empty.yaml"
    empty.write_text("", encoding="utf-8")
    monkeypatch.delenv("HOMELAB_PORT")
    monkeypatch.delenv("HOMELAB_HOST")
    monkeypatch.delenv("HOMELAB_DB")
    assert load_settings(empty).server.port == 8787


def test_demo_story_rules(demo_monitor: Monitor) -> None:
    open_ids = {alert.rule_id for alert in demo_monitor.open_alerts()}
    assert open_ids == {"pihole_gravity_stale", "package_held", "tailscale_peer_offline"}
    history = demo_monitor.store.recent_alerts()
    assert any(
        alert.rule_id == "homebridge_node_upgrade" and alert.status == "resolved"
        for alert in history
    )
    payloads = demo_payloads(utcnow())
    assert payloads["system"]["primary_ip"] == "192.168.1.10"
    assert payloads["tailscale"]["self_ip"] == "100.64.0.1"
    assert human_duration(90) == "1m"
    assert human_duration(-1) == "n/a"
    assert human_duration(None) == "n/a"
    assert human_duration(30) == "30s"
    assert human_duration(3700) == "1h 1m"
    assert human_duration(90000) == "1d 1h"


def test_build_monitor_closes(tmp_path: Path) -> None:
    from homelab_copilot.config import DatabaseSettings, Settings

    settings = Settings(
        database=DatabaseSettings(path=str(tmp_path / "plain.db")), poll_interval_seconds=0
    )
    monitor = build_monitor(settings)
    monitor.store.close()


def test_repository_has_no_personal_data() -> None:
    root = Path(__file__).resolve().parents[1]
    emails: list[str] = []
    public_ips: list[str] = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in _SKIP_DIRS for part in path.parts):
            continue
        if path.suffix.lower() not in _TEXT_SUFFIXES and path.name not in {
            "Dockerfile",
            "LICENSE",
            "Makefile",
        }:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for match in _EMAIL.finditer(text):
            email = match.group(0)
            domain = email.rsplit("@", 1)[-1].lower()
            if domain not in {"example.com", "example.test", "localhost"}:
                emails.append(f"{path.relative_to(root)}:{email}")
        for match in _IPV4.finditer(text):
            try:
                address = ipaddress.ip_address(match.group(0))
            except ValueError:
                continue
            if (
                address.is_private
                or address.is_loopback
                or address.is_unspecified
                or address.is_multicast
            ):
                continue
            if address in ipaddress.ip_network("100.64.0.0/10"):
                continue
            public_ips.append(f"{path.relative_to(root)}:{address}")
    assert emails == []
    assert public_ips == []
