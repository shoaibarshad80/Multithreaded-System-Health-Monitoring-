"""History recorder thread (File Management OS concept).

Periodically archives a snapshot of CPU / RAM utilization plus the current
top-CPU process into SQLite so that trends can be reviewed later on the
History tab of the dashboard.
"""

from datetime import datetime

from core.monitor_base import StoppableThread


class HistoryRecorderThread(StoppableThread):
    def __init__(self, datastore, database, config):
        super().__init__("HistoryRecorder", config.history_interval)
        self.datastore = datastore
        self.database = database

    def run_loop(self):
        snap = self.datastore.get_snapshot()
        ts = datetime.now()
        self.database.insert_metric(
            ts, snap["cpu"]["overall"], snap["memory"]["percent"])

        top = snap.get("top_cpu")
        if top:
            self.database.insert_process_sample(
                ts, top["pid"], top["name"],
                top["cpu_percent"], top["mem_mb"])
