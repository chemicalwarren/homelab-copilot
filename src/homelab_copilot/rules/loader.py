"""Load and validate rules YAML."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from homelab_copilot.config import Settings
from homelab_copilot.rules.duration import parse_duration

OPERATORS = {"gt", "gte", "lt", "lte", "eq", "neq"}
SEVERITIES = {"info", "warning", "critical"}
KINDS = {"metric", "each"}
FIELDS = {
    "id",
    "title",
    "message",
    "description",
    "severity",
    "cooldown_seconds",
    "kind",
    "metric",
    "operator",
    "threshold",
    "items",
    "for",
}


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    message: str
    severity: str
    cooldown_seconds: int
    kind: str
    metric: str | None = None
    operator: str | None = None
    threshold: Any = None
    items: str | None = None
    description: str = ""
    for_seconds: int = 0


def packaged_rules_path() -> Path:
    return Path(__file__).resolve().parent.parent / "data" / "rules.yaml"


def load_rules(settings: Settings | None = None, path: Path | None = None) -> list[Rule]:
    if path is None:
        if settings is not None and settings.rules_file:
            path = Path(settings.rules_file)
        else:
            path = packaged_rules_path()
    if not path.is_file():
        raise FileNotFoundError(path)
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict) or not isinstance(loaded.get("rules"), list):
        raise ValueError("rules file must contain a rules list")
    return [_rule(item, index) for index, item in enumerate(loaded["rules"])]


def _rule(item: Any, index: int) -> Rule:
    if not isinstance(item, dict):
        raise ValueError(f"rule {index} must be a mapping")
    unknown = set(item) - FIELDS
    if unknown:
        raise ValueError(f"rule {item.get('id', index)} has unknown fields: {sorted(unknown)}")
    rule_id = str(item.get("id") or "").strip()
    if not rule_id:
        raise ValueError(f"rule {index} is missing id")
    severity = str(item.get("severity") or "")
    if severity not in SEVERITIES:
        raise ValueError(f"rule {rule_id} has invalid severity {severity!r}")
    kind = str(item.get("kind") or "metric")
    if kind not in KINDS:
        raise ValueError(f"rule {rule_id} has invalid kind {kind!r}")
    title = str(item.get("title") or rule_id)
    message = str(item.get("message") or title)
    cooldown = int(item.get("cooldown_seconds") or 900)
    try:
        for_seconds = parse_duration(item.get("for"))
    except ValueError as exc:
        raise ValueError(f"rule {rule_id} has invalid for {item.get('for')!r}") from exc
    if kind == "metric":
        metric = item.get("metric")
        operator = item.get("operator")
        if not isinstance(metric, str) or not metric:
            raise ValueError(f"rule {rule_id} needs a metric")
        if operator not in OPERATORS:
            raise ValueError(f"rule {rule_id} has invalid operator {operator!r}")
        if "threshold" not in item:
            raise ValueError(f"rule {rule_id} needs a threshold")
        return Rule(
            id=rule_id,
            title=title,
            message=message,
            severity=severity,
            cooldown_seconds=cooldown,
            kind=kind,
            metric=metric,
            operator=str(operator),
            threshold=item.get("threshold"),
            description=str(item.get("description") or ""),
            for_seconds=for_seconds,
        )
    items = item.get("items")
    if not isinstance(items, str) or not items:
        raise ValueError(f"rule {rule_id} needs an items path")
    return Rule(
        id=rule_id,
        title=title,
        message=message,
        severity=severity,
        cooldown_seconds=cooldown,
        kind=kind,
        items=items,
        description=str(item.get("description") or ""),
        for_seconds=for_seconds,
    )
