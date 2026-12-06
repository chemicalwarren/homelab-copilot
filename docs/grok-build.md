# Built with Grok Build

Homelab Copilot is an open-source project for people who run a small Linux server and want Grok in the loop without giving it the keys to the machine.

## How the code uses the API

The client in `src/homelab_copilot/ai/grok.py` talks to `https://api.x.ai/v1/responses`. The default model id is `grok-4.7`, which the models page lists as the current flagship for code and chat, including image understanding.

| Capability | Where | Docs |
| --- | --- | --- |
| Function tools | Agent investigation | [Function calling and structured outputs](https://docs.x.ai/developers/model-capabilities/text/structured-outputs) |
| JSON schema | Runbook, triage, screenshot diagnosis | same page, `text.format.type = json_schema` |
| Streaming | `GET /api/alerts/{id}/explain/stream` and the agent loop | [Streaming](https://docs.x.ai/developers/tools/streaming-and-sync) |
| Image input | `homelab-copilot diagnose-image` | [Image understanding](https://docs.x.ai/developers/model-capabilities/images/understanding) |

Nothing in CI calls the API. `homelab-copilot eval` checks golden cases against the mock provider. Add `--live` only on a machine where you have exported `XAI_API_KEY`.

## Grok Build and Grok Bot

Both can attach a local stdio MCP server. The example config is [examples/mcp.json](../examples/mcp.json):

```json
{
  "mcpServers": {
    "homelab-copilot": {
      "command": "homelab-copilot",
      "args": ["mcp", "--demo"]
    }
  }
}
```

The server exposes `homelab_status`, `list_alerts`, and `explain_alert`, plus `homelab://status` and `homelab://alerts`. Every tool is read-only. Point the command at a real config with `--config` when you leave the demo.

Grok Build can also edit this repository. [AGENTS.md](../AGENTS.md) is the note for that agent: what not to break, and how to run the checks.

## Sharing on X

`homelab-copilot recap` drafts a short, redacted note about an incident. It prints the text and stops. There is no X client in this project.
