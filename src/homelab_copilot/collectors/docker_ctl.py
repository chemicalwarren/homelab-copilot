"""Optional Docker container status via the docker CLI."""

from __future__ import annotations

import json
from typing import Any

from homelab_copilot.collectors.base import (
    Collector,
    CommandRunner,
    command_missing,
    run_command,
    skipped,
)
from homelab_copilot.models import CollectorResult


def parse_docker_ps(text: str) -> dict[str, Any]:
    containers: list[dict[str, object]] = []
    running = 0
    unhealthy = 0
    stopped = 0
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            item = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if not isinstance(item, dict):
            continue
        state = str(item.get("State") or "")
        status = str(item.get("Status") or "")
        name = str(item.get("Names") or item.get("Name") or "")
        is_unhealthy = "unhealthy" in status.lower() or "unhealthy" in state.lower()
        is_running = state.lower() == "running" or status.lower().startswith("up ")
        if is_unhealthy:
            unhealthy += 1
        if is_running:
            running += 1
        else:
            stopped += 1
        containers.append(
            {
                "name": name,
                "image": str(item.get("Image") or ""),
                "state": state,
                "status": status,
                "unhealthy": is_unhealthy,
            }
        )
    return {
        "containers": containers,
        "running_count": running,
        "unhealthy_count": unhealthy,
        "stopped_count": stopped,
        "total_count": len(containers),
    }


class DockerCollector(Collector):
    name = "docker"

    def __init__(self, runner: CommandRunner | None = None, *, timeout: float = 5.0) -> None:
        self._run = runner or run_command
        self._timeout = timeout

    def collect(self) -> CollectorResult:
        proc = self._run(["docker", "ps", "-a", "--format", "{{json .}}"], self._timeout)
        if command_missing(proc):
            return skipped(self.name, "docker command not found")
        assert proc is not None
        if proc.returncode != 0:
            detail = proc.stderr.strip() or f"docker exited {proc.returncode}"
            return CollectorResult(name=self.name, ok=False, error=detail)
        data = parse_docker_ps(proc.stdout)
        return CollectorResult(name=self.name, ok=True, data=data)
