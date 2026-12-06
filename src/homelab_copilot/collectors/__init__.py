"""Pluggable health collectors."""

from homelab_copilot.collectors.base import Collector, CollectorResult, skipped
from homelab_copilot.collectors.registry import build_collectors

__all__ = ["Collector", "CollectorResult", "build_collectors", "skipped"]
