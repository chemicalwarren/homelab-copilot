# Changelog

All notable changes to Homelab Copilot are documented here.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.4.0] - 2026-12-26

- YAML rules accept `for` (`5m`, `30s`, `1h`, or seconds). The alert opens only after SQLite snapshot history shows the condition for that whole window, so a brief CPU, memory, or temperature spike stays pending. The packaged CPU and memory rules use `5m`. Temperature uses `3m`.
- `notify.quiet_hours` holds ntfy and webhook delivery during a local-time window. Critical alerts still notify unless `allow_critical` is false. The dashboard still opens the alert, and the audit log records `notify.suppressed`.
- The dashboard draws server-rendered SVG sparklines for CPU, memory, disk, and temperature from snapshot history. Demo mode and `export-preview` seed a few hours of samples so the static site shows the same charts.
- The Pages workflow builds the MkDocs site and the static demo, then deploys with the GitHub Pages actions. The previous run built the site and skipped deploy because Pages was not enabled yet.

## [0.3.0] - 2026-12-06

- One-command demo: `uvx --from git+https://github.com/chemicalwarren/homelab-copilot homelab-copilot demo`. CI runs that install against the commit under test and waits for `/healthz`.
- Animated demo at the top of the README: dashboard, an alert, the investigation, and the runbook.
- Chat and the agent view stream tokens over SSE. When AI is on, Responses requests ask for `reasoning.encrypted_content` and send those items back on the next turn.
- Mock-provider evals are their own required CI job (`homelab-copilot eval --demo`).
- MkDocs Material site, built in CI, with the static demo included. The Pages workflow at that time deployed only when Pages was already enabled.
- Example postmortems in `docs/incidents/`, including the Node.js rollback reference incident. The others are labeled as examples.
- `examples/grok-bot/` shows a Grok Bot or Grok Build agent using the MCP server.
- Line coverage is held at 90% or higher, including the MCP stdio loop and the image path.

## [0.2.0] - 2026-12-06

- Read-only agent mode. Grok calls journal, service, and apt tools, then returns a JSON-schema runbook. Mutating steps are recorded only after an explicit approval and are never executed. Every tool call is written to the audit log.
- Journal triage with clustering and dedupe.
- stdio MCP server (`homelab-copilot mcp`) for Grok Build, Grok Bot, and other clients.
- Weekly digest, a redacted X recap that is never posted, and screenshot diagnosis through Grok image understanding when AI is enabled.
- Prometheus `/metrics` and a `homelab_copilot.collectors` plugin entry point, with an example plugin.
- Golden eval cases run against the mock provider in CI. `homelab-copilot eval --live` calls Grok only when `XAI_API_KEY` is set.
- Streaming explain endpoint and Responses API structured outputs.

## [0.1.0] - 2026-12-06

First public release.

- Collect CPU, memory, disk, temperature, throttling, systemd units, apt holds and pending updates, Pi-hole (v6 with a v5 fallback), Homebridge, Tailscale, and optional Docker.
- Evaluate YAML rules with severity, dedup, cooldown, and SQLite history.
- Explain alerts and answer snapshot questions with Grok through the OpenAI-compatible xAI API. AI is off unless you set `XAI_API_KEY`. A mock provider works with no key and no network.
- Redact IPs, hostnames, usernames, MAC addresses, and tokens before anything can be sent, and cache explanations.
- Optional ntfy and generic webhook notifications.
- `homelab-copilot demo` serves a simulated Raspberry Pi 5 running Pi-hole, Homebridge, and Tailscale, including a Node.js major upgrade that broke a plugin and was rolled back and pinned.
- Server-rendered dashboard, Dockerfile, Compose file, and a systemd unit.
