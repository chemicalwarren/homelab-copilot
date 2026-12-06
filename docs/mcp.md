# MCP server

```bash
homelab-copilot mcp --demo
```

The process speaks JSON-RPC 2.0 on stdio with `Content-Length` framing (protocol `2024-11-05`). It is meant for Grok Build, Grok Bot, or any other MCP client on the same machine.

Tools:

| Name | Effect |
| --- | --- |
| `homelab_status` | Latest metric map |
| `list_alerts` | Open alerts |
| `explain_alert` | Explanation for one id. Uses the mock provider unless AI is enabled |

Resources: `homelab://status`, `homelab://alerts`.

Each call is appended to the audit log. See [examples/mcp.json](https://github.com/chemicalwarren/homelab-copilot/blob/main/examples/mcp.json), the [Grok Bot recipe](https://github.com/chemicalwarren/homelab-copilot/tree/main/examples/grok-bot), and [Built with Grok Build](grok-build.md).
