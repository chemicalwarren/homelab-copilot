# Architecture

Homelab Copilot is one Python process. Collectors read the machine, a rules engine turns the latest sample into alerts, SQLite remembers them, and the dashboard asks an explainer only when you click.

```mermaid
flowchart LR
  subgraph host [Home server]
    SYS[psutil and thermal zones]
    SD[systemd]
    APT[apt]
    PH[Pi-hole API]
    HB[Homebridge UI]
    TS[tailscale status]
    DK[docker CLI]
  end
  COL[Collectors]
  RULES[Rules engine]
  DB[(SQLite and audit log)]
  AGENT[Read-only agent]
  MCP[MCP stdio]
  RED[Redaction]
  AI{AI enabled and key set?}
  MOCK[Mock provider]
  GROK[Grok tools, schema, stream, image]
  UI[FastAPI and Jinja]
  NOTE[ntfy or webhook]

  SYS --> COL
  SD --> COL
  APT --> COL
  PH --> COL
  HB --> COL
  TS --> COL
  DK --> COL
  COL --> RULES
  RULES --> DB
  RULES --> NOTE
  DB --> UI
  DB --> MCP
  UI --> AGENT
  AGENT --> RED
  RED --> AI
  AI -->|no| MOCK
  AI -->|yes| GROK
  GROK --> AGENT
  MOCK --> UI
  GROK --> UI
```

## Process

1. `Monitor.collect_once` runs every enabled collector in a small thread pool. A collector that cannot find its tool returns `skipped=True`. An unexpected exception becomes `ok=False` and does not stop the others.
2. Scalar fields and lists of strings are promoted to dotted metrics such as `system.cpu_percent` and `tailscale.offline_peers`. Nested objects stay on the collector payload for the dashboard.
3. `evaluate` walks the YAML rules. A rule whose metric is missing is not evaluated, so a machine without Pi-hole does not resolve or raise Pi-hole alerts. A rule with `for` stays pending until SQLite snapshot history shows the condition for that whole duration.
4. `Store.sync_alerts` opens, updates, or resolves rows. A notification is sent only when an alert is opened, or reopened after the cooldown. Repeating samples while it stays open are deduplicated. Quiet hours skip ntfy and webhook delivery and write `notify.suppressed` to the audit log.
5. The FastAPI app renders the latest snapshot, including SVG sparklines from the last few hours of host metrics. Explain and chat build a text context, redact it, then call the mock provider or Grok. Successful replies are cached in SQLite for `ai.cache_ttl_seconds`.

## Reference host

The demo and the example config describe one machine: a Raspberry Pi 5 on Debian, with Pi-hole, Homebridge, and Tailscale. Docker is present in the collector set but skipped, which is the intended "service not installed" path. The same binary runs on any Linux host. systemd, apt, vcgencmd, tailscale, and docker are all optional.

## Packages

| Path | Role |
| --- | --- |
| `collectors/` | One class per source. Parsers are pure functions. |
| `rules/` | Load and evaluate YAML, including `for` windows. |
| `store.py` | Snapshots, alerts, events, and the AI cache. |
| `ai/` | Prompts, redaction, Grok, and the mock. |
| `notify/` | ntfy and a JSON webhook. |
| `demo/` | The simulated Pi and the Node.js incident. |
| `web/` | Jinja templates and the small page script. |
| `app.py` / `cli.py` | HTTP routes and `serve`, `check`, `explain`, `demo`. |

## Explain sequence

```mermaid
sequenceDiagram
  participant Op as Operator
  participant UI as Dashboard
  participant Red as Redactor
  participant Cache as SQLite cache
  participant Model as Mock or Grok
  Op->>UI: Explain this alert
  UI->>Red: snapshot plus alert text
  Red->>Cache: hash of the redacted prompt
  alt cache hit
    Cache-->>UI: stored explanation
  else cache miss
    UI->>Model: redacted prompt only
    Model-->>UI: summary, causes, steps
    UI->>Cache: store the reply
  end
```

Volatile percentages in the prompt are rounded to integers so a one-point CPU change does not bust the cache. The alert message still carries the exact value the rule saw.
