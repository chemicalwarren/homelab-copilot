"""Build the configured collector set."""

from __future__ import annotations

from homelab_copilot.collectors.apt import AptCollector
from homelab_copilot.collectors.base import Collector
from homelab_copilot.collectors.docker_ctl import DockerCollector
from homelab_copilot.collectors.homebridge import HomebridgeCollector
from homelab_copilot.collectors.pihole import PiholeCollector
from homelab_copilot.collectors.system import SystemCollector
from homelab_copilot.collectors.systemd import SystemdCollector
from homelab_copilot.collectors.tailscale import TailscaleCollector
from homelab_copilot.config import Settings
from homelab_copilot.plugins import iter_plugin_collectors


def build_collectors(settings: Settings) -> list[Collector]:
    chosen = settings.collectors
    collectors: list[Collector] = []
    if chosen.system.enabled:
        collectors.append(
            SystemCollector(
                disk_path=chosen.system.disk_path,
                cpu_sample_seconds=chosen.system.cpu_sample_seconds,
            )
        )
    if chosen.systemd.enabled:
        collectors.append(SystemdCollector(chosen.systemd.units))
    if chosen.apt.enabled:
        collectors.append(AptCollector())
    if chosen.pihole.enabled:
        collectors.append(PiholeCollector(chosen.pihole))
    if chosen.homebridge.enabled:
        collectors.append(HomebridgeCollector(chosen.homebridge))
    if chosen.tailscale.enabled:
        collectors.append(TailscaleCollector(timeout=chosen.tailscale.timeout_seconds))
    if chosen.docker.enabled:
        collectors.append(DockerCollector(timeout=chosen.docker.timeout_seconds))
    if settings.plugins.enabled:
        allowed = settings.plugins.allow or None
        collectors.extend(iter_plugin_collectors(allowed))
    return collectors
