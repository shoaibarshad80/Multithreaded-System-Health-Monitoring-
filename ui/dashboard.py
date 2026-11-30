"""Tkinter graphical dashboard.

Threading rule used in this file (important for the viva): ONLY the main
thread touches Tkinter widgets. Worker threads never call anything in this
module - they write to the thread-safe DataStore, and the dashboard polls a
consistent snapshot every ``ui_poll_interval_ms`` using ``root.after()``.
That is why the GUI never freezes and never reads half-updated data.

Tabs:
  1. Overview      - live CPU / RAM gauges, Matplotlib graphs, system info
  2. Processes     - full process table (PID, name, state, CPU, memory)
  3. Alerts        - alert log, threshold settings, test email button
  4. History       - CPU/RAM trends loaded from the SQLite database
"""

import logging
import threading
import tkinter as tk
import tkinter.font as tkfont
from datetime import datetime, timedelta
from tkinter import messagebox, ttk

import matplotlib
matplotlib.use("TkAgg")
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure

C = {
    "bg": "#eef2f7",
    "card": "#ffffff",
    "border": "#dbe2ea",
    "header": "#0f172a",
    "header2": "#1e293b",
    "accent": "#2563eb",
    "ok": "#16a34a",
    "warn": "#d97706",
    "danger": "#dc2626",
    "text": "#0f172a",
    "muted": "#64748b",
    "bar_bg": "#e2e8f0",
}

HISTORY_RANGES = {
    "Last 15 minutes": 0.25,
    "Last hour": 1.0,
    "Last 6 hours": 6.0,
    "Last 24 hours": 24.0,
}


class Dashboard(tk.Tk):
    def __init__(self, config, datastore, database, notifier, threads):
        super().__init__()
        self.config_obj = config
        self.datastore = datastore
        self.database = database
        self.notifier = notifier
        self.threads = threads

        self.title("Multithreaded System Health Monitor "
                   "- Operating Systems Project")
        self.geometry("1180x760")
        self.minsize(980, 640)

        self._fonts()
        self._style()
        self._build_header()
        self._build_notebook()
        self._build_statusbar()

        self._poll_count = 0
        self._alert_rows_shown = -1
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(self.config_obj.ui_poll_interval_ms, self._poll)

    # ================================================================== #
    # Appearance                                                          #
    # ================================================================== #
    def _fonts(self):
        base = tkfont.nametofont("TkDefaultFont")
        self.option_add("*Font", base)

        def mk(**kw):
            f = base.copy()
            f.configure(**kw)
            return f

        self.f_title = mk(size=17, weight="bold")
        self.f_gauge = mk(size=24, weight="bold")
        self.f_card = mk(size=9, weight="bold")
        self.f_small = mk(size=9)

    def _style(self):
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TNotebook", background=C["bg"], borderwidth=0)
        style.configure("TNotebook.Tab", padding=(16, 9))
        style.configure("TButton", padding=(10, 4))
        style.configure("Cpu.Horizontal.TProgressbar",
                        troughcolor=C["bar_bg"], background=C["accent"],
                        thickness=16)
        style.configure("Mem.Horizontal.TProgressbar",
                        troughcolor=C["bar_bg"], background=C["ok"],
                        thickness=16)
        style.configure("Treeview", rowheight=25)

    def _card(self, parent, **pack):
        frame = tk.Frame(parent, bg=C["card"],
                         highlightbackground=C["border"],
                         highlightthickness=1)
        if pack:
            frame.pack(**pack)
        return frame

    # ================================================================== #
    # Header / status bar                                                 #
    # ================================================================== #
    def _build_header(self):
        header = tk.Frame(self, bg=C["header"], height=62)
        header.pack(fill="x")
        header.pack_propagate(False)

        tk.Label(header, text="System Health Monitor", bg=C["header"],
                 fg="white", font=self.f_title).pack(side="left", padx=(16, 8))
        tk.Label(header,
                 text="multithreaded process & resource monitoring",
                 bg=C["header"], fg="#94a3b8",
                 font=self.f_small).pack(side="left")

        self.health_label = tk.Label(header, text="STARTING", bg=C["header"],
                                     fg=C["muted"], font=self.f_card)
        self.health_label.pack(side="right", padx=16)

    def _build_statusbar(self):
        bar = tk.Frame(self, bg=C["bar_bg"], height=26)
        bar.pack(fill="x", side="bottom")
        bar.pack_propagate(False)
        self.status_label = tk.Label(bar, text="initializing...",
                                     bg=C["bar_bg"], fg=C["muted"],
                                     anchor="w", font=self.f_small)
        self.status_label.pack(side="left", padx=10)
        self.threads_label = tk.Label(bar, text="", bg=C["bar_bg"],
                                      fg=C["muted"], anchor="e",
                                      font=self.f_small)
        self.threads_label.pack(side="right", padx=10)

    # ================================================================== #
    # Tabs                                                                #
    # ================================================================== #
    def _build_notebook(self):
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True,
                           padx=10, pady=(10, 6))
        self._build_tab_overview()
        self._build_tab_processes()
        self._build_tab_alerts()
        self._build_tab_history()

    # ---------------- Tab 1: Overview --------------------------------- #
    def _build_tab_overview(self):
        tab = ttk.Frame(self.notebook)
        self.notebook.add(tab, text="  Overview  ")

        row = tk.Frame(tab, bg=C["bg"])
        row.pack(fill="x", pady=(12, 0))
        for i in range(3):
            row.grid_columnconfigure(i, weight=1)

        self.cpu_card = self._gauge_card(row, "CPU UTILIZATION", "Cpu")
        self.cpu_card["frame"].grid(row=0, column=0, sticky="nsew",
                                    padx=(0, 8))
        self.mem_card = self._gauge_card(row, "MEMORY (RAM)", "Mem")
        self.mem_card["frame"].grid(row=0, column=1, sticky="nsew", padx=8)
        self._build_top_card(row)
        row.grid_columnconfigure(2, weight=1)

        graph = self._card(tab)
        graph.pack(fill="both", expand=True, padx=12, pady=10)
        self.fig = Figure(figsize=(9.2, 3.4), dpi=100,
                          constrained_layout=True)
        self.fig.patch.set_facecolor(C["card"])
        self.ax_cpu = self.fig.add_subplot(121)
        self.ax_mem = self.fig.add_subplot(122)
        self.canvas = FigureCanvasTkAgg(self.fig, master=graph)
        self.canvas.get_tk_widget().pack(fill="both", expand=True,
                                         padx=6, pady=6)

        info = self._card(tab)
        info.pack(fill="x", padx=12, pady=(0, 12))
        self.info_label = tk.Label(info, text="", bg=C["card"],
                                   fg=C["muted"], justify="left",
                                   font=self.f_small, anchor="w")
        self.info_label.pack(fill="x", padx=12, pady=8)
        self._fill_system_info()

    def _gauge_card(self, parent, title, kind):
        color = C["accent"] if kind == "Cpu" else C["ok"]
        card = self._card(parent)
        inner = tk.Frame(card, bg=C["card"], padx=14, pady=12)
        inner.pack(fill="both", expand=True)
        tk.Label(inner, text=title, bg=C["card"], fg=C["muted"],
                 font=self.f_card).pack(anchor="w")
        value = tk.Label(inner, text="--", bg=C["card"], fg=color,
                         font=self.f_gauge)
        value.pack(anchor="w")
        bar = ttk.Progressbar(inner, style=f"{kind}.Horizontal.TProgressbar",
                              maximum=100.0, value=0.0)
        bar.pack(fill="x", pady=(10, 2))
        sub = tk.Label(inner, text="", bg=C["card"], fg=C["muted"],
                       font=self.f_small, anchor="w")
        sub.pack(anchor="w")
        return {"frame": card, "value": value, "bar": bar, "sub": sub}

    def _build_top_card(self, parent):
        card = self._card(parent)
        card.grid(row=0, column=2, sticky="nsew", padx=(8, 0))
        inner = tk.Frame(card, bg=C["card"], padx=14, pady=12)
        inner.pack(fill="both", expand=True)
        tk.Label(inner, text="TOP CONSUMERS", bg=C["card"], fg=C["muted"],
                 font=self.f_card).pack(anchor="w")
        self.top_cpu_label = tk.Label(inner, text="CPU: waiting for data...",
                                      bg=C["card"], fg=C["text"],
                                      font=self.f_small, anchor="w")
        self.top_cpu_label.pack(anchor="w", pady=(6, 0))
        self.top_mem_label = tk.Label(inner, text="RAM: waiting for data...",
                                      bg=C["card"], fg=C["text"],
                                      font=self.f_small, anchor="w")
        self.top_mem_label.pack(anchor="w", pady=(2, 0))

    def _fill_system_info(self):
        i = self.datastore.system_info
        text = (f"Host {i['node']}   |   {i['os']}   |   Python {i['python']}   "
                f"|   psutil {i['psutil_version']}   |   "
                f"{i['physical_cores']} physical / {i['logical_cores']} "
                f"logical cores   |   {i['cpu_freq']}   |   "
                f"{i['ram_total_gb']} GB RAM   |   boot {i['boot_time']}")
        self.info_label.config(text=text)

    # ---------------- Tab 2: Processes -------------------------------- #
    def _build_tab_processes(self):
        tab = ttk.Frame(self.notebook)
        self.notebook.add(tab, text="  Processes  ")

        bar = tk.Frame(tab, bg=C["bg"])
        bar.pack(fill="x", pady=(10, 4))

        tk.Label(bar, text="Filter:", bg=C["bg"], fg=C["muted"],
                 font=self.f_small).pack(side="left", padx=(2, 4))
        self.search_var = tk.StringVar()
        entry = ttk.Entry(bar, textvariable=self.search_var, width=24)
        entry.pack(side="left")
        self.search_var.trace_add("write", lambda *_: self._refresh_tree())

        tk.Label(bar, text="   Sort by:", bg=C["bg"], fg=C["muted"],
                 font=self.f_small).pack(side="left", padx=(10, 4))
        self.sort_var = tk.StringVar(value="CPU %")
        combo = ttk.Combobox(bar, textvariable=self.sort_var, width=10,
                             values=["CPU %", "Memory"],
                             state="readonly")
        combo.pack(side="left")
        combo.bind("<<ComboboxSelected>>", lambda *_: self._refresh_tree())

        self.proc_count = tk.Label(bar, text="", bg=C["bg"], fg=C["muted"],
                                   font=self.f_small)
        self.proc_count.pack(side="right", padx=6)

        wrap = tk.Frame(tab, bg=C["bg"])
        wrap.pack(fill="both", expand=True, padx=10, pady=(4, 10))
        cols = ("pid", "name", "status", "cpu", "mempct", "mem")
        self.proc_tree = ttk.Treeview(wrap, columns=cols, show="headings")
        heads = [("pid", "PID", 70, "e"), ("name", "Process name", 250, "w"),
                 ("status", "State", 100, "w"), ("cpu", "CPU %", 70, "e"),
                 ("mempct", "Mem %", 70, "e"), ("mem", "Memory (MB)", 110, "e")]
        for col, text, width, anchor in heads:
            self.proc_tree.heading(col, text=text)
            self.proc_tree.column(col, width=width, anchor=anchor)
        self.proc_tree.tag_configure("hot", foreground=C["danger"])
        self.proc_tree.tag_configure("heavy", foreground=C["warn"])
        vsb = ttk.Scrollbar(wrap, orient="vertical",
                            command=self.proc_tree.yview)
        self.proc_tree.configure(yscrollcommand=vsb.set)
        self.proc_tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

    # ---------------- Tab 3: Alerts & settings ------------------------- #
    def _build_tab_alerts(self):
        tab = ttk.Frame(self.notebook)
        self.notebook.add(tab, text="  Alerts  ")

        settings = self._card(tab)
        settings.pack(fill="x", padx=10, pady=(10, 6))
        inner = tk.Frame(settings, bg=C["card"], padx=14, pady=10)
        inner.pack(fill="x")

        tk.Label(inner, text="ALERT SETTINGS (applied live)",
                 bg=C["card"], fg=C["muted"],
                 font=self.f_card).pack(anchor="w")

        grid = tk.Frame(inner, bg=C["card"])
        grid.pack(anchor="w", pady=(8, 4))

        self.cpu_thr_var = tk.StringVar(
            value=f"{self.config_obj.cpu_threshold:.0f}")
        self.mem_thr_var = tk.StringVar(
            value=f"{self.config_obj.memory_threshold:.0f}")
        self.cooldown_var = tk.StringVar(
            value=f"{self.config_obj.alert_cooldown / 60:.0f}")

        def field(frame, label, var, row):
            tk.Label(frame, text=label, bg=C["card"], fg=C["text"],
                     font=self.f_small).grid(row=row, column=0, sticky="w",
                                             pady=3)
            ttk.Spinbox(frame, from_=10, to=100, increment=1, width=6,
                        textvariable=var).grid(row=row, column=1, padx=(8, 24))

        field(grid, "CPU threshold (%)", self.cpu_thr_var, 0)
        field(grid, "RAM threshold (%)", self.mem_thr_var, 1)
        field(grid, "Cooldown (minutes)", self.cooldown_var, 2)

        ttk.Button(inner, text="Apply settings",
                   command=self._apply_settings).pack(anchor="w", pady=(4, 0))
        self.settings_status = tk.Label(inner, text="", bg=C["card"],
                                        fg=C["ok"], font=self.f_small)
        self.settings_status.pack(anchor="w")

        email_row = tk.Frame(inner, bg=C["card"])
        email_row.pack(anchor="w", pady=(10, 0))
        ttk.Button(email_row, text="Send test email",
                   command=self._test_email).pack(side="left")
        self.test_result = tk.Label(email_row, text="", bg=C["card"],
                                    fg=C["muted"], font=self.f_small)
        self.test_result.pack(side="left", padx=10)

        log_card = self._card(tab)
        log_card.pack(fill="both", expand=True, padx=10, pady=(4, 10))
        tk.Label(log_card, text="ALERT LOG (newest first)", bg=C["card"],
                 fg=C["muted"], font=self.f_card).pack(anchor="w",
                                                       padx=12, pady=(8, 2))
        wrap = tk.Frame(log_card, bg=C["card"])
        wrap.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        cols = ("time", "type", "value", "thr", "message", "email")
        self.alert_tree = ttk.Treeview(wrap, columns=cols, show="headings")
        for col, text, width, anchor in [
                ("time", "Time", 80, "w"), ("type", "Type", 80, "w"),
                ("value", "Value", 70, "e"), ("thr", "Threshold", 80, "e"),
                ("message", "What happened", 480, "w"),
                ("email", "Email", 80, "w")]:
            self.alert_tree.heading(col, text=text)
            self.alert_tree.column(col, width=width, anchor=anchor)
        vsb = ttk.Scrollbar(wrap, orient="vertical",
                            command=self.alert_tree.yview)
        self.alert_tree.configure(yscrollcommand=vsb.set)
        self.alert_tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

    # ---------------- Tab 4: History ----------------------------------- #
    def _build_tab_history(self):
        tab = ttk.Frame(self.notebook)
        self.notebook.add(tab, text="  History  ")

        bar = tk.Frame(tab, bg=C["bg"])
        bar.pack(fill="x", pady=(10, 4))
        tk.Label(bar, text="Range:", bg=C["bg"], fg=C["muted"],
                 font=self.f_small).pack(side="left", padx=(2, 4))
        self.range_var = tk.StringVar(value="Last hour")
        combo = ttk.Combobox(bar, textvariable=self.range_var, width=18,
                             values=list(HISTORY_RANGES.keys()),
                             state="readonly")
        combo.pack(side="left")
        combo.bind("<<ComboboxSelected>>", lambda *_: self._refresh_history())
        ttk.Button(bar, text="Refresh", command=self._refresh_history).pack(
            side="left", padx=8)
        self.db_counts = tk.Label(bar, text="", bg=C["bg"], fg=C["muted"],
                                  font=self.f_small)
        self.db_counts.pack(side="right", padx=6)

        card = self._card(tab)
        card.pack(fill="both", expand=True, padx=10, pady=(4, 10))
        self.hist_fig = Figure(figsize=(9.4, 3.8), dpi=100,
                               constrained_layout=True)
        self.hist_fig.patch.set_facecolor(C["card"])
        self.ax_hist = self.hist_fig.add_subplot(111)
        self.hist_canvas = FigureCanvasTkAgg(self.hist_fig, master=card)
        self.hist_canvas.get_tk_widget().pack(fill="both", expand=True,
                                              padx=6, pady=6)

    # ================================================================== #
    # Polling - the ONLY place the GUI reads shared data                  #
    # ================================================================== #
    def _poll(self):
        self._poll_count += 1
        try:
            snap = self.datastore.get_snapshot()
            self._update_overview(snap)
            self._update_health(snap)
            self._update_statusbar()
            if self._poll_count % 2 == 0:
                self._refresh_tree()
            self._refresh_alerts(snap)
            if (self.notebook.index(self.notebook.select()) == 3
                    and self._poll_count % 30 == 0):
                self._refresh_history()
        except Exception:
            logging.getLogger("dashboard").exception("poll cycle failed")
        self.after(self.config_obj.ui_poll_interval_ms, self._poll)

    def _update_overview(self, snap):
        cpu, mem = snap["cpu"], snap["memory"]
        self.cpu_card["value"].config(text=f"{cpu['overall']:.1f}%")
        self.cpu_card["bar"].config(value=cpu["overall"])
        cores = self.datastore.system_info["logical_cores"]
        freq = (f"{cpu['freq_mhz']/1000:.2f} GHz"
                if cpu["freq_mhz"] else "freq n/a")
        self.cpu_card["sub"].config(
            text=f"{cores} logical cores   |   {freq}")

        total_gb = mem["total"] / 1024 ** 3
        self.mem_card["value"].config(text=f"{mem['percent']:.1f}%")
        self.mem_card["bar"].config(value=mem["percent"])
        self.mem_card["sub"].config(
            text=(f"{mem['used']/1024**3:.1f} GB used of {total_gb:.1f} GB   "
                  f"|   free {mem['available']/1024**3:.1f} GB   "
                  f"|   swap {mem['swap_percent']:.0f}%"))

        top_cpu, top_mem = snap.get("top_cpu"), snap.get("top_mem")
        if top_cpu:
            self.top_cpu_label.config(
                text=(f"CPU: {top_cpu['name']} (PID {top_cpu['pid']}) - "
                      f"{top_cpu['cpu_percent']:.1f}%"))
        if top_mem:
            self.top_mem_label.config(
                text=(f"RAM: {top_mem['name']} (PID {top_mem['pid']}) - "
                      f"{top_mem['mem_mb']:.0f} MB"))

        if snap["cpu_history"]:
            self._draw_live(self.ax_cpu, snap["cpu_history"],
                            self.config_obj.cpu_threshold, C["accent"],
                            "CPU utilization (%)")
            self._draw_live(self.ax_mem, snap["mem_history"],
                            self.config_obj.memory_threshold, C["ok"],
                            "Memory utilization (%)")
            self.canvas.draw_idle()

    def _draw_live(self, ax, history, threshold, color, title):
        t0 = history[0][0]
        xs = [(ts - t0).total_seconds() for ts, _ in history]
        ys = [v for _, v in history]
        ax.clear()
        ax.plot(xs, ys, color=color, linewidth=1.6)
        ax.fill_between(xs, ys, color=color, alpha=0.14)
        ax.axhline(threshold, color=C["danger"], linestyle="--", linewidth=1)
        ax.set_ylim(0, 105)
        ax.set_title(title, fontsize=9, color=C["text"])
        ax.set_xlabel("seconds in current window", fontsize=8)
        ax.tick_params(labelsize=7)
        ax.set_facecolor(C["card"])

    def _update_health(self, snap):
        cpu = snap["cpu"]["overall"]
        mem = snap["memory"]["percent"]
        if cpu >= self.config_obj.cpu_threshold or mem >= self.config_obj.memory_threshold:
            text, color = "CRITICAL", C["danger"]
        elif max(cpu, mem) >= min(self.config_obj.cpu_threshold,
                                  self.config_obj.memory_threshold) - 15:
            text, color = "WARNING", C["warn"]
        else:
            text, color = "NORMAL", C["ok"]
        self.health_label.config(text=f"SYSTEM: {text}", fg=color)

    def _update_statusbar(self):
        alive = sum(1 for t in self.threads if t.is_alive())
        snap_time = ""
        last = self.datastore.get_snapshot().get("last_update")
        if last:
            snap_time = f"   |   last update {last:%H:%M:%S}"
        self.status_label.config(
            text=(f"Monitoring history: {self.config_obj.db_path}"
                  f"{snap_time}"))
        marks = "   ".join(
            f"{t.name.split('Thread')[0]}{'●' if t.is_alive() else '×'}"
            for t in self.threads)
        self.threads_label.config(
            text=f"threads {alive}/{len(self.threads)}   |   {marks}")

    # ---------------- Process table ------------------------------------ #
    def _refresh_tree(self):
        snap = self.datastore.get_snapshot()
        procs = snap["processes"]
        query = self.search_var.get().strip().lower()
        if query:
            procs = [p for p in procs
                     if query in p["name"].lower()
                     or query == str(p["pid"])]
        if self.sort_var.get() == "Memory":
            procs = sorted(procs, key=lambda p: p["mem_mb"], reverse=True)

        self.proc_tree.delete(*self.proc_tree.get_children())
        for p in procs[:400]:
            tags = []
            if p["cpu_percent"] >= self.config_obj.high_cpu_flag:
                tags.append("hot")
            if p["mem_mb"] >= self.config_obj.high_mem_mb:
                tags.append("heavy")
            self.proc_tree.insert("", "end", tags=tags, values=(
                p["pid"], p["name"], p["status"],
                f"{p['cpu_percent']:.1f}", f"{p['memory_percent']:.1f}",
                f"{p['mem_mb']:.0f}"))

        total = len(snap["processes"])
        shown = len(procs[:400])
        self.proc_count.config(
            text=f"{total} processes" +
                 (f"   |   {shown} match filter" if query else ""))

    # ---------------- Alert log ---------------------------------------- #
    def _refresh_alerts(self, snap):
        alerts = snap["alerts"]
        if len(alerts) == self._alert_rows_shown:
            return
        self._alert_rows_shown = len(alerts)
        self.alert_tree.delete(*self.alert_tree.get_children())
        for a in alerts:
            if a.email_sent:
                email = "Sent"
            elif a.email_detail.startswith("Email"):
                email = "Off"
            else:
                email = "Failed"
            self.alert_tree.insert("", "end", values=(
                a.ts.strftime("%H:%M:%S"), a.alert_type,
                f"{a.value:.1f}%", f"{a.threshold:.0f}%",
                a.message, email))

    # ---------------- Settings / email --------------------------------- #
    def _apply_settings(self):
        try:
            cpu = float(self.cpu_thr_var.get())
            mem = float(self.mem_thr_var.get())
            cooldown_min = float(self.cooldown_var.get())
            if not (10 <= cpu <= 100 and 10 <= mem <= 100
                    and 1 <= cooldown_min <= 60):
                raise ValueError
        except ValueError:
            messagebox.showerror(
                "Invalid settings",
                "Thresholds must be 10-100 (%), cooldown 1-60 minutes.")
            return
        self.config_obj.cpu_threshold = cpu
        self.config_obj.memory_threshold = mem
        self.config_obj.alert_cooldown = cooldown_min * 60
        self.settings_status.config(
            text=(f"Applied: CPU {cpu:.0f}%  |  RAM {mem:.0f}%  |  "
                  f"cooldown {cooldown_min:.0f} min"), fg=C["ok"])

    def _test_email(self):
        self.test_result.config(text="sending...", fg=C["muted"])

        def work():
            ok, detail = self.notifier.send_test()
            def show():
                self.test_result.config(
                    text=("sent successfully" if ok else f"failed: {detail}"),
                    fg=(C["ok"] if ok else C["danger"]))
            self.after(0, show)

        # Send on a helper thread - the GUI thread must never block on I/O.
        threading.Thread(target=work, daemon=True).start()

    # ---------------- History tab -------------------------------------- #
    def _refresh_history(self):
        hours = HISTORY_RANGES.get(self.range_var.get(), 1.0)
        since = datetime.now() - timedelta(hours=hours)
        try:
            rows = self.database.metrics_since(since)
        except Exception:
            logging.getLogger("dashboard").exception("history query failed")
            return

        xs, cpu_ys, mem_ys = [], [], []
        for ts_str, cpu_v, mem_v in rows:
            try:
                ts = datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S")
            except ValueError:
                continue
            xs.append(ts)
            cpu_ys.append(cpu_v)
            mem_ys.append(mem_v)

        self.ax_hist.clear()
        if xs:
            self.ax_hist.plot(xs, cpu_ys, color=C["accent"],
                              linewidth=1.5, label="CPU %")
            self.ax_hist.plot(xs, mem_ys, color=C["ok"],
                              linewidth=1.5, label="RAM %")
            self.ax_hist.set_ylim(0, 105)
            self.ax_hist.legend(loc="upper right", fontsize=8)
            self.ax_hist.set_title(
                f"Utilization history - {self.range_var.get()} "
                f"({len(xs)} samples)", fontsize=9, color=C["text"])
        else:
            self.ax_hist.text(0.5, 0.5, "No history yet in this range",
                              ha="center", va="center", fontsize=10,
                              color=C["muted"])
        self.ax_hist.tick_params(labelsize=7)
        self.ax_hist.set_facecolor(C["card"])
        self.hist_canvas.draw_idle()

        try:
            counts = self.database.counts()
            self.db_counts.config(
                text=(f"DB: {counts['metrics']} metric rows, "
                      f"{counts['process_samples']} process samples, "
                      f"{counts['alerts']} alerts"))
        except Exception:
            pass

    # ================================================================== #
    # Shutdown                                                            #
    # ================================================================== #
    def _on_close(self):
        if not messagebox.askokcancel(
                "Quit", "Stop monitoring threads and close the dashboard?"):
            return
        for t in self.threads:
            t.stop()
        for t in self.threads:
            t.join(timeout=2.0)
        try:
            self.database.close()
        except Exception:
            pass
        self.destroy()
