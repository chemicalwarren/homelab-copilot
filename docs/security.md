# Security and privacy

Homelab Copilot is a local tool. The interesting risk is not the dashboard itself. It is copying a snapshot of your house onto someone else's API, or binding the port where you did not mean to.

## Threat model

Homelab Copilot assumes the person at the keyboard is the administrator and the network path to port 8787 is trusted (localhost or a tailnet). It does not assume the model is trusted with shell access.

| Action | What happens |
| --- | --- |
| Read a metric, journal, or package policy | Allowed. The argv is fixed and the unit or package name is validated. |
| Model asks for any other tool | Refused. The attempt is stored in `audit_log`. |
| Runbook step marked mutating | Shown in the UI. Approval writes an audit row and does not execute the command. |
| Explain, digest, triage, recap | Text is redacted before it can be sent. The X recap is printed only. |
| Screenshot diagnosis | Bytes stay local while AI is off. When AI is on, the upload is the explicit send. The audit log stores a sha256 and the size, not the image. |
| MCP clients | Same read-only tools. A client cannot add a tool. |

There is no path in this version that runs `systemctl restart`, `apt-get install`, or an arbitrary shell.

## What stays on the machine

With the defaults (`ai.enabled: false`), nothing is sent to xAI. Explanations come from the mock provider. Demo mode forces that path even when `XAI_API_KEY` is present, so trying the story cannot leak a key or a prompt.

SQLite holds samples, alerts, and cached replies. It does not hold the API key. The key is read from the environment at request time and sent only as an `Authorization` header.

## What redaction removes

The redactor runs on the prompt and on notification bodies. The same value always becomes the same placeholder inside one prompt, so the model can still tell two peers apart.

| Shape | Placeholder |
| --- | --- |
| IPv4 and IPv6 | `[ip-1]` |
| DNS names, including `*.ts.net` | `[host-1]` |
| MAC addresses | `[mac-1]` |
| Email addresses | `[email-1]` |
| `/home/<name>` and `/Users/<name>` | `/home/[user-1]` |
| `user=` and `"username"` values | `[user-1]` |
| Bearer tokens, `sk-` / `xai-` / `ghp_` keys, JWTs, long hex, assigned passwords | `[token-1]` |

Unit names such as `homebridge.service` are not treated as hostnames. A second pass over an already redacted string does not renumber placeholders.

The dashboard still shows the real addresses. Redaction is for text that can leave the host, not for the local UI. Tests in `tests/test_redact.py` and `tests/test_ai.py` assert that a raw address is absent from the HTTP body and that the bearer header is the only place the API key appears.

## Network exposure

- Default bind is `127.0.0.1:8787`.
- Docker Compose sets `HOMELAB_HOST=0.0.0.0` and publishes the port. Do not forward that port from your router. Use Tailscale or an SSH tunnel.
- `HOMELAB_AUTH_TOKEN` protects `/api/*` only. The HTML pages are meant for a trusted network. If you need both locked down, put a proxy with authentication in front.

## Notifications

ntfy and webhook payloads are redacted. The webhook URL itself is the destination you configured, so it is not rewritten. Do not put a secret in an alert message and expect the dashboard to hide it from you. Expect it to be hidden from the provider.

## Supply chain

Dependencies are pinned loosely in `pyproject.toml` and reviewed by Dependabot. There is no telemetry library. The only outbound calls the program can make are the ones you enable: Pi-hole, Homebridge, Grok, ntfy, and the webhook.

## What we will not store in git

Real names, email addresses, locations, tailnet names, and public IP addresses do not belong in issues, fixtures, or screenshots. Use `pi`, `admin`, `192.168.1.10`, `100.64.0.1`, and `pi.example-tailnet.ts.net`.
