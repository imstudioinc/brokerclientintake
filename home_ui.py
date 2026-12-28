"""Home ("Today"): what needs the broker today, before any client list.

Three counters (due now, clients in progress, new company updates), the reminders / renewals / quote follow-ups that
are due, the newest company updates (from the broker's OWN emails, see company_updates.py), and the clients touched
last. Client files are read in a thread (records.scan_all); the window only draws the finished result.
"""
import datetime
import sys
import threading

import customtkinter as ctk

import company_updates as cu
import records


class HomeView(ctk.CTkFrame):
    def __init__(self, parent, app):
        self.m = m = sys.modules[type(app).__module__]
        super().__init__(parent, fg_color="transparent")
        self.app = app
        self._busy = False
        self.grid_columnconfigure(0, weight=3, uniform="home")
        self.grid_columnconfigure(1, weight=2, uniform="home")
        self.grid_rowconfigure(2, weight=1)

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, m.SP))
        self.hello = ctk.CTkLabel(head, text="", font=m.font(26, "bold"), text_color=m.TEXT, anchor="w")
        self.hello.pack(side="left")
        ctk.CTkButton(head, text="+  New client", height=38, width=130, font=m.font(14, "bold"), fg_color=m.PRIMARY,
                      hover_color=m.PRIMARY_HOVER, corner_radius=8, command=app.new_client).pack(side="right")
        self.date_label = ctk.CTkLabel(self, text="", font=m.font(14), text_color=m.MUTED, anchor="w")
        self.date_label.grid(row=1, column=0, columnspan=2, sticky="w", pady=(0, 2 * m.SP))

        # left: the work that is due; right: updates + recent clients
        left = self.left = ctk.CTkScrollableFrame(self, fg_color=m.SURFACE, corner_radius=10, border_width=1,
                                                  border_color=m.BORDER, label_text="")
        left.grid(row=2, column=0, sticky="nsew", padx=(0, m.SP))
        left.grid_columnconfigure(0, weight=1)
        right = ctk.CTkFrame(self, fg_color="transparent")
        right.grid(row=2, column=1, sticky="nsew", padx=(m.SP, 0))
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure((0, 1), weight=1, uniform="r")
        self.updates_box = self._box(right, 0, "Company updates", "Open", lambda: app.open_updates())
        self.recent_box = self._box(right, 1, "Recent clients", "All clients", lambda: app.show_view("Clients"))
        self._tiles = {}

    def _box(self, parent, row, title, link, command):
        m = self.m
        box = ctk.CTkFrame(parent, fg_color=m.SURFACE, corner_radius=10, border_width=1, border_color=m.BORDER)
        box.grid(row=row, column=0, sticky="nsew", pady=(0 if row == 0 else m.SP, 0))
        box.grid_columnconfigure(0, weight=1)
        top = ctk.CTkFrame(box, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=2 * m.SP, pady=(1.5 * m.SP, 0))
        ctk.CTkLabel(top, text=title, font=m.font(15, "bold"), text_color=m.TEXT).pack(side="left")
        b = ctk.CTkButton(top, text=link, width=80, height=26, font=m.font(12, "bold"), fg_color="transparent",
                          text_color=m.ACCENT, hover_color=m.SURFACE_ALT, corner_radius=6, command=command)
        b.pack(side="right")
        body = ctk.CTkFrame(box, fg_color="transparent", height=1)
        body.grid(row=1, column=0, sticky="nsew", padx=2 * m.SP, pady=(m.SP / 2, m.SP))
        body.grid_columnconfigure(0, weight=1)
        box.grid_rowconfigure(1, weight=1)
        return body

    # ----- data
    def load(self):
        m = self.m
        now = datetime.datetime.now()
        who = (self.app.cfg.get("current_broker") or "").split(" ")[0]
        part = "morning" if now.hour < 12 else "afternoon" if now.hour < 18 else "evening"
        self.hello.configure(text=f"Good {part}" + (f", {who}" if who else ""))
        self.date_label.configure(text=f"{now:%A, %B} {now.day}")
        if self._busy or not self.app.clients_root:
            return
        self._busy = True
        folders = list(self.app.client_type_of)

        def work():
            try:
                result = records.scan_all(folders)
            except Exception:
                result = []
            self.app.ui(self._loaded, result)
        threading.Thread(target=work, daemon=True).start()
        self._draw_updates()
        self._draw_recent()

    def _loaded(self, result):
        self._busy = False
        if not self.winfo_exists():
            return
        today = datetime.date.today()
        rows = sorted(((d["due"], folder, d) for folder, data in result for d in records.due_items(folder, data)),
                      key=lambda x: x[0])
        self._draw_due(rows, today)

    # ----- drawing
    def _clear(self, frame):
        for w in frame.winfo_children():
            w.destroy()

    def _open_client(self, folder):
        self.app.show_view("Clients")
        self.app.select(folder)

    def _line(self, parent, r, title, sub, tag, command, tag_color=None):
        m = self.m
        row = ctk.CTkFrame(parent, fg_color="transparent", cursor="hand2")
        row.grid(row=r, column=0, sticky="ew", pady=(0, 2))
        row.grid_columnconfigure(0, weight=1)
        t = ctk.CTkLabel(row, text=title, font=m.font(14, "bold"), text_color=m.TEXT, anchor="w", cursor="hand2")
        t.grid(row=0, column=0, sticky="w", padx=SP2(m), pady=(m.SP / 2, 0))
        s = ctk.CTkLabel(row, text=sub, font=m.font(13), text_color=m.MUTED, anchor="w", justify="left",
                         wraplength=420, cursor="hand2")
        s.grid(row=1, column=0, sticky="w", padx=SP2(m), pady=(0, m.SP / 2))
        if not sub:
            s.grid_remove()
        g = ctk.CTkLabel(row, text=tag, font=m.font(12, "bold"), text_color=tag_color or m.MUTED, cursor="hand2")
        g.grid(row=0, column=1, rowspan=2, padx=SP2(m))
        sep = ctk.CTkFrame(row, fg_color=m.BORDER, height=1)
        sep.grid(row=2, column=0, columnspan=2, sticky="ew")
        for w in (row, t, s, g):
            w.bind("<Button-1>", lambda e: command())
            w.bind("<Enter>", lambda e: row.configure(fg_color=m.SURFACE_ALT))
            w.bind("<Leave>", lambda e: row.configure(fg_color="transparent"))

    def _draw_due(self, rows, today):
        m = self.m
        self._clear(self.left)
        due_now = sum(1 for r in rows if r[0] <= today)
        soon = sum(1 for r in rows if today < r[0] <= today + datetime.timedelta(days=14))
        ctk.CTkLabel(self.left, text="Needs you", font=m.font(18, "bold"), text_color=m.TEXT, anchor="w") \
            .grid(row=0, column=0, sticky="w", padx=SP2(m), pady=(m.SP, 0))
        ctk.CTkLabel(self.left, text=f"{due_now} due now  ·  {soon} in the next 14 days", font=m.font(13),
                     text_color=m.WARN if due_now else m.MUTED, anchor="w") \
            .grid(row=1, column=0, sticky="w", padx=SP2(m), pady=(0, m.SP))
        if not rows:
            ctk.CTkLabel(self.left, text="Nothing is due.\nReminders, renewals and quote follow-ups show here.",
                         font=m.font(14), text_color=m.MUTED, justify="left").grid(row=2, column=0, sticky="w",
                                                                                   padx=SP2(m), pady=2 * m.SP)
            return
        for i, (due, folder, d) in enumerate(rows[:40]):
            days = (due - today).days
            when = "overdue" if days < 0 else "today" if days == 0 else f"in {days} d"
            self._line(self.left, 2 + i, folder.name, d["what"], when,
                       lambda f=folder: self._open_client(f),
                       m.DANGER if days < 0 else m.WARN if days <= 0 else m.MUTED)

    def _draw_updates(self):
        m = self.m
        self._clear(self.updates_box)
        items = [i for i in cu.load()["items"] if i.get("category") != "Other"]
        items.sort(key=lambda i: (i.get("reviewed", False), i.get("date") or ""), reverse=False)
        new = [i for i in items if not i.get("reviewed")]
        shown = (new or items)[:3]
        if not shown:
            ctk.CTkLabel(self.updates_box, text="Nothing learned yet. Open Updates to choose your email folder.",
                         font=m.font(13), text_color=m.MUTED, wraplength=260, justify="left") \
                .grid(row=0, column=0, sticky="w", padx=SP2(m), pady=m.SP)
            return
        for i, it in enumerate(shown):
            self._line(self.updates_box, i, it.get("subject", "")[:70],
                       " · ".join(x for x in (it.get("category"), ", ".join(it.get("carriers") or [])) if x),
                       "new" if not it.get("reviewed") else "", lambda: self.app.open_updates(), m.ACCENT)

    def _draw_recent(self):
        m = self.m
        self._clear(self.recent_box)
        scan = (self.app._scan or [])[:5]
        if not scan:
            ctk.CTkLabel(self.recent_box, text="No clients yet.", font=m.font(13), text_color=m.MUTED) \
                .grid(row=0, column=0, sticky="w", pady=m.SP)
            return
        for i, (folder, kind, mod) in enumerate(scan):
            cached = self.app._row_cache.get(folder)
            steps = cached[1][2] if cached else ""
            self._line(self.recent_box, i, f"{folder.name}   ·   {kind}", "", steps, lambda f=folder: self._open_client(f))


def SP2(m):
    return 1.5 * m.SP
