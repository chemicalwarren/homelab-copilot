"""Collect, evaluate, store, and notify."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import timedelta
from typing import Any

from homelab_copilot.ai.service import CopilotAI
from homelab_copilot.collectors.base import Collector, failed, promote_metrics
from homelab_copilot.collectors.registry import build_collectors
from homelab_copilot.config import Settings
from homelab_copilot.demo.fixture import demo_collectors, seed_demo_history
from homelab_copilot.models import Alert, CollectorResult, Explanation, Snapshot
from homelab_copilot.notify.dispatch import Notifier, build_notifiers
from homelab_copilot.notify.quiet import should_suppress
from homelab_copilot.rules.engine import evaluate
from homelab_copilot.rules.loader import Rule, load_rules
from homelab_copilot.rules.pending import apply_for_windows
from homelab_copilot.store import Store
from homelab_copilot.util import utcnow

log = logging.getLogger(__name__)

DISPLAY_ORDER = [
    "system",
    "systemd",
    "apt",
    "pihole",
    "homebridge",
    "tailscale",
    "docker",
]


class Monitor:
    def __init__(
        self,
        settings: Settings,
        collectors: list[Collector],
        rules: list[Rule],
        store: Store,
        ai: CopilotAI,
        notifiers: list[Notifier],
    ) -> None:
        self.settings = settings
        self.collectors = collectors
        self.rules = rules
        self.store = store
        self.ai = ai
        self.notifiers = notifiers
        self.latest: Snapshot | None = None
        self.transcript: list[dict[str, Any]] = []

    def collect_once(self) -> Snapshot:
        results = {}
        workers = max(1, min(8, len(self.collectors)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {
                pool.submit(self._safe_collect, collector): collector
                for collector in self.collectors
            }
            for future in as_completed(futures):
                result = future.result()
                results[result.name] = result
        ordered = {name: results[name] for name in DISPLAY_ORDER if name in results}
        for name, result in results.items():
            ordered.setdefault(name, result)
        snapshot = Snapshot(
            collected_at=utcnow(), results=ordered, metrics=promote_metrics(ordered)
        )
        self.latest = snapshot
        self.store.save_snapshot(snapshot)
        matches, evaluated = evaluate(self.rules, snapshot.metrics)
        window = max((rule.for_seconds for rule in self.rules), default=0)
        history = (
            self.store.snapshots_since(snapshot.collected_at - timedelta(seconds=window + 120))
            if window
            else []
        )
        matches, evaluated, hold = apply_for_windows(
            self.rules, matches, evaluated, history, snapshot.collected_at
        )
        to_notify = self.store.sync_alerts(matches, evaluated, snapshot.collected_at, hold=hold)
        for alert in to_notify:
            self._notify(alert)
        self.store.prune(self.settings.database.retention_days, snapshot.collected_at)
        return snapshot

    def open_alerts(self) -> list[Alert]:
        return self.store.open_alerts()

    def explain_alert(self, alert: Alert) -> Explanation:
        metrics = self.latest.metrics if self.latest else {}
        return self.ai.explain(alert, metrics, self.open_alerts())

    def ask(self, question: str) -> str:
        metrics = self.latest.metrics if self.latest else {}
        return self.ai.chat(question, metrics, self.open_alerts())

    def _safe_collect(self, collector: Collector) -> CollectorResult:
        try:
            return collector.collect()
        except Exception as exc:
            log.exception("collector %s failed", collector.name)
            return failed(collector.name, str(exc))

    def _notify(self, alert: Alert) -> None:
        quiet = self.settings.notify.quiet_hours
        if should_suppress(quiet, alert, utcnow()):
            self.store.add_audit(
                "notify",
                "notify.suppressed",
                f"{alert.fingerprint} {alert.severity}",
            )
            return
        for notifier in self.notifiers:
            try:
                notifier.send(alert)
            except Exception:
                log.exception("notifier %s failed", type(notifier).__name__)


def build_monitor(settings: Settings) -> Monitor:
    store = Store(settings.database.path)
    if settings.demo:
        collectors: list[Collector] = demo_collectors()
        notifiers: list[Notifier] = []
        seed_demo_history(store)
    else:
        collectors = build_collectors(settings)
        notifiers = build_notifiers(settings)
    monitor = Monitor(
        settings=settings,
        collectors=collectors,
        rules=load_rules(settings),
        store=store,
        ai=CopilotAI(settings, store),
        notifiers=notifiers,
    )
    return monitor
