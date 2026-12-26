# Homelab Copilot

A self-hosted copilot for a Raspberry Pi or any small Linux server. It watches the host. When something breaks, Grok investigates with read-only tools and returns a runbook. Steps that would change the machine are shown for approval and are never run.

```bash
uvx --from git+https://github.com/chemicalwarren/homelab-copilot homelab-copilot demo
```

That command needs [uv](https://docs.astral.sh/uv/). It does not call xAI. Open <http://127.0.0.1:8787>.

![Demo: dashboard, the held-Node alert, the investigation, and the runbook](img/demo.gif)

The reference story is a Node.js major upgrade that broke a Homebridge plugin, then was rolled back and pinned. Read the [write-up](incidents/node-rollback.md), or open the [static demo](demo.md) that ships with these pages. The dashboard draws sparklines from snapshot history, and rules can wait out a brief spike with `for: 5m`.

AI stays off until you set `XAI_API_KEY`. The mock provider runs the same dashboard, chat, and agent flows at no cost.
