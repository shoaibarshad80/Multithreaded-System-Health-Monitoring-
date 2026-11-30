"""Central configuration for the Multithreaded System Health Monitor.

All tunable values live here. The dashboard can change thresholds and the
cooldown at runtime - it mutates the shared CONFIG object, and the
AlertManager picks up new values on its next loop iteration.
"""

import os
from dataclasses import dataclass, field


@dataclass
class Config:
    # ---- Monitoring intervals (seconds) -------------------------------
    cpu_interval: float = 1.0            # CPU sampling loop
    memory_interval: float = 2.0         # RAM sampling loop
    process_interval: float = 2.0        # process-table scan loop
    alert_check_interval: float = 2.0    # threshold evaluation loop
    history_interval: float = 5.0        # SQLite archiving loop
    top_process_count: int = 25          # rows kept highlighted / shown in CLI

    # ---- Thresholds (percent of capacity) ------------------------------
    cpu_threshold: float = 90.0          # alert when overall CPU >= this
    memory_threshold: float = 90.0       # alert when RAM usage >= this
    high_cpu_flag: float = 50.0          # red row highlight in process table
    high_mem_mb: float = 500.0           # orange row highlight (MB of RAM)

    # ---- Alerts ---------------------------------------------------------
    alert_cooldown: float = 300.0        # seconds between repeat alerts of
                                         # the same type (anti-spam)

    # ---- Database --------------------------------------------------------
    db_path: str = "monitoring_history.db"
    db_retention_days: int = 7           # rows older than this are purged

    # ---- Email (real SMTP - Gmail app password) --------------------------
    email_enabled: bool = True
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 465                 # SSL
    smtp_email: str = field(
        default_factory=lambda: os.environ.get("SMTP_EMAIL", ""))
    smtp_app_password: str = field(
        default_factory=lambda: os.environ.get("SMTP_APP_PASSWORD", ""))
    alert_recipient: str = field(
        default_factory=lambda: os.environ.get("ALERT_RECIPIENT", ""))
    email_subject_prefix: str = "[System Health Alert]"

    # ---- Dashboard -------------------------------------------------------
    ui_poll_interval_ms: int = 1000      # GUI refresh period
    graph_points: int = 180              # points kept for the live graph

    @property
    def email_configured(self) -> bool:
        """True when every SMTP field needed to send an alert is present."""
        return bool(self.smtp_email and self.smtp_app_password
                    and self.alert_recipient)


# Single shared instance used by every module of the application.
CONFIG = Config()
