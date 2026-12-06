# Contributing

Thanks for helping Homelab Copilot stay small, testable, and safe to run on a home server.

## Setup

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pre-commit install
pytest
ruff check src tests
mypy src
```

Python 3.11 or newer is required. CI runs 3.11 and 3.12.

## What a change should include

- A collector or rule change needs a unit test with the subprocess or HTTP call mocked. Do not hit a live Pi-hole, Homebridge, or the xAI API in tests.
- Behaviour that leaves the machine (Grok, ntfy, webhooks) must go through the redactor. Add a test that the outbound body does not contain the raw value.
- Keep the default path useful with no API key. Demo mode and the mock provider are part of the product, not a fallback to hide.
- Prefer the standard library and the existing dependencies. The dashboard stays server-rendered.

## Privacy

Do not commit personal information. That includes real names, email addresses, employer names, locations, tailnet names, hostnames, MAC addresses, and IP addresses that are not documentation ranges.

Use:

- host `pi`, user `admin`
- LAN addresses in `192.168.1.0/24`
- Tailscale-style addresses in `100.64.0.0/10`
- DNS names like `pi.example-tailnet.ts.net`

`tests/test_config_demo.py` scans the tree for emails and public IPs.

## Adding a collector

See [docs/writing-a-collector.md](docs/writing-a-collector.md). A missing binary or a refused connection should return a skipped result, not raise and not open an alert.

## Commit messages

Use a short imperative subject, for example `Add a quiet-hours window to notifications`.

## Reporting vulnerabilities

Use GitHub private vulnerability reporting. See [SECURITY.md](SECURITY.md). Do not open a public issue for a security report.
