"""SQLite storage for monitoring history (File Management OS concept).

One persistent connection is shared by several threads, so every operation is
guarded by its own ``threading.Lock`` (SQLite connections are not thread-safe
by default). WAL journal mode keeps readers and writers from blocking each
other.
"""

import logging
import sqlite3
import threading
from datetime import datetime, timedelta

SCHEMA = """
CREATE TABLE IF NOT EXISTS metrics (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    cpu_percent REAL NOT NULL,
    mem_percent REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS process_samples (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    pid         INTEGER NOT NULL,
    name        TEXT NOT NULL,
    cpu_percent REAL NOT NULL,
    mem_mb      REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS alerts (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    ts           TEXT NOT NULL,
    alert_type   TEXT NOT NULL,
    level        TEXT NOT NULL,
    value        REAL NOT NULL,
    threshold    REAL NOT NULL,
    message      TEXT NOT NULL,
    process_info TEXT,
    email_sent   INTEGER NOT NULL DEFAULT 0,
    email_detail TEXT
);
CREATE INDEX IF NOT EXISTS idx_metrics_ts ON metrics(ts);
CREATE INDEX IF NOT EXISTS idx_alerts_ts  ON alerts(ts);
"""


class Database:
    """SQLite wrapper safe to call from any thread."""

    def __init__(self, path: str, retention_days: int = 7):
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.executescript(SCHEMA)
        self._conn.commit()
        self.retention_days = retention_days
        self.logger = logging.getLogger("Database")

    @staticmethod
    def _fmt(ts: datetime) -> str:
        return ts.strftime("%Y-%m-%d %H:%M:%S")

    # ------------------------------------------------------------------ #
    # Writers                                                             #
    # ------------------------------------------------------------------ #
    def insert_metric(self, ts: datetime, cpu_percent: float,
                      mem_percent: float) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO metrics (ts, cpu_percent, mem_percent) "
                "VALUES (?, ?, ?)",
                (self._fmt(ts), cpu_percent, mem_percent))
            self._conn.commit()

    def insert_process_sample(self, ts: datetime, pid: int, name: str,
                              cpu_percent: float, mem_mb: float) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO process_samples (ts, pid, name, cpu_percent, mem_mb) "
                "VALUES (?, ?, ?, ?, ?)",
                (self._fmt(ts), pid, name, cpu_percent, mem_mb))
            self._conn.commit()

    def insert_alert(self, alert) -> int:
        """Store an alert; returns the new row id."""
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO alerts (ts, alert_type, level, value, threshold, "
                "message, process_info, email_sent, email_detail) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (self._fmt(alert.ts), alert.alert_type, alert.level,
                 alert.value, alert.threshold, alert.message,
                 alert.process_info, 1 if alert.email_sent else 0,
                 alert.email_detail))
            self._conn.commit()
            return cur.lastrowid

    # ------------------------------------------------------------------ #
    # Readers                                                             #
    # ------------------------------------------------------------------ #
    def metrics_since(self, since: datetime):
        """Rows of (ts, cpu_percent, mem_percent) newer than ``since``."""
        with self._lock:
            return self._conn.execute(
                "SELECT ts, cpu_percent, mem_percent FROM metrics "
                "WHERE ts >= ? ORDER BY ts",
                (self._fmt(since),)).fetchall()

    def recent_alerts(self, limit: int = 200):
        with self._lock:
            return self._conn.execute(
                "SELECT ts, alert_type, level, value, threshold, message, "
                "process_info, email_sent, email_detail FROM alerts "
                "ORDER BY id DESC LIMIT ?", (limit,)).fetchall()

    def counts(self) -> dict:
        with self._lock:
            m = self._conn.execute("SELECT COUNT(*) FROM metrics").fetchone()[0]
            p = self._conn.execute(
                "SELECT COUNT(*) FROM process_samples").fetchone()[0]
            a = self._conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]
        return {"metrics": m, "process_samples": p, "alerts": a}

    # ------------------------------------------------------------------ #
    # Maintenance                                                         #
    # ------------------------------------------------------------------ #
    def cleanup_old(self) -> None:
        """Delete rows older than the configured retention window."""
        cutoff = datetime.now() - timedelta(days=self.retention_days)
        with self._lock:
            for table in ("metrics", "process_samples", "alerts"):
                self._conn.execute(
                    f"DELETE FROM {table} WHERE ts < ?", (self._fmt(cutoff),))
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except sqlite3.Error:
                pass
