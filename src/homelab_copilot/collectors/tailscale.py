"""Tailscale peers, online state, and node-key expiry."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from homelab_copilot.collectors.base import (
    Collector,
    CommandRunner,
    command_missing,
    failed,
    run_command,
    skipped,
)
from homelab_copilot.models import CollectorResult
from homelab_copilot.util import as_dict, parse_iso, utcnow


def expiry_days(value: Any, now: datetime) -> float | None:
    if not isinstance(value, str) or not value.strip():
        return None
    if value.startswith("0001-01-01"):
        return None
    try:
        expires = parse_iso(value)
    except ValueError:
        return None
    return round((expires - now).total_seconds() / 86400, 1)


def _clean_dns(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return value.rstrip(".")


def _first_ip(value: Any) -> str:
    if isinstance(value, list) and value:
        return str(value[0])
    return ""


def parse_tailscale_status(payload: dict[str, Any], now: datetime) -> dict[str, Any]:
    self_info = as_dict(payload.get("Self"))
    peers_raw = as_dict(payload.get("Peer"))
    peer_rows: list[dict[str, Any]] = []
    offline: list[str] = []
    online = 0
    for peer in peers_raw.values():
        if not isinstance(peer, dict):
            continue
        name = str(peer.get("HostName") or _clean_dns(peer.get("DNSName")) or "peer")
        is_online = bool(peer.get("Online"))
        if is_online:
            online += 1
        else:
            offline.append(name)
        peer_rows.append(
            {
                "name": name,
                "online": is_online,
                "os": str(peer.get("OS") or ""),
                "ip": _first_ip(peer.get("TailscaleIPs")),
                "dns_name": _clean_dns(peer.get("DNSName")),
                "key_expiry_days": expiry_days(peer.get("KeyExpiry"), now),
            }
        )
    peer_rows.sort(key=lambda row: str(row["name"]))
    offline.sort()
    return {
        "backend_state": str(payload.get("BackendState") or ""),
        "self_online": bool(self_info.get("Online")),
        "self_name": str(self_info.get("HostName") or ""),
        "dns_name": _clean_dns(self_info.get("DNSName")),
        "self_ip": _first_ip(self_info.get("TailscaleIPs")),
        "key_expiry_days": expiry_days(self_info.get("KeyExpiry"), now),
        "peer_count": len(peer_rows),
        "peers_online": online,
        "offline_peers": offline,
        "peers": peer_rows,
    }


class TailscaleCollector(Collector):
    name = "tailscale"

    def __init__(
        self,
        runner: CommandRunner | None = None,
        *,
        timeout: float = 5.0,
        now: datetime | None = None,
    ) -> None:
        self._run = runner or run_command
        self._timeout = timeout
        self._now = now

    def collect(self) -> CollectorResult:
        proc = self._run(["tailscale", "status", "--json"], self._timeout)
        if command_missing(proc):
            return skipped(self.name, "tailscale command not found")
        assert proc is not None
        if proc.returncode != 0:
            detail = proc.stderr.strip() or f"tailscale exited {proc.returncode}"
            return failed(self.name, detail)
        try:
            payload = json.loads(proc.stdout)
        except json.JSONDecodeError:
            return failed(self.name, "tailscale status did not return JSON")
        if not isinstance(payload, dict):
            return failed(self.name, "tailscale status JSON was not an object")
        return CollectorResult(
            name=self.name,
            ok=True,
            data=parse_tailscale_status(payload, self._now or utcnow()),
        )
