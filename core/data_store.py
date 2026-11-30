"""Thread-safe shared monitoring data - the synchronization hub of the app.

Every monitoring thread writes its latest readings through the update_*()
methods and the GUI/CLI reads everything through get_snapshot(). A single
mutex (``threading.Lock``) guards ALL reads and writes, so a reader never
sees a half-updated mix of values. This is the project's practical
implementation of the "Synchronization / race condition prevention" OS
concept: without this lock, the dashboard could read CPU from one update
cycle together with RAM from another, or crash while a list is being
replaced underneath it.
"""

from __future__ import annotations

import platform
import threading
from collections import deque
from datetime import datetime

import psutil


def _copy_processes(procs):
    return [dict(p) for p in procs]


class DataStore:
    """Shared state protected by a mutex (threading.Lock)."""

    def __init__(self, graph_points: int = 180):
        self._lock = threading.Lock()

        self._cpu = {"overall": 0.0, "per_core": [], "freq_mhz": 0.0}
        self._memory = {
            "total": 0, "used": 0, "available": 0, "percent": 0.0,
            "swap_total": 0, "swap_used": 0, "swap_percent": 0.0,
        }
        self._processes: list = []
        self._top_cpu: dict | None = None
        self._top_mem: dict | None = None

        self._alerts: deque = deque(maxlen=100)
        self._cpu_history: deque = deque(maxlen=graph_points)
        self._mem_history: deque = deque(maxlen=graph_points)
        self._last_update: datetime | None = None

        self.system_info = self._collect_system_info()

    # ------------------------------------------------------------------ #
    # Writers (called by monitoring threads)                              #
    # ------------------------------------------------------------------ #
    def update_cpu(self, overall: float, per_core: list, freq_mhz: float) -> None:
        """Store the latest CPU readings (guarded by the mutex)."""
        with self._lock:
            self._cpu = {
                "overall": float(overall),
                "per_core": list(per_core),
                "freq_mhz": float(freq_mhz or 0.0),
            }
            self._cpu_history.append((datetime.now(), float(overall)))
            self._last_update = datetime.now()

    def update_memory(self, vm, swap) -> None:
        """Store the latest RAM/swap readings (guarded by the mutex)."""
        with self._lock:
            self._memory = {
                "total": int(vm.total),
                "used": int(vm.used),
                "available": int(vm.available),
                "percent": float(vm.percent),
                "swap_total": int(swap.total),
                "swap_used": int(swap.used),
                "swap_percent": float(swap.percent),
            }
            self._mem_history.append((datetime.now(), float(vm.percent)))
            self._last_update = datetime.now()

    def update_processes(self, processes: list) -> None:
        """Replace the process table and recompute the top consumers."""
        with self._lock:
            self._processes = processes  # monitor thread builds a fresh list
            self._top_cpu = (
                max(processes, key=lambda p: p["cpu_percent"]) if processes else None)
            self._top_mem = (
                max(processes, key=lambda p: p["mem_mb"]) if processes else None)
            self._last_update = datetime.now()

    def add_alert(self, alert) -> None:
        """Publish a new alert so the dashboard can display it instantly."""
        with self._lock:
            self._alerts.appendleft(alert)

    # ------------------------------------------------------------------ #
    # Reader (called by the GUI / CLI thread)                             #
    # ------------------------------------------------------------------ #
    def get_snapshot(self) -> dict:
        """Return one consistent copy of all shared data."""
        with self._lock:
            return {
                "ts": datetime.now(),
                "cpu": dict(self._cpu),
                "memory": dict(self._memory),
                "processes": _copy_processes(self._processes),
                "top_cpu": dict(self._top_cpu) if self._top_cpu else None,
                "top_mem": dict(self._top_mem) if self._top_mem else None,
                "alerts": list(self._alerts),
                "cpu_history": list(self._cpu_history),
                "mem_history": list(self._mem_history),
                "last_update": self._last_update,
            }

    # ------------------------------------------------------------------ #
    # Static system information (read-only, collected once)                #
    # ------------------------------------------------------------------ #
    @staticmethod
    def _collect_system_info() -> dict:
        vm = psutil.virtual_memory()
        sw = psutil.swap_memory()
        uname = platform.uname()
        try:
            freq = psutil.cpu_freq()
            freq_txt = f"{freq.current:.0f} MHz" if freq and freq.current else "not reported"
        except Exception:
            freq_txt = "not reported"
        try:
            boot = datetime.fromtimestamp(psutil.boot_time()).strftime("%Y-%m-%d %H:%M")
        except Exception:
            boot = "unknown"
        return {
            "os": f"{uname.system} {uname.release}",
            "node": uname.node or "unknown",
            "python": platform.python_version(),
            "physical_cores": psutil.cpu_count(logical=False) or 0,
            "logical_cores": psutil.cpu_count(logical=True) or 0,
            "cpu_freq": freq_txt,
            "ram_total_gb": round(vm.total / 1024 ** 3, 2),
            "swap_total_gb": round(sw.total / 1024 ** 3, 2),
            "boot_time": boot,
            "psutil_version": psutil.__version__,
        }
