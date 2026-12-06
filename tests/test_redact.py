"""Redaction runs before any provider can see a prompt."""

from __future__ import annotations

from homelab_copilot.ai.redact import Redactor

SECRET_EMAIL = "admin" + "@" + "example.com"
TOKEN = "sk-" + "abcDEF1234567890xyz"
JWT = (
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
    "eyJzdWIiOiIxMjM0NTY3ODkwIn0."
    "dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"
)


def test_redacts_identifiers_and_keeps_placeholders_stable() -> None:
    raw = "\n".join(
        [
            "lan 192.168.1.10 and again 192.168.1.10 peer 100.64.0.2",
            "dns pi.example-tailnet.ts.net",
            "v6 2001:db8::1 and fe80::1",
            "mac aa:bb:cc:dd:ee:ff",
            f"mail {SECRET_EMAIL}",
            f"Authorization: Bearer {TOKEN}",
            f"key {TOKEN}",
            f"jwt {JWT}",
            "password=s3cret-value",
            "https://admin:s3cret-value@192.168.1.10/admin",
            "path /home/admin/.config and user=admin",
            'json {"username": "admin"}',
            "unit homebridge.service stays",
            "hex " + "ab" * 20,
        ]
    )
    redactor = Redactor()
    cleaned = redactor.redact(raw)
    assert cleaned == redactor.redact(cleaned)
    for secret in (
        "192.168.1.10",
        "100.64.0.2",
        "2001:db8::1",
        "fe80::1",
        "pi.example-tailnet.ts.net",
        "aa:bb:cc:dd:ee:ff",
        SECRET_EMAIL,
        TOKEN,
        JWT,
        "s3cret-value",
        "ab" * 20,
    ):
        assert secret not in cleaned
    assert cleaned.count("[ip-1]") >= 2
    assert "[ip-2]" in cleaned
    assert "[host-1]" in cleaned
    assert "[mac-1]" in cleaned
    assert "[email-1]" in cleaned
    assert "[user-1]" in cleaned
    assert "homebridge.service" in cleaned
    assert "/home/[user-" in cleaned


def test_redact_object_walks_nested_values() -> None:
    cleaned = Redactor().redact_obj({"ip": "192.168.1.20", "peers": ["100.64.0.8"], "n": 3})
    assert cleaned["n"] == 3
    assert "192.168.1.20" not in str(cleaned)
    assert "100.64.0.8" not in str(cleaned)


def test_empty_string_is_unchanged() -> None:
    assert Redactor().redact("") == ""
