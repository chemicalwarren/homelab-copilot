"""Write a static demo dashboard for GitHub Pages."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from homelab_copilot.app import WEB_DIR
from homelab_copilot.config import AISettings, DatabaseSettings, ServerSettings, Settings
from homelab_copilot.monitor import build_monitor
from homelab_copilot.web.view import present


def write_preview(out: Path) -> None:
    settings = Settings(
        demo=True,
        poll_interval_seconds=0,
        database=DatabaseSettings(path=":memory:"),
        server=ServerSettings(),
        ai=AISettings(enabled=False, provider="mock"),
    )
    monitor = build_monitor(settings)
    try:
        monitor.collect_once()
        view = present(monitor)
        explanations = {}
        for alert in monitor.open_alerts():
            if alert.id is None:
                continue
            explanations[alert.id] = monitor.explain_alert(alert)
        replies = {
            "node": monitor.ask("what happened with node and homebridge?"),
            "pihole": monitor.ask("is pi-hole gravity fresh?"),
            "tailscale": monitor.ask("which tailscale peer is offline?"),
            "temp": monitor.ask("is the temperature ok?"),
            "default": monitor.ask("give me a status"),
        }
        view["explanations"] = explanations
        view["mode"] = "static"
        view["static_base"] = "static"
        view["nav_dashboard"] = "index.html"
        view["nav_history"] = "history.html"
        view["nav_triage"] = "triage.html"
        view["nav_digest"] = "digest.html"
        view["nav_audit"] = "audit.html"
        view["page"] = "dashboard"
        view["static_replies_json"] = json.dumps(replies).replace("<", "\\u003c")
        from homelab_copilot.digest import weekly_digest
        from homelab_copilot.triage import triage as build_triage

        view["triage"] = build_triage(monitor)
        view["digest_markdown"] = weekly_digest(monitor)
        view["audit_rows"] = monitor.store.audit_entries()
        out.mkdir(parents=True, exist_ok=True)
        env = Environment(
            loader=FileSystemLoader(WEB_DIR / "templates"),
            autoescape=select_autoescape(["html", "xml"]),
        )
        (out / "index.html").write_text(
            env.get_template("dashboard.html").render(**view),
            encoding="utf-8",
        )
        history = dict(view)
        history["page"] = "history"
        (out / "history.html").write_text(
            env.get_template("history.html").render(**history),
            encoding="utf-8",
        )
        for page_name, filename in (
            ("triage", "triage.html"),
            ("digest", "digest.html"),
            ("audit", "audit.html"),
        ):
            page = dict(view)
            page["page"] = page_name
            (out / filename).write_text(env.get_template(filename).render(**page), encoding="utf-8")
        shutil.copytree(WEB_DIR / "static", out / "static", dirs_exist_ok=True)
    finally:
        monitor.store.close()
