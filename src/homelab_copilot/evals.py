"""Golden cases for the mock provider. Optional live runs need XAI_API_KEY."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from homelab_copilot.agent.runner import Investigator
from homelab_copilot.config import env_value
from homelab_copilot.models import Alert
from homelab_copilot.monitor import Monitor
from homelab_copilot.recap import incident_recap
from homelab_copilot.util import utcnow

_CASES = Path(__file__).resolve().parent / "data" / "evals.json"


@dataclass
class EvalResult:
    case_id: str
    passed: bool
    detail: str


def load_cases(path: Path | None = None) -> list[dict[str, object]]:
    raw = json.loads((path or _CASES).read_text(encoding="utf-8"))
    cases = raw.get("cases") if isinstance(raw, dict) else None
    if not isinstance(cases, list):
        raise ValueError("evals file needs a cases list")
    return [item for item in cases if isinstance(item, dict)]


def run_mock_evals(monitor: Monitor, path: Path | None = None) -> list[EvalResult]:
    results: list[EvalResult] = []
    for case in load_cases(path):
        results.append(_run_one(monitor, case))
    return results


def live_available() -> bool:
    return bool(env_value("XAI_API_KEY"))


def _run_one(monitor: Monitor, case: dict[str, object]) -> EvalResult:
    case_id = str(case.get("id") or "case")
    alert = _alert(str(case.get("rule_id") or "rule"), str(case.get("message") or ""))
    kind = str(case.get("kind") or "explain")
    if kind == "runbook":
        text = json.dumps(Investigator(monitor).investigate(alert).to_dict())
    elif kind == "recap":
        text = incident_recap(monitor, alert)
    else:
        text = (
            monitor.explain_alert(alert).summary
            + "\n"
            + "\n".join(monitor.explain_alert(alert).steps)
        )
    expected = case.get("expect_substrings")
    banned = case.get("forbid")
    expected_items = expected if isinstance(expected, list) else []
    banned_items = banned if isinstance(banned, list) else []
    missing = [str(item) for item in expected_items if str(item) not in text]
    forbidden = [str(item) for item in banned_items if str(item) in text]
    effect = str(case.get("expect_effect") or "")
    if effect and effect not in text:
        missing.append(effect)
    if missing or forbidden:
        return EvalResult(case_id, False, f"missing={missing} forbidden={forbidden}")
    return EvalResult(case_id, True, "ok")


def _alert(rule_id: str, message: str) -> Alert:
    now = utcnow()
    return Alert(
        id=1,
        fingerprint=f"{rule_id}:host",
        rule_id=rule_id,
        severity="warning",
        status="open",
        title=rule_id,
        message=message,
        subject="host",
        context={},
        first_seen=now,
        last_seen=now,
        resolved_at=None,
        occurrences=1,
        last_notified=None,
    )
