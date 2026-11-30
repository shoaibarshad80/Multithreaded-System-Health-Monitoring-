"""Process monitoring thread (Process Management OS concept).

Scans the operating system's process table (equivalent to Windows Task
Manager's process list or `ps`/`top` on Linux) and publishes a sorted list of
processes with their PID, name, state, CPU %, memory % and RSS memory.
The DataStore derives the top CPU / top memory consumers from this list.
"""

import psutil

from core.monitor_base import StoppableThread

PROC_ATTRS = ["pid", "name", "status", "cpu_percent",
              "memory_percent", "memory_info"]


class ProcessMonitorThread(StoppableThread):
    def __init__(self, datastore, config):
        super().__init__("ProcessMonitor", config.process_interval)
        self.datastore = datastore

    def on_start(self):
        # Prime per-process CPU counters: the first cpu_percent() call always
        # returns 0.0 because it only *starts* measuring.
        for p in psutil.process_iter():
            try:
                p.cpu_percent(interval=None)
            except psutil.Error:
                pass

    def run_loop(self):
        procs = []
        # ad_value=None -> on AccessDenied the missing attrs become None
        # instead of raising, so one protected system process cannot break
        # the whole scan.
        for p in psutil.process_iter(attrs=PROC_ATTRS, ad_value=None):
            info = p.info
            mem_info = info.get("memory_info")
            try:
                mem_mb = (mem_info.rss / (1024 * 1024)) if mem_info else 0.0
            except psutil.Error:
                mem_mb = 0.0
            procs.append({
                "pid": info["pid"],
                "name": str(info.get("name") or "unknown")[:40],
                "status": info.get("status") or "?",
                "cpu_percent": round(info.get("cpu_percent") or 0.0, 1),
                "memory_percent": round(info.get("memory_percent") or 0.0, 1),
                "mem_mb": round(mem_mb, 1),
            })

        procs.sort(key=lambda d: d["cpu_percent"], reverse=True)
        self.datastore.update_processes(procs)
