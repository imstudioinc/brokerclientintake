"""Company updates page: what the app learned from the broker's OWN emails (see company_updates.py for the privacy rules).

Sources (set once, per computer): one folder of the broker's own Outlook mailbox (Classic Outlook), and / or a folder of
saved .eml / .txt emails (works with New Outlook), and a box to paste one email. The app re-reads them by itself while
it is open. Each update shows its category, carriers, topics, effective date and a two-line summary.
"""
import datetime
import sys
import threading
import tkinter as tk
from tkinter import filedialog

import customtkinter as ctk

import company_updates as cu
import config
import ui_kit
from panel import Panel

FILTERS = ["New", "All", "Regulation", "Carrier", "Internal"]
PILL = {"Regulation": ("#E4DAFF", "#3A2E66"), "Carrier": ("#D6E9FF", "#1F3F66"), "Internal": ("#D6F2DD", "#1F5A33"),
        "Other": ("#EEE5DD", "#6B5A4C")}


class UpdatesPage(Panel):
    def __init__(self, parent, app=None):
        super().__init__(parent)
        self.app = app = app or parent.winfo_toplevel()
        self.ui = ui = sys.modules[type(app).__module__]
        self.title("Company updates")
        self.configure(fg_color="transparent")
        self.filter = tk.StringVar(value="New")
        self.busy = False
        self.grid_columnconfigure(0, weight=0, minsize=320)       # left: where the emails come from
        self.grid_columnconfigure(1, weight=1)                    # right: what was learned
        self.grid_rowconfigure(1, weight=1)
        SP = ui.SP

        # ---- sources (left panel) ----
        src = ctk.CTkFrame(self, fg_color=ui.SURFACE, corner_radius=10, border_width=1, border_color=ui.BORDER)
        src.grid(row=0, column=0, rowspan=3, sticky="new", padx=(SP, SP), pady=(0, SP))
        src.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(src, text="Sources", font=ui.font(16, "bold"), text_color=ui.TEXT, anchor="w") \
            .grid(row=0, column=0, columnspan=2, sticky="w", padx=2 * SP, pady=(2 * SP, 0))
        ctk.CTkLabel(src, text="Learned from your own emails, on this computer only. Read-only: nothing is moved, "
                               "deleted or sent, and nobody else's mailbox is opened.", font=ui.font(12), text_color=ui.MUTED,
                     justify="left", anchor="w", wraplength=270).grid(row=1, column=0, columnspan=2, sticky="w",
                                                                      padx=2 * SP, pady=(SP / 2, SP))
        ctk.CTkLabel(src, text="Outlook folder", font=ui.font(13, "bold"), text_color=ui.TEXT).grid(
            row=2, column=0, columnspan=2, sticky="w", padx=2 * SP)
        self.folder_label = ctk.CTkLabel(src, text="", font=ui.font(13), text_color=ui.TEXT, anchor="w", wraplength=170,
                                         justify="left")
        self.folder_label.grid(row=3, column=0, sticky="w", padx=(2 * SP, 0))
        self.folder_menu = ctk.CTkOptionMenu(src, values=["…"], width=270, height=34, font=ui.font(13),
                                             command=self.pick_folder)
        self.find_btn = app.secondary_button(src, "Choose…", self.find_folders, width=84)
        self.find_btn.grid(row=3, column=1, padx=(SP, 2 * SP), pady=(0, SP))
        ctk.CTkLabel(src, text="Saved emails folder", font=ui.font(13, "bold"), text_color=ui.TEXT).grid(
            row=5, column=0, columnspan=2, sticky="w", padx=2 * SP)
        self.files_label = ctk.CTkLabel(src, text="", font=ui.font(13), text_color=ui.TEXT, anchor="w", wraplength=170,
                                        justify="left")
        self.files_label.grid(row=6, column=0, sticky="w", padx=(2 * SP, 0))
        app.secondary_button(src, "Choose…", self.pick_files_dir, width=84).grid(row=6, column=1, padx=(SP, 2 * SP), pady=(0, SP))
        ctk.CTkLabel(src, text="New Outlook: drag an email from Outlook into the saved-emails folder (or File, Save as), "
                               "or press Add emails.", font=ui.font(12), text_color=ui.MUTED, justify="left", anchor="w",
                     wraplength=270).grid(row=7, column=0, columnspan=2, sticky="w", padx=2 * SP)
        app.secondary_button(src, "Add emails…", self.pick_emails, height=34).grid(row=8, column=0, columnspan=2, sticky="ew",
                                                                                  padx=2 * SP, pady=(SP / 2, 0))
        bottom = ctk.CTkFrame(src, fg_color="transparent")
        bottom.grid(row=9, column=0, columnspan=2, sticky="ew", padx=2 * SP, pady=(SP / 2, 2 * SP))
        self.auto = ctk.CTkSwitch(bottom, text="Read by itself", font=ui.font(13), command=self.save_auto)
        self.auto.pack(anchor="w")
        if app.cfg.get("updates_auto", True):
            self.auto.select()
        self.status = ctk.CTkLabel(bottom, text="", font=ui.font(12), text_color=ui.MUTED, anchor="w")
        self.status.pack(anchor="w", pady=(SP / 2, SP / 2))
        self.read_btn = ctk.CTkButton(bottom, text="Read now", height=38, corner_radius=8, font=ui.font(14, "bold"),
                                      fg_color=ui.PRIMARY, hover_color=ui.PRIMARY_HOVER, command=self.read_now)
        self.read_btn.pack(fill="x")

        # ---- filters ----
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=0, column=1, sticky="new", padx=SP, pady=(0, SP / 2))
        self.chips = ui_kit.Chips(bar, values=FILTERS, variable=self.filter, command=lambda _: self.draw())
        self.chips.pack(side="left")
        app.secondary_button(bar, "Paste an email", self.toggle_paste, width=130).pack(side="right")

        # ---- list ----
        self.listing = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.listing.grid(row=1, column=1, sticky="nsew")
        self.listing.grid_columnconfigure(0, weight=1)
        self.paste_box = None
        self.refresh_sources()
        self.draw()

    # ---------- sources ----------
    def refresh_sources(self):
        cfg, ui = self.app.cfg, self.ui
        self.folder_label.configure(text=cfg.get("updates_folder") or "Not chosen",
                                    text_color=ui.TEXT if cfg.get("updates_folder") else ui.MUTED)
        self.files_label.configure(text=cfg.get("updates_files_dir") or "Not chosen",
                                   text_color=ui.TEXT if cfg.get("updates_files_dir") else ui.MUTED)
        last = cu.load().get("last_sync")
        self.status.configure(text=f"Last read {last.replace('T', ' ')}" if last else "", text_color=ui.MUTED)

    def find_folders(self):
        self.find_btn.configure(state="disabled", text="Looking…")

        def work():
            try:
                folders, err = cu.list_folders(), ""
            except Exception as e:
                folders = []
                err = str(e) if isinstance(e, cu.OutlookNotReady) else f"Outlook could not be opened ({e.__class__.__name__})."
            self.app.ui(self._folders_found, folders, err)
        threading.Thread(target=work, daemon=True).start()

    def _folders_found(self, folders, err):
        if not self.winfo_exists():
            return
        self.find_btn.configure(state="normal", text="Choose…")
        if err or not folders:
            self.status.configure(text=err or "No folders found.", text_color=self.ui.DANGER)
            return
        self.folder_menu.configure(values=folders)
        self.folder_menu.set(self.app.cfg.get("updates_folder") or folders[0])
        self.folder_menu.grid(row=4, column=0, columnspan=2, padx=self.ui.SP * 2, pady=(0, self.ui.SP))

    def pick_folder(self, value):
        config.update(self.app.cfg, updates_folder=value)
        self.folder_menu.grid_remove()
        self.refresh_sources()
        self.read_now()

    def pick_files_dir(self):
        d = filedialog.askdirectory(parent=self.app, title="Folder with saved update emails (.eml / .txt)")
        if d:
            config.update(self.app.cfg, updates_files_dir=d)
            self.refresh_sources()
            self.read_now()

    def save_auto(self):
        config.update(self.app.cfg, updates_auto=bool(self.auto.get()))

    def read_now(self):
        if self.busy:
            return
        self.busy = True
        self.read_btn.configure(state="disabled", text="Reading…")

        def work():
            try:
                new, msg = cu.sync(self.app.cfg, launch=True)
            except Exception as e:
                new, msg = 0, f"Could not read ({e.__class__.__name__})."
            self.app.ui(self._read_done, new, msg)
        threading.Thread(target=work, daemon=True).start()

    def _read_done(self, new, msg):
        self.busy = False
        self.app.update_updates_badge()
        if not self.winfo_exists():
            return
        self.read_btn.configure(state="normal", text="Read now")
        self.refresh_sources()
        ui = self.ui
        if msg:
            self.status.configure(text=msg, text_color=ui.DANGER)
        else:
            self.status.configure(text=f"{new} new update{'s' if new != 1 else ''} found" if new else "Nothing new",
                                  text_color=ui.SUCCESS if new else ui.MUTED)
        self.draw()

    # ---------- paste ----------
    def toggle_paste(self):
        ui = self.ui
        if self.paste_box is not None:
            self.paste_box.destroy()
            self.paste_box = None
            return
        box = self.paste_box = ctk.CTkFrame(self, fg_color=ui.SURFACE, corner_radius=10)
        box.grid(row=3, column=0, sticky="ew", padx=ui.SP, pady=ui.SP)
        ctk.CTkLabel(box, text="Paste the email (first line = subject)", font=ui.font(13, "bold"), text_color=ui.TEXT) \
            .pack(anchor="w", padx=2 * ui.SP, pady=(ui.SP, 0))
        text = ctk.CTkTextbox(box, height=130, font=ui.font(13))
        text.pack(fill="x", padx=2 * ui.SP, pady=ui.SP)

        def add():
            n = cu.add_pasted(self.app.cfg, text.get("1.0", "end"))
            self.toggle_paste()
            self.app.update_updates_badge()
            self.filter.set("New")
            self.status.configure(text="Added" if n else "Nothing to add", text_color=ui.SUCCESS if n else ui.MUTED)
            self.draw()
        ctk.CTkButton(box, text="Add", width=100, height=36, corner_radius=8, font=ui.font(14, "bold"), fg_color=ui.PRIMARY,
                      hover_color=ui.PRIMARY_HOVER, command=add).pack(anchor="e", padx=2 * ui.SP, pady=(0, ui.SP))

    # ---------- list ----------
    def draw(self):
        ui = self.ui
        for w in self.listing.winfo_children():
            w.destroy()
        mode = self.filter.get()
        items = [i for i in cu.load()["items"]
                 if mode == "All" or (mode == "New" and not i.get("reviewed") and i["category"] != "Other")
                 or i["category"] == mode]
        if not items:
            ctk.CTkLabel(self.listing, text="Nothing here yet.\nChoose where your update emails are, then press Read now.",
                         font=ui.font(14), text_color=ui.MUTED, justify="center").grid(row=0, column=0, pady=6 * ui.SP)
            return
        for r, item in enumerate(items[:80]):
            self._card(r, item)

    def _card(self, r, item):
        ui = self.ui
        SP = ui.SP
        card = ctk.CTkFrame(self.listing, fg_color=ui.SURFACE, corner_radius=10)
        card.grid(row=r, column=0, sticky="ew", padx=SP, pady=(0, SP))
        card.grid_columnconfigure(0, weight=1)
        top = ctk.CTkFrame(card, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=2 * SP, pady=(1.5 * SP, 0))
        fill = PILL.get(item["category"], PILL["Other"])
        ctk.CTkLabel(top, text=f"  {item['category']}  ", font=ui.font(12, "bold"), text_color=fill[1], fg_color=fill[0],
                     corner_radius=11, height=24).pack(side="left")
        try:
            when = datetime.datetime.fromisoformat(item["date"]).strftime("%b %d, %Y")
        except (KeyError, ValueError):
            when = ""
        tags = "  ·  ".join(filter(None, [when, ", ".join(item.get("carriers", [])), ", ".join(item.get("topics", []))]))
        ctk.CTkLabel(top, text="   " + tags, font=ui.font(13), text_color=ui.MUTED).pack(side="left")
        ctk.CTkLabel(card, text=item["subject"], font=ui.font(16, "bold"), text_color=ui.TEXT, anchor="w", justify="left",
                     wraplength=390).grid(row=1, column=0, sticky="w", padx=2 * SP, pady=(SP / 2, 0))
        if item.get("effective"):
            ctk.CTkLabel(card, text=f"Effective {item['effective']}", font=ui.font(13, "bold"), text_color=ui.WARN,
                         anchor="w").grid(row=2, column=0, sticky="w", padx=2 * SP)
        ctk.CTkLabel(card, text=item.get("summary", ""), font=ui.font(14), text_color=ui.TEXT, anchor="w", justify="left",
                     wraplength=390).grid(row=3, column=0, sticky="w", padx=2 * SP, pady=(2, SP))
        btns = ctk.CTkFrame(card, fg_color="transparent")
        btns.grid(row=4, column=0, sticky="w", padx=2 * SP, pady=(0, 1.5 * SP))
        done = item.get("reviewed")
        self.app.secondary_button(btns, "Reviewed ✓" if done else "Mark reviewed",
                                  lambda i=item["id"], d=done: self._toggle(i, d), width=112, height=32).pack(side="left", padx=(0, SP))
        applied = item.get("applied")
        ctk.CTkButton(btns, text="Applied ✓  (undo)" if applied else "Apply to the app", width=138, height=32, corner_radius=8,
                      font=ui.font(13, "bold"), fg_color=ui.SUCCESS if applied else ui.PRIMARY,
                      hover_color=ui.SUCCESS if applied else ui.PRIMARY_HOVER, text_color=("#FFFFFF", "#0F1419"),
                      command=lambda i=item["id"], a=applied: self._apply(i, a)).pack(side="left", padx=(0, SP))
        self.app.secondary_button(btns, "Copy", lambda t=f"{item['subject']}\n{item.get('summary', '')}": self.app._copy_value(t),
                                  width=60, height=32).pack(side="left", padx=(0, SP))
        self.app.secondary_button(btns, "Remove", lambda i=item["id"]: self._remove(i), width=60, height=32).pack(side="left")

    def _apply(self, item_id, applied):
        if applied:
            cu.unapply_rule(item_id)
            msg = "Rule removed from quote reviews (the Rules note stays; edit it in the notes folder if needed)."
        else:
            msg = cu.apply_rule(item_id, self.app.cfg)
        self.app.update_updates_badge()
        self.draw()
        self.status.configure(text=msg, text_color=self.ui.SUCCESS if not applied else self.ui.MUTED)

    def pick_emails(self):
        paths = filedialog.askopenfilenames(parent=self, title="Choose saved emails (.eml or .txt)",
                                            filetypes=[("Saved emails", "*.eml *.txt")])
        if not paths:
            return
        new = cu.read_paths(self.app.cfg, paths)
        self.app.update_updates_badge()
        self.draw()
        self.status.configure(text=f"{new} new update{'s' if new != 1 else ''} from {len(paths)} file(s)", text_color=self.ui.SUCCESS)

    def _toggle(self, item_id, done):
        cu.set_reviewed(item_id, not done)
        self.app.update_updates_badge()
        self.draw()

    def _remove(self, item_id):
        cu.forget(item_id)
        self.app.update_updates_badge()
        self.draw()
