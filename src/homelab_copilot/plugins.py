"""Load third-party collectors from the homelab_copilot.collectors entry point."""

from __future__ import annotations

from collections.abc import Iterable
from importlib.metadata import EntryPoint, entry_points
from typing import Any

from homelab_copilot.collectors.base import Collector


def iter_plugin_collectors(allow: list[str] | None = None) -> list[Collector]:
    """Instantiate installed collector plugins.

    An entry point may name a Collector subclass, a Collector instance, or a
    zero-argument factory. `allow` restricts discovery to those entry-point
    names. An empty list means every installed plugin.
    """
    names = set(allow or [])
    found: list[Collector] = []
    for item in _group():
        if names and item.name not in names:
            continue
        instance = _instantiate(item.load())
        if isinstance(instance, Collector):
            found.append(instance)
    return found


def _group() -> Iterable[EntryPoint]:
    return entry_points(group="homelab_copilot.collectors")


def _instantiate(loaded: Any) -> Any:
    if isinstance(loaded, type):
        return loaded()
    if isinstance(loaded, Collector):
        return loaded
    if callable(loaded):
        return loaded()
    return loaded
