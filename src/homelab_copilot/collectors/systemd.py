"""systemd unit status via systemctl show."""

from __future__ import annotations

from homelab_copilot.collectors.base import (
    Collector,
    CommandRunner,
    command_missing,
    run_command,
    skipped,
)
from homelab_copilot.models import CollectorResult


def parse_systemctl_show(text: str) -> list[dict[str, str | bool]]:
    blocks: list[dict[str, str]] = []
    current: dict[str, str] = {}
    for line in text.splitlines():
        if not line.strip():
            if current:
                blocks.append(current)
                current = {}
            continue
        if "=" in line:
            key, value = line.split("=", 1)
            current[key] = value
    if current:
        blocks.append(current)

    units: list[dict[str, str | bool]] = []
    for block in blocks:
        load = block.get("LoadState", "")
        active = block.get("ActiveState", "")
        units.append(
            {
                "id": block.get("Id", ""),
                "load_state": load,
                "active_state": active,
                "sub_state": block.get("SubState", ""),
                "unit_file_state": block.get("UnitFileState", ""),
                "installed": load == "loaded",
                "active": active == "active",
            }
        )
    return units


class SystemdCollector(Collector):
    name = "systemd"

    def __init__(self, units: list[str], runner: CommandRunner | None = None) -> None:
        self._units = units
        self._run = runner or run_command

    def collect(self) -> CollectorResult:
        if not self._units:
            return skipped(self.name, "no units configured")
        proc = self._run(
            [
                "systemctl",
                "show",
                *self._units,
                "--property=Id,ActiveState,SubState,UnitFileState,LoadState",
            ],
            5.0,
        )
        if command_missing(proc):
            return skipped(self.name, "systemctl not found")
        assert proc is not None
        if proc.returncode != 0 and not proc.stdout.strip():
            detail = proc.stderr.strip() or f"systemctl exited {proc.returncode}"
            return CollectorResult(name=self.name, ok=False, error=detail)
        units = parse_systemctl_show(proc.stdout)
        installed = [unit for unit in units if unit["installed"]]
        inactive = [str(unit["id"]) for unit in installed if not unit["active"]]
        active_count = sum(1 for unit in installed if unit["active"])
        return CollectorResult(
            name=self.name,
            ok=True,
            data={
                "units": units,
                "tracked": len(self._units),
                "installed_count": len(installed),
                "active_count": active_count,
                "inactive_units": inactive,
            },
        )
