"""End-to-end test WITHOUT a GUI.

Runs the full pipeline (CPU + memory + process monitors, alert manager,
history recorder) for ~12 seconds, with email disabled and the CPU threshold
forced down to 1% so an alert is guaranteed to fire. Then it stops all
threads and verifies the results.

Run:  python tests/headless_test.py
"""

import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from alerts.email_notifier import EmailNotifier
from config import Config
from core.alert_manager import AlertManager
from core.data_store import DataStore
from core.database import Database
from monitoring.cpu_monitor import CpuMonitorThread
from monitoring.history_recorder import HistoryRecorderThread
from monitoring.memory_monitor import MemoryMonitorThread
from monitoring.process_monitor import ProcessMonitorThread

RUN_SECONDS = 12


def main():
    results = []

    def check(name, ok, detail=""):
        results.append(ok)
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}"
              + (f" - {detail}" if detail else ""))

    tmp_db = os.path.join(tempfile.gettempdir(), "sysmon_test.db")
    for suffix in ("", "-wal", "-shm"):
        try:
            os.remove(tmp_db + suffix)
        except OSError:
            pass

    # Thresholds chosen so the test is deterministic:
    #   CPU threshold 1%   -> an alert ALWAYS fires (any real CPU >= 1%)
    #   RAM threshold 200% -> a RAM alert NEVER fires (percent caps at 100)
    config = Config(email_enabled=False,
                    cpu_threshold=1.0,
                    memory_threshold=200.0,
                    alert_check_interval=1.0,
                    history_interval=2.0,
                    alert_cooldown=60.0)

    datastore = DataStore(graph_points=60)
    database = Database(tmp_db, retention_days=1)
    notifier = EmailNotifier(config)
    threads = [
        CpuMonitorThread(datastore, config),
        MemoryMonitorThread(datastore, config),
        ProcessMonitorThread(datastore, config),
        AlertManager(datastore, database, notifier, config),
        HistoryRecorderThread(datastore, database, config),
    ]
    for t in threads:
        t.start()

    print(f"Running the pipeline for {RUN_SECONDS}s "
          "(email disabled, CPU threshold forced to 1%)...")
    saw_processes = 0
    last_cpu = None
    deadline = time.time() + RUN_SECONDS
    while time.time() < deadline:
        time.sleep(2)
        snap = datastore.get_snapshot()
        saw_processes = max(saw_processes, len(snap["processes"]))
        last_cpu = snap["cpu"]["overall"]

    for t in threads:
        t.stop()
    for t in threads:
        t.join(timeout=3.0)

    counts = database.counts()
    alerts = database.recent_alerts(10)

    check("all 5 threads stopped cleanly",
          all(not t.is_alive() for t in threads))
    check("process table collected", saw_processes >= 3,
          f"max processes seen: {saw_processes}")
    check("CPU sample received", last_cpu is not None,
          f"last overall CPU: {last_cpu}%")
    check("metrics archived to SQLite", counts["metrics"] >= 2,
          f"{counts['metrics']} metric rows")
    check("top-process samples archived", counts["process_samples"] >= 1,
          f"{counts['process_samples']} rows")
    check("forced alert fired and was recorded", counts["alerts"] >= 1,
          f"{counts['alerts']} alert rows")
    check("cooldown prevented alert spam", counts["alerts"] <= 2,
          f"{counts['alerts']} alerts in {RUN_SECONDS}s with 60s cooldown")
    check("alert marked 'email not sent' (disabled)",
          bool(alerts) and alerts[0][7] == 0,
          f"email_sent flag: {alerts[0][7] if alerts else None}")

    database.close()
    passed = sum(1 for r in results if r)
    print(f"\n{passed}/{len(results)} checks passed")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
