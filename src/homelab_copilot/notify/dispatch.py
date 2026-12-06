"""Notifier interface and factory."""

from __future__ import annotations

from typing import Protocol

import httpx

from homelab_copilot.config import Settings
from homelab_copilot.models import Alert
from homelab_copilot.notify.ntfy import NtfyNotifier
from homelab_copilot.notify.webhook import WebhookNotifier


class Notifier(Protocol):
    def send(self, alert: Alert) -> None:
        """Deliver one alert. Implementations must not include secrets."""


def build_notifiers(settings: Settings, client: httpx.Client | None = None) -> list[Notifier]:
    notifiers: list[Notifier] = []
    if settings.notify.ntfy.enabled:
        notifiers.append(NtfyNotifier(settings, client=client))
    if settings.notify.webhook.enabled and settings.notify.webhook.url:
        notifiers.append(WebhookNotifier(settings, client=client))
    return notifiers
