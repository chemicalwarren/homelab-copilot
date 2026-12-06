"""Collectors parse host tools and skip when a service is absent."""

from __future__ import annotations

import json
import subprocess
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
import respx

from homelab_copilot.collectors.apt import AptCollector, parse_held, parse_upgradable
from homelab_copilot.collectors.base import command_missing, promote_metrics, run_command
from homelab_copilot.collectors.docker_ctl import DockerCollector, parse_docker_ps
from homelab_copilot.collectors.homebridge import (
    HomebridgeCollector,
    node_is_incompatible,
    parse_homebridge,
    parse_node_major,
)
from homelab_copilot.collectors.pihole import (
    PiholeCollector,
    gravity_age_hours,
    normalize_pihole_base,
    parse_v5,
    parse_v6,
)
from homelab_copilot.collectors.registry import build_collectors
from homelab_copilot.collectors.static import StaticCollector
from homelab_copilot.collectors.system import (
    SystemCollector,
    parse_throttled,
    parse_vcgencmd_temp,
    read_device_model,
    read_os_name,
    read_thermal_celsius,
)
from homelab_copilot.collectors.systemd import SystemdCollector, parse_systemctl_show
from homelab_copilot.collectors.tailscale import (
    TailscaleCollector,
    expiry_days,
    parse_tailscale_status,
)
from homelab_copilot.config import (
    DockerSettings,
    HomebridgeSettings,
    PiholeSettings,
    Settings,
)
from homelab_copilot.models import CollectorResult


class _Mem:
    percent = 41.0
    used = 100 * 1024 * 1024
    total = 200 * 1024 * 1024


class _Disk:
    percent = 62.0
    used = 2 * 1024**3
    total = 8 * 1024**3


class _Psutil:
    def cpu_percent(self, interval: float | None = None) -> float:
        return 18.0

    def virtual_memory(self) -> _Mem:
        return _Mem()

    def disk_usage(self, path: str) -> _Disk:
        return _Disk()

    def getloadavg(self) -> tuple[float, float, float]:
        return (0.4, 0.3, 0.2)

    def boot_time(self) -> float:
        return time.time() - 3600

    def cpu_count(self) -> int:
        return 4


class _NoLoad(_Psutil):
    def getloadavg(self) -> tuple[float, float, float]:
        raise OSError("unsupported")


class _BrokenPsutil:
    def cpu_percent(self, interval: float | None = None) -> float:
        raise RuntimeError("no counters")


def _completed(argv: list[str], stdout: str, code: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(argv, code, stdout, "")


def test_system_collector_prefers_vcgencmd(tmp_path: Path) -> None:
    def runner(argv: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
        if "measure_temp" in argv:
            return _completed(argv, "temp=48.5'C\n")
        return _completed(argv, "throttled=0x4\n")

    result = SystemCollector(runner=runner, psutil_mod=_Psutil(), sys_root=tmp_path).collect()
    assert result.ok
    assert result.data["temperature_c"] == 48.5
    assert result.data["temperature_source"] == "vcgencmd"
    assert result.data["throttled"] is True
    assert "currently-throttled" in result.data["throttle_flags"]
    assert result.data["uptime_seconds"] >= 3590


def test_system_thermal_zone_and_history_bits(tmp_path: Path) -> None:
    zone = tmp_path / "sys" / "class" / "thermal" / "thermal_zone0"
    zone.mkdir(parents=True)
    (zone / "temp").write_text("51200\n", encoding="utf-8")
    (zone / "type").write_text("cpu-thermal\n", encoding="utf-8")
    model = tmp_path / "proc" / "device-tree"
    model.mkdir(parents=True)
    (model / "model").write_text("Raspberry Pi 5\x00", encoding="utf-8")

    def runner(argv: list[str], timeout: float) -> None:
        return None

    result = SystemCollector(runner=runner, psutil_mod=_NoLoad(), sys_root=tmp_path).collect()
    assert result.data["temperature_c"] == 51.2
    assert result.data["temperature_source"] == "cpu-thermal"
    assert result.data["load_1"] == 0.0
    assert result.data["model"] == "Raspberry Pi 5"
    assert result.data["throttled"] is None


def test_system_failure_and_parsers(tmp_path: Path) -> None:
    result = SystemCollector(psutil_mod=_BrokenPsutil(), sys_root=tmp_path).collect()
    assert result.ok is False
    assert parse_vcgencmd_temp("nope") is None
    assert parse_throttled("nope")["throttled"] is None
    parsed = parse_throttled("throttled=0x50000")
    assert parsed["throttled"] is False
    assert "under-voltage-occurred" in parsed["throttle_flags"]
    assert read_thermal_celsius(tmp_path) == (None, None)
    assert read_device_model(tmp_path) is None
    assert read_os_name()
    junk = tmp_path / "thermal_zone1"
    junk.mkdir()
    (junk / "temp").write_text("nope", encoding="utf-8")
    assert read_thermal_celsius(tmp_path) == (None, None)


def test_systemd_and_apt_skip_or_parse() -> None:
    assert (
        parse_systemctl_show(
            "Id=homebridge.service\nActiveState=inactive\nSubState=dead\nLoadState=loaded\n\n"
            "Id=missing.service\nActiveState=inactive\nLoadState=not-found\n"
        )[0]["active"]
        is False
    )
    show = (
        "Id=homebridge.service\nActiveState=inactive\nSubState=dead\n"
        "UnitFileState=enabled\nLoadState=loaded\n"
    )

    def runner(argv: list[str], timeout: float) -> subprocess.CompletedProcess[str] | None:
        if argv[0] == "systemctl":
            return _completed(argv, show)
        return None

    result = SystemdCollector(["homebridge.service"], runner=runner).collect()
    assert result.data["inactive_units"] == ["homebridge.service"]
    assert SystemdCollector([], runner=runner).collect().skipped
    assert SystemdCollector(["x"], runner=lambda argv, timeout: None).collect().skipped
    failed = SystemdCollector(
        ["x"],
        runner=lambda argv, timeout: _completed(argv, "", code=1),
    ).collect()
    assert failed.ok is False

    assert parse_upgradable("Listing...\ncurl/bookworm 1.2 amd64 [upgradable from: 1.1]\n") == [
        "curl"
    ]
    assert parse_held("nodejs\n\n") == ["nodejs"]
    apt = AptCollector(
        runner=lambda argv, timeout: _completed(
            argv, "curl/stable 1 amd64 [upgradable from: 0]\n" if argv[0] == "apt" else "nodejs\n"
        )
    ).collect()
    assert apt.data["pending_count"] == 1
    assert apt.data["held"] == ["nodejs"]
    assert AptCollector(runner=lambda argv, timeout: None).collect().skipped
    errored = AptCollector(
        runner=lambda argv, timeout: _completed(argv, "", code=1) if argv[0] == "apt" else None
    ).collect()
    assert errored.ok is False


def test_pihole_v6_and_v5() -> None:
    now = datetime(2026, 12, 6, tzinfo=UTC)
    assert normalize_pihole_base("http://127.0.0.1/admin/") == "http://127.0.0.1"
    assert gravity_age_hours("nope", now) is None
    summary = {
        "queries": {"total": 10, "blocked": 2, "percent_blocked": 20},
        "gravity": {"domains_being_blocked": 100, "last_update": now.timestamp() - 7200},
        "clients": {"active": 1},
    }
    parsed = parse_v6(summary, {"blocking": "enabled"}, now)
    assert parsed["api"] == "v6"
    assert parsed["blocking"] is True
    assert parsed["gravity_age_hours"] == 2.0
    v5 = parse_v5(
        {
            "status": "enabled",
            "dns_queries_today": "10",
            "ads_blocked_today": "2",
            "ads_percentage_today": "20",
            "domains_being_blocked": "100",
            "unique_clients": "1",
            "gravity_last_updated": {"absolute": now.timestamp() - 3600},
        },
        now,
    )
    assert v5["api"] == "v5"
    assert v5["gravity_age_hours"] == 1.0

    with respx.mock:
        respx.post("http://pi.local/api/auth").mock(
            return_value=httpx.Response(200, json={"session": {"valid": True, "sid": "sid-1"}})
        )
        respx.get("http://pi.local/api/stats/summary").mock(
            return_value=httpx.Response(200, json=summary)
        )
        respx.get("http://pi.local/api/dns/blocking").mock(
            return_value=httpx.Response(200, json={"blocking": False})
        )
        result = PiholeCollector(
            PiholeSettings(base_url="http://pi.local"),
            client=httpx.Client(),
            now=now,
        ).collect()
    assert result.ok
    assert result.data["blocking"] is False

    with respx.mock:
        respx.post("http://pi.local/api/auth").mock(return_value=httpx.Response(404))
        respx.get("http://pi.local/admin/api.php").mock(
            return_value=httpx.Response(
                200,
                json={"status": "disabled", "dns_queries_today": "3", "ads_percentage_today": "1"},
            )
        )
        fallback = PiholeCollector(
            PiholeSettings(base_url="http://pi.local"),
            client=httpx.Client(),
            now=now,
        ).collect()
    assert fallback.data["api"] == "v5"
    assert fallback.data["blocking"] is False

    with respx.mock:
        respx.post("http://pi.local/api/auth").mock(side_effect=httpx.ConnectError("down"))
        skipped = PiholeCollector(
            PiholeSettings(base_url="http://pi.local"),
            client=httpx.Client(),
        ).collect()
    assert skipped.skipped
    assert "not reachable" in (skipped.skip_reason or "")


def test_pihole_auth_failure() -> None:
    with respx.mock:
        respx.post("http://pi.local/api/auth").mock(
            return_value=httpx.Response(200, json={"session": {"valid": False}})
        )
        respx.get("http://pi.local/admin/api.php").mock(return_value=httpx.Response(404))
        result = PiholeCollector(
            PiholeSettings(base_url="http://pi.local"),
            client=httpx.Client(),
        ).collect()
    assert result.ok is False
    assert "authentication" in (result.error or "")


def test_homebridge_and_node_major() -> None:
    assert parse_node_major("v20.18.1") == 20
    assert parse_node_major("") is None
    assert node_is_incompatible(22, [22]) is True
    parsed = parse_homebridge(
        status_payload={"status": "up", "version": "1.8.4"},
        version_payload=None,
        node_payload="v22.1.0",
        plugins_payload=[
            {
                "name": "homebridge-camera-ffmpeg",
                "installedVersion": "3.1.4",
                "updateAvailable": True,
            }
        ],
        incompatible_majors=[22],
    )
    assert parsed["incompatible"] is True
    assert parsed["plugin_update_count"] == 1

    with respx.mock:
        respx.post("http://hb.local:8581/api/auth/login").mock(
            return_value=httpx.Response(200, json={"access_token": "token-1"})
        )
        respx.get("http://hb.local:8581/api/status/homebridge").mock(
            return_value=httpx.Response(200, json={"status": "down", "version": "1.8.4"})
        )
        respx.get("http://hb.local:8581/api/status/homebridge-version").mock(
            return_value=httpx.Response(404)
        )
        respx.get("http://hb.local:8581/api/status/node-version").mock(
            return_value=httpx.Response(200, json={"currentVersion": "v20.18.1"})
        )
        respx.get("http://hb.local:8581/api/plugins").mock(
            return_value=httpx.Response(200, json=[])
        )
        monkey = httpx.Client()
        result = HomebridgeCollector(
            HomebridgeSettings(base_url="http://hb.local:8581"),
            client=monkey,
        ).collect()
    assert result.data["running"] is False
    assert result.data["node_major"] == 20

    with respx.mock:
        respx.get("http://hb.local:8581/api/status/homebridge").mock(
            return_value=httpx.Response(401)
        )
        denied = HomebridgeCollector(
            HomebridgeSettings(base_url="http://hb.local:8581"),
            client=httpx.Client(),
        ).collect()
    assert denied.ok is False
    with respx.mock:
        respx.get("http://hb.local:8581/api/status/homebridge").mock(
            side_effect=httpx.ConnectError("down")
        )
        missing = HomebridgeCollector(
            HomebridgeSettings(base_url="http://hb.local:8581"),
            client=httpx.Client(),
        ).collect()
    assert missing.skipped


def test_tailscale_and_docker() -> None:
    now = datetime(2026, 12, 6, tzinfo=UTC)
    assert expiry_days("0001-01-01T00:00:00Z", now) is None
    assert expiry_days("not-a-date", now) is None
    soon = (now + timedelta(days=3)).isoformat().replace("+00:00", "Z")
    payload = {
        "BackendState": "Running",
        "Self": {
            "HostName": "pi",
            "DNSName": "pi.example-tailnet.ts.net.",
            "Online": True,
            "TailscaleIPs": ["100.64.0.1"],
            "KeyExpiry": soon,
        },
        "Peer": {
            "node": {
                "HostName": "phone",
                "Online": False,
                "OS": "iOS",
                "TailscaleIPs": ["100.64.0.3"],
                "DNSName": "phone.example-tailnet.ts.net.",
            }
        },
    }
    parsed = parse_tailscale_status(payload, now)
    assert parsed["offline_peers"] == ["phone"]
    assert parsed["key_expiry_days"] == 3.0
    assert parsed["dns_name"] == "pi.example-tailnet.ts.net"

    def runner(argv: list[str], timeout: float) -> subprocess.CompletedProcess[str] | None:
        if argv[0] == "tailscale":
            return _completed(argv, json.dumps(payload))
        return None

    assert TailscaleCollector(runner=runner, now=now).collect().data["self_name"] == "pi"
    assert TailscaleCollector(runner=lambda argv, timeout: None).collect().skipped
    bad = TailscaleCollector(runner=lambda argv, timeout: _completed(argv, "nope")).collect()
    assert bad.ok is False
    failed = TailscaleCollector(runner=lambda argv, timeout: _completed(argv, "", code=1)).collect()
    assert failed.ok is False

    text = "\n".join(
        [
            json.dumps({"Names": "ok", "State": "running", "Status": "Up 2 hours", "Image": "a"}),
            json.dumps(
                {
                    "Names": "bad",
                    "State": "running",
                    "Status": "Up 2 hours (unhealthy)",
                    "Image": "b",
                }
            ),
            json.dumps({"Names": "gone", "State": "exited", "Status": "Exited (0)", "Image": "c"}),
            "not-json",
        ]
    )
    docker = parse_docker_ps(text)
    assert docker["unhealthy_count"] == 1
    assert docker["running_count"] == 2
    assert docker["stopped_count"] == 1
    collected = DockerCollector(runner=lambda argv, timeout: _completed(argv, text)).collect()
    assert collected.data["total_count"] == 3
    assert DockerCollector(runner=lambda argv, timeout: None).collect().skipped
    assert command_missing(None) is True


def test_registry_and_static_and_promote() -> None:
    settings = Settings()
    names = [collector.name for collector in build_collectors(settings)]
    assert "docker" not in names
    assert "pihole" in names
    enabled = settings.model_copy(
        update={
            "collectors": settings.collectors.model_copy(
                update={"docker": DockerSettings(enabled=True)}
            )
        }
    )
    assert "docker" in [collector.name for collector in build_collectors(enabled)]
    skipped = StaticCollector("docker", skipped_reason="not used").collect()
    broken = StaticCollector("system", error="boom").collect()
    metrics = promote_metrics(
        {
            "system": CollectorResult(
                name="system", ok=True, data={"cpu_percent": 1, "flags": ["a"]}
            ),
            "docker": skipped,
            "extra": broken,
        }
    )
    assert metrics["system.cpu_percent"] == 1
    assert metrics["docker.skipped"] is True
    assert metrics["extra.available"] is False
    assert run_command(["/no/such/homelab-binary"], 1) is None


def test_homebridge_login_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOMEBRIDGE_USERNAME", "admin")
    monkeypatch.setenv("HOMEBRIDGE_PASSWORD", "secret")
    with respx.mock:
        respx.post("http://hb.local:8581/api/auth/login").mock(return_value=httpx.Response(401))
        result = HomebridgeCollector(
            HomebridgeSettings(base_url="http://hb.local:8581"),
            client=httpx.Client(),
        ).collect()
    assert "rejected" in (result.error or "")
