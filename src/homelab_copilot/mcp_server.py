"""Minimal MCP server over stdio for Grok Build, Grok Bot, and other clients.

The framing is Content-Length, as in the Model Context Protocol stdio transport.
Every tool here is read-only.
"""

from __future__ import annotations

import json
import sys
from typing import Any, TextIO

from homelab_copilot import __version__
from homelab_copilot.monitor import Monitor

PROTOCOL = "2024-11-05"


def serve_stdio(
    monitor: Monitor, stdin: TextIO | None = None, stdout: TextIO | None = None
) -> None:
    incoming = stdin or sys.stdin
    outgoing = stdout or sys.stdout
    while True:
        message = _read_message(incoming)
        if message is None:
            return
        response = handle_message(monitor, message)
        if response is not None:
            _write_message(outgoing, response)


def handle_message(monitor: Monitor, message: dict[str, Any]) -> dict[str, Any] | None:
    method = str(message.get("method") or "")
    msg_id = message.get("id")
    raw_params = message.get("params")
    params: dict[str, Any] = raw_params if isinstance(raw_params, dict) else {}
    result: dict[str, Any]
    if method.startswith("notifications/"):
        return None
    if method == "initialize":
        result = {
            "protocolVersion": PROTOCOL,
            "capabilities": {"tools": {"listChanged": False}, "resources": {"listChanged": False}},
            "serverInfo": {"name": "homelab-copilot", "version": __version__},
        }
    elif method == "tools/list":
        result = {"tools": _tools()}
    elif method == "tools/call":
        result = _call_tool(monitor, str(params.get("name") or ""), params.get("arguments") or {})
    elif method == "resources/list":
        result = {
            "resources": [
                {"uri": "homelab://status", "name": "status", "mimeType": "application/json"},
                {"uri": "homelab://alerts", "name": "alerts", "mimeType": "application/json"},
            ]
        }
    elif method == "resources/read":
        result = _read_resource(monitor, str(params.get("uri") or ""))
    elif method == "ping":
        result = {}
    else:
        return _error(msg_id, -32601, f"unknown method {method}")
    if msg_id is None:
        return None
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _tools() -> list[dict[str, Any]]:
    return [
        {
            "name": "homelab_status",
            "description": "Latest redacted collector metrics. Read-only.",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        },
        {
            "name": "list_alerts",
            "description": "Open alerts. Read-only.",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        },
        {
            "name": "explain_alert",
            "description": "Offline or Grok explanation for one alert id. Does not change the host.",
            "inputSchema": {
                "type": "object",
                "properties": {"alert_id": {"type": "integer"}},
                "required": ["alert_id"],
                "additionalProperties": False,
            },
        },
    ]


def _call_tool(monitor: Monitor, name: str, arguments: object) -> dict[str, Any]:
    args = arguments if isinstance(arguments, dict) else {}
    payload: Any
    if name == "homelab_status":
        payload = monitor.latest.metrics if monitor.latest else {}
    elif name == "list_alerts":
        payload = [
            {
                "id": alert.id,
                "rule_id": alert.rule_id,
                "severity": alert.severity,
                "message": alert.message,
            }
            for alert in monitor.open_alerts()
        ]
    elif name == "explain_alert":
        alert = monitor.store.get_alert(int(args.get("alert_id") or 0))
        if alert is None:
            payload = {"error": "alert not found"}
        else:
            explanation = monitor.explain_alert(alert)
            payload = explanation.to_dict()
    else:
        payload = {"error": "unknown tool"}
    monitor.store.add_audit("mcp", name or "unknown", json.dumps(payload, default=str)[:500])
    return {
        "content": [{"type": "text", "text": json.dumps(payload, default=str)}],
        "isError": False,
    }


def _read_resource(monitor: Monitor, uri: str) -> dict[str, Any]:
    if uri == "homelab://status":
        text = json.dumps(monitor.latest.metrics if monitor.latest else {}, default=str)
    elif uri == "homelab://alerts":
        text = json.dumps(
            [{"id": alert.id, "rule_id": alert.rule_id} for alert in monitor.open_alerts()]
        )
    else:
        text = json.dumps({"error": "not found"})
    return {"contents": [{"uri": uri, "mimeType": "application/json", "text": text}]}


def _error(msg_id: object, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def _read_message(stream: TextIO) -> dict[str, Any] | None:
    headers: list[str] = []
    while True:
        line = stream.readline()
        if line == "":
            return None
        if line in {"\r\n", "\n"}:
            break
        headers.append(line)
    length = 0
    for header in headers:
        if header.lower().startswith("content-length:"):
            length = int(header.split(":", 1)[1].strip())
    if length <= 0:
        return None
    raw = stream.read(length)
    if not raw:
        return None
    payload = json.loads(raw)
    if isinstance(payload, dict):
        return payload
    return None


def _write_message(stream: TextIO, payload: dict[str, Any]) -> None:
    encoded = json.dumps(payload).encode("utf-8")
    stream.write(f"Content-Length: {len(encoded)}\r\n\r\n")
    buffer = getattr(stream, "buffer", None)
    if buffer is not None:
        stream.flush()
        buffer.write(encoded)
        buffer.flush()
        return
    stream.write(encoded.decode("utf-8"))
    stream.flush()
