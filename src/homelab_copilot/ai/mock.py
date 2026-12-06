"""Deterministic offline explanations. No network and no API key."""

from __future__ import annotations

import json
import re
from typing import Any

_RULE = re.compile(r"^Rule:\s*(\S+)", re.MULTILINE)

_NODE_INCIDENT = {
    "summary": (
        "Homebridge stopped because a Node.js major upgrade broke the native "
        "addon in homebridge-camera-ffmpeg. The working fix on this host was "
        "to roll Node back to v20.18.1 and hold the nodejs package."
    ),
    "likely_causes": [
        "apt upgraded nodejs from 20.18.1 to 22.21.0, which changed NODE_MODULE_VERSION.",
        "homebridge-camera-ffmpeg ships a compiled addon that does not load on that Node ABI.",
        "Homebridge exits when a configured platform plugin fails during startup.",
    ],
    "steps": [
        "Read the Homebridge log and confirm the error mentions NODE_MODULE_VERSION or homebridge-camera-ffmpeg.",
        "Check the running Node with `node -v`. The known-good version in this incident is v20.18.1.",
        "If Node 22 is installed, roll back to the Node 20 package from the previous Debian package and restart Homebridge.",
        "Hold it so the next upgrade cannot repeat the outage: `sudo apt-mark hold nodejs`.",
        "Start Homebridge again and confirm the camera accessories republish. Only then consider a plugin release that declares Node 22 support.",
    ],
}

_NODE_HOLD = {
    "summary": (
        "nodejs is held on purpose. A move from Node 20.18.1 to Node 22.21.0 "
        "broke homebridge-camera-ffmpeg, and the package was pinned after the rollback."
    ),
    "likely_causes": [
        "The hold was added with apt-mark after the Homebridge outage.",
        "Unattended upgrades will skip nodejs until the hold is cleared.",
    ],
    "steps": [
        "Confirm the pin with `apt-mark showhold` and `node -v` (expect v20.18.1).",
        "Leave the hold in place unless homebridge-camera-ffmpeg has a release that supports the newer Node major.",
        "Before removing it, take a note of the working versions, then `sudo apt-mark unhold nodejs` only as a planned change.",
    ],
}

_CANNED: dict[str, Any] = {
    "homebridge_node_upgrade": _NODE_INCIDENT,
    "cpu_high": {
        "summary": "The CPU has been busy enough to cross the configured threshold.",
        "likely_causes": [
            "A backup, index, or package task is running.",
            "Homebridge or Pi-hole is doing a burst of work.",
            "The board is throttling and the same work takes longer.",
        ],
        "steps": [
            "Run `top` or `ps aux --sort=-%cpu` and see which process is using the cores.",
            "If it is a one-off apt or gravity update, let it finish and recheck.",
            "If a service is stuck in a loop, restart that one service rather than the whole machine.",
        ],
    },
    "memory_high": {
        "summary": "Memory use is above the threshold on a machine that has little RAM to spare.",
        "likely_causes": [
            "Node (Homebridge) and Pi-hole FTL are resident at the same time.",
            "A leak in a plugin or container is holding pages.",
            "The kernel is using cache, which is less urgent than anonymous process memory.",
        ],
        "steps": [
            "Check `free -h` and distinguish used memory from cache.",
            "Sort processes with `ps aux --sort=-%mem`.",
            "Restart the single greediest service if it is far above its usual size.",
        ],
    },
    "disk_high": {
        "summary": "The root filesystem is crossing the free-space threshold.",
        "likely_causes": [
            "Package caches, journal logs, or Homebridge recordings are growing.",
            "An old kernel or apt archive was never cleaned.",
        ],
        "steps": [
            "Run `df -h` and `sudo du -xh / --max-depth=1 | sort -h` to find the large directory.",
            "Inspect `sudo journalctl --disk-usage` before deleting anything.",
            "Clear the apt cache with `sudo apt-get clean` only after you know the disk is the real constraint.",
        ],
    },
    "temperature_high": {
        "summary": "The board temperature is high enough to risk throttling.",
        "likely_causes": [
            "The case or ambient temperature is high.",
            "A sustained CPU load is heating a Raspberry Pi with a small heatsink.",
            "The power supply is sagging, which shows up together with throttle flags.",
        ],
        "steps": [
            "Confirm with `vcgencmd measure_temp` and `vcgencmd get_throttled`.",
            "Reduce load, improve airflow, and reseat the heatsink before changing software.",
            "If get_throttled shows under-voltage, replace the power supply with one rated for the board.",
        ],
    },
    "throttled": {
        "summary": "The CPU is throttled right now, so work will run slower and hotter.",
        "likely_causes": [
            "Under-voltage from a weak power supply or cable.",
            "Thermal throttling after a sustained load.",
        ],
        "steps": [
            "Run `vcgencmd get_throttled` and decode the flags before changing services.",
            "If the under-voltage bit is set, swap the power supply and cable first.",
            "If only the thermal bit is set, improve cooling and check what is using CPU.",
        ],
    },
    "service_inactive": {
        "summary": "A systemd unit that is installed on this host is not active.",
        "likely_causes": [
            "The process crashed after a package upgrade.",
            "The unit was stopped by hand and not started again.",
            "A dependency such as the network or a config file is missing.",
        ],
        "steps": [
            "Run `systemctl status` on the unit named in the alert and read the last log lines.",
            "Follow with `journalctl -u <unit> -n 80 --no-pager`.",
            "Fix the error in the log, then `sudo systemctl start` that unit. Do not mask it to silence the alert.",
        ],
    },
    "apt_pending": {
        "summary": "A large set of apt updates is waiting.",
        "likely_causes": [
            "Unattended upgrades are disabled or stuck.",
            "A held package is blocking a wider upgrade.",
        ],
        "steps": [
            "Review `apt list --upgradable` before installing anything.",
            "Check holds with `apt-mark showhold`. Leave an intentional hold, such as nodejs, in place.",
            "Apply the rest with `sudo apt-get update && sudo apt-get upgrade` during a window when a reboot is acceptable.",
        ],
    },
    "package_held": {
        "summary": "A package is held, so apt will not upgrade it.",
        "likely_causes": [
            "Someone pinned it after a bad upgrade.",
            "The hold is leftover and no longer needed.",
        ],
        "steps": [
            "Run `apt-mark showhold` and confirm the package name matches the alert.",
            "Read the alert history before removing the hold.",
            "Clear it only with `sudo apt-mark unhold <package>` when you intend to take the upgrade.",
        ],
    },
    "pihole_blocking_off": {
        "summary": "Pi-hole is answering DNS but not blocking.",
        "likely_causes": [
            "Blocking was paused from the web UI or a timer.",
            "A client or group is set to bypass Pi-hole.",
        ],
        "steps": [
            "Check the Pi-hole UI for a disable timer.",
            "Re-enable blocking with `pihole enable` on the host, or the v6 API, once you mean to.",
            "Query a known blocked name afterwards and confirm it does not resolve.",
        ],
    },
    "pihole_gravity_stale": {
        "summary": "The blocklist database is older than the configured limit, so newly listed domains are not blocked.",
        "likely_causes": [
            "The weekly gravity cron did not run.",
            "A list download failed and the last good database was kept.",
            "The Pi-hole host was off when the timer was due.",
        ],
        "steps": [
            "Update the lists with `pihole -g` while the network is up.",
            "If that fails, read the gravity log for a refused or timed-out list URL.",
            "Confirm the age drops in the dashboard after gravity finishes. Do not delete the gravity database by hand.",
        ],
    },
    "homebridge_down": {
        "summary": "The Homebridge UI reports that the bridge is not running, so accessories will show as no response.",
        "likely_causes": [
            "A plugin threw during startup, often after a Node.js or plugin upgrade.",
            "The service crashed and systemd did not restart it.",
            "The UI and the bridge disagree because the bridge port is already taken.",
        ],
        "steps": [
            "Read `journalctl -u homebridge -n 100 --no-pager` and look for the first plugin error.",
            "Check `node -v` against the version Homebridge was last known to run.",
            "Start it again with `sudo systemctl start homebridge` only after the log points at a cause.",
        ],
    },
    "homebridge_node_incompatible": {
        "summary": "Homebridge is running a Node.js major that this install treats as incompatible.",
        "likely_causes": [
            "Node was upgraded by apt or a third-party repository.",
            "A native plugin was compiled for a different ABI.",
        ],
        "steps": [
            "Compare `node -v` with the majors listed in the Homebridge collector config.",
            "Roll back to the previous Node LTS that this bridge was using, then hold the package if apt keeps moving it.",
            "Rebuild or update native plugins only after the Node version is back on a supported major.",
        ],
    },
    "tailscale_down": {
        "summary": "The Tailscale daemon is not in the Running state, so this host may be unreachable over the tailnet.",
        "likely_causes": [
            "tailscaled is stopped.",
            "The node is logged out.",
            "A recent upgrade is waiting for `tailscale up`.",
        ],
        "steps": [
            "Run `tailscale status` and `systemctl status tailscaled`.",
            "Start the daemon if it is inactive: `sudo systemctl start tailscaled`.",
            "If status says LoggedOut, run `tailscale up` on the host. Do not paste an auth key into chat.",
        ],
    },
    "tailscale_key_expiry": {
        "summary": "This node's Tailscale key is close to expiry. When it expires, the node drops off the tailnet until it is reauthenticated.",
        "likely_causes": [
            "The tailnet policy sets a key expiry and this node has not renewed.",
            "A machine that stays on for months reaches the expiry without anyone noticing.",
        ],
        "steps": [
            "Run `tailscale status` and read the key expiry for this node.",
            "Renew it from a tailnet admin account before the date, or disable key expiry only if that is the tailnet policy.",
            "Re-check the dashboard after renewal. The days-remaining value should jump forward.",
        ],
    },
    "tailscale_peer_offline": {
        "summary": "A Tailscale peer that this node knows about is offline. That peer cannot be reached until it reconnects.",
        "likely_causes": [
            "The other device is asleep, powered off, or off the network.",
            "The peer's key expired or tailscaled is stopped on that device.",
            "A phone peer often looks offline when the app is suspended. That is expected.",
        ],
        "steps": [
            "Confirm with `tailscale status` and see whether the peer is offline or just idle.",
            "If it should be on, check that device locally. Do not remove the peer from the tailnet just because it is asleep.",
            "If the peer has been offline for days and its key expired, reauthenticate it from that device.",
        ],
    },
    "docker_unhealthy": {
        "summary": "At least one Docker container is reporting an unhealthy healthcheck.",
        "likely_causes": [
            "The process inside the container is up but its healthcheck command is failing.",
            "A dependency such as a socket or disk is missing.",
        ],
        "steps": [
            "Run `docker ps` and find the container whose status contains unhealthy.",
            "Read `docker logs --tail 80 <name>` before restarting it.",
            "Restart that container only after the log shows a cause you can fix.",
        ],
    },
}


def mock_explain(prompt: str) -> str:
    rule = _rule_id(prompt)
    lowered = prompt.lower()
    if rule == "package_held" and "nodejs" in lowered:
        return json.dumps(_NODE_HOLD)
    canned = _CANNED.get(rule or "")
    if canned is not None:
        return json.dumps(canned)
    return json.dumps(
        {
            "summary": "The offline explainer has no specialised note for this alert, so this is a direct reading of it.",
            "likely_causes": [
                "The metric in the alert crossed a rule in the YAML config.",
                "A collector reported a new value since the last quiet sample.",
            ],
            "steps": [
                "Read the alert message and compare it with the redacted snapshot.",
                "Open the collector that owns the metric and confirm the service is the one you expect.",
                "Adjust the threshold in the rules file only after you have seen a normal day of samples.",
            ],
        }
    )


def mock_chat(prompt: str) -> str:
    question, _, snapshot = prompt.partition("Redacted snapshot:")
    lowered = question.lower()
    if any(word in lowered for word in ("node", "homebridge", "plugin", "ffmpeg", "rollback")):
        return (
            "Homebridge is up on Node v20.18.1. Eight days ago apt moved nodejs to 22.21.0 and "
            "homebridge-camera-ffmpeg failed with a NODE_MODULE_VERSION mismatch. Node was rolled "
            "back to 20.18.1 and held with apt-mark. Leave that hold in place until the plugin "
            "supports the newer major. This answer came from the offline explainer and was not sent to xAI."
        )
    if any(word in lowered for word in ("pi-hole", "pihole", "gravity", "block", "ad")):
        return (
            "Pi-hole blocking is on. The gravity list is past the seven-day threshold, so newly "
            "published domains may not be blocked yet. Run `pihole -g` on the host and then recheck "
            "the gravity age. This answer came from the offline explainer and was not sent to xAI."
        )
    if any(word in lowered for word in ("tailscale", "peer", "phone", "vpn", "tailnet")):
        return (
            "Tailscale is running. The phone peer is offline, which is common when that device is "
            "asleep. The laptop peer is online, and this node's key is not near expiry. Confirm "
            "with `tailscale status` before removing any peer. This answer came from the offline "
            "explainer and was not sent to xAI."
        )
    if any(word in lowered for word in ("temp", "hot", "throttl", "cpu", "memory", "disk")):
        return (
            "The latest sample is comfortably inside the default thresholds: CPU and memory are "
            "well under 90%, disk is under 85%, and the board is not throttled. Temperature is "
            "being read from vcgencmd. This answer came from the offline explainer and was not sent to xAI."
        )
    lines = [line for line in snapshot.splitlines() if line.startswith(("system.", "- "))][:8]
    body = "\n".join(lines) if lines else "No snapshot lines were available."
    return (
        "Offline reading of the latest snapshot. Nothing was sent to xAI.\n\n"
        f"Current signals:\n{body}"
    )


def _rule_id(prompt: str) -> str | None:
    match = _RULE.search(prompt)
    if not match:
        return None
    return match.group(1)
