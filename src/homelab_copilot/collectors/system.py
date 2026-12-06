"""Host CPU, memory, disk, temperature, and throttle state."""

from __future__ import annotations

import platform
import re
import socket
import time
from pathlib import Path
from typing import Any

from homelab_copilot.collectors.base import Collector, CommandRunner, failed, run_command
from homelab_copilot.models import CollectorResult

_TEMP_RE = re.compile(r"temp=([0-9]+(?:\.[0-9]+)?)")
_THROTTLE_RE = re.compile(r"throttled=(0x[0-9a-fA-F]+)")

_CURRENT_BITS = {
    0: "under-voltage",
    1: "arm-frequency-capped",
    2: "currently-throttled",
    3: "soft-temperature-limit",
}
_HISTORY_BITS = {
    16: "under-voltage-occurred",
    17: "arm-frequency-capped-occurred",
    18: "throttling-occurred",
    19: "soft-temperature-limit-occurred",
}
_PREFERRED_ZONES = {"cpu-thermal", "x86_pkg_temp"}


def parse_vcgencmd_temp(text: str) -> float | None:
    match = _TEMP_RE.search(text)
    if not match:
        return None
    return float(match.group(1))


def parse_throttled(text: str) -> dict[str, Any]:
    match = _THROTTLE_RE.search(text)
    if not match:
        return {"throttled": None, "throttle_hex": None, "throttle_flags": []}
    value = int(match.group(1), 16)
    flags = [name for bit, name in {**_CURRENT_BITS, **_HISTORY_BITS}.items() if value & (1 << bit)]
    current = any(value & (1 << bit) for bit in _CURRENT_BITS)
    return {"throttled": current, "throttle_hex": match.group(1), "throttle_flags": flags}


def read_thermal_celsius(root: Path) -> tuple[float | None, str | None]:
    base = root / "sys" / "class" / "thermal"
    if not base.is_dir():
        base = root
    chosen: tuple[float, str] | None = None
    for zone in sorted(path for path in base.glob("thermal_zone*") if path.is_dir()):
        temp_file = zone / "temp"
        if not temp_file.is_file():
            continue
        try:
            raw = int(temp_file.read_text(encoding="utf-8").strip())
        except ValueError:
            continue
        celsius = raw / 1000 if raw > 200 else float(raw)
        type_file = zone / "type"
        kind = type_file.read_text(encoding="utf-8").strip() if type_file.is_file() else zone.name
        chosen = (round(celsius, 1), kind)
        if kind in _PREFERRED_ZONES:
            break
    if chosen is None:
        return None, None
    return chosen


def read_device_model(root: Path) -> str | None:
    path = root / "proc" / "device-tree" / "model"
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8", errors="replace").replace("\x00", "").strip()
    return text or None


def read_os_name() -> str:
    try:
        info = platform.freedesktop_os_release()
    except OSError:
        return platform.system()
    return info.get("PRETTY_NAME") or platform.system()


class SystemCollector(Collector):
    name = "system"

    def __init__(
        self,
        *,
        disk_path: str = "/",
        cpu_sample_seconds: float = 0.1,
        runner: CommandRunner | None = None,
        psutil_mod: Any | None = None,
        sys_root: Path | None = None,
    ) -> None:
        self._disk_path = disk_path
        self._cpu_sample = cpu_sample_seconds
        self._run = runner or run_command
        self._psutil = psutil_mod
        self._sys_root = sys_root or Path("/")

    def collect(self) -> CollectorResult:
        try:
            psutil = self._psutil if self._psutil is not None else _load_psutil()
            cpu = float(psutil.cpu_percent(interval=self._cpu_sample))
            memory = psutil.virtual_memory()
            disk = psutil.disk_usage(self._disk_path)
            try:
                load = tuple(float(part) for part in psutil.getloadavg())
            except (OSError, AttributeError):
                load = (0.0, 0.0, 0.0)
            uptime = max(0, int(time.time() - float(psutil.boot_time())))
            cpu_count = int(psutil.cpu_count() or 0)
        except Exception as exc:
            return failed(self.name, f"system metrics unavailable: {exc}")

        temperature, temp_source = self._temperature()
        throttle = self._throttle()
        model = read_device_model(self._sys_root)
        data: dict[str, Any] = {
            "hostname": socket.gethostname(),
            "os_name": read_os_name(),
            "kernel": platform.release(),
            "arch": platform.machine(),
            "model": model or "",
            "cpu_percent": round(cpu, 1),
            "cpu_count": cpu_count,
            "memory_percent": round(float(memory.percent), 1),
            "memory_used_mb": round(float(memory.used) / (1024 * 1024), 1),
            "memory_total_mb": round(float(memory.total) / (1024 * 1024), 1),
            "disk_percent": round(float(disk.percent), 1),
            "disk_used_gb": round(float(disk.used) / (1024**3), 2),
            "disk_total_gb": round(float(disk.total) / (1024**3), 2),
            "disk_path": self._disk_path,
            "load_1": round(load[0], 2),
            "load_5": round(load[1], 2),
            "load_15": round(load[2], 2),
            "uptime_seconds": uptime,
            "temperature_c": temperature,
            "temperature_source": temp_source or "",
            "throttled": throttle["throttled"],
            "throttle_hex": throttle["throttle_hex"],
            "throttle_flags": throttle["throttle_flags"],
        }
        return CollectorResult(name=self.name, ok=True, data=data)

    def _temperature(self) -> tuple[float | None, str | None]:
        proc = self._run(["vcgencmd", "measure_temp"], 2.0)
        if proc is not None and proc.returncode == 0:
            parsed = parse_vcgencmd_temp(proc.stdout)
            if parsed is not None:
                return round(parsed, 1), "vcgencmd"
        return read_thermal_celsius(self._sys_root)

    def _throttle(self) -> dict[str, Any]:
        proc = self._run(["vcgencmd", "get_throttled"], 2.0)
        if proc is None or proc.returncode != 0:
            return {"throttled": None, "throttle_hex": None, "throttle_flags": []}
        return parse_throttled(proc.stdout)


def _load_psutil() -> Any:
    import psutil

    return psutil
