"""Quiet-hours window for outbound notifications."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from homelab_copilot.config import QuietHoursSettings
from homelab_copilot.models import Alert


def parse_hhmm(value: str) -> int:
    parts = value.split(":")
    if len(parts) != 2:
        raise ValueError(f"quiet hours time must be HH:MM, got {value!r}")
    try:
        hour = int(parts[0])
        minute = int(parts[1])
    except ValueError as exc:
        raise ValueError(f"quiet hours time must be HH:MM, got {value!r}") from exc
    if hour < 0 or hour > 23 or minute < 0 or minute > 59:
        raise ValueError(f"quiet hours time must be HH:MM, got {value!r}")
    return hour * 60 + minute


def in_quiet_hours(settings: QuietHoursSettings, now: datetime) -> bool:
    if not settings.enabled:
        return False
    try:
        zone = ZoneInfo(settings.timezone)
    except ZoneInfoNotFoundError:
        return False
    local = now.astimezone(zone)
    current = local.hour * 60 + local.minute
    start = parse_hhmm(settings.start)
    end = parse_hhmm(settings.end)
    if start == end:
        return True
    if start < end:
        return start <= current < end
    return current >= start or current < end


def should_suppress(settings: QuietHoursSettings, alert: Alert, now: datetime) -> bool:
    if not in_quiet_hours(settings, now):
        return False
    return not (alert.severity == "critical" and settings.allow_critical)
