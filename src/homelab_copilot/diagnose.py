"""Diagnose an uploaded screenshot with Grok image understanding.

The image is sent only when AI is enabled and a key is set. Otherwise the
mock provider answers and the bytes stay on the machine.
"""

from __future__ import annotations

import base64
import hashlib
from pathlib import Path

from homelab_copilot.ai.parsing import extract_json, extract_provider_text
from homelab_copilot.ai.schemas import DIAGNOSIS_SCHEMA
from homelab_copilot.monitor import Monitor

_MAX_BYTES = 4_000_000
_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}


def diagnose_image(monitor: Monitor, data: bytes, *, suffix: str = ".png") -> dict[str, object]:
    if len(data) > _MAX_BYTES:
        raise ValueError("image is larger than 4 MB")
    digest = hashlib.sha256(data).hexdigest()
    monitor.store.add_audit(
        "diagnose",
        "image.received",
        f"sha256={digest} bytes={len(data)}",
    )
    if monitor.ai.mode != "grok":
        return {
            "summary": (
                "Offline diagnosis. The image was not sent to xAI. "
                "If this is the Homebridge crash, compare `node -v` with the pinned 20.18.1 package."
            ),
            "likely_causes": ["A native plugin failed after a runtime upgrade."],
            "safe_checks": [
                "journalctl -u homebridge -n 80 --no-pager",
                "node -v",
                "apt-mark showhold",
            ],
            "source": "mock",
            "sent": False,
            "sha256": digest,
        }
    mime = _TYPES.get(suffix.lower(), "image/png")
    data_url = f"data:{mime};base64,{base64.standard_b64encode(data).decode('ascii')}"
    from homelab_copilot.ai.grok import GrokClient
    from homelab_copilot.config import env_value

    client = GrokClient(monitor.settings, env_value("XAI_API_KEY") or "")
    body = client.respond(
        "Describe the error in this screenshot and suggest safe read-only checks. Do not invent host names.",
        schema_name="diagnosis",
        schema=DIAGNOSIS_SCHEMA,
        image_data_url=data_url,
        stream=False,
    )
    try:
        text = extract_provider_text(body)
    except ValueError:
        text = str(body.get("output_text") or "")
    parsed = extract_json(text) or {}
    monitor.store.add_audit("diagnose", "image.sent", f"sha256={digest} bytes={len(data)}")
    return {
        "summary": str(parsed.get("summary") or text or "No summary."),
        "likely_causes": [str(item) for item in parsed.get("likely_causes") or []],
        "safe_checks": [str(item) for item in parsed.get("safe_checks") or []],
        "source": "grok",
        "sent": True,
        "sha256": digest,
    }


def diagnose_path(monitor: Monitor, path: Path) -> dict[str, object]:
    return diagnose_image(monitor, path.read_bytes(), suffix=path.suffix)
