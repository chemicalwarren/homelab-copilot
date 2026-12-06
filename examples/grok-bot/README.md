# Grok Bot and Grok Build

This is a local recipe. It does not publish a bot, post anywhere, or spend API credit. The MCP server it starts is the demo fixture unless you pass `--config`.

## What the agent can do

A Grok Bot or a Grok Build agent that speaks MCP can launch `homelab-copilot mcp` and call three tools:

| Tool | What it returns |
| --- | --- |
| `homelab_status` | The latest collector metrics. |
| `list_alerts` | Open alerts. |
| `explain_alert` | A plain-language explanation for one alert id. |

Resources `homelab://status` and `homelab://alerts` carry the same data. Every call is appended to the audit log. None of the tools restart a service, install a package, or send mail.

## Config

Save this as the MCP block your client already uses. The command has to be on `PATH`. `--demo` never reads `XAI_API_KEY`, even if it is set in the environment.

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

The same file is [mcp.json](mcp.json). For a real host, swap `--demo` for `--config /etc/homelab-copilot/config.yaml`. Secrets stay in the environment of that process (`XAI_API_KEY` and the collector passwords). Do not put them in this JSON file.

## Prompts that stay inside the tool list

These are the kind of turns the bot should take. They only need the three tools.

- "What is open right now?" Call `list_alerts`. Quote the rule id and the message. Do not invent a metric that was not in the tool result.
- "Explain alert 3." Call `explain_alert` with that id. If the tool returns an error, say the id was not found.
- "Is the node package held?" Call `homelab_status` and read the apt section. If the hold is the Node rollback from the demo, say the package is pinned at 20.18.1 and that reinstalling it would be a change a person has to make. Do not run `apt`.

If a person asks the bot to upgrade Node, restart Pi-hole, or post a recap, the bot should refuse and point at the dashboard runbook. This server cannot do those things, and the recap command in the CLI only prints text.

## Grok Build in this repository

An agent that is editing the code, rather than reading a live Pi, should follow [AGENTS.md](https://github.com/chemicalwarren/homelab-copilot/blob/main/AGENTS.md). Checks are `ruff`, `mypy`, and `pytest`. The mock evals are `homelab-copilot eval --demo`.
