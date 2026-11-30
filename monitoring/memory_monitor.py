"""Memory (RAM) monitoring thread.

Reads total / used / available memory and swap from the operating system's
memory manager via psutil and publishes them to the shared DataStore.
"""

import psutil

from core.monitor_base import StoppableThread


class MemoryMonitorThread(StoppableThread):
    def __init__(self, datastore, config):
        super().__init__("MemoryMonitor", config.memory_interval)
        self.datastore = datastore

    def run_loop(self):
        vm = psutil.virtual_memory()
        swap = psutil.swap_memory()
        self.datastore.update_memory(vm, swap)
