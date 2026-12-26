"""Hold a match until the condition has been true for the rule's `for` window."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from homelab_copilot.models import RuleMatch
from homelab_copilot.rules.engine import evaluate
from homelab_copilot.rules.loader import Rule


def apply_for_windows(
    rules: list[Rule],
    matches: list[RuleMatch],
    evaluated: set[str],
    history: list[tuple[datetime, dict[str, Any]]],
    now: datetime,
) -> tuple[list[RuleMatch], set[str], set[str]]:
    """Return ready matches, evaluated ids, and fingerprints that must stay open.

    A match whose rule has ``for_seconds`` stays pending until every snapshot in
    that window still matches. Pending fingerprints are held so an already-open
    alert is not resolved while the condition is currently true.
    """
    by_id = {rule.id: rule for rule in rules}
    ready: list[RuleMatch] = []
    hold: set[str] = set()
    pending_rules: set[str] = set()
    for match in matches:
        rule = by_id.get(match.rule_id)
        if rule is None or rule.for_seconds <= 0:
            ready.append(match)
            continue
        if _sustained(rule, match, history, now):
            ready.append(match)
            continue
        hold.add(match.fingerprint)
        pending_rules.add(rule.id)
    adjusted = set(evaluated)
    ready_rules = {match.rule_id for match in ready}
    for rule_id in pending_rules:
        if rule_id not in ready_rules:
            adjusted.discard(rule_id)
    return ready, adjusted, hold


def _sustained(
    rule: Rule,
    match: RuleMatch,
    history: list[tuple[datetime, dict[str, Any]]],
    now: datetime,
) -> bool:
    window = timedelta(seconds=rule.for_seconds)
    samples = sorted(history, key=lambda item: item[0])
    streak_start: datetime | None = None
    for at, metrics in samples:
        found, evaluated = evaluate([rule], metrics)
        matched = rule.id in evaluated and match.fingerprint in {item.fingerprint for item in found}
        if matched:
            if streak_start is None:
                streak_start = at
            continue
        streak_start = None
    if streak_start is None:
        return False
    return now - streak_start >= window
