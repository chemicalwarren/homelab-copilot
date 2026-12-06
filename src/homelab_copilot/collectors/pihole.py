"""Pi-hole v6 REST API, with a v5 admin API fallback."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx

from homelab_copilot.collectors.base import Collector, failed, skipped
from homelab_copilot.config import PiholeSettings, env_value
from homelab_copilot.models import CollectorResult
from homelab_copilot.util import as_dict, utcnow


def normalize_pihole_base(url: str) -> str:
    base = url.rstrip("/")
    if base.endswith("/admin"):
        base = base[: -len("/admin")]
    return base


def gravity_age_hours(last_update: Any, now: datetime) -> float | None:
    if not isinstance(last_update, (int, float)) or last_update <= 0:
        return None
    return round((now.timestamp() - float(last_update)) / 3600, 1)


def _as_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _as_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return round(float(value), 1)
    except (TypeError, ValueError):
        return None


def parse_v6(
    summary: dict[str, Any], blocking: dict[str, Any] | None, now: datetime
) -> dict[str, Any]:
    queries = as_dict(summary.get("queries"))
    gravity = as_dict(summary.get("gravity"))
    clients = as_dict(summary.get("clients"))
    last_update = gravity.get("last_update")
    blocking_state: bool | None = None
    if isinstance(blocking, dict):
        raw = blocking.get("blocking")
        if isinstance(raw, str):
            blocking_state = raw.lower() in {"enabled", "on", "true"}
        elif isinstance(raw, bool):
            blocking_state = raw
    return {
        "api": "v6",
        "blocking": blocking_state,
        "queries_total": _as_int(queries.get("total")),
        "queries_blocked": _as_int(queries.get("blocked")),
        "blocked_percent": _as_float(queries.get("percent_blocked")),
        "gravity_domains": _as_int(gravity.get("domains_being_blocked")),
        "gravity_last_update": last_update if isinstance(last_update, (int, float)) else None,
        "gravity_age_hours": gravity_age_hours(last_update, now),
        "clients_active": _as_int(clients.get("active")),
    }


def parse_v5(payload: dict[str, Any], now: datetime) -> dict[str, Any]:
    status = str(payload.get("status") or "").lower()
    blocking = status == "enabled" if status else None
    gravity = payload.get("gravity_last_updated")
    absolute = gravity.get("absolute") if isinstance(gravity, dict) else None
    return {
        "api": "v5",
        "blocking": blocking,
        "queries_total": _as_int(payload.get("dns_queries_today")),
        "queries_blocked": _as_int(payload.get("ads_blocked_today")),
        "blocked_percent": _as_float(payload.get("ads_percentage_today")),
        "gravity_domains": _as_int(payload.get("domains_being_blocked")),
        "gravity_last_update": absolute if isinstance(absolute, (int, float)) else None,
        "gravity_age_hours": gravity_age_hours(absolute, now),
        "clients_active": _as_int(payload.get("unique_clients")),
    }


class PiholeCollector(Collector):
    name = "pihole"

    def __init__(
        self,
        settings: PiholeSettings,
        client: httpx.Client | None = None,
        *,
        now: datetime | None = None,
    ) -> None:
        self.settings = settings
        self._client = client
        self._now = now

    def collect(self) -> CollectorResult:
        owns = self._client is None
        client = self._client or httpx.Client(timeout=self.settings.timeout_seconds)
        try:
            return self._collect(client)
        except httpx.HTTPError as exc:
            return skipped(self.name, f"Pi-hole API not reachable ({exc.__class__.__name__})")
        finally:
            if owns:
                client.close()

    def _collect(self, client: httpx.Client) -> CollectorResult:
        base = normalize_pihole_base(self.settings.base_url)
        password = env_value(self.settings.password_env)
        token = env_value(self.settings.token_env)
        now = self._now or utcnow()
        v6 = self._try_v6(client, base, password, now)
        if isinstance(v6, dict):
            return CollectorResult(name=self.name, ok=True, data=v6)
        if v6 == "auth":
            if token:
                parsed = self._try_v5(client, base, token, now)
                if isinstance(parsed, dict):
                    return CollectorResult(name=self.name, ok=True, data=parsed)
            return failed(
                self.name,
                "Pi-hole rejected authentication. Set PIHOLE_PASSWORD (v6) or PIHOLE_API_TOKEN (v5).",
            )
        parsed = self._try_v5(client, base, token, now)
        if isinstance(parsed, dict):
            return CollectorResult(name=self.name, ok=True, data=parsed)
        return failed(self.name, "Pi-hole API did not return a v6 or v5 summary")

    def _try_v6(
        self,
        client: httpx.Client,
        base: str,
        password: str | None,
        now: datetime,
    ) -> dict[str, Any] | str | None:
        body = {"password": password} if password else {}
        response = client.post(f"{base}/api/auth", json=body)
        if response.status_code == 404:
            return None
        if response.status_code in {401, 403}:
            return "auth"
        if response.status_code >= 400:
            return None
        try:
            payload = response.json()
        except ValueError:
            return None
        session = payload.get("session") if isinstance(payload, dict) else None
        if not isinstance(session, dict) or not session.get("valid") or not session.get("sid"):
            return "auth"
        headers = {"sid": str(session["sid"]), "X-FTL-SID": str(session["sid"])}
        summary_response = client.get(f"{base}/api/stats/summary", headers=headers)
        summary_response.raise_for_status()
        summary = summary_response.json()
        if not isinstance(summary, dict):
            return None
        blocking_payload: dict[str, Any] | None = None
        blocking_response = client.get(f"{base}/api/dns/blocking", headers=headers)
        if blocking_response.status_code == 200:
            parsed_blocking = blocking_response.json()
            if isinstance(parsed_blocking, dict):
                blocking_payload = parsed_blocking
        return parse_v6(summary, blocking_payload, now)

    def _try_v5(
        self,
        client: httpx.Client,
        base: str,
        token: str | None,
        now: datetime,
    ) -> dict[str, Any] | None:
        params = {"summaryRaw": "1"}
        if token:
            params["auth"] = token
        response = client.get(f"{base}/admin/api.php", params=params)
        if response.status_code == 404:
            return None
        if response.status_code in {401, 403}:
            return None
        response.raise_for_status()
        try:
            payload = response.json()
        except ValueError:
            return None
        if not isinstance(payload, dict) or (
            "dns_queries_today" not in payload and "status" not in payload
        ):
            return None
        return parse_v5(payload, now)
