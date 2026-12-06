"""homebridge-config-ui-x status, plugins, and Node.js version."""

from __future__ import annotations

import re
from typing import Any

import httpx

from homelab_copilot.collectors.base import Collector, failed, skipped
from homelab_copilot.config import HomebridgeSettings, env_value
from homelab_copilot.models import CollectorResult

_MAJOR = re.compile(r"v?(\d+)")


def parse_node_major(version: str | None) -> int | None:
    if not version:
        return None
    match = _MAJOR.search(version)
    if not match:
        return None
    return int(match.group(1))


def node_is_incompatible(major: int | None, majors: list[int]) -> bool:
    return major is not None and major in majors


def _node_version(payload: Any) -> str | None:
    if isinstance(payload, str):
        return payload
    if not isinstance(payload, dict):
        return None
    for key in ("current", "currentVersion", "version", "nodeVersion"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _plugin_rows(payload: Any) -> list[dict[str, Any]]:
    raw = payload
    if isinstance(payload, dict):
        raw = payload.get("plugins") or payload.get("data") or []
    if not isinstance(raw, list):
        return []
    rows: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or item.get("displayName") or "")
        if not name:
            continue
        installed = str(item.get("installedVersion") or item.get("version") or "")
        latest = str(item.get("latestVersion") or "")
        update = bool(item.get("updateAvailable"))
        rows.append(
            {
                "name": name,
                "installed": installed,
                "latest": latest,
                "update_available": update,
            }
        )
    return rows


def parse_homebridge(
    *,
    status_payload: dict[str, Any] | None,
    version_payload: dict[str, Any] | None,
    node_payload: Any,
    plugins_payload: Any,
    incompatible_majors: list[int],
) -> dict[str, Any]:
    status = ""
    version = ""
    if isinstance(status_payload, dict):
        status = str(status_payload.get("status") or "")
        version = str(status_payload.get("version") or status_payload.get("packageVersion") or "")
    if not version and isinstance(version_payload, dict):
        version = str(version_payload.get("version") or version_payload.get("currentVersion") or "")
    node_version = _node_version(node_payload)
    major = parse_node_major(node_version)
    plugins = _plugin_rows(plugins_payload)
    updates = [plugin["name"] for plugin in plugins if plugin["update_available"]]
    running = status.lower() == "up" if status else None
    return {
        "running": running,
        "status": status,
        "version": version,
        "node_version": node_version or "",
        "node_major": major,
        "incompatible": node_is_incompatible(major, incompatible_majors),
        "plugin_count": len(plugins),
        "plugin_updates": updates,
        "plugin_update_count": len(updates),
        "plugins": plugins,
    }


class HomebridgeCollector(Collector):
    name = "homebridge"

    def __init__(self, settings: HomebridgeSettings, client: httpx.Client | None = None) -> None:
        self.settings = settings
        self._client = client

    def collect(self) -> CollectorResult:
        owns = self._client is None
        client = self._client or httpx.Client(timeout=self.settings.timeout_seconds)
        try:
            return self._collect(client)
        except httpx.HTTPError as exc:
            return skipped(self.name, f"Homebridge UI not reachable ({exc.__class__.__name__})")
        finally:
            if owns:
                client.close()

    def _collect(self, client: httpx.Client) -> CollectorResult:
        base = self.settings.base_url.rstrip("/")
        headers: dict[str, str] = {}
        username = env_value(self.settings.username_env)
        password = env_value(self.settings.password_env)
        if username and password:
            login = client.post(
                f"{base}/api/auth/login",
                json={"username": username, "password": password},
            )
            if login.status_code in {401, 403}:
                return failed(self.name, "Homebridge UI rejected the username or password.")
            if login.status_code == 404:
                return skipped(self.name, "Homebridge UI login endpoint not found")
            login.raise_for_status()
            try:
                body = login.json()
            except ValueError:
                return failed(self.name, "Homebridge login did not return JSON")
            token = body.get("access_token") if isinstance(body, dict) else None
            if not token:
                return failed(self.name, "Homebridge login did not return an access token")
            headers["Authorization"] = f"Bearer {token}"

        status_response = client.get(f"{base}/api/status/homebridge", headers=headers)
        if status_response.status_code in {401, 403}:
            return failed(
                self.name,
                "Homebridge UI requires authentication. Set HOMEBRIDGE_USERNAME and HOMEBRIDGE_PASSWORD.",
            )
        if status_response.status_code == 404:
            return skipped(self.name, "Homebridge status endpoint not found")
        status_response.raise_for_status()
        status_payload = _json_dict(status_response)
        version_payload = _optional_json(client, f"{base}/api/status/homebridge-version", headers)
        node_payload = _optional_json(client, f"{base}/api/status/node-version", headers)
        plugins_payload = _optional_json(client, f"{base}/api/plugins", headers)
        data = parse_homebridge(
            status_payload=status_payload,
            version_payload=version_payload if isinstance(version_payload, dict) else None,
            node_payload=node_payload,
            plugins_payload=plugins_payload,
            incompatible_majors=self.settings.incompatible_node_majors,
        )
        return CollectorResult(name=self.name, ok=True, data=data)


def _json_dict(response: httpx.Response) -> dict[str, Any] | None:
    try:
        payload = response.json()
    except ValueError:
        return None
    if isinstance(payload, dict):
        return payload
    return None


def _optional_json(client: httpx.Client, url: str, headers: dict[str, str]) -> Any:
    response = client.get(url, headers=headers)
    if response.status_code != 200:
        return None
    try:
        return response.json()
    except ValueError:
        return None
