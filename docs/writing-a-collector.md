# Writing a collector

A collector is a class with a `name` and a `collect` method that returns a `CollectorResult`. It must not raise when the thing it watches is not installed.

```python
from homelab_copilot.collectors.base import Collector, skipped
from homelab_copilot.models import CollectorResult


class UpsCollector(Collector):
    name = "ups"

    def collect(self) -> CollectorResult:
        proc = self._run(["apcaccess", "status"], 3.0)
        if proc is None:
            return skipped(self.name, "apcaccess not found")
        if proc.returncode != 0:
            return CollectorResult(name=self.name, ok=False, error=proc.stderr.strip())
        return CollectorResult(name=self.name, ok=True, data={"charge_percent": 94.0})
```

## Rules of the result

- `skipped=True` means the dependency is absent. Rules that read your metrics are not evaluated, so old alerts are left alone and new ones are not opened.
- `ok=False` means the service appears to be there but the read failed (bad credentials, unexpected output).
- Put numbers, strings, bools, and lists of strings in `data` if a rule should see them. They are promoted to `ups.charge_percent`. Lists of objects stay on the payload for the template and are not copied into the metric map.
- Never put a password, token, or raw environment value in `data`.

## Wire it in

1. Add a settings model in `config.py` and a field on `CollectorsSettings`.
2. Construct the collector from `build_collectors` when it is enabled.
3. Add a default rule only if a missing metric must stay quiet on hosts that do not run the service. Do not alert on absence.
4. Teach `web/view.py` how to render a card, and add a paragraph to the dashboard template if the card should be visible.
5. Test the parser with a fixture string, and test `collect` with a fake command runner or `respx`. Include the skip path.

## Demo

If the collector matters to the reference Pi, add a static payload in `demo/fixture.py`. If the reference host does not use it, add a skipped result the way Docker does, so the dashboard shows the graceful path.

## Redaction

Anything in the metric map can be copied into a Grok prompt. Hostnames, IPs, and usernames are redacted later, but you should still avoid putting secrets in the payload. Add a case to `tests/test_redact.py` if you introduce a new identifier shape.
