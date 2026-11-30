#!/usr/bin/env python3
"""Application entry point - Multithreaded System Health Monitor.

Usage:
    python main.py              # graphical dashboard (default)
    python main.py --cli        # console mode, no GUI needed
    python main.py --no-email   # disable email notifications
    python main.py --db PATH    # use a custom SQLite database file
"""

import argparse
import logging
import os
import sys
import time

# Allow running from any working directory: python /path/to/main.py
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from alerts.email_notifier import EmailNotifier
from config import CONFIG
from core.alert_manager import AlertManager
from core.data_store import DataStore
from core.database import Database
from monitoring.cpu_monitor import CpuMonitorThread
from monitoring.history_recorder import HistoryRecorderThread
from monitoring.memory_monitor import MemoryMonitorThread
from monitoring.process_monitor import ProcessMonitorThread


def setup_logging():
    fmt = ("%(asctime)s | %(levelname)-7s | %(threadName)-16s | "
           "%(name)s: %(message)s")
    handlers = [logging.StreamHandler(sys.stdout),
                logging.FileHandler("app.log", "a", encoding="utf-8")]
    logging.basicConfig(level=logging.INFO, format=fmt, handlers=handlers)


def build_stack(config):
    """Create the shared data store, database, notifier and all threads."""
    datastore = DataStore(graph_points=config.graph_points)
    database = Database(config.db_path,
                        retention_days=config.db_retention_days)
    notifier = EmailNotifier(config)
    threads = [
        CpuMonitorThread(datastore, config),
        MemoryMonitorThread(datastore, config),
        ProcessMonitorThread(datastore, config),
        AlertManager(datastore, database, notifier, config),
        HistoryRecorderThread(datastore, database, config),
    ]
    return datastore, database, notifier, threads


def start_threads(threads):
    for t in threads:
        t.start()


def stop_threads(threads):
    for t in threads:
        t.stop()
    for t in threads:
        t.join(timeout=3.0)


# --------------------------------------------------------------------- #
# Console mode (no GUI - handy for servers, SSH demos and quick tests)   #
# --------------------------------------------------------------------- #
def run_cli(datastore, threads, config):
    BAR = 28

    def bar(pct):
        filled = max(0, min(BAR, int(BAR * pct / 100)))
        return "#" * filled + "-" * (BAR - filled)

    info = datastore.system_info
    while True:
        snap = datastore.get_snapshot()
        os.system("cls" if os.name == "nt" else "clear")

        print("=" * 64)
        print(" SYSTEM HEALTH MONITOR - console mode (Ctrl+C to quit)")
        print("=" * 64)
        print(f" Host: {info['node']}  |  {info['os']}  |  "
              f"{info['logical_cores']} logical cores")

        cpu = snap["cpu"]["overall"]
        mem = snap["memory"]["percent"]
        print(f" CPU  [{bar(cpu)}] {cpu:5.1f}%   "
              f"(threshold {config.cpu_threshold:.0f}%)")
        print(f" RAM  [{bar(mem)}] {mem:5.1f}%   "
              f"of {info['ram_total_gb']} GB")

        print("-" * 64)
        print(f" {'PID':>7}  {'NAME':<26}{'CPU%':>6}{'MEM%':>6}"
              f"{'MB':>9}  STATE")
        for p in snap["processes"][:12]:
            print(f" {p['pid']:>7}  {p['name'][:26]:<26}"
                  f"{p['cpu_percent']:>6.1f}{p['memory_percent']:>6.1f}"
                  f"{p['mem_mb']:>9.0f}  {p['status']}")

        print("-" * 64)
        alerts = snap["alerts"][:5]
        if alerts:
            print(" Recent alerts:")
            for a in alerts:
                print(f"  {a.ts:%H:%M:%S} {a.alert_type:<7}"
                      f"{a.value:>6.1f}%  {a.message[:64]}")
        else:
            print(" No alerts yet.")

        alive = sum(1 for t in threads if t.is_alive())
        print(f" Threads alive: {alive}/{len(threads)}   "
              f"(CPU, Memory, Process, Alert, History)")
        time.sleep(2.0)


# --------------------------------------------------------------------- #
def main():
    parser = argparse.ArgumentParser(
        description="Multithreaded System Health Monitoring and Process "
                    "Management System (Operating Systems project)")
    parser.add_argument("--cli", action="store_true",
                        help="console mode (no GUI)")
    parser.add_argument("--no-email", action="store_true",
                        help="disable email notifications")
    parser.add_argument("--db", default=None,
                        help="path of the SQLite database file")
    args = parser.parse_args()

    config = CONFIG
    if args.no_email:
        config.email_enabled = False
    if args.db:
        config.db_path = args.db

    setup_logging()
    log = logging.getLogger("main")
    log.info("starting on python %s (%s)", sys.version.split()[0],
             sys.platform)

    datastore, database, notifier, threads = build_stack(config)
    info = datastore.system_info
    log.info("host=%s os=%s cores=%d psutil=%s", info["node"], info["os"],
             info["logical_cores"], info["psutil_version"])
    if config.email_enabled and not notifier.active:
        log.warning(
            "email alerts are INACTIVE - set SMTP_EMAIL, "
            "SMTP_APP_PASSWORD and ALERT_RECIPIENT (README section 6)")

    start_threads(threads)
    exit_code = 0
    try:
        if args.cli:
            run_cli(datastore, threads, config)
        else:
            # Imported here so --cli works even without tkinter installed.
            from ui.dashboard import Dashboard
            app = Dashboard(config, datastore, database, notifier, threads)
            app.mainloop()
    except KeyboardInterrupt:
        log.info("Ctrl+C received - shutting down")
    except Exception:
        log.exception("fatal error")
        exit_code = 1
    finally:
        stop_threads(threads)
        try:
            database.close()
        except Exception:
            pass
        log.info("shutdown complete")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
