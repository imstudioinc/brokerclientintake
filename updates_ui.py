"""Company updates page: what the app learned from the emails the broker handed it (see company_updates.py for the privacy rules).

The app never connects to Outlook. The broker adds emails by picking saved .eml / .txt files (Add emails), reading a folder
of saved emails when they press the button, or pasting one. An .eml counts only if it was sent to or from the broker's own
address. Each update shows its category, carriers, topics, effective date and a two-line summary, and can be applied.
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
        ctk.CTkLabel(src, text="Your emails", font=ui.font(16, "bold"), text_color=ui.TEXT, anchor="w") \
            .grid(row=0, column=0, columnspan=2, sticky="w", padx=2 * SP, pady=(2 * SP, 0))
        ctk.CTkLabel(src, text="Private. The app never connects to Outlook or any mailbox. It only reads the emails "
                               "YOU save or pick here, and only when you press a button. An email is used only if it was "
                               "sent to or from your own address.", font=ui.font(12), text_color=ui.MUTED,
                     justify="left", anchor="w", wraplength=270).grid(row=1, column=0, columnspan=2, sticky="w",
                                                                      padx=2 * SP, pady=(SP / 2, SP))
        self.me_label = ctk.CTkLabel(src, text="", font=ui.font(13, "bold"), text_color=ui.TEXT, anchor="w", wraplength=270,
                                     justify="left")
        self.me_label.grid(row=2, column=0, columnspan=2, sticky="w", padx=2 * SP, pady=(0, SP))
        ctk.CTkLabel(src, text="How to add emails", font=ui.font(13, "bold"), text_color=ui.TEXT).grid(
            row=3, column=0, columnspan=2, sticky="w", padx=2 * SP)
        ctk.CTkLabel(src, text="1. In Outlook, drag an email out onto the desktop or into a folder (or File, Save as).\n"
                               "2. Press Add emails and pick the file(s).\n"
                               "Or paste the text of an email (button on the right).", font=ui.font(12), text_color=ui.MUTED,
                     justify="left", anchor="w", wraplength=270).grid(row=4, column=0, columnspan=2, sticky="w",
                                                                      padx=2 * SP, pady=(2, SP))
        ctk.CTkButton(src, text="Add emails…", height=40, corner_radius=8, font=ui.font(14, "bold"), fg_color=ui.PRIMARY,
                      hover_color=ui.PRIMARY_HOVER, command=self.pick_emails) \
            .grid(row=5, column=0, columnspan=2, sticky="ew", padx=2 * SP)
        ctk.CTkLabel(src, text="Optional: a folder where you keep saved emails", font=ui.font(12), text_color=ui.MUTED,
                     anchor="w", wraplength=270, justify="left").grid(row=6, column=0, columnspan=2, sticky="w",
                                                                      padx=2 * SP, pady=(2 * SP, 0))
        self.files_label = ctk.CTkLabel(src, text="", font=ui.font(12), text_color=ui.TEXT, anchor="w", wraplength=170,
                                        justify="left")
        self.files_label.grid(row=7, column=0, sticky="w", padx=(2 * SP, 0))
        app.secondary_button(src, "Choose…", self.pick_files_dir, width=84).grid(row=7, column=1, padx=(SP, 2 * SP))
        self.read_btn = app.secondary_button(src, "Read that folder now", self.read_now, height=34)
        self.read_btn.grid(row=8, column=0, columnspan=2, sticky="ew", padx=2 * SP, pady=(SP, 0))
        self.status = ctk.CTkLabel(src, text="", font=ui.font(12), text_color=ui.MUTED, anchor="w", wraplength=270,
                                   justify="left")
        self.status.grid(row=9, column=0, columnspan=2, sticky="w", padx=2 * SP, pady=(SP, 2 * SP))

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
        me = cu.own_address(cfg)
        self.me_label.configure(text=f"Reading emails for: {me}" if me else
                                "Your email address is not set. Add it to your profile (Settings, You): only emails sent to or from you are read.",
                                text_color=ui.TEXT if me else ui.WARN)
        self.files_label.configure(text=cfg.get("updates_files_dir") or "Not chosen",
                                   text_color=ui.TEXT if cfg.get("updates_files_dir") else ui.MUTED)
        last = cu.load().get("last_sync")
        if not self.status.cget("text"):
            self.status.configure(text=f"Last read {last.replace('T', ' ')}" if last else "", text_color=ui.MUTED)

    def pick_files_dir(self):
        d = filedialog.askdirectory(parent=self.app, title="Folder with saved update emails (.eml / .txt)")
        if d:
            config.update(self.app.cfg, updates_files_dir=d)
            self.refresh_sources()
            self.read_now()

    def read_now(self):
        if self.busy:
            return
        self.busy = True
        self.read_btn.configure(state="disabled", text="Reading…")

        def work():
            try:
                new, msg = cu.sync(self.app.cfg)
            except Exception as e:
                new, msg = 0, f"Could not read ({e.__class__.__name__})."
            self.app.ui(self._read_done, new, msg)
        threading.Thread(target=work, daemon=True).start()

    def _read_done(self, new, msg):
        self.busy = False
        self.app.update_updates_badge()
        if not self.winfo_exists():
            return
        self.read_btn.configure(state="normal", text="Read that folder now")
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
                                  lambda i=item["id"], d=done: self._toggle(i, d), width=104, height=32).pack(side="left", padx=(0, SP))
        applied = item.get("applied")
        ctk.CTkButton(btns, text="Applied ✓  (undo)" if applied else "Apply to the app", width=132, height=32, corner_radius=8,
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
        if not cu.own_address(self.app.cfg) and any(str(p).lower().endswith(".eml") for p in paths):
            self.status.configure(text="Add your email address to your profile first: only emails sent to or from you are read.",
                                  text_color=self.ui.DANGER)
            return
        new = cu.read_paths(self.app.cfg, paths)
        self.app.update_updates_badge()
        self.draw()
        skipped = cu.SKIPPED["n"]
        self.status.configure(text=f"{new} new update{'s' if new != 1 else ''} from {len(paths)} file(s)"
                                   + (f". {skipped} skipped: not sent to or from you." if skipped else ""),
                              text_color=self.ui.SUCCESS if new else self.ui.MUTED)

    def _toggle(self, item_id, done):
        cu.set_reviewed(item_id, not done)
        self.app.update_updates_badge()
        self.draw()

    def _remove(self, item_id):
        cu.forget(item_id)
        self.app.update_updates_badge()
        self.draw()
