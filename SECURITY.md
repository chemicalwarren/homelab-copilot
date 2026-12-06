# Security policy

## Supported versions

| Version | Supported |
| --- | --- |
| 0.1.x | yes |

## Reporting a vulnerability

Use [GitHub private vulnerability reporting](https://github.com/chemicalwarren/homelab-copilot/security/advisories/new).

Do not open a public issue, and do not include live hostnames, tokens, or your tailnet name in the report. A maintainer will answer on the advisory.

## What this program does with secrets

- API keys and passwords are read from the environment. They are not written to SQLite, logs, or the dashboard.
- Before a prompt is sent to the xAI API, Homelab Copilot redacts IPv4, IPv6, hostnames, MAC addresses, home-directory usernames, email addresses, and common token shapes. The same redaction is applied to ntfy and webhook bodies.
- AI is off by default. Demo mode never calls the network, even if `XAI_API_KEY` is set in the environment.
- The HTTP server binds to `127.0.0.1` unless you change it. Set `HOMELAB_AUTH_TOKEN` if you expose `/api/*`.

## Hardening the service

The systemd unit runs as an unprivileged user with `NoNewPrivileges`, `ProtectSystem=strict`, and `ProtectHome`. Put the env file in `/etc/homelab-copilot/` and mode `0600`. Do not publish port 8787 on a router. Reach it over the tailnet or an SSH tunnel instead.
