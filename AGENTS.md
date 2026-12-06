# Working on Homelab Copilot

This repo is developed with coding agents (Grok Build and others). Read this before editing.

## Invariants

- Python 3.11+, FastAPI, Jinja, no frontend build.
- AI is off unless `ai.enabled` is true and `XAI_API_KEY` is set. Demo mode forces the mock provider.
- Do not add a paid dependency or a live call to api.x.ai in tests. Mock HTTP with respx or `httpx.MockTransport`.
- Tools the agent can run are read-only. A step with `effect: mutating` is shown to a person and never executed, even after they record approval.
- Redact IPs, hostnames, usernames, MACs, and tokens before text is sent to Grok, ntfy, or a webhook. Log tool calls in the audit table. Do not log image bytes; log a sha256 and a size.
- No personal data in fixtures, docs, screenshots, or commit messages. Use `pi`, `admin`, `192.168.1.10`, `100.64.0.1`, and `pi.example-tailnet.ts.net`.

## Checks

```bash
pytest
ruff check src tests
ruff format --check src tests
mypy src
```

Coverage must stay at or above 85%.

## API shape

Grok calls use the Responses API at `https://api.x.ai/v1/responses` with model `grok-4.7`:

- client tools: `{ "type": "function", "name", "description", "parameters" }`
- structured output: `text.format` with `type: json_schema`
- streaming: `stream: true` and `response.output_text.delta`
- images: `input_image` with a data URL

See [docs/grok-build.md](docs/grok-build.md).

## Where to extend

- A new collector implements `Collector` and is registered under the `homelab_copilot.collectors` entry point. [docs/plugins.md](docs/plugins.md).
- A new read-only agent tool is added to `READONLY` and `TOOL_SPECS` together, with a unit-name or package-name allowlist. Do not pass a free-form shell string to `subprocess`.
