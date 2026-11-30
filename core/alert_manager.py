"""Threshold detection, cooldown logic and alert dispatch.

The AlertManager runs on its own thread. Every cycle it reads a consistent
snapshot of the shared data, compares CPU / RAM utilization against the
configured thresholds and, when a threshold is exceeded and the cooldown has
elapsed, it (1) sends an email through the EmailNotifier, (2) archives the
alert in SQLite and (3) publishes it to the DataStore so the dashboard shows
it immediately.
"""

import time
from dataclasses import dataclass
from datetime import datetime

from core.monitor_base import StoppableThread


@dataclass
class Alert:
    """One raised alert (immutable value object)."""
    ts: datetime
    alert_type: str          # "CPU" or "MEMORY"
    level: str               # e.g. "CRITICAL"
    value: float             # observed utilization in percent
    threshold: float         # configured threshold in percent
    message: str             # human-readable description
    process_info: str = ""   # top consuming process, if known
    email_sent: bool = False
    email_detail: str = ""   # "sent" / reason why not


class AlertManager(StoppableThread):
    """Evaluates thresholds every ``alert_check_interval`` seconds."""

    def __init__(self, datastore, database, notifier, config):
        super().__init__("AlertManager", config.alert_check_interval)
        self.datastore = datastore
        self.database = database
        self.notifier = notifier
        self.config = config
        self._last_alert_ts = {}      # alert_type -> time.monotonic()
        self._last_cleanup = time.monotonic()

    # ------------------------------------------------------------------ #
    def run_loop(self):
        snap = self.datastore.get_snapshot()
        self._evaluate("CPU", snap["cpu"]["overall"],
                       self.config.cpu_threshold, snap.get("top_cpu"))
        self._evaluate("MEMORY", snap["memory"]["percent"],
                       self.config.memory_threshold, snap.get("top_mem"))

        # Purge old history rows roughly once an hour.
        if time.monotonic() - self._last_cleanup > 3600:
            try:
                self.database.cleanup_old()
            except Exception:
                self.logger.exception("history cleanup failed")
            self._last_cleanup = time.monotonic()

    # ------------------------------------------------------------------ #
    def _evaluate(self, alert_type: str, value, threshold: float, proc) -> None:
        if value is None or value < threshold:
            return

        # Cooldown: never alert the same type twice within the window.
        now = time.monotonic()
        if now - self._last_alert_ts.get(alert_type, 0.0) < self.config.alert_cooldown:
            self.logger.debug("cooldown active for %s alerts", alert_type)
            return
        self._last_alert_ts[alert_type] = now

        proc_info = ""
        if proc:
            proc_info = (
                f"{proc.get('name', 'unknown')} (PID {proc.get('pid', '?')}) - "
                f"{proc.get('cpu_percent', 0.0):.1f}% CPU, "
                f"{proc.get('mem_mb', 0.0):.0f} MB RAM")

        message = (
            f"{alert_type} usage {value:.1f}% exceeded the {threshold:.0f}% "
            f"threshold." + (f" Main consumer: {proc_info}" if proc_info else ""))

        alert = Alert(
            ts=datetime.now(), alert_type=alert_type, level="CRITICAL",
            value=float(value), threshold=float(threshold),
            message=message, process_info=proc_info)

        self.logger.warning("%s", message)

        if self.notifier.active:
            ok, detail = self.notifier.send_alert(
                subject=(f"{alert_type} at {value:.1f}% on "
                         f"{self.datastore.system_info['node']}"),
                body=self._email_body(alert))
            alert.email_sent = ok
            alert.email_detail = detail
        else:
            alert.email_detail = "Email notifications are disabled or not configured"

        self.database.insert_alert(alert)
        self.datastore.add_alert(alert)

    # ------------------------------------------------------------------ #
    def _email_body(self, alert: Alert) -> str:
        info = self.datastore.system_info
        lines = [
            "SYSTEM HEALTH ALERT",
            "-" * 46,
            f"Type       : {alert.alert_type} utilization",
            f"Level      : {alert.level}",
            f"Value      : {alert.value:.1f}%",
            f"Threshold  : {alert.threshold:.0f}%",
            f"Time       : {alert.ts:%Y-%m-%d %H:%M:%S}",
            f"Host       : {info['node']} ({info['os']})",
            f"Cores      : {info['physical_cores']} physical / "
            f"{info['logical_cores']} logical",
            f"Total RAM  : {info['ram_total_gb']} GB",
        ]
        if alert.process_info:
            lines.append(f"Main consumer: {alert.process_info}")
        lines += [
            "-" * 46,
            "This alert was generated automatically by the Multithreaded",
            "System Health Monitoring and Process Management System.",
        ]
        return "\n".join(lines)
