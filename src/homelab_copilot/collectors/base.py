"""Collector interface and process helper."""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from typing import Any

from homelab_copilot.models import CollectorResult


class Collector:
    """A collector returns one result and must not raise for a missing service."""

    name: str = "collector"

    def collect(self) -> CollectorResult:
        raise NotImplementedError


def skipped(name: str, reason: str) -> CollectorResult:
    return CollectorResult(name=name, ok=True, skipped=True, skip_reason=reason)


def failed(name: str, error: str, data: dict[str, Any] | None = None) -> CollectorResult:
    return CollectorResult(name=name, ok=False, error=error, data=data or {})


CommandRunner = Callable[[list[str], float], subprocess.CompletedProcess[str] | None]


def run_command(argv: list[str], timeout: float = 5.0) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return None


def command_missing(proc: subprocess.CompletedProcess[str] | None) -> bool:
    return proc is None or proc.returncode == 127


def promote_metrics(results: dict[str, CollectorResult]) -> dict[str, Any]:
    """Flatten collector payloads into rule-friendly scalar metrics."""
    metrics: dict[str, Any] = {}
    for name, result in results.items():
        metrics[f"{name}.available"] = bool(result.ok and not result.skipped)
        metrics[f"{name}.skipped"] = result.skipped
        if not result.ok or result.skipped:
            continue
        _promote(name, result.data, metrics)
    return metrics


def _promote(prefix: str, data: dict[str, Any], metrics: dict[str, Any]) -> None:
    for key, value in data.items():
        path = f"{prefix}.{key}"
        if isinstance(value, dict):
            _promote(path, value, metrics)
            continue
        if isinstance(value, list):
            if all(not isinstance(item, (dict, list)) for item in value):
                metrics[path] = value
            continue
        if isinstance(value, (str, int, float, bool)) or value is None:
            metrics[path] = value
