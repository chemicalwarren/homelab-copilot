"""Evaluate rules against a flat metric map."""

from __future__ import annotations

from typing import Any

from homelab_copilot.models import RuleMatch
from homelab_copilot.rules.loader import Rule
from homelab_copilot.util import format_safe


def compare(operator: str, value: Any, threshold: Any) -> bool:
    if isinstance(value, bool) or isinstance(threshold, bool):
        if operator == "eq":
            return bool(value) is bool(threshold)
        if operator == "neq":
            return bool(value) is not bool(threshold)
        return False
    if isinstance(value, str) or isinstance(threshold, str):
        if operator == "eq":
            return str(value) == str(threshold)
        if operator == "neq":
            return str(value) != str(threshold)
        return False
    left = float(value)
    right = float(threshold)
    if operator == "gt":
        return left > right
    if operator == "gte":
        return left >= right
    if operator == "lt":
        return left < right
    if operator == "lte":
        return left <= right
    if operator == "eq":
        return left == right
    if operator == "neq":
        return left != right
    return False


def evaluate(rules: list[Rule], metrics: dict[str, Any]) -> tuple[list[RuleMatch], set[str]]:
    matches: list[RuleMatch] = []
    evaluated: set[str] = set()
    for rule in rules:
        if rule.kind == "each":
            path = rule.items or ""
            if path not in metrics:
                continue
            raw = metrics[path]
            if not isinstance(raw, list):
                continue
            evaluated.add(rule.id)
            for item in raw:
                if isinstance(item, (dict, list)):
                    continue
                subject = str(item)
                matches.append(_match(rule, subject=subject, value=subject))
            continue
        metric = rule.metric or ""
        if metric not in metrics:
            continue
        value = metrics[metric]
        if value is None:
            continue
        try:
            fired = compare(rule.operator or "", value, rule.threshold)
        except (TypeError, ValueError):
            continue
        evaluated.add(rule.id)
        if fired:
            matches.append(_match(rule, subject="host", value=value))
    return matches, evaluated


def _match(rule: Rule, *, subject: str, value: Any) -> RuleMatch:
    fields = {
        "item": subject,
        "value": value,
        "threshold": rule.threshold,
        "metric": rule.metric or rule.items or "",
        "operator": rule.operator or "",
    }
    return RuleMatch(
        rule_id=rule.id,
        fingerprint=f"{rule.id}:{subject}",
        severity=rule.severity,
        title=format_safe(rule.title, **fields),
        message=format_safe(rule.message, **fields),
        subject=subject,
        context={
            "metric": rule.metric or rule.items,
            "operator": rule.operator,
            "threshold": rule.threshold,
            "value": value,
            "subject": subject,
        },
        cooldown_seconds=rule.cooldown_seconds,
    )
