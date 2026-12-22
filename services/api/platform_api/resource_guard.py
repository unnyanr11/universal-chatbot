"""Low-overhead local resource admission; no telemetry service or database calls."""

import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from threading import Lock

MIB = 1024 * 1024


def _read(path):
    try:
        return path.read_text()
    except OSError:
        return ""


def _number(value):
    try:
        return int(value.strip())
    except ValueError:
        return None


def _fields(value):
    return dict(line.split(maxsplit=1) for line in value.splitlines() if len(line.split()) >= 2)


@dataclass(frozen=True)
class Pressure:
    available_memory_mib: int | None
    memory_limit_mib: int | None
    cpu_pressure_percent: float | None

    @property
    def reasons(self):
        result = []
        if self.available_memory_mib is not None and self.memory_limit_mib:
            threshold = min(256, max(32, self.memory_limit_mib / 10))
            if self.available_memory_mib < threshold:
                result.append("memory")
        if self.cpu_pressure_percent is not None and self.cpu_pressure_percent >= 50:
            result.append("cpu")
        return result

    def report(self):
        return {**asdict(self), "busy": bool(self.reasons), "reasons": self.reasons}


def sample_pressure(cgroup=Path("/sys/fs/cgroup"), meminfo=Path("/proc/meminfo")):
    # Docker's cgroup v2 limit is often smaller than host RAM. Exclude reclaimable
    # file cache so an idle cache does not pause indexing unnecessarily.
    host = _fields(_read(meminfo))
    total = _number(host.get("MemTotal:", "").split(" ")[0])
    available = _number(host.get("MemAvailable:", "").split(" ")[0])
    total = total * 1024 if total is not None else None
    available = available * 1024 if available is not None else None
    limit = _number(_read(cgroup / "memory.max"))
    current = _number(_read(cgroup / "memory.current"))
    if limit is not None and limit > 0 and current is not None:
        inactive = _number(_fields(_read(cgroup / "memory.stat")).get("inactive_file", "")) or 0
        remaining = max(0, limit - max(0, current - inactive))
        total = min(total, limit) if total is not None else limit
        available = min(available, remaining) if available is not None else remaining
    cpu = None
    for line in _read(cgroup / "cpu.pressure").splitlines():
        if line.startswith("some "):
            for token in line.split():
                if token.startswith("avg10="):
                    try:
                        value = float(token.split("=", 1)[1])
                        if 0 <= value <= 100:
                            cpu = value
                    except ValueError:
                        pass
    return Pressure(
        available // MIB if available is not None else None,
        total // MIB if total is not None else None,
        cpu,
    )


class ResourceGuard:
    def __init__(self, sampler=sample_pressure, clock=time.monotonic):
        self._sampler = sampler
        self._clock = clock
        self._lock = Lock()
        self._last = None
        self._until = 0.0

    def snapshot(self):
        with self._lock:
            now = self._clock()
            if self._last is None or now >= self._until:
                self._last = self._sampler()
                self._until = now + 5
            return self._last

    def busy(self):
        return os.getenv("RUNTIME_RESOURCE_GUARD") == "1" and bool(self.snapshot().reasons)


guard = ResourceGuard()
