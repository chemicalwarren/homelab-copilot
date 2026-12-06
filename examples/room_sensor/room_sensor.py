"""Example third-party collector.

Install this folder in a virtualenv to register it:

    pip install -e examples/room_sensor
"""

from __future__ import annotations

from homelab_copilot.collectors.base import Collector
from homelab_copilot.models import CollectorResult


class RoomSensorCollector(Collector):
    """Stand-in for a USB temperature sensor that this host does not have."""

    name = "room_sensor"

    def collect(self) -> CollectorResult:
        return CollectorResult(
            name=self.name,
            ok=True,
            skipped=True,
            skip_reason="example plugin: no room sensor is configured on this host",
            data={"temperature_c": None},
        )
