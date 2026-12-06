"""Investigate an alert with read-only tools and return a structured runbook.

Mutating steps are described for a person to approve. They are never executed.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

from homelab_copilot.agent.tools import TOOL_SPECS, DiagnosticTools
from homelab_copilot.ai.parsing import extract_json
from homelab_copilot.ai.redact import Redactor
from homelab_copilot.ai.schemas import RUNBOOK_SCHEMA
from homelab_copilot.models import Alert
from homelab_copilot.monitor import Monitor

Transport = Callable[[dict[str, Any]], dict[str, Any]]

SYSTEM = """You are Homelab Copilot's read-only investigator.
Use the diagnostic tools to look at the alert. Do not invent metrics.
Identifiers may already be redacted as [ip-1] or [host-1]. Do not guess originals.
Never request a tool that restarts a service, installs a package, or runs a shell.
When you are done, answer with the JSON runbook schema only.
Mark any step that would change the machine as effect=mutating and put the command in `command`.
You cannot run those commands. A person will decide.
"""


@dataclass
class RunbookStep:
    title: str
    detail: str
    effect: str
    command: str = ""
    rollback: str = ""

    @property
    def needs_approval(self) -> bool:
        return self.effect == "mutating"


@dataclass
class Runbook:
    summary: str
    risk: str
    steps: list[RunbookStep]
    rollback: str
    source: str
    tool_trace: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "summary": self.summary,
            "risk": self.risk,
            "rollback": self.rollback,
            "source": self.source,
            "steps": [
                {
                    "title": step.title,
                    "detail": step.detail,
                    "effect": step.effect,
                    "command": step.command,
                    "rollback": step.rollback,
                    "needs_approval": step.needs_approval,
                }
                for step in self.steps
            ],
            "tool_trace": self.tool_trace,
        }


class Investigator:
    def __init__(self, monitor: Monitor, transport: Transport | None = None) -> None:
        self.monitor = monitor
        self.tools = DiagnosticTools(monitor)
        self._transport = transport

    def iter_events(self, alert: Alert) -> Iterator[dict[str, str]]:
        """Yield SSE-ready events: token deltas, then the finished runbook JSON."""
        if self.monitor.ai.mode != "grok" or self._transport is not None:
            runbook = self.investigate(alert)
            yield from _token_events(runbook.summary)
            yield {"event": "runbook", "data": json.dumps(runbook.to_dict())}
            return
        yield from self._live(alert)

    def investigate(self, alert: Alert) -> Runbook:
        redactor = Redactor()
        prompt = redactor.redact(
            f"Rule: {alert.rule_id}\nSeverity: {alert.severity}\nMessage: {alert.message}\n"
        )
        self._audit("investigate.start", prompt)
        if self.monitor.ai.mode != "grok" and self._transport is None:
            return self._mock(alert, redactor)
        transport = self._transport or self._grok_transport
        return self._loop(alert, prompt, transport, redactor, source="grok")

    def approve(self, alert: Alert, step_index: int) -> dict[str, str]:
        """Record that a person accepts a mutating step. Do not run it."""
        runbook = self.investigate(alert)
        if step_index < 0 or step_index >= len(runbook.steps):
            raise IndexError("step not found")
        step = runbook.steps[step_index]
        if not step.needs_approval:
            self._audit("approve.ignored", step.title)
            return {"status": "read_only", "detail": "This step does not change the system."}
        self._audit(
            "approve.recorded",
            f"step {step_index} acknowledged and NOT executed: {step.command or step.title}",
        )
        return {
            "status": "recorded",
            "detail": "Approval stored in the audit log. Homelab Copilot did not run the command.",
        }

    def _loop(
        self,
        alert: Alert,
        prompt: str,
        transport: Transport,
        redactor: Redactor,
        *,
        source: str,
    ) -> Runbook:
        items: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": prompt},
        ]
        trace: list[dict[str, Any]] = []
        for _ in range(6):
            body = transport({"input": items, "tools": TOOL_SPECS, "schema": RUNBOOK_SCHEMA})
            calls = _function_calls(body)
            _remember_output(items, body)
            if not calls:
                data = _runbook_json(body)
                runbook = _parse_runbook(data, source=source, trace=trace)
                self._audit("investigate.done", runbook.summary)
                return runbook
            for call in calls:
                raw_args = call.get("arguments") or "{}"
                try:
                    arguments = (
                        json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                    )
                except json.JSONDecodeError:
                    arguments = {}
                if not isinstance(arguments, dict):
                    arguments = {}
                name = str(call.get("name") or "")
                output, executed = self.tools.call(name, arguments)
                safe_output = redactor.redact(output)
                trace.append({"tool": name, "executed": executed, "output": safe_output[:500]})
                self._audit(
                    "tool.executed" if executed else "tool.refused",
                    redactor.redact(f"{name} {json.dumps(arguments, default=str)}"),
                )
                items.append(
                    {
                        "type": "function_call_output",
                        "call_id": str(call.get("call_id") or name),
                        "output": safe_output[:4000],
                    }
                )
        fallback = _parse_runbook({}, source=source, trace=trace)
        fallback.summary = "The investigation stopped after the tool limit without a runbook."
        return fallback

    def _mock(self, alert: Alert, redactor: Redactor) -> Runbook:
        """Scripted tool calls so demo mode still exercises the audit log."""

        def transport(payload: dict[str, Any]) -> dict[str, Any]:
            done = sum(
                1
                for item in payload["input"]
                if isinstance(item, dict) and item.get("type") == "function_call_output"
            )
            unit = (
                "homebridge.service"
                if "node" in alert.rule_id or "homebridge" in alert.rule_id
                else "pihole-FTL.service"
            )
            if done == 0:
                return {
                    "output": [
                        {
                            "type": "function_call",
                            "name": "journal_tail",
                            "call_id": "mock-1",
                            "arguments": json.dumps({"unit": unit, "lines": 20}),
                        }
                    ]
                }
            if done == 1:
                return {
                    "output": [
                        {
                            "type": "function_call",
                            "name": "service_status",
                            "call_id": "mock-2",
                            "arguments": json.dumps({"unit": unit}),
                        }
                    ]
                }
            return {"output_text": json.dumps(_mock_runbook(alert))}

        return self._loop(alert, redactor.redact(alert.message), transport, redactor, source="mock")

    def _live(self, alert: Alert) -> Iterator[dict[str, str]]:
        from homelab_copilot.ai.grok import GrokClient
        from homelab_copilot.config import env_value

        redactor = Redactor()
        prompt = redactor.redact(
            f"Rule: {alert.rule_id}\nSeverity: {alert.severity}\nMessage: {alert.message}\n"
        )
        items: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": prompt},
        ]
        client = GrokClient(self.monitor.settings, env_value("XAI_API_KEY") or "")
        trace: list[dict[str, Any]] = []
        for _ in range(6):
            final: dict[str, Any] | None = None
            for event in client.iter_events(
                items, tools=TOOL_SPECS, schema_name="runbook", schema=RUNBOOK_SCHEMA
            ):
                if str(event.get("type") or "") == "response.output_text.delta":
                    chunk = str(event.get("delta") or "")
                    if chunk:
                        yield {"event": "token", "data": chunk}
                elif str(event.get("type") or "") in {"response.completed", "response.incomplete"}:
                    response = event.get("response")
                    if isinstance(response, dict):
                        final = response
            body = final or {}
            calls = _function_calls(body)
            _remember_output(items, body)
            if not calls:
                runbook = _parse_runbook(_runbook_json(body), source="grok", trace=trace)
                self._audit("investigate.done", runbook.summary)
                yield {"event": "runbook", "data": json.dumps(runbook.to_dict())}
                return
            for call in calls:
                raw_args = call.get("arguments") or "{}"
                try:
                    arguments = (
                        json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                    )
                except json.JSONDecodeError:
                    arguments = {}
                if not isinstance(arguments, dict):
                    arguments = {}
                name = str(call.get("name") or "")
                output, executed = self.tools.call(name, arguments)
                safe_output = redactor.redact(output)
                trace.append({"tool": name, "executed": executed, "output": safe_output[:500]})
                self._audit(
                    "tool.executed" if executed else "tool.refused",
                    redactor.redact(f"{name} {json.dumps(arguments, default=str)}"),
                )
                items.append(
                    {
                        "type": "function_call_output",
                        "call_id": str(call.get("call_id") or name),
                        "output": safe_output[:4000],
                    }
                )
                yield {"event": "tool", "data": name}
        yield {"event": "token", "data": "Investigation stopped before a runbook."}

    def _grok_transport(self, payload: dict[str, Any]) -> dict[str, Any]:
        from homelab_copilot.ai.grok import GrokClient
        from homelab_copilot.config import env_value

        key = env_value("XAI_API_KEY") or ""
        client = GrokClient(self.monitor.settings, key)
        return client.respond(
            payload["input"],
            tools=payload["tools"],
            schema_name="runbook",
            schema=payload["schema"],
            stream=True,
        )

    def _audit(self, action: str, detail: str) -> None:
        self.monitor.store.add_audit("agent", action, detail)


def _remember_output(items: list[dict[str, Any]], body: dict[str, Any]) -> None:
    """Keep reasoning items, including encrypted_content, for the next turn."""
    output = body.get("output")
    if not isinstance(output, list):
        return
    for item in output:
        if isinstance(item, dict):
            items.append(item)


def _token_events(text: str) -> Iterator[dict[str, str]]:
    for word in text.split(" "):
        if word:
            yield {"event": "token", "data": word + " "}


def _function_calls(body: dict[str, Any]) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    for item in body.get("output") or []:
        if isinstance(item, dict) and item.get("type") == "function_call":
            calls.append(item)
    return calls


def _runbook_json(body: dict[str, Any]) -> dict[str, Any]:
    text = ""
    if isinstance(body.get("output_text"), str):
        text = body["output_text"]
    else:
        from homelab_copilot.ai.parsing import extract_provider_text

        try:
            text = extract_provider_text(body)
        except ValueError:
            text = ""
    data = extract_json(text) or {}
    return data


def _parse_runbook(data: dict[str, Any], *, source: str, trace: list[dict[str, Any]]) -> Runbook:
    raw_steps = data.get("steps")
    steps_raw = raw_steps if isinstance(raw_steps, list) else []
    steps: list[RunbookStep] = []
    for item in steps_raw:
        if not isinstance(item, dict):
            continue
        effect = str(item.get("effect") or "read_only")
        if effect not in {"read_only", "mutating"}:
            effect = "read_only"
        steps.append(
            RunbookStep(
                title=str(item.get("title") or "Step"),
                detail=str(item.get("detail") or ""),
                effect=effect,
                command=str(item.get("command") or ""),
                rollback=str(item.get("rollback") or ""),
            )
        )
    risk = str(data.get("risk") or "medium")
    if risk not in {"low", "medium", "high"}:
        risk = "medium"
    return Runbook(
        summary=str(data.get("summary") or "No summary was returned."),
        risk=risk,
        steps=steps,
        rollback=str(data.get("rollback") or ""),
        source=source,
        tool_trace=trace,
    )


def _mock_runbook(alert: Alert) -> dict[str, Any]:
    if "node" in alert.rule_id or "homebridge" in alert.rule_id or "held" in alert.rule_id:
        return {
            "summary": (
                "Homebridge is up on Node v20.18.1 after a NODE_MODULE_VERSION mismatch "
                "in homebridge-camera-ffmpeg. The journal shows the failure and the later clean start."
            ),
            "risk": "medium",
            "rollback": "Reinstall nodejs 20.18.1 and hold the package if a later change goes badly.",
            "steps": [
                {
                    "title": "Read the unit journal",
                    "detail": "The demo journal shows the mismatch, then a clean start on v20.18.1.",
                    "effect": "read_only",
                    "command": "journalctl -u homebridge -n 40 --no-pager",
                    "rollback": "",
                },
                {
                    "title": "Confirm the running Node",
                    "detail": "node -v should print v20.18.1 while the package is held.",
                    "effect": "read_only",
                    "command": "node -v",
                    "rollback": "",
                },
                {
                    "title": "Do not upgrade nodejs yet",
                    "detail": "Installing the candidate Node 22 would repeat the outage. This command is shown for approval only and is not run.",
                    "effect": "mutating",
                    "command": "sudo apt-get install nodejs",
                    "rollback": "sudo apt-get install nodejs=20.18.1 && sudo apt-mark hold nodejs",
                },
            ],
        }
    return {
        "summary": f"Read-only look at {alert.rule_id}. No change was made.",
        "risk": "low",
        "rollback": "No change was applied, so there is nothing to roll back.",
        "steps": [
            {
                "title": "Re-read the collector",
                "detail": alert.message,
                "effect": "read_only",
                "command": "homelab-copilot check",
                "rollback": "",
            }
        ],
    }
