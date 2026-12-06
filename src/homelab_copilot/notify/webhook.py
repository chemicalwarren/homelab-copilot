"""Generic JSON webhook."""

from __future__ import annotations

import httpx

from homelab_copilot.ai.redact import Redactor
from homelab_copilot.config import Settings, env_value
from homelab_copilot.models import Alert
from homelab_copilot.util import isoformat


class WebhookNotifier:
    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        self._settings = settings
        self._client = client

    def send(self, alert: Alert) -> None:
        redactor = Redactor()
        payload = {
            "source": "homelab-copilot",
            "id": alert.id,
            "rule_id": alert.rule_id,
            "severity": alert.severity,
            "title": redactor.redact(alert.title),
            "message": redactor.redact(alert.message),
            "subject": redactor.redact(alert.subject),
            "first_seen": isoformat(alert.first_seen),
            "occurrences": alert.occurrences,
        }
        headers = {"Content-Type": "application/json"}
        token = env_value(self._settings.notify.webhook.token_env)
        if token:
            headers["Authorization"] = f"Bearer {token}"
        owns = self._client is None
        client = self._client or httpx.Client(timeout=10.0)
        try:
            response = client.post(self._settings.notify.webhook.url, headers=headers, json=payload)
            response.raise_for_status()
        finally:
            if owns:
                client.close()
