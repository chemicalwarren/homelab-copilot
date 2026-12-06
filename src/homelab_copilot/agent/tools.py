"""Read-only diagnostic tools. Anything else is refused and never executed."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

from homelab_copilot.collectors.base import CommandRunner, run_command
from homelab_copilot.monitor import Monitor

_UNIT = re.compile(r"^[A-Za-z0-9@:_./-]{1,128}$")
_PACKAGE = re.compile(r"^[a-z0-9][a-z0-9+.-]{0,80}$")

READONLY = ("snapshot", "alerts", "journal_tail", "service_status", "apt_policy")

TOOL_SPECS: list[dict[str, Any]] = [
    {
        "type": "function",
        "name": "snapshot",
        "description": "Read the latest redacted health snapshot. Read-only.",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "alerts",
        "description": "List open alerts. Read-only.",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "journal_tail",
        "description": "Read the last journal lines for one systemd unit. Read-only.",
        "parameters": {
            "type": "object",
            "properties": {
                "unit": {"type": "string"},
                "lines": {"type": "integer"},
            },
            "required": ["unit"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "service_status",
        "description": "Read systemctl show for one unit. Read-only.",
        "parameters": {
            "type": "object",
            "properties": {"unit": {"type": "string"}},
            "required": ["unit"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "apt_policy",
        "description": "Read apt-cache policy for one package. Read-only.",
        "parameters": {
            "type": "object",
            "properties": {"package": {"type": "string"}},
            "required": ["package"],
            "additionalProperties": False,
        },
    },
]


def demo_journal(unit: str) -> str:
    """Canned journal for the reference Pi. Includes an example address so redaction is testable."""
    if "homebridge" in unit:
        return "\n".join(
            [
                "2026-11-28T09:16:02Z homebridge[482]: NODE_MODULE_VERSION mismatch in homebridge-camera-ffmpeg",
                "2026-11-28T09:16:03Z homebridge[482]: NODE_MODULE_VERSION mismatch in homebridge-camera-ffmpeg",
                "2026-11-28T09:16:04Z homebridge[482]: Failed to load plugin homebridge-camera-ffmpeg",
                "2026-11-28T09:40:11Z homebridge[510]: bridge started on node v20.18.1",
            ]
        )
    if "pihole" in unit or "FTL" in unit:
        return "2026-12-06T03:00:01Z pihole-FTL[90]: gravity last update is stale for client 192.168.1.50"
    return f"2026-12-06T03:00:01Z {unit}: no error lines in the demo journal"


class DiagnosticTools:
    def __init__(self, monitor: Monitor, runner: CommandRunner | None = None) -> None:
        self.monitor = monitor
        self._run = runner or run_command

    def call(self, name: str, arguments: dict[str, Any]) -> tuple[str, bool]:
        """Return (text, executed). Refused tools are not executed."""
        if name not in READONLY:
            return (
                json.dumps(
                    {
                        "error": "refused",
                        "reason": "only read-only diagnostics are available; mutating tools are never run",
                    }
                ),
                False,
            )
        handler: dict[str, Callable[[dict[str, Any]], str]] = {
            "snapshot": self._snapshot,
            "alerts": self._alerts,
            "journal_tail": self._journal,
            "service_status": self._status,
            "apt_policy": self._apt,
        }
        try:
            return handler[name](arguments), True
        except (ValueError, KeyError) as exc:
            return json.dumps({"error": str(exc)}), True

    def _snapshot(self, _arguments: dict[str, Any]) -> str:
        if self.monitor.latest is None:
            return json.dumps({"snapshot": None})
        return json.dumps(self.monitor.latest.metrics, default=str)

    def _alerts(self, _arguments: dict[str, Any]) -> str:
        rows = [
            {
                "id": alert.id,
                "rule_id": alert.rule_id,
                "severity": alert.severity,
                "message": alert.message,
            }
            for alert in self.monitor.open_alerts()
        ]
        return json.dumps(rows)

    def _journal(self, arguments: dict[str, Any]) -> str:
        unit = _require_unit(str(arguments.get("unit") or ""))
        lines = int(arguments.get("lines") or 40)
        lines = max(1, min(lines, 200))
        if self.monitor.settings.demo:
            return demo_journal(unit)
        proc = self._run(
            ["journalctl", "-u", unit, "-n", str(lines), "--no-pager", "-o", "short-iso"], 8.0
        )
        if proc is None:
            return "journalctl not found"
        if proc.returncode != 0:
            return proc.stderr.strip() or "journalctl failed"
        return proc.stdout

    def _status(self, arguments: dict[str, Any]) -> str:
        unit = _require_unit(str(arguments.get("unit") or ""))
        if self.monitor.settings.demo and self.monitor.latest is not None:
            units = self.monitor.latest.results.get("systemd")
            data = units.data if units is not None else {}
            for row in data.get("units") or []:
                if isinstance(row, dict) and str(row.get("id")) == unit:
                    return json.dumps(row)
            return json.dumps({"id": unit, "note": "not in the demo sample"})
        proc = self._run(
            ["systemctl", "show", unit, "--property=Id,ActiveState,SubState,LoadState"],
            5.0,
        )
        if proc is None:
            return "systemctl not found"
        return proc.stdout or proc.stderr

    def _apt(self, arguments: dict[str, Any]) -> str:
        package = str(arguments.get("package") or "")
        if not _PACKAGE.match(package):
            raise ValueError("invalid package name")
        if self.monitor.settings.demo:
            if package == "nodejs":
                return "nodejs:\n  Installed: 20.18.1\n  Candidate: 22.21.0\n  Version table:\n *** 20.18.1\n        100\n     held"
            return f"{package}:\n  Installed: (none)"
        proc = self._run(["apt-cache", "policy", package], 8.0)
        if proc is None:
            return "apt-cache not found"
        return proc.stdout or proc.stderr


def _require_unit(unit: str) -> str:
    if not _UNIT.match(unit):
        raise ValueError("invalid unit name")
    return unit
