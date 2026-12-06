"""Rules engine and the packaged rule file."""

from __future__ import annotations

from pathlib import Path

import pytest

from homelab_copilot.rules.engine import compare, evaluate
from homelab_copilot.rules.loader import load_rules


def test_compare_numbers_strings_and_bools() -> None:
    assert compare("gt", 91, 90)
    assert not compare("gt", 90, 90)
    assert compare("gte", 90, 90)
    assert compare("lt", 13, 14)
    assert compare("lte", 14, 14)
    assert compare("eq", 1, 1)
    assert compare("neq", "Stopped", "Running")
    assert compare("eq", True, True)
    assert not compare("eq", False, True)
    assert not compare("gt", True, False)
    assert not compare("gt", "nope", "1")


def test_missing_and_null_metrics_are_not_evaluated() -> None:
    rules = load_rules()
    matches, evaluated = evaluate(rules, {"system.cpu_percent": None, "apt.held": []})
    assert matches == []
    assert "cpu_high" not in evaluated
    assert "package_held" in evaluated


def test_each_rule_skips_nested_items_and_fires_per_subject() -> None:
    rules = [rule for rule in load_rules() if rule.id == "tailscale_peer_offline"]
    matches, evaluated = evaluate(rules, {"tailscale.offline_peers": ["phone", {"skip": True}]})
    assert evaluated == {"tailscale_peer_offline"}
    assert [match.subject for match in matches] == ["phone"]
    assert "phone" in matches[0].message


def test_bad_rule_files(tmp_path: Path) -> None:
    broken = tmp_path / "rules.yaml"
    broken.write_text("rules: [1]\n", encoding="utf-8")
    with pytest.raises(ValueError, match="mapping"):
        load_rules(path=broken)
    broken.write_text("[]\n", encoding="utf-8")
    with pytest.raises(ValueError, match="rules list"):
        load_rules(path=broken)
    missing = tmp_path / "missing.yaml"
    with pytest.raises(FileNotFoundError):
        load_rules(path=missing)


def test_rule_validation_errors(tmp_path: Path) -> None:
    cases = [
        ("rules: [{severity: info}]\n", "missing id"),
        ("rules: [{id: x, severity: nope, metric: a, operator: gt, threshold: 1}]\n", "severity"),
        (
            "rules: [{id: x, severity: info, kind: other, metric: a, operator: gt, threshold: 1}]\n",
            "kind",
        ),
        (
            "rules: [{id: x, severity: info, metric: a, operator: gt, threshold: 1, extra: 1}]\n",
            "unknown",
        ),
        ("rules: [{id: x, severity: info, operator: gt, threshold: 1}]\n", "metric"),
        ("rules: [{id: x, severity: info, metric: a, operator: no, threshold: 1}]\n", "operator"),
        ("rules: [{id: x, severity: info, metric: a, operator: gt}]\n", "threshold"),
        ("rules: [{id: x, severity: info, kind: each}]\n", "items"),
    ]
    path = tmp_path / "rules.yaml"
    for text, message in cases:
        path.write_text(text, encoding="utf-8")
        with pytest.raises(ValueError, match=message):
            load_rules(path=path)


def test_non_numeric_value_does_not_fire_a_threshold() -> None:
    rules = [rule for rule in load_rules() if rule.id == "cpu_high"]
    matches, evaluated = evaluate(rules, {"system.cpu_percent": "high"})
    assert matches == []
    assert evaluated == {"cpu_high"}
