"""homelab-copilot command line."""

from __future__ import annotations

import argparse
import logging
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from homelab_copilot import __version__
from homelab_copilot.config import (
    AISettings,
    DatabaseSettings,
    ServerSettings,
    Settings,
    discover_config,
    load_settings,
)
from homelab_copilot.models import Alert
from homelab_copilot.monitor import Monitor, build_monitor
from homelab_copilot.reporting import exit_code, render_explanation, render_json, render_report
from homelab_copilot.web.export import write_preview


def main(argv: list[str] | None = None, *, server: Callable[..., Any] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        if args.command == "serve":
            return _serve(args, server)
        if args.command == "check":
            return _check(args)
        if args.command == "explain":
            return _explain(args)
        if args.command == "demo":
            return _demo(args, server)
        if args.command == "export-preview":
            write_preview(Path(args.out))
            print(f"Wrote a static demo dashboard to {args.out}")
            return 0
        if args.command == "agent":
            return _agent(args)
        if args.command == "triage":
            return _triage(args)
        if args.command == "digest":
            return _digest(args)
        if args.command == "recap":
            return _recap(args)
        if args.command == "diagnose-image":
            return _diagnose(args)
        if args.command == "mcp":
            return _mcp(args)
        if args.command == "eval":
            return _eval(args)
    except FileNotFoundError as exc:
        print(f"Config not found: {exc}", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(f"Unknown command {args.command}", file=sys.stderr)
    return 2


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="homelab-copilot")
    parser.add_argument("--version", action="version", version=f"homelab-copilot {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="Run the web dashboard")
    _config_args(serve)
    serve.add_argument("--demo", action="store_true", help="Serve the simulated Raspberry Pi")
    serve.add_argument("--host", default=None)
    serve.add_argument("--port", type=int, default=None)

    check = sub.add_parser("check", help="Collect once and print alerts")
    _config_args(check)
    check.add_argument("--demo", action="store_true")
    check.add_argument("--json", action="store_true")

    explain = sub.add_parser("explain", help="Explain one alert in plain English")
    _config_args(explain)
    explain.add_argument("alert_id", nargs="?", type=int)
    explain.add_argument("--rule", default=None)
    explain.add_argument("--demo", action="store_true")

    demo = sub.add_parser("demo", help="Serve simulated data and the offline explainer")
    demo.add_argument("--host", default="127.0.0.1")
    demo.add_argument("--port", type=int, default=8787)

    export = sub.add_parser("export-preview", help="Write a static copy of the demo dashboard")
    export.add_argument("--out", default="site")

    agent = sub.add_parser("agent", help="Investigate an alert with read-only tools")
    _config_args(agent)
    agent.add_argument("--demo", action="store_true")
    agent.add_argument("--rule", default=None)
    agent.add_argument("alert_id", nargs="?", type=int)

    triage = sub.add_parser("triage", help="Cluster recent journal errors")
    _config_args(triage)
    triage.add_argument("--demo", action="store_true")

    digest = sub.add_parser("digest", help="Write a weekly markdown digest")
    _config_args(digest)
    digest.add_argument("--demo", action="store_true")
    digest.add_argument("--deliver", action="store_true")

    recap = sub.add_parser("recap", help="Draft a redacted X post. Never posts.")
    _config_args(recap)
    recap.add_argument("--demo", action="store_true")
    recap.add_argument("--rule", default=None)
    recap.add_argument("alert_id", nargs="?", type=int)

    image = sub.add_parser("diagnose-image", help="Diagnose an error screenshot")
    _config_args(image)
    image.add_argument("--demo", action="store_true")
    image.add_argument("path")

    mcp = sub.add_parser("mcp", help="Serve read-only MCP tools on stdio")
    _config_args(mcp)
    mcp.add_argument("--demo", action="store_true")

    evaluate = sub.add_parser("eval", help="Run golden cases against the mock provider")
    _config_args(evaluate)
    evaluate.add_argument("--demo", action="store_true", default=True)
    evaluate.add_argument(
        "--live", action="store_true", help="Also call Grok when XAI_API_KEY is set"
    )
    return parser


def _config_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--config", default=None, help="Path to config.yaml")


def _serve(args: argparse.Namespace, server: Callable[..., Any] | None) -> int:
    settings = _settings(args, demo=bool(args.demo), serve=True)
    _announce(settings)
    _run_server(settings, server)
    return 0


def _demo(args: argparse.Namespace, server: Callable[..., Any] | None) -> int:
    settings = _demo_settings(host=args.host, port=args.port, serve=True)
    print(
        "Demo mode. The dashboard is a simulated Raspberry Pi with Pi-hole, Homebridge, and Tailscale."
    )
    print("The Node.js rollback story is included. Mock AI is on, so nothing is sent to xAI.")
    _announce(settings)
    _run_server(settings, server)
    return 0


def _check(args: argparse.Namespace) -> int:
    settings = _settings(args, demo=bool(args.demo), serve=False)
    monitor = build_monitor(settings)
    try:
        snapshot = monitor.collect_once()
        alerts = monitor.open_alerts()
        if args.json:
            print(render_json(snapshot, alerts, badge=monitor.ai.badge, demo=settings.demo))
        else:
            print(render_report(snapshot, alerts, badge=monitor.ai.badge, demo=settings.demo))
        return exit_code(alerts)
    finally:
        monitor.store.close()


def _explain(args: argparse.Namespace) -> int:
    settings = _settings(args, demo=bool(args.demo), serve=False)
    monitor = build_monitor(settings)
    try:
        monitor.collect_once()
        alert = _select_alert(monitor, args.alert_id, args.rule)
        if alert is None:
            print("No matching alert. Run check, or pass an alert id or --rule.", file=sys.stderr)
            return 2
        explanation = monitor.explain_alert(alert)
        print(render_explanation(alert, explanation))
        return 0
    finally:
        monitor.store.close()


def _with_monitor(args: argparse.Namespace):  # type: ignore[no-untyped-def]
    settings = _settings(args, demo=bool(getattr(args, "demo", False)), serve=False)
    monitor = build_monitor(settings)
    monitor.collect_once()
    return monitor


def _agent(args: argparse.Namespace) -> int:
    from homelab_copilot.agent.runner import Investigator

    monitor = _with_monitor(args)
    try:
        alert = _select_alert(monitor, args.alert_id, args.rule)
        if alert is None:
            print("No matching alert.", file=sys.stderr)
            return 2
        runbook = Investigator(monitor).investigate(alert)
        print(runbook.summary)
        print(f"risk: {runbook.risk}")
        for index, step in enumerate(runbook.steps, start=1):
            gate = " [needs approval, not run]" if step.needs_approval else ""
            print(f"{index}. {step.title}{gate}")
            if step.command:
                print(f"   {step.command}")
        print("Mutating steps are never executed.")
        return 0
    finally:
        monitor.store.close()


def _triage(args: argparse.Namespace) -> int:
    from homelab_copilot.triage import triage

    monitor = _with_monitor(args)
    try:
        report = triage(monitor)
        print(report["summary"])
        return 0
    finally:
        monitor.store.close()


def _digest(args: argparse.Namespace) -> int:
    from homelab_copilot.digest import deliver_digest, weekly_digest

    monitor = _with_monitor(args)
    try:
        markdown = weekly_digest(monitor)
        print(markdown)
        if args.deliver:
            count = deliver_digest(monitor, markdown)
            print(f"Delivered to {count} notifier(s).")
        return 0
    finally:
        monitor.store.close()


def _recap(args: argparse.Namespace) -> int:
    from homelab_copilot.recap import incident_recap

    monitor = _with_monitor(args)
    try:
        alert = _select_alert(monitor, args.alert_id, args.rule)
        if alert is None:
            print("No matching alert.", file=sys.stderr)
            return 2
        print(incident_recap(monitor, alert))
        return 0
    finally:
        monitor.store.close()


def _diagnose(args: argparse.Namespace) -> int:
    from homelab_copilot.diagnose import diagnose_path

    monitor = _with_monitor(args)
    try:
        path = Path(args.path)
        if not path.is_file():
            print(f"Image not found: {path}", file=sys.stderr)
            return 2
        result = diagnose_path(monitor, path)
        print(result["summary"])
        print(f"sent={result['sent']}")
        return 0
    finally:
        monitor.store.close()


def _mcp(args: argparse.Namespace) -> int:
    from homelab_copilot.mcp_server import serve_stdio

    monitor = _with_monitor(args)
    try:
        serve_stdio(monitor)
        return 0
    finally:
        monitor.store.close()


def _eval(args: argparse.Namespace) -> int:
    from homelab_copilot.evals import live_available, run_mock_evals

    monitor = _with_monitor(args)
    try:
        results = run_mock_evals(monitor)
        failed = [item for item in results if not item.passed]
        for item in results:
            print(f"{'PASS' if item.passed else 'FAIL'} {item.case_id} {item.detail}")
        if args.live and not live_available():
            print("Live Grok eval skipped: XAI_API_KEY is not set.")
        return 1 if failed else 0
    finally:
        monitor.store.close()


def _select_alert(monitor: Monitor, alert_id: int | None, rule: str | None) -> Alert | None:
    if alert_id is not None:
        return monitor.store.get_alert(alert_id)
    if rule:
        found = monitor.store.find_open_rule(rule)
        if found is not None:
            return found
        for alert in monitor.store.recent_alerts(limit=200):
            if alert.rule_id == rule:
                return alert
        return None
    open_alerts = monitor.open_alerts()
    if open_alerts:
        return open_alerts[0]
    recent = monitor.store.recent_alerts(limit=1)
    return recent[0] if recent else None


def _settings(args: argparse.Namespace, *, demo: bool, serve: bool) -> Settings:
    if demo:
        host = getattr(args, "host", None) or "127.0.0.1"
        port = getattr(args, "port", None) or 8787
        return _demo_settings(host=host, port=port, serve=serve)
    discovered = discover_config(getattr(args, "config", None))
    settings = load_settings(discovered)
    host = getattr(args, "host", None)
    port = getattr(args, "port", None)
    if host or port:
        settings = settings.model_copy(
            update={
                "server": settings.server.model_copy(
                    update={
                        "host": host or settings.server.host,
                        "port": port or settings.server.port,
                    }
                )
            }
        )
    return settings


def _demo_settings(*, host: str, port: int, serve: bool) -> Settings:
    if serve:
        path = Path(tempfile.gettempdir()) / "homelab-copilot" / "demo.db"
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            path.unlink()
        database = str(path)
        poll = 15
    else:
        database = ":memory:"
        poll = 0
    return Settings(
        demo=True,
        poll_interval_seconds=poll,
        database=DatabaseSettings(path=database),
        server=ServerSettings(host=host, port=port),
        ai=AISettings(enabled=False, provider="mock"),
    )


def _announce(settings: Settings) -> None:
    print(f"Homelab Copilot {__version__} at http://{settings.server.host}:{settings.server.port}")


def _run_server(settings: Settings, server: Callable[..., Any] | None) -> None:
    from homelab_copilot.app import create_app

    app = create_app(settings)
    if server is not None:
        server(app, host=settings.server.host, port=settings.server.port, log_level="info")
        return
    import uvicorn

    uvicorn.run(app, host=settings.server.host, port=settings.server.port, log_level="info")
