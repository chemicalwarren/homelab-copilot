"""Cluster recent journal errors and summarize them."""

from __future__ import annotations

import re
from dataclasses import dataclass

from homelab_copilot.agent.tools import demo_journal
from homelab_copilot.ai.redact import Redactor
from homelab_copilot.monitor import Monitor

_LINE = re.compile(r"^(?P<stamp>\S+)\s+(?P<unit>[\w@./:+-]+?)(?:\[\d+\])?:\s+(?P<msg>.+)$")
_NUMBERS = re.compile(r"\d+")


@dataclass
class Cluster:
    service: str
    signature: str
    count: int
    sample: str

    def to_dict(self) -> dict[str, object]:
        return {
            "service": self.service,
            "signature": self.signature,
            "count": self.count,
            "sample": self.sample,
        }


def parse_journal(text: str) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    for line in text.splitlines():
        match = _LINE.match(line.strip())
        if not match:
            continue
        unit = match.group("unit").split("[", 1)[0]
        rows.append((unit, match.group("msg").strip()))
    return rows


def cluster_lines(rows: list[tuple[str, str]]) -> list[Cluster]:
    grouped: dict[tuple[str, str], Cluster] = {}
    for unit, message in rows:
        signature = _NUMBERS.sub("N", message.lower())
        key = (unit, signature)
        current = grouped.get(key)
        if current is None:
            grouped[key] = Cluster(service=unit, signature=signature, count=1, sample=message)
        else:
            current.count += 1
    return sorted(grouped.values(), key=lambda item: (-item.count, item.service))


def triage(monitor: Monitor, *, text: str | None = None) -> dict[str, object]:
    raw = text if text is not None else _collect_text(monitor)
    clusters = cluster_lines(parse_journal(raw))
    redactor = Redactor()
    safe_clusters = []
    for item in clusters:
        safe_clusters.append(
            {
                "service": item.service,
                "count": item.count,
                "sample": redactor.redact(item.sample),
            }
        )
    summary = _summarize(monitor, safe_clusters)
    monitor.store.add_audit("triage", "summarize", redactor.redact(summary)[:500])
    return {"summary": summary, "clusters": safe_clusters, "source": monitor.ai.mode}


def _collect_text(monitor: Monitor) -> str:
    if monitor.settings.demo:
        return "\n".join(
            [
                demo_journal("homebridge.service"),
                demo_journal("pihole-FTL.service"),
            ]
        )
    from homelab_copilot.collectors.base import run_command

    proc = run_command(
        ["journalctl", "-p", "err", "-n", "200", "--no-pager", "-o", "short-iso"], 8.0
    )
    if proc is None or proc.returncode != 0:
        return ""
    return proc.stdout


def _summarize(monitor: Monitor, clusters: list[dict[str, object]]) -> str:
    if not clusters:
        return "No error lines were clustered."
    if monitor.ai.mode != "grok":
        parts = [f"{item['service']} x{item['count']}: {item['sample']}" for item in clusters[:5]]
        return "Offline triage. Nothing was sent to xAI. " + " ".join(parts)
    from homelab_copilot.ai.grok import GrokClient
    from homelab_copilot.ai.schemas import TRIAGE_SCHEMA
    from homelab_copilot.config import env_value

    client = GrokClient(monitor.settings, env_value("XAI_API_KEY") or "")
    body = client.respond(
        "Summarize these clustered journal errors:\n" + "\n".join(str(item) for item in clusters),
        schema_name="triage",
        schema=TRIAGE_SCHEMA,
        stream=True,
    )
    text = str(body.get("output_text") or "")
    return text or "Grok returned an empty triage."
