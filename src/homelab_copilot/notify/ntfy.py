"""ntfy.sh-compatible notifications."""

from __future__ import annotations

import httpx

from homelab_copilot.ai.redact import Redactor
from homelab_copilot.config import Settings, env_value
from homelab_copilot.models import Alert

_PRIORITY = {"info": "3", "warning": "4", "critical": "5"}
_TAGS = {"info": "information_source", "warning": "warning", "critical": "rotating_light"}


class NtfyNotifier:
    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        self._settings = settings
        self._client = client

    def send(self, alert: Alert) -> None:
        redactor = Redactor()
        title = redactor.redact(alert.title)
        message = redactor.redact(alert.message)
        topic = self._settings.notify.ntfy.topic.strip().strip("/")
        base = self._settings.notify.ntfy.base_url.rstrip("/")
        headers = {
            "Title": title[:250],
            "Priority": _PRIORITY.get(alert.severity, "3"),
            "Tags": _TAGS.get(alert.severity, "information_source"),
        }
        token = env_value(self._settings.notify.ntfy.token_env)
        if token:
            headers["Authorization"] = f"Bearer {token}"
        public = self._settings.server.public_url.strip()
        if public:
            headers["Click"] = public
        owns = self._client is None
        client = self._client or httpx.Client(timeout=10.0)
        try:
            response = client.post(
                f"{base}/{topic}", headers=headers, content=message.encode("utf-8")
            )
            response.raise_for_status()
        finally:
            if owns:
                client.close()
