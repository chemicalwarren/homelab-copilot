"""Choose mock or Grok, redact first, and cache the answer."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

import httpx

from homelab_copilot.ai.grok import GrokClient, GrokError
from homelab_copilot.ai.mock import mock_chat, mock_explain
from homelab_copilot.ai.parsing import parse_explanation
from homelab_copilot.ai.prompts import (
    SYSTEM_CHAT,
    SYSTEM_EXPLAIN,
    build_context,
    chat_user,
    explain_user,
)
from homelab_copilot.ai.redact import Redactor
from homelab_copilot.config import Settings, env_value
from homelab_copilot.models import Alert, Explanation
from homelab_copilot.store import Store
from homelab_copilot.util import sha256_text, utcnow

log = logging.getLogger(__name__)


class CopilotAI:
    def __init__(
        self,
        settings: Settings,
        store: Store,
        client: httpx.Client | None = None,
    ) -> None:
        self.settings = settings
        self.store = store
        self._client = client

    @property
    def mode(self) -> str:
        if self.settings.demo or not self.settings.ai.enabled:
            return "mock"
        if self.settings.ai.provider == "mock":
            return "mock"
        if not env_value("XAI_API_KEY"):
            return "mock"
        return "grok"

    @property
    def badge(self) -> str:
        if self.mode == "grok":
            return f"Grok · {self.settings.ai.model}"
        if self.settings.demo or self.settings.ai.enabled:
            return "Mock AI"
        return "AI off"

    @property
    def notice(self) -> str:
        if self.mode == "grok":
            return ""
        if self.settings.demo:
            return "Demo mode uses the offline explainer. Nothing is sent to xAI."
        if self.settings.ai.enabled and self.settings.ai.provider == "grok":
            return "XAI_API_KEY is not set, so this stayed on the machine."
        if self.settings.ai.enabled:
            return "Mock provider. Nothing was sent to xAI."
        return "AI is off. This explanation stayed on this machine."

    def explain(self, alert: Alert, metrics: dict[str, Any], alerts: list[Alert]) -> Explanation:
        safe_user = Redactor().redact(explain_user(alert, build_context(metrics, alerts)))
        cached = self._cached("explain", safe_user)
        if cached is not None:
            text = str(cached.get("text") or "")
            return parse_explanation(
                text,
                source=self.mode,
                model=self._model_name(),
                cached=True,
                notice=self.notice,
            )
        generated = self._generate(SYSTEM_EXPLAIN, safe_user, mock_explain)
        if generated is None:
            return Explanation(
                summary="Grok could not be reached. The alert is still recorded locally.",
                likely_causes=["The API key, network path, or model name was rejected."],
                steps=[
                    "Confirm XAI_API_KEY is set in the service environment and not in the YAML file.",
                    "Check outbound HTTPS to the configured base URL.",
                    "Set ai.provider to mock to keep explanations fully offline.",
                ],
                source="grok",
                model=self.settings.ai.model,
                cached=False,
                notice=self.notice,
            )
        self._store("explain", safe_user, generated)
        return parse_explanation(
            generated,
            source=self.mode,
            model=self._model_name(),
            cached=False,
            notice=self.notice,
        )

    def chat(self, question: str, metrics: dict[str, Any], alerts: list[Alert]) -> str:
        safe_user = Redactor().redact(chat_user(question, build_context(metrics, alerts)))
        cached = self._cached("chat", safe_user)
        if cached is not None:
            return str(cached.get("text") or "")
        text = self._generate(SYSTEM_CHAT, safe_user, mock_chat)
        if text is None:
            return (
                "Grok could not be reached. Nothing else was sent. Check the API key and try again."
            )
        self._store("chat", safe_user, text)
        return text

    def _model_name(self) -> str:
        if self.mode == "grok":
            return self.settings.ai.model
        return "mock"

    def _cached(self, kind: str, prompt: str) -> dict[str, Any] | None:
        return self.store.get_cache(
            self._key(kind, prompt), self.settings.ai.cache_ttl_seconds, utcnow()
        )

    def _store(self, kind: str, prompt: str, text: str) -> None:
        self.store.put_cache(self._key(kind, prompt), kind, {"text": text}, utcnow())

    def _key(self, kind: str, prompt: str) -> str:
        return sha256_text(f"{kind}\n{self._model_name()}\n{prompt}")

    def _generate(self, system: str, safe_user: str, offline: Callable[[str], str]) -> str | None:
        if self.mode != "grok":
            return str(offline(safe_user))
        api_key = env_value("XAI_API_KEY")
        if not api_key:
            return str(offline(safe_user))
        client = GrokClient(self.settings, api_key, self._client)
        try:
            return client.complete(system, safe_user)
        except (GrokError, httpx.HTTPError) as exc:
            log.warning("grok request failed: %s", exc.__class__.__name__)
            return None
