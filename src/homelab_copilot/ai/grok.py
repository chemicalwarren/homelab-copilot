"""xAI API client. OpenAI-compatible base URL, Responses API by default.

Tool calling, JSON-schema outputs, streaming, and image input follow
https://docs.x.ai/developers/model-capabilities/text/structured-outputs
https://docs.x.ai/developers/tools/streaming-and-sync
https://docs.x.ai/developers/model-capabilities/images/understanding
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import httpx

from homelab_copilot.ai.parsing import extract_provider_text
from homelab_copilot.ai.schemas import text_format
from homelab_copilot.ai.stream import deltas_and_final, iter_sse_json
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

    def respond(
        self,
        user_input: list[dict[str, Any]] | str,
        *,
        tools: list[dict[str, Any]] | None = None,
        schema_name: str | None = None,
        schema: dict[str, Any] | None = None,
        image_data_url: str | None = None,
        stream: bool = False,
    ) -> dict[str, Any]:
        """One Responses API call.

        When `stream` is true the body is read as SSE and the completed
        response object is returned, which is how tool loops stay streaming
        without dropping function calls.
        """
        payload = self._responses_payload(
            user_input,
            tools=tools,
            schema_name=schema_name,
            schema=schema,
            image_data_url=image_data_url,
            stream=stream,
        )
        if stream:
            return self._streamed(payload)
        return self._json(payload)

    def iter_events(
        self,
        user_input: list[dict[str, Any]] | str,
        *,
        tools: list[dict[str, Any]] | None = None,
        schema_name: str | None = None,
        schema: dict[str, Any] | None = None,
    ) -> Iterator[dict[str, Any]]:
        """Yield SSE events as they arrive, including text deltas."""
        payload = self._responses_payload(
            user_input,
            tools=tools,
            schema_name=schema_name,
            schema=schema,
            stream=True,
        )
        yield from self._events(payload)

    def stream_text(self, system: str, user: str) -> Iterator[str]:
        """Yield text deltas as the Responses stream arrives."""
        payload = self._responses_payload(
            [{"role": "system", "content": system}, {"role": "user", "content": user}],
            stream=True,
        )
        for event in self._events(payload):
            if str(event.get("type") or "") == "response.output_text.delta":
                chunk = str(event.get("delta") or "")
                if chunk:
                    yield chunk

    def _streamed(self, payload: dict[str, Any]) -> dict[str, Any]:
        _pieces, final = deltas_and_final(self._events(payload))
        if final is None:
            raise GrokError("stream ended without a completed response")
        return final

    def _events(self, payload: dict[str, Any]) -> Iterator[dict[str, Any]]:
        owns = self._client is None
        client = self._client or httpx.Client(timeout=self._settings.timeout_seconds)
        url = self._settings.base_url.rstrip("/") + "/responses"
        try:
            with client.stream(
                "POST",
                url,
                headers=self._headers(),
                json=payload,
            ) as response:
                try:
                    response.raise_for_status()
                except httpx.HTTPStatusError as exc:
                    raise GrokError(f"HTTP {exc.response.status_code}") from exc
                yield from iter_sse_json(response.iter_lines())
        finally:
            if owns:
                client.close()

    def _json(self, payload: dict[str, Any]) -> dict[str, Any]:
        owns = self._client is None
        client = self._client or httpx.Client(timeout=self._settings.timeout_seconds)
        url = self._settings.base_url.rstrip("/") + "/responses"
        try:
            response = client.post(url, headers=self._headers(), json=payload)
            try:
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                raise GrokError(f"HTTP {exc.response.status_code}") from exc
            body = response.json()
        finally:
            if owns:
                client.close()
        if not isinstance(body, dict):
            raise GrokError("response JSON was not an object")
        return body

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

    def _responses_payload(
        self,
        user_input: list[dict[str, Any]] | str,
        *,
        tools: list[dict[str, Any]] | None = None,
        schema_name: str | None = None,
        schema: dict[str, Any] | None = None,
        image_data_url: str | None = None,
        stream: bool = False,
    ) -> dict[str, Any]:
        if isinstance(user_input, str):
            content: list[dict[str, Any]] | str = user_input
            if image_data_url:
                content = [
                    {"type": "input_image", "image_url": image_data_url, "detail": "high"},
                    {"type": "input_text", "text": user_input},
                ]
            items: list[dict[str, Any]] = [{"role": "user", "content": content}]
        else:
            items = list(user_input)
            if image_data_url:
                items.append(
                    {
                        "role": "user",
                        "content": [
                            {"type": "input_image", "image_url": image_data_url, "detail": "high"},
                            {"type": "input_text", "text": "Diagnose this screenshot."},
                        ],
                    }
                )
        payload: dict[str, Any] = {
            "model": self._settings.model,
            "temperature": 0.2,
            "input": items,
            "store": False,
            # Docs: send encrypted reasoning back on the next turn.
            # https://docs.x.ai/developers/model-capabilities/text/best-practices
            "include": ["reasoning.encrypted_content"],
            "reasoning": {"effort": "low"},
        }
        if tools:
            payload["tools"] = tools
        if schema is not None and schema_name:
            payload["text"] = {"format": text_format(schema_name, schema)}
        if stream:
            payload["stream"] = True
        return payload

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
