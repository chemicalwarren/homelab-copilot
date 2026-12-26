"""YAML configuration."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator


def env_value(name: str) -> str | None:
    value = os.environ.get(name, "").strip()
    return value or None


class ServerSettings(BaseModel):
    host: str = "127.0.0.1"
    port: int = 8787
    public_url: str = ""


class DatabaseSettings(BaseModel):
    path: str = "homelab-copilot.db"
    retention_days: int = 14


class SystemCollectorSettings(BaseModel):
    enabled: bool = True
    disk_path: str = "/"
    cpu_sample_seconds: float = 0.1


class SystemdCollectorSettings(BaseModel):
    enabled: bool = True
    units: list[str] = Field(
        default_factory=lambda: [
            "pihole-FTL.service",
            "homebridge.service",
            "tailscaled.service",
        ]
    )


class AptCollectorSettings(BaseModel):
    enabled: bool = True


class PiholeSettings(BaseModel):
    enabled: bool = True
    base_url: str = "http://127.0.0.1"
    password_env: str = "PIHOLE_PASSWORD"
    token_env: str = "PIHOLE_API_TOKEN"
    timeout_seconds: float = 5.0


class HomebridgeSettings(BaseModel):
    enabled: bool = True
    base_url: str = "http://127.0.0.1:8581"
    username_env: str = "HOMEBRIDGE_USERNAME"
    password_env: str = "HOMEBRIDGE_PASSWORD"
    timeout_seconds: float = 5.0
    incompatible_node_majors: list[int] = Field(default_factory=lambda: [16, 17, 19, 21, 23, 25])


class TailscaleSettings(BaseModel):
    enabled: bool = True
    timeout_seconds: float = 5.0


class DockerSettings(BaseModel):
    enabled: bool = False
    timeout_seconds: float = 5.0


class CollectorsSettings(BaseModel):
    system: SystemCollectorSettings = Field(default_factory=SystemCollectorSettings)
    systemd: SystemdCollectorSettings = Field(default_factory=SystemdCollectorSettings)
    apt: AptCollectorSettings = Field(default_factory=AptCollectorSettings)
    pihole: PiholeSettings = Field(default_factory=PiholeSettings)
    homebridge: HomebridgeSettings = Field(default_factory=HomebridgeSettings)
    tailscale: TailscaleSettings = Field(default_factory=TailscaleSettings)
    docker: DockerSettings = Field(default_factory=DockerSettings)


class AISettings(BaseModel):
    enabled: bool = False
    provider: Literal["grok", "mock"] = "mock"
    api: Literal["responses", "chat"] = "responses"
    model: str = "grok-4.7"
    base_url: str = "https://api.x.ai/v1"
    cache_ttl_seconds: int = 3600
    timeout_seconds: float = 60.0


class NtfySettings(BaseModel):
    enabled: bool = False
    base_url: str = "https://ntfy.sh"
    topic: str = "homelab-copilot"
    token_env: str = "NTFY_TOKEN"


class WebhookSettings(BaseModel):
    enabled: bool = False
    url: str = ""
    token_env: str = "HOMELAB_WEBHOOK_TOKEN"


class QuietHoursSettings(BaseModel):
    enabled: bool = False
    start: str = "22:00"
    end: str = "07:00"
    timezone: str = "UTC"
    allow_critical: bool = True

    @field_validator("start", "end")
    @classmethod
    def _hhmm(cls, value: str) -> str:
        parts = value.split(":")
        if len(parts) != 2:
            raise ValueError("quiet hours must be HH:MM")
        hour = int(parts[0])
        minute = int(parts[1])
        if hour < 0 or hour > 23 or minute < 0 or minute > 59:
            raise ValueError("quiet hours must be HH:MM")
        return f"{hour:02d}:{minute:02d}"

    @field_validator("timezone")
    @classmethod
    def _timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"unknown timezone {value!r}") from exc
        return value


class NotifySettings(BaseModel):
    ntfy: NtfySettings = Field(default_factory=NtfySettings)
    webhook: WebhookSettings = Field(default_factory=WebhookSettings)
    quiet_hours: QuietHoursSettings = Field(default_factory=QuietHoursSettings)


class PluginSettings(BaseModel):
    """Third-party collectors discovered via the homelab_copilot.collectors entry point."""

    enabled: bool = True
    allow: list[str] = Field(default_factory=list)


class Settings(BaseModel):
    model_config = ConfigDict(extra="ignore")

    server: ServerSettings = Field(default_factory=ServerSettings)
    database: DatabaseSettings = Field(default_factory=DatabaseSettings)
    collectors: CollectorsSettings = Field(default_factory=CollectorsSettings)
    rules_file: str | None = None
    ai: AISettings = Field(default_factory=AISettings)
    notify: NotifySettings = Field(default_factory=NotifySettings)
    plugins: PluginSettings = Field(default_factory=PluginSettings)
    poll_interval_seconds: int = 60
    demo: bool = False
    auth_token_env: str = "HOMELAB_AUTH_TOKEN"


def load_settings(path: Path | None) -> Settings:
    raw: dict[str, Any] = {}
    if path is not None:
        if not path.is_file():
            raise FileNotFoundError(path)
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        if loaded is None:
            loaded = {}
        if not isinstance(loaded, dict):
            raise ValueError("config root must be a mapping")
        raw = loaded
    settings = Settings.model_validate(raw)
    updates: dict[str, Any] = {}
    host = env_value("HOMELAB_HOST")
    port = env_value("HOMELAB_PORT")
    if host or port:
        server_update: dict[str, Any] = {}
        if host:
            server_update["host"] = host
        if port:
            server_update["port"] = int(port)
        updates["server"] = settings.server.model_copy(update=server_update)
    db_path = env_value("HOMELAB_DB")
    if db_path:
        updates["database"] = settings.database.model_copy(update={"path": db_path})
    if updates:
        settings = settings.model_copy(update=updates)
    return settings


def discover_config(explicit: str | None = None) -> Path | None:
    if explicit:
        return Path(explicit)
    env = env_value("HOMELAB_CONFIG")
    if env:
        return Path(env)
    local = Path("config.yaml")
    if local.is_file():
        return local
    return None
