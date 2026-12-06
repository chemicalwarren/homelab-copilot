"""Replace identifiers before any text can leave the machine."""

from __future__ import annotations

import re
from typing import Any

_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
_BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]+=*")
_KEY_PREFIX = re.compile(
    r"\b(?:sk|xai|rk|pk|ghp|gho|github_pat|glpat|xox[baprs]|ntfy)-[A-Za-z0-9_\-]{8,}\b"
)
_ASSIGNED = re.compile(
    r"(?i)\b((?:api[_-]?key|access[_-]?token|token|secret|password|passwd|sid)\s*[:=]\s*)"
    r"([^\s,;\"']+)"
)
_MAC = re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b")
_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_IPV4 = re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\.){3}(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\b")
_IPV6 = re.compile(
    r"(?i)(?<![A-Za-z0-9:])(?:(?:[0-9a-f]{1,4}:){7}[0-9a-f]{1,4}|"
    r"(?:[0-9a-f]{1,4}:){1,7}:|(?:[0-9a-f]{1,4}:){1,6}:[0-9a-f]{1,4}|"
    r"(?:[0-9a-f]{1,4}:){1,5}(?::[0-9a-f]{1,4}){1,2}|"
    r"(?:[0-9a-f]{1,4}:){1,4}(?::[0-9a-f]{1,4}){1,3}|"
    r"(?:[0-9a-f]{1,4}:){1,3}(?::[0-9a-f]{1,4}){1,4}|"
    r"(?:[0-9a-f]{1,4}:){1,2}(?::[0-9a-f]{1,4}){1,5}|"
    r"[0-9a-f]{1,4}:(?::[0-9a-f]{1,4}){1,6}|:(?::[0-9a-f]{1,4}){1,7}|::)"
)
_LONG_HEX = re.compile(r"\b[a-fA-F0-9]{32,}\b")
_USERINFO = re.compile(r"://([^/\s:@]+):([^@\s/]+)@")
_HOME = re.compile(r"(?i)(/(?:home|Users)/)([A-Za-z0-9._-]+)")
_USER_FIELD = re.compile(
    r"(?i)((?:\"(?:username|user)\"\s*:\s*\"|user(?:name)?\s*[:=]\s*))([A-Za-z0-9._-]+)"
)
_HOST = re.compile(r"\b(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+(?:[A-Za-z]{2,63})\b")
_OPAQUE = re.compile(
    r"\b(?=[A-Za-z0-9+/]*[A-Z])(?=[A-Za-z0-9+/]*[a-z])(?=[A-Za-z0-9+/]*\d)"
    r"[A-Za-z0-9+/]{40,}={0,2}\b"
)
_PLACEHOLDER = re.compile(r"^\[[a-z]+-\d+\]$")
_SKIP_HOST_SUFFIX = {
    "service",
    "socket",
    "timer",
    "target",
    "mount",
    "scope",
    "slice",
    "conf",
    "yaml",
    "yml",
    "json",
    "md",
    "py",
    "txt",
    "log",
    "sh",
}


class Redactor:
    """Stable placeholders so one prompt can still tell two addresses apart."""

    def __init__(self) -> None:
        self._counts: dict[str, int] = {}
        self._seen: dict[str, str] = {}

    def token(self, label: str, raw: str) -> str:
        if _PLACEHOLDER.fullmatch(raw):
            return raw
        existing = self._seen.get(raw)
        if existing is not None:
            return existing
        self._counts[label] = self._counts.get(label, 0) + 1
        placeholder = f"[{label}-{self._counts[label]}]"
        self._seen[raw] = placeholder
        return placeholder

    def redact(self, text: str) -> str:
        if not text:
            return text
        text = _JWT.sub(lambda match: self.token("token", match.group(0)), text)
        text = _BEARER.sub(lambda match: self.token("token", match.group(0)), text)
        text = _KEY_PREFIX.sub(lambda match: self.token("token", match.group(0)), text)
        text = _ASSIGNED.sub(self._assigned, text)
        text = _MAC.sub(lambda match: self.token("mac", match.group(0)), text)
        text = _EMAIL.sub(lambda match: self.token("email", match.group(0)), text)
        text = _IPV4.sub(lambda match: self.token("ip", match.group(0)), text)
        text = _IPV6.sub(lambda match: self.token("ip", match.group(0)), text)
        text = _LONG_HEX.sub(lambda match: self.token("token", match.group(0)), text)
        text = _USERINFO.sub(self._userinfo, text)
        text = _HOME.sub(self._home, text)
        text = _USER_FIELD.sub(self._user_field, text)
        text = _HOST.sub(self._host, text)
        text = _OPAQUE.sub(lambda match: self.token("token", match.group(0)), text)
        return text

    def redact_obj(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.redact(value)
        if isinstance(value, dict):
            return {str(key): self.redact_obj(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self.redact_obj(item) for item in value]
        return value

    def _assigned(self, match: re.Match[str]) -> str:
        return match.group(1) + self.token("token", match.group(2))

    def _userinfo(self, match: re.Match[str]) -> str:
        user = self.token("user", match.group(1))
        secret = self.token("token", match.group(2))
        return f"://{user}:{secret}@"

    def _home(self, match: re.Match[str]) -> str:
        name = match.group(2)
        if name.startswith("["):
            return match.group(0)
        return match.group(1) + self.token("user", name)

    def _user_field(self, match: re.Match[str]) -> str:
        value = match.group(2)
        if value.startswith("["):
            return match.group(0)
        replaced = self.token("user", value)
        prefix = match.group(1)
        if prefix.endswith('"'):
            return prefix + replaced
        return prefix + replaced

    def _host(self, match: re.Match[str]) -> str:
        name = match.group(0)
        suffix = name.rsplit(".", 1)[-1].lower()
        if suffix in _SKIP_HOST_SUFFIX:
            return name
        return self.token("host", name)
