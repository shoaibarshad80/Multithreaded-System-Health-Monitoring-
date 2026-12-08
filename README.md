# Multithreaded System Health Monitoring and Process Management System

![Language](https://img.shields.io/badge/Python-3776AB?logo=python&logoColor=white) ![Platform](https://img.shields.io/badge/platform-Desktop-24292F?logo=project&logoColor=white) ![Stars](https://img.shields.io/github/stars/shoaibarshad80/Multithreaded-System-Health-Monitoring-?style=social) ![Last%20Commit](https://img.shields.io/github/last-commit/shoaibarshad80/Multithreaded-System-Health-Monitoring-/main?label=last%20commit)

Operating Systems course project - Riphah International University,
Department of Software Engineering.

A cross-platform (Windows + Ubuntu) desktop application that monitors
running processes and system resources using **separate threads**, protects
the shared monitoring data with a **mutex lock**, raises **alerts with real
email notifications** when CPU or RAM usage crosses a threshold, and stores
monitoring history in **SQLite**.

| Member | SAP ID |
|---|---|
| Tabussam Yasin | 63981 |
| Muhammad Shoaib | 64673 |

---

## 1. Features

- Live **process table**: PID, name, state, CPU %, memory %, RSS memory -
  sorted by CPU or memory, with name/PID filter and colour highlights for
  resource-heavy processes.
- **CPU monitoring**: overall + per-core utilization and current frequency.
- **Memory monitoring**: total / used / free RAM, usage %, swap.
- **Multithreading**: 5 background threads run concurrently and never block
  the GUI (see section 4).
- **Synchronization**: one `threading.Lock` guards all shared data; the
  included `tests/race_demo.py` proves what happens without it.
- **Alerts**: warnings when CPU or RAM exceeds the threshold (default 90%),
  with a **cooldown** so the same alert is not repeated.
- **Email notifications**: real emails via `smtplib` + Gmail app password,
  with a "Send test email" button.
- **Dashboard**: Tkinter GUI with Matplotlib live graphs, system info and
  thread status lights.
- **History**: every few seconds a snapshot is archived to SQLite and can be
  reviewed for the last 15 min / hour / 6 h / 24 h; old rows are purged
  automatically.

## 2. OS concepts covered (and where to find them)

| OS concept | Where it is implemented |
|---|---|
| Process management | `monitoring/process_monitor.py` - scans the OS process table (like Task Manager / `ps`) |
| CPU scheduling & utilization | `monitoring/cpu_monitor.py` - observes how much CPU each process gets |
| Multithreading | `core/monitor_base.py` + the 5 thread classes in `monitoring/` and `core/` |
| Synchronization / race conditions | `core/data_store.py` (mutex), `core/monitor_base.py` (`threading.Event`), `tests/race_demo.py` |
| Memory management | `monitoring/memory_monitor.py` - RAM + swap accounting |
| I/O management | `alerts/email_notifier.py` - network I/O via SMTP |
| File management | `core/database.py` - SQLite storage and retention |

## 3. Project structure

```
multithreaded-system-monitor/
├── main.py                      entry point (GUI or --cli mode)
├── config.py                    all thresholds, intervals, SMTP settings
├── run.bat / run.sh             one-click launchers
├── core/
│   ├── monitor_base.py          StoppableThread: base class for all threads
│   ├── data_store.py            THREAD-SAFE shared data (the mutex lives here)
│   ├── alert_manager.py         threshold checks + cooldown + dispatch
│   └── database.py              SQLite storage (thread-safe wrapper)
├── monitoring/
│   ├── cpu_monitor.py           CPU utilization thread
│   ├── memory_monitor.py        RAM / swap thread
│   ├── process_monitor.py       process table thread
│   └── history_recorder.py      archives snapshots to SQLite
├── alerts/
│   └── email_notifier.py        real SMTP email sender
├── ui/
│   └── dashboard.py             Tkinter dashboard + Matplotlib graphs
└── tests/
    ├── headless_test.py         full pipeline test without GUI
    ├── accuracy_check.py        verifies readings vs /proc, `ps`, real load
    └── race_demo.py             race condition vs. mutex demonstration
```

## 4. How the threading works

```
                 (mutex: threading.Lock inside DataStore)
   CpuMonitorThread ──────update_cpu()───────┐
   MemoryMonitorThread ────update_memory()───┤
   ProcessMonitorThread ───update_processes()┼──> DataStore ──get_snapshot()──> GUI thread
   AlertManagerThread ─────reads snapshot────┤   (shared)                        (Tkinter,
   HistoryRecorderThread ──reads snapshot────┘                                    root.after)
                    │
                    └── alert? ──> EmailNotifier (SMTP) + SQLite + DataStore
```

- Worker threads are **daemon threads**: they never block program exit.
- Each thread sleeps between samples but wakes up **instantly** on shutdown
  because the sleep uses `threading.Event.wait()`.
- The **GUI thread never calls psutil or the database directly** - it reads
  one consistent copy (`get_snapshot()`) about once per second. This is why
  the interface stays responsive.

## 5. Setup and run

### Windows

```bat
cd multithreaded-system-monitor
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

### Ubuntu / Linux

```bash
cd multithreaded-system-monitor
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
# tkinter is sometimes a separate package on Linux:
sudo apt install python3-tk
python3 main.py
```

### Modes

| Command | What it does |
|---|---|
| `python main.py` | graphical dashboard (default) |
| `python main.py --cli` | console dashboard, no GUI needed |
| `python main.py --no-email` | run without email notifications |
| `python main.py --db D:\demo.db` | custom SQLite location |
| `python tests/headless_test.py` | automated end-to-end test |
| `python tests/accuracy_check.py` | proves readings match ground truth |
| `python tests/race_demo.py` | race condition vs. mutex demo for the viva |

## 6. Email alerts (Gmail app password)

1. On your Google account go to **Security > 2-Step Verification** and turn
   it on (required for app passwords).
2. Search "App passwords" in your Google account page, create one
   (e.g. name "sysmonitor"). Google shows a **16-character password**.
3. Set three environment variables:

Windows (Command Prompt):
```bat
setx SMTP_EMAIL "you@gmail.com"
setx SMTP_APP_PASSWORD "abcd efgh ijkl mnop"
setx ALERT_RECIPIENT "you@gmail.com"
```
(close and reopen the terminal afterwards)

Ubuntu / Linux:
```bash
export SMTP_EMAIL="you@gmail.com"
export SMTP_APP_PASSWORD="abcdefghijklmnop"
export ALERT_RECIPIENT="you@gmail.com"
```
(add these lines to `~/.bashrc` to make them permanent)

4. Start the app and press **Send test email** on the Alerts tab.

If you have no internet during the demo, run with `--no-email` (or just
leave the variables unset): alerts are still detected, logged to the
dashboard and stored in SQLite - only the SMTP step is skipped.

## 7. Configuration (config.py)

| Setting | Default | Meaning |
|---|---|---|
| `cpu_threshold` | 90.0 | alert when CPU % >= this |
| `memory_threshold` | 90.0 | alert when RAM % >= this |
| `alert_cooldown` | 300 s | minimum seconds between repeat alerts |
| `cpu_interval` | 1.0 s | CPU sampling period |
| `memory_interval` | 2.0 s | RAM sampling period |
| `process_interval` | 2.0 s | process table refresh period |
| `history_interval` | 5.0 s | how often a snapshot is written to SQLite |
| `db_retention_days` | 7 | rows older than this are deleted hourly |
| `high_cpu_flag` / `high_mem_mb` | 50% / 500 MB | row highlight rules |

Thresholds and the cooldown can also be changed **live** in the UI
(Alerts tab > Apply settings).

## 8. Testing

```bash
python tests/headless_test.py
```
Runs the entire pipeline for 12 seconds without a GUI, forces the CPU
threshold to 1% so an alert is guaranteed, then verifies: all threads
started and stopped cleanly, process data was collected, metrics and alerts
were written to SQLite, and the cooldown blocked duplicate alerts.

```bash
python tests/race_demo.py
```
Increments a shared counter from 4 threads with and without a lock and
prints the number of lost updates - a one-minute demonstration of why the
DataStore needs its mutex.

## 9. Troubleshooting

| Problem | Fix |
|---|---|
| `ModuleNotFoundError: tkinter` (Linux) | `sudo apt install python3-tk` |
| Some processes show 0 CPU or missing name | normal: protected system processes deny access; run as administrator/root to see more |
| `cpu_freq` shows "not reported" | some CPUs/VMs do not expose frequency; everything else still works |
| Gmail: `Username and Password not accepted` | use the **16-char App Password** (with or without spaces), not your normal password |
| Email timeout | check internet/firewall; port 465 must be reachable |
| Alerts fire but no email | set the 3 env vars (section 6) or run `--no-email`; the alert log column shows `Off` |

## 10. Viva demo script (5 minutes)

1. `python main.py` - show Overview tab: gauges + live graphs updating.
2. Processes tab - filter by name (e.g. "chrome"), point at PID / state /
   CPU % columns; compare with Windows Task Manager or `top`.
3. Open a browser and run a heavy page, or set CPU threshold to 50 in
   Alerts tab > Apply - the header turns WARNING/CRITICAL, an alert appears
   in the log and (if configured) an email arrives.
4. Explain threads: status bar shows 5 threads; each does one job
   concurrently; the mutex in `DataStore` protects their shared data.
5. Run `python tests/race_demo.py` - show lost updates without a lock.
6. History tab - show the utilization trend loaded from SQLite.
7. Close the app - explain the clean shutdown (Event signals, threads join).

---

⭐ **Found this project useful? Give it a star — it really helps!**

Connect: [GitHub](https://github.com/shoaibarshad80) · [Portfolio](https://shoaibarshad-seven.vercel.app) · [LinkedIn](https://linkedin.com/in/shoaib-arshad-24200339b)
