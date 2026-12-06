"""xAI API client. OpenAI-compatible base URL, Responses API by default."""

from __future__ import annotations

from typing import Any

import httpx

from homelab_copilot.ai.parsing import extract_provider_text
from homelab_copilot.config import Settings


class GrokError(RuntimeError):
    """The API answered with an error or a body we could not read."""


class GrokClient:
    def __init__(
        self,
        settings: Settings,
        api_key: str,
        client: httpx.Client | None = None,
    ) -> None:
        self._settings = settings.ai
        self._api_key = api_key
        self._client = client

    def complete(self, system: str, user: str) -> str:
        owns = self._client is None
        client = self._client or httpx.Client(timeout=self._settings.timeout_seconds)
        try:
            url, payload = self._request(system, user)
            response = client.post(
                url,
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
            )
            try:
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                raise GrokError(f"HTTP {exc.response.status_code}") from exc
            try:
                body = response.json()
            except ValueError as exc:
                raise GrokError("response was not JSON") from exc
            if not isinstance(body, dict):
                raise GrokError("response JSON was not an object")
            try:
                return extract_provider_text(body)
            except ValueError as exc:
                raise GrokError("response did not include text") from exc
        finally:
            if owns:
                client.close()

    def _request(self, system: str, user: str) -> tuple[str, dict[str, Any]]:
        base = self._settings.base_url.rstrip("/")
        if self._settings.api == "chat":
            return (
                f"{base}/chat/completions",
                {
                    "model": self._settings.model,
                    "temperature": 0.2,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                },
            )
        return (
            f"{base}/responses",
            {
                "model": self._settings.model,
                "temperature": 0.2,
                "input": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            },
        )
