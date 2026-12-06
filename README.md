# Homelab Copilot

[![CI](https://github.com/chemicalwarren/homelab-copilot/actions/workflows/ci.yml/badge.svg)](https://github.com/chemicalwarren/homelab-copilot/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

```bash
uvx --from git+https://github.com/chemicalwarren/homelab-copilot homelab-copilot demo
```

![Demo: dashboard, the held-Node alert, the investigation, and the runbook](docs/img/demo.gif)

A [WebM](docs/img/demo.webm) of the same walk-through is next to the GIF. The command above needs [uv](https://docs.astral.sh/uv/). It installs nothing into the system Python and never calls xAI.

Homelab Copilot is a self-hosted copilot for a Raspberry Pi or any small Linux server, built on the Grok API. It watches the host, and when something breaks Grok investigates with read-only tools (journal, service status, apt policy) and returns a structured runbook. Steps that would change the machine are shown for approval and are never run automatically. AI is off until you set `XAI_API_KEY`. The mock provider runs the same flows at no cost, including the real incident this project is about: a Node.js major upgrade that broke a Homebridge plugin, then was rolled back and pinned.

The reference setup is a Raspberry Pi 5 on Debian with Pi-hole, Homebridge, and Tailscale. Collectors skip cleanly when a service is not installed, so the same program is happy on a laptop that has none of those.

![Demo dashboard showing the Node.js rollback incident, live gauges, and a plain-English explanation](docs/img/dashboard.png)

## Features

- **Agent mode.** Grok tool-calling over read-only diagnostics, then a JSON-schema runbook (risk, steps, rollback). Tokens stream into the dashboard. Encrypted reasoning from one turn is sent back on the next. Mutating commands are logged as needing approval and are not executed.
- **Log triage.** Cluster and dedupe recent journal errors, then summarize them.
- **MCP server.** `homelab-copilot mcp` speaks stdio MCP so Grok Build, Grok Bot, or any MCP client can read status, alerts, and explanations.
- **Weekly digest, X recap, screenshot diagnosis.** A markdown report (optional ntfy or webhook), a redacted incident post that is never sent, and Grok image understanding for an error screenshot when AI is on.
- **Prometheus `/metrics`** and a `homelab_copilot.collectors` entry point for third-party collectors. See [examples/room_sensor](examples/room_sensor).
- Host metrics through psutil: CPU, memory, disk, load, uptime, temperature (`vcgencmd` or a thermal zone), and throttle flags.
- systemd units, apt pending updates, and held packages.
- Pi-hole v6 (`POST /api/auth`, summary, blocking, gravity age) with a v5 fallback.
- Homebridge via homebridge-config-ui-x: bridge status, plugin versions, Node version, and a warning for known-incompatible Node majors.
- Tailscale peers, online state, and node-key expiry from `tailscale status --json`.
- Optional Docker container health.
- YAML rules with severity, dedup, cooldown, and history in SQLite.
- Grok explanations and a snapshot chat, with redaction and a response cache.
- Deterministic mock explanations, including the Node.js rollback story, so demo mode needs no network.
- Optional ntfy and generic webhook notifications.
- Server-rendered UI. Jinja2 plus a small script that swaps HTML partials. No frontend build.

## Architecture

```mermaid
flowchart LR
  subgraph host [Home server]
    SYS[psutil / thermal]
    SD[systemd]
    APT[apt]
    PH[Pi-hole]
    HB[Homebridge]
    TS[Tailscale]
    DK[Docker]
  end
  COL[Collectors]
  RULES[Rules]
  DB[(SQLite and audit log)]
  AGENT[Read-only agent]
  MCP[MCP stdio]
  RED[Redaction]
  AI{AI on?}
  MOCK[Mock]
  GROK[Grok tools, schema, stream, image]
  UI[Dashboard]

  SYS --> COL
  SD --> COL
  APT --> COL
  PH --> COL
  HB --> COL
  TS --> COL
  DK --> COL
  COL --> RULES --> DB --> UI
  UI --> AGENT --> RED
  MCP --> DB
  RED --> AI
  AI -->|off or no key| MOCK --> UI
  AI -->|XAI_API_KEY| GROK --> AGENT
```

More detail is in [docs/architecture.md](docs/architecture.md).

## Quick start

### Demo in about ten seconds

```bash
pip install .
homelab-copilot demo
```

Open <http://127.0.0.1:8787>. The page is a simulated Pi. Eight days ago apt moved Node.js from 20.18.1 to 22.21.0, `homebridge-camera-ffmpeg` failed with a `NODE_MODULE_VERSION` mismatch, and Node was rolled back and held. Gravity is stale and one Tailscale peer is offline. Explanations are the mock provider. Nothing is sent to xAI.

### Install on the host

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install .
homelab-copilot check          # one sample, no server
homelab-copilot serve          # http://127.0.0.1:8787
```

`check` exits 1 when a critical alert is open, which makes it useful from cron.

`homelab-copilot export-preview --out site/demo` writes a static copy of the demo dashboard. The docs site is MkDocs Material (`mkdocs build`). `.github/workflows/pages.yml` publishes both once GitHub Pages is enabled for this repository, and the workflow succeeds without deploying when Pages is still off.

### Docker

```bash
docker compose up --build
```

The image is based on `python:3.12-slim-bookworm`, which publishes amd64 and arm64. Host CPU, temperature, apt, and the `tailscale` binary are more accurate when you run the systemd unit on the Pi. Compose is the easy way to try the dashboard and the HTTP collectors. See [deploy/homelab-copilot.service](deploy/homelab-copilot.service).

```bash
# arm64 on a Pi, or any mix of architectures
docker buildx build --platform linux/amd64,linux/arm64 -t homelab-copilot:0.3.0 .
```

## Configuration

Copy [deploy/config.example.yaml](deploy/config.example.yaml). The full field list is [docs/configuration.md](docs/configuration.md).

```bash
homelab-copilot serve --config /etc/homelab-copilot/config.yaml
```

Secrets are environment variables, not YAML: `XAI_API_KEY`, `PIHOLE_PASSWORD`, `PIHOLE_API_TOKEN`, `HOMEBRIDGE_USERNAME`, `HOMEBRIDGE_PASSWORD`, `HOMELAB_AUTH_TOKEN`.

## Grok

Homelab Copilot calls the OpenAI-compatible xAI API at `https://api.x.ai/v1`. The default model is `grok-4.7` and the default path is the Responses API (`POST /v1/responses`). Set `ai.api: chat` to use `/v1/chat/completions` instead. Both are configured in YAML. The model name is `ai.model`.

AI is **off by default**. Turning it on looks like this:

```yaml
ai:
  enabled: true
  provider: grok
  api: responses
  model: grok-4.7
  base_url: https://api.x.ai/v1
```

```bash
export XAI_API_KEY=...   # never commit this
```

If the key is missing, the mock provider answers and the page says so. You do not need a paid account to run the tests, the demo, or the dashboard.

When you click Explain, the app builds a prompt from the alert and a rounded snapshot, then redacts it **before** the HTTP call:

- IPv4 and IPv6 become `[ip-1]`, `[ip-2]`, …
- Hostnames, including tailnet names, become `[host-1]`
- MAC addresses become `[mac-1]`
- Usernames in `/home` and `/Users`, and `user=` fields, become `[user-1]`
- Bearer tokens, `sk-` / `xai-` style keys, JWTs, and long secrets become `[token-1]`

The same input always maps to the same placeholder inside one prompt, so the reply can still say "the offline peer" without ever seeing the real name. Replies are cached in SQLite. Notification bodies are redacted the same way. The local dashboard is not redacted, because you are the operator.

The system prompt tells Grok to use only the supplied facts, to prefer read-only checks, and not to suggest exposing a service to the internet. A typical reply is a short summary, likely causes, and ordered steps.

```text
lan 192.168.1.10 peer pi.example-tailnet.ts.net
→ lan [ip-1] peer [host-1]
```

Details and the threat model are in [docs/security.md](docs/security.md).

## Roadmap

Good first issues are marked. Start with [docs/writing-a-collector.md](docs/writing-a-collector.md).

- A second notifier backend such as Gotify. Good first issue.
- Wire `homelab-copilot mcp` into a Grok Bot listing. Good first issue.
- A Prometheus `/metrics` export of the same flat metric map. Good first issue.
- A SMART or NVMe temperature collector that skips when `smartctl` is absent. Good first issue.
- Quiet hours so a warning does not notify overnight.
- Sparklines drawn from the snapshot history that is already in SQLite.
- A sustained-condition window (`for: 5m`) in front of a threshold.
- Home Assistant long-term stats as another optional collector.

## Development

```bash
pip install -e ".[dev]"
pytest
ruff check src tests
mypy src
```

See [CONTRIBUTING.md](CONTRIBUTING.md). The license is [MIT](LICENSE), copyright the repository author.

## Documentation

- [Architecture](docs/architecture.md)
- [Agent mode](docs/agent.md)
- [MCP and Grok Build](docs/grok-build.md)
- [Plugins](docs/plugins.md)
- [Configuration reference](docs/configuration.md)
- [Writing a collector](docs/writing-a-collector.md)
- [Security and privacy](docs/security.md)
- [Changelog](CHANGELOG.md)
