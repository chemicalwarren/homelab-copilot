"""Reference incident: a Node.js major upgrade broke Homebridge, then was pinned."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from homelab_copilot.collectors.base import Collector, promote_metrics
from homelab_copilot.collectors.static import StaticCollector
from homelab_copilot.models import Alert, CollectorResult, Snapshot
from homelab_copilot.store import Store
from homelab_copilot.util import utcnow

GRAVITY_AGE_HOURS = 218.4
NODE_GOOD = "v20.18.1"
NODE_BAD = "22.21.0"
PLUGIN = "homebridge-camera-ffmpeg"


def demo_collectors(now: datetime | None = None) -> list[Collector]:
    moment = now or utcnow()
    payloads = demo_payloads(moment)
    collectors: list[Collector] = []
    for name, data in payloads.items():
        if name == "docker":
            collectors.append(
                StaticCollector("docker", skipped_reason="Docker is not used on this Pi")
            )
            continue
        collectors.append(StaticCollector(name, data))
    return collectors


def demo_payloads(now: datetime) -> dict[str, dict[str, Any]]:
    pending = [
        "ca-certificates",
        "curl",
        "libssl3",
        "python3",
        "python3-minimal",
        "raspberrypi-sys-mods",
        "tzdata",
        "wget",
        "bash",
        "ncurses-base",
        "libpam-systemd",
        "systemd",
        "udev",
        "libc6",
    ]
    return {
        "system": {
            "hostname": "pi",
            "os_name": "Debian GNU/Linux 12 (bookworm)",
            "kernel": "6.12.0",
            "arch": "aarch64",
            "model": "Raspberry Pi 5",
            "primary_ip": "192.168.1.10",
            "cpu_percent": 18.2,
            "cpu_count": 4,
            "memory_percent": 41.0,
            "memory_used_mb": 3302.4,
            "memory_total_mb": 8054.6,
            "disk_percent": 62.4,
            "disk_used_gb": 18.11,
            "disk_total_gb": 29.02,
            "disk_path": "/",
            "load_1": 0.42,
            "load_5": 0.38,
            "load_15": 0.31,
            "uptime_seconds": 14 * 86400 + 3 * 3600,
            "temperature_c": 51.8,
            "temperature_source": "vcgencmd",
            "throttled": False,
            "throttle_hex": "0x0",
            "throttle_flags": [],
        },
        "systemd": {
            "units": [
                _unit("pihole-FTL.service"),
                _unit("homebridge.service"),
                _unit("tailscaled.service"),
            ],
            "tracked": 3,
            "installed_count": 3,
            "active_count": 3,
            "inactive_units": [],
        },
        "apt": {
            "pending": pending,
            "pending_count": len(pending),
            "held": ["nodejs"],
            "held_count": 1,
            "held_error": "",
        },
        "pihole": {
            "api": "v6",
            "blocking": True,
            "queries_total": 8420,
            "queries_blocked": 1971,
            "blocked_percent": 23.4,
            "gravity_domains": 312440,
            "gravity_last_update": int(now.timestamp() - GRAVITY_AGE_HOURS * 3600),
            "gravity_age_hours": GRAVITY_AGE_HOURS,
            "clients_active": 4,
        },
        "homebridge": {
            "running": True,
            "status": "up",
            "version": "1.8.4",
            "node_version": NODE_GOOD,
            "node_major": 20,
            "incompatible": False,
            "plugin_count": 3,
            "plugin_updates": [],
            "plugin_update_count": 0,
            "plugins": [
                {
                    "name": "homebridge",
                    "installed": "1.8.4",
                    "latest": "1.8.4",
                    "update_available": False,
                },
                {
                    "name": "homebridge-config-ui-x",
                    "installed": "5.5.0",
                    "latest": "5.5.0",
                    "update_available": False,
                },
                {
                    "name": PLUGIN,
                    "installed": "3.1.4",
                    "latest": "3.1.4",
                    "update_available": False,
                },
            ],
        },
        "tailscale": {
            "backend_state": "Running",
            "self_online": True,
            "self_name": "pi",
            "dns_name": "pi.example-tailnet.ts.net",
            "self_ip": "100.64.0.1",
            "key_expiry_days": 142.0,
            "peer_count": 2,
            "peers_online": 1,
            "offline_peers": ["phone"],
            "peers": [
                {
                    "name": "laptop",
                    "online": True,
                    "os": "linux",
                    "ip": "100.64.0.2",
                    "dns_name": "laptop.example-tailnet.ts.net",
                    "key_expiry_days": 142.0,
                },
                {
                    "name": "phone",
                    "online": False,
                    "os": "iOS",
                    "ip": "100.64.0.3",
                    "dns_name": "phone.example-tailnet.ts.net",
                    "key_expiry_days": 88.0,
                },
            ],
        },
        "docker": {},
    }


def story(now: datetime | None = None) -> dict[str, Any]:
    moment = now or utcnow()
    started = moment - timedelta(days=8)
    restored = started + timedelta(minutes=26)
    return {
        "kicker": "Reference incident",
        "title": "Node.js 22 broke a Homebridge plugin, then was rolled back and pinned",
        "summary": (
            "apt upgraded Node.js from 20.18.1 to 22.21.0. homebridge-camera-ffmpeg "
            "failed to load with a NODE_MODULE_VERSION mismatch, and Homebridge stopped "
            "publishing accessories. Node was rolled back to 20.18.1 and held with "
            "apt-mark so the next unattended upgrade cannot repeat it."
        ),
        "timeline": [
            {
                "at": started,
                "when": "8 days ago",
                "label": "apt upgraded nodejs 20.18.1 → 22.21.0",
            },
            {
                "at": started + timedelta(minutes=2),
                "when": "+2 min",
                "label": "homebridge-camera-ffmpeg failed: NODE_MODULE_VERSION mismatch",
            },
            {
                "at": restored,
                "when": "+26 min",
                "label": "nodejs rolled back to 20.18.1 and marked held",
            },
            {
                "at": moment,
                "when": "now",
                "label": "Homebridge is up on Node v20.18.1. The hold is still in place.",
            },
        ],
    }


def seed_demo_history(store: Store, now: datetime | None = None) -> None:
    moment = now or utcnow()
    fingerprint = "homebridge_node_upgrade:nodejs"
    if store.fingerprint_exists(fingerprint):
        return
    started = moment - timedelta(days=8)
    restored = started + timedelta(minutes=26)
    alert = Alert(
        fingerprint=fingerprint,
        rule_id="homebridge_node_upgrade",
        severity="critical",
        status="resolved",
        title="Homebridge failed after a Node.js major upgrade",
        message=(
            "homebridge-camera-ffmpeg failed to load after nodejs moved from "
            "20.18.1 to 22.21.0 (NODE_MODULE_VERSION mismatch)."
        ),
        subject="nodejs",
        context={
            "from": "20.18.1",
            "to": NODE_BAD,
            "plugin": PLUGIN,
            "rolled_back_to": "20.18.1",
        },
        first_seen=started,
        last_seen=restored,
        resolved_at=restored,
        occurrences=4,
        last_notified=started,
        cooldown_seconds=300,
    )
    store.insert_history(
        alert,
        [
            ("opened", started, alert.message),
            ("notified", started, alert.message),
            (
                "resolved",
                restored,
                "Rolled nodejs back to 20.18.1 and held the package with apt-mark.",
            ),
        ],
    )
    _seed_demo_snapshots(store, moment)


def _seed_demo_snapshots(store: Store, now: datetime) -> None:
    """Give the dashboard a few hours of host metrics for the sparklines."""
    if store.latest_snapshot_payload() is not None:
        return
    cpu = [12.0, 14.5, 18.0, 22.4, 19.1, 16.8, 31.2, 27.0, 21.5, 18.6, 17.2, 24.0]
    memory = [38.0, 38.4, 39.1, 40.0, 40.6, 41.2, 42.0, 41.5, 40.8, 41.0, 40.4, 41.0]
    disk = [62.1, 62.1, 62.2, 62.2, 62.3, 62.3, 62.3, 62.4, 62.4, 62.4, 62.4, 62.4]
    temp = [48.2, 48.8, 49.5, 50.1, 51.0, 52.4, 53.1, 52.0, 51.2, 50.6, 51.4, 51.8]
    steps = len(cpu)
    for index in range(steps):
        at = now - timedelta(minutes=10 * (steps - index))
        payload = demo_payloads(at)
        payload["system"] = dict(payload["system"])
        payload["system"]["cpu_percent"] = cpu[index]
        payload["system"]["memory_percent"] = memory[index]
        payload["system"]["disk_percent"] = disk[index]
        payload["system"]["temperature_c"] = temp[index]
        results = {
            name: CollectorResult(name=name, ok=True, data=data, collected_at=at)
            for name, data in payload.items()
            if name != "docker"
        }
        results["docker"] = CollectorResult(
            name="docker",
            ok=True,
            skipped=True,
            skip_reason="Docker is not used on this Pi",
            collected_at=at,
        )
        store.save_snapshot(
            Snapshot(collected_at=at, results=results, metrics=promote_metrics(results))
        )


def _unit(unit_id: str) -> dict[str, object]:
    return {
        "id": unit_id,
        "load_state": "loaded",
        "active_state": "active",
        "sub_state": "running",
        "unit_file_state": "enabled",
        "installed": True,
        "active": True,
    }
