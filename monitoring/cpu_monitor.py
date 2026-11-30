"""CPU monitoring thread.

Samples overall and per-core CPU utilization plus the current frequency.
psutil's cpu_percent() works like the OS kernel's accounting: the first call
returns 0.0 and primes the counters, subsequent calls return the utilization
accumulated since the previous call (that is why on_start() primes them).
"""

import psutil

from core.monitor_base import StoppableThread


class CpuMonitorThread(StoppableThread):
    def __init__(self, datastore, config):
        super().__init__("CpuMonitor", config.cpu_interval)
        self.datastore = datastore

    def on_start(self):
        # Prime the counters so the first real sample is meaningful.
        psutil.cpu_percent(interval=None)
        psutil.cpu_percent(interval=None, percpu=True)

    def run_loop(self):
        overall = psutil.cpu_percent(interval=None)
        per_core = psutil.cpu_percent(interval=None, percpu=True)

        freq_mhz = 0.0
        try:
            freq = psutil.cpu_freq()
            if freq and freq.current:
                freq_mhz = float(freq.current)
        except Exception:
            # Some CPUs / virtual machines do not expose frequency - not fatal.
            pass

        self.datastore.update_cpu(overall, per_core, freq_mhz)
