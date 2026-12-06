"""Pending apt upgrades and held packages."""

from __future__ import annotations

from homelab_copilot.collectors.base import (
    Collector,
    CommandRunner,
    command_missing,
    run_command,
    skipped,
)
from homelab_copilot.models import CollectorResult


def parse_upgradable(text: str) -> list[str]:
    packages: list[str] = []
    for line in text.splitlines():
        lowered = line.lower()
        if "/" not in line or "upgradable" not in lowered:
            continue
        name = line.split("/", 1)[0].strip()
        if name and name.lower() != "listing...":
            packages.append(name)
    return packages


def parse_held(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]


class AptCollector(Collector):
    name = "apt"

    def __init__(self, runner: CommandRunner | None = None) -> None:
        self._run = runner or run_command

    def collect(self) -> CollectorResult:
        listing = self._run(["apt", "list", "--upgradable"], 20.0)
        if command_missing(listing):
            return skipped(self.name, "apt not found")
        assert listing is not None
        held = self._run(["apt-mark", "showhold"], 10.0)
        if command_missing(held):
            held_packages: list[str] = []
            held_error = "apt-mark not found"
        else:
            assert held is not None
            held_packages = parse_held(held.stdout)
            held_error = ""
        pending = parse_upgradable(listing.stdout)
        data = {
            "pending": pending,
            "pending_count": len(pending),
            "held": held_packages,
            "held_count": len(held_packages),
            "held_error": held_error,
        }
        if listing.returncode != 0 and not pending:
            detail = listing.stderr.strip() or f"apt exited {listing.returncode}"
            return CollectorResult(name=self.name, ok=False, error=detail, data=data)
        return CollectorResult(name=self.name, ok=True, data=data)
