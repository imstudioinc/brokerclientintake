"""Client Intake - desktop app for new client setup.

Creates the client folder, fills the consent form, and shows which
documents (Consent, DASH, Quote, MVR) each client folder already has.
"""
import datetime
import fnmatch
import functools
import os
import queue
import re
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog
from tkinter import font as tkfont

import customtkinter as ctk

import ui_kit

import config
from fill_consent import fill, format_dln, is_valid_dln, read_consent, read_dash
import dash_import
import emails
import mvr_email
import nsf_notice
import mvr_watch
import panel
from panel import Panel
import checklist
import client_edit
import client_facts
import ars_ui
import client_card
import household
import household_ui
import carriers
import carriers_ui
import policy_ui
import broker_ui
import brokers
import settings_ui
import commercial_risk
import commercial_ui
import property_risk
import property_ui
import records
import rules_ui
import eligibility_ui
import tracker_ui
import company_updates
import updates_ui
import home_ui
import updater
from version import __version__

# ---------- Design tokens (light, dark) ----------
BG = ("#F6F8FB", "#0F1419")
SURFACE = ("#FFFFFF", "#1A2027")
SURFACE_ALT = ("#F1F5F9", "#202832")
BORDER = ("#E2E8F0", "#2C3540")
TEXT = ("#0F172A", "#E6EAF0")
MUTED = ("#64748B", "#9AA4B2")
PRIMARY = ("#2563EB", "#3B82F6")
PRIMARY_HOVER = ("#1D4ED8", "#2F6FDB")
ACCENT = ("#2563EB", "#3B82F6")         # ticks, switches, selected tabs, the main action: one blue
ACCENT_HOVER = ("#1D4ED8", "#2F6FDB")
SELECTED = ("#EAF1FF", "#1E2A44")
SUCCESS = ("#15803D", "#4ADE80")
SUCCESS_BG = ("#E8F5EC", "#16291D")
DANGER = ("#B91C1C", "#F87171")
WARN_BG = ("#EEF2F7", "#252D37")
WARN = ("#B45309", "#FBBF24")           # amber: check this
WARN_SOFT = ("#FEF3C7", "#2E2717")
WARM = ("#F6F8FB", "#0F1419")              # client page background (same as the window)
PEACH = ("#EFF5FF", "#1B2A44")             # the next-step card (light blue tint)
PILL_BG = ("#E8EEF7", "#26303D")           # stage tabs
PILL_OK = (("#DCFCE7", "#16331F"), ("#166534", "#86EFAC"))      # (fill, text): document received
PILL_NO = (("#FEF3C7", "#3A2F12"), ("#92400E", "#FCD34D"))      # document missing
ICONS = {"dash": "📥", "mvr": "📨", "review": "🔍", "uwcall": "📞", "payments": "💳", "consent": "📝",
         "property": "🏠", "capp": "📄", "preview": "🔍", "pentry": "⌨", "ars": "🚗", "folder": "📁",
         "email": "✉", "accept": "✅", "docs": "📎", "edit": "👤"}
RAISED = ("#FFFFFF", "#2E3946")          # selected tab / segment

# widget defaults (corners, borders, colours) that match the tokens above: templates/theme.json, see tools/make_theme.py
_THEME = Path(__file__).parent / "templates" / "theme.json"
if _THEME.exists():
    ctk.set_default_color_theme(str(_THEME))

# Text size setting -> widget scaling (every screen grows evenly)
TEXT_SIZES = {"Normal": 1.0, "Large": 1.15, "Extra large": 1.3}

# Scroll speed setting. customtkinter scrolls a CTkScrollableFrame by wheel-delta / 6 pixels on Windows (20 px for one
# notch, a few px for a touchpad): far too slow for the long client page. Pixels per unit of wheel delta (a notch is 120).
SCROLL_SPEEDS = {"Normal": 0.17, "Fast": 0.6, "Very fast": 1.1}
SCROLL = {"factor": SCROLL_SPEEDS["Fast"]}


def _fast_wheel(self, event):
    """CTkScrollableFrame's mouse-wheel handler, with the speed from Settings (Windows; elsewhere the original)."""
    if not sys.platform.startswith("win") or not hasattr(self, "_check_if_valid_scroll"):
        return _original_wheel(self, event)
    if not self._check_if_valid_scroll(event.widget):
        return None
    step = -int(event.delta * SCROLL["factor"])
    if step == 0:
        step = -1 if event.delta > 0 else 1
    if self._shift_pressed:
        if self._parent_canvas.xview() != (0.0, 1.0):
            self._parent_canvas.xview("scroll", step, "units")
    elif self._parent_canvas.yview() != (0.0, 1.0):
        self._parent_canvas.yview("scroll", step, "units")
    return None


_original_wheel = ctk.CTkScrollableFrame._mouse_wheel_all
ctk.CTkScrollableFrame._mouse_wheel_all = _fast_wheel

FONT = "Segoe UI"
SP = 8  # spacing unit


def _pick_font(root):
    """Segoe UI Variable Text (Windows 11's UI font: sharper small text) when installed, else plain Segoe UI."""
    global FONT
    try:
        import tkinter.font as tkfont
        if "Segoe UI Variable Text" in set(tkfont.families(root)):
            FONT = "Segoe UI Variable Text"
    except Exception:
        pass

# Documents tracked per client: (label, glob patterns)
# (any extension in DOC_EXTS: a signed consent or an MVR can come back as a photo)
DOCUMENTS = [
    ("Client consent", ["*Client Consent*", "*Consent Form*"]),
    ("DASH report", ["DASH Report*"]),
    ("Quote (ARS)", ["*Quote*"]),
    ("MVR", ["*MVR*"]),
]
# Also needed for Auto clients: (label, file name patterns, name given by Add…, can be "not needed")
AUTO_DOCUMENTS = [
    ("Driver's licence", ["*licen[cs]e*"], "Driver Licence", False),
    ("Ownership", ["*ownership*", "*registration*", "*permit*"], "Ownership", False),
    ("Bill of sale", ["*bill of sale*", "*bill_of_sale*", "*billofsale*"], "Bill of Sale", True),
    ("Winter tire photo", ["*winter*", "*tire*", "*tyre*"], "Winter Tires", True),
    ("Void cheque", ["*void*", "*cheque*", "*direct deposit*", "*pad form*"], "Void Cheque", True),
    ("Financing / lease", ["*financ*", "lease*", "* lease*", "*_lease*", "*-lease*", "*loan*", "*lienholder*"], "Financing Papers", True),
]
# Home / Tenant / Commercial documents: same shape as AUTO_DOCUMENTS. Those in CONDITIONAL_DOCS are only listed
# when the property details say the property needs them (property_risk.docs_needed) or a file is already there.
_PAC = ["*void*", "*cheque*", "*direct deposit*", "*pad form*", "*pac form*", "*signed pac*"]
_SIGNED_APP = ["*signed application*", "*application*signed*", "*habitational*application*"]
_PROPERTY_DOCS = {
    "ezitv": ("EZITV (replacement cost)", ["*ezitv*", "*e2value*", "*iclarify*", "*replacement cost*", "*valuation*"],
              "EZITV", False),
    "signed": ("Signed application", _SIGNED_APP, "Signed Application", False),
    "pac": ("PAC form + void cheque", _PAC, "PAC Form and Void Cheque", False),
    "photos": ("Photos", ["*photo*"], "Photos", True),
    "mortgage": ("Mortgage information", ["*mortgage*", "*lender*"], "Mortgage Information", True),
    "alarm": ("Alarm certificate", ["*alarm*"], "Alarm Certificate", True),
    "sewer": ("Sewer backup questionnaire", ["*sewer*", "*backup questionnaire*"], "Sewer Backup Questionnaire", True),
    "oil": ("Oil tank questionnaire", ["*oil tank*"], "Oil Tank Questionnaire", True),
    "wood": ("Wood stove questionnaire", ["*wood stove*", "*woodstove*", "*solid fuel*"], "Wood Stove Questionnaire", True),
    "rented": ("Rented dwelling questionnaire", ["*rented dwelling*", "*rental questionnaire*", "*landlord*"],
               "Rented Dwelling Questionnaire", True),
    "loe": ("Letter of experience", ["*letter of experience*", "*experience letter*", "loe *", "* loe *"],
            "Letter of Experience", True),
    "appraisal": ("Appraisal", ["*apprais*"], "Appraisal", True),
}
HOME_DOCUMENTS = [_PROPERTY_DOCS[k] for k in ("ezitv", "signed", "pac", "photos", "mortgage", "alarm", "sewer", "oil",
                                              "wood", "rented", "loe", "appraisal")]
TENANT_DOCUMENTS = [_PROPERTY_DOCS[k] for k in ("signed", "pac", "photos", "alarm", "sewer", "loe")]
COMMERCIAL_DOCUMENTS = [
    ("Commercial application", ["*commercial*application*", "*commercial quote application*"], "Commercial Application", False),
    ("Signed application", _SIGNED_APP + ["*signed*commercial*"], "Signed Application", False),
    ("PAC form + void cheque", _PAC, "PAC Form and Void Cheque", True),
    ("Vehicle supplement", ["*vehicle supplement*", "*cvs*", "*auto quote form*"], "Commercial Vehicle Supplement", True),
    ("Fleet supplement", ["*fleet*supplement*"], "Fleet Supplement", True),
    ("CVOR certificate", ["*cvor*"], "CVOR Certificate", True),
    ("Garage form", ["*garage form*", "*automobile garage*"], "Garage Form", True),
    ("Articles of incorporation", ["*articles*", "*incorporation*", "*master business*"], "Articles of Incorporation", True),
    ("Restaurant questionnaire", ["*restaurant*"], "Restaurant Questionnaire", True),
    ("Industry application", ["*allied*health*", "*cosmetolog*", "*industry application*", "*malpractice*"],
     "Industry Application", True),
    ("Photos of the location", ["*photo*"], "Photos", True),
    ("Alarm certificate (ULC)", ["*alarm*", "*ulc*"], "Alarm Certificate", True),
    ("Prior insurance and claims", ["*loss run*", "*claims history*", "*prior insurance*", "*previous insurance*"],
     "Prior Insurance", True),
    ("Subcontractor insurance", ["*subcontract*", "*certificate of insurance*"], "Subcontractor Insurance", True),
    ("Mortgage information", ["*mortgage*", "*lender*"], "Mortgage Information", True),
]
CONDITIONAL_DOCS = {"Photos", "Mortgage information", "Alarm certificate", "Sewer backup questionnaire",
                    "Oil tank questionnaire", "Wood stove questionnaire", "Rented dwelling questionnaire",
                    "Letter of experience", "Appraisal", "Vehicle supplement", "Fleet supplement", "CVOR certificate",
                    "Garage form", "Articles of incorporation", "Restaurant questionnaire", "Industry application",
                    "Alarm certificate (ULC)", "Subcontractor insurance", "Photos of the location"}
_PROP_BASE = [("Client consent", ["*Client Consent*", "*Consent Form*"]), ("HITS report", ["*HITS*"]),
              ("Quote (ARS)", ["*Quote*"])]
BASE_DOCS = {"Home": _PROP_BASE, "Tenant": _PROP_BASE,
             "Commercial": [("Client consent", ["*Client Consent*", "*Consent Form*"]), ("Quote (ARS)", ["*Quote*"])]}
def _docs_needed(kind, data):
    """The extra documents this client's saved details ask for (Home / Tenant property answers, Commercial answers)."""
    if kind == "Commercial":
        return commercial_risk.docs_needed(data.get(commercial_risk.KEY) or {})
    return property_risk.docs_needed(data.get(property_risk.KEY) or {})


KIND_DOCS = {"Auto": AUTO_DOCUMENTS, "Home": HOME_DOCUMENTS, "Tenant": TENANT_DOCUMENTS,
             "Commercial": COMMERCIAL_DOCUMENTS}
# which documents show on which stage's page, per client type ("Other" uses Auto's page, extras hidden)
STAGE_DOCS = {
    "Auto": [["Client consent", "DASH report", "MVR"] + [d[0] for d in AUTO_DOCUMENTS], ["Quote (ARS)"], []],
    "Home": [["Client consent", "HITS report", "Photos", "Mortgage information", "Alarm certificate",
              "Sewer backup questionnaire", "Oil tank questionnaire", "Wood stove questionnaire",
              "Rented dwelling questionnaire", "Letter of experience", "Appraisal"],
             ["Quote (ARS)", "EZITV (replacement cost)"], ["Signed application", "PAC form + void cheque"]],
    "Tenant": [["Client consent", "HITS report", "Photos", "Alarm certificate", "Sewer backup questionnaire",
                "Letter of experience"], ["Quote (ARS)"], ["Signed application", "PAC form + void cheque"]],
    "Commercial": [["Client consent", "Commercial application", "Vehicle supplement", "Fleet supplement",
                    "CVOR certificate", "Garage form", "Articles of incorporation", "Restaurant questionnaire",
                    "Industry application", "Photos of the location", "Alarm certificate (ULC)",
                    "Prior insurance and claims", "Subcontractor insurance", "Mortgage information"],
                   ["Quote (ARS)"], ["Signed application", "PAC form + void cheque"]],
}
DOC_EXTS = {".pdf", ".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".tif", ".tiff", ".bmp", ".gif",
            ".doc", ".docx"}
DOC_FILES = " ".join("*" + e for e in sorted(DOC_EXTS))


def clean_name(name):
    name = re.sub(r'[\\/:*?"<>|]', "", name)
    name = re.sub(r"\s+", " ", name).strip().rstrip(".")
    return name.upper()


def base_docs(kind):
    """[(label, patterns)] every client of this type has (consent, quote ... DASH + MVR for Auto)."""
    return BASE_DOCS.get(kind, DOCUMENTS)


def doc_list(kind):
    """[(label, patterns)] tracked for a client of this type."""
    return base_docs(kind) + [(label, pats) for label, pats, _, _ in KIND_DOCS.get(kind, [])]


def folder_files(folder):
    """[(name, mtime)] of the files in a folder from ONE directory listing. (Every glob() is another
    listing, and on the shared drive each listing is a network round trip.)"""
    try:
        with os.scandir(folder) as entries:
            return [(e.name, e.stat().st_mtime) for e in entries if e.is_file()]
    except OSError:
        return []


def name_matches(name, patterns):
    """Windows-style (case-insensitive) glob match of a file name against several patterns."""
    low = name.lower()
    return any(fnmatch.fnmatchcase(low, pat.lower()) for pat in patterns)


def find_docs(folder, kind=""):
    """Return {label: [files]} for the tracked documents in a client folder."""
    folder = Path(folder)
    files = [(n, m) for n, m in folder_files(folder) if Path(n).suffix.lower() in DOC_EXTS]
    found, base = {}, set()
    base_labels = dict(base_docs(kind))
    for label, patterns in doc_list(kind):
        hits = {n: m for n, m in files if name_matches(n, patterns)}
        if label == "Quote (ARS)":         # "Commercial Quote Application", supplements, questionnaires are not the quote
            hits = {n: m for n, m in hits.items()
                    if not any(w in n.lower() for w in ("application", "supplement", "questionnaire"))}
        names = set(hits)
        if label in base_labels:
            base |= names
        else:
            names -= base            # e.g. "Client Consent" is not a lienholder paper
        found[label] = [folder / n for n in sorted(names, key=hits.get)]
    return found


def parse_birth(text):
    """Date of birth typed as YYYY-MM-DD or MM/DD/YYYY -> "YYYY-MM-DD", "" when empty, None when not a date."""
    text = (text or "").strip()
    if not text:
        return ""
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%Y/%m/%d", "%b %d, %Y", "%b %d %Y"):
        try:
            return datetime.datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            pass
    return None


def format_birth(value):
    try:
        return datetime.date.fromisoformat(value).strftime("%b %d, %Y")
    except (TypeError, ValueError):
        return value or ""


def shorten(text, n):
    return text if len(text) <= n else text[: n - 1] + "…"


def shorten_path(path, n=70):
    path = str(path)
    return path if len(path) <= n else path[:20] + "…" + path[-(n - 21):]


def parse_types(text):
    return [t.strip() for t in (text or "").split(",") if t.strip()]


def scan_clients(root, types):
    """[(folder, type, modified)] for Clients/<Type>/<client>, plus older client folders kept
    directly in Clients (type "Other"). One directory listing per Clients / <Type> folder, and no
    call per client: the listing already carries each folder's modified time."""
    wanted = {t.lower(): t for t in types}

    def subfolders(path):
        try:
            with os.scandir(path) as entries:
                return [(Path(e.path), e.stat().st_mtime) for e in entries if e.is_dir()]
        except OSError:
            return []
    found = []
    for child, modified in subfolders(root):
        t = wanted.get(child.name.lower())
        if t:
            found += [(c, t, m) for c, m in subfolders(child)]
        else:
            found.append((child, "Other", modified))
    return found


def type_folder(root, client_type):
    """The existing Clients/<Type> folder (any capitalisation), or the one to create."""
    for child in root.iterdir():
        if child.is_dir() and child.name.lower() == client_type.lower():
            return child
    return root / client_type


@functools.lru_cache(maxsize=None)
def font(size=14, weight="normal"):
    """One shared CTkFont per size / weight (a new one for every widget made drawing slower)."""
    return ctk.CTkFont(family=FONT, size=size, weight=weight)


SettingsDialog = settings_ui.SettingsDialog      # the Settings page lives in settings_ui.py


class SignatureDialog(Panel):
    """Per-computer email signature details (logo, website and notice come from templates/)."""


    FIELDS = [("name", "Your name", "e.g. Ilkin Mammadzada"),
              ("title", "Title", "e.g. Insurance Broker"),
              ("phone", "Phone", "e.g. +1 (437) 421-3210"),
              ("email", "Email", "e.g. name@wellcareinsurance.ca"),
              ("address1", "Address line 1", "e.g. Unit 2-427 Dundas St E"),
              ("address2", "Address line 2", "e.g. Waterdown, ON L8B 0K4"),
              ("branch", "Branch", "e.g. Branch #24")]

    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.title("Email signature")
        self.geometry("520x660")
        self.configure(fg_color=BG)
        self.transient(parent)
        self.grab_set()

        body = ctk.CTkScrollableFrame(self, fg_color=SURFACE, corner_radius=10,
                                      border_width=1, border_color=BORDER)
        body.pack(fill="both", expand=True, padx=2 * SP, pady=(2 * SP, 0))
        body.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(body, text="Added to the bottom of every email the app creates (New and Classic Outlook).\n"
                                "Logo, website and confidentiality notice are added automatically.\n"
                                "Empty fields use the default details shown.",
                     font=font(12), text_color=MUTED, justify="left") \
            .grid(row=0, column=0, sticky="w", padx=2 * SP, pady=(2 * SP, 0))

        self.entries = {}
        current = mvr_email.signature_values(app.cfg)
        for i, (key, label, hint) in enumerate(self.FIELDS):
            ctk.CTkLabel(body, text=label, font=font(13, "bold"), text_color=TEXT) \
                .grid(row=1 + 2 * i, column=0, sticky="w", padx=2 * SP, pady=(1.5 * SP, SP / 2))
            e = ctk.CTkEntry(body, height=36, font=font(13), border_color=BORDER, placeholder_text=hint)
            e.grid(row=2 + 2 * i, column=0, sticky="ew", padx=2 * SP)
            e.insert(0, current[key])
            self.entries[key] = e
        ctk.CTkLabel(body, text="").grid(row=99, column=0)

        btns = ctk.CTkFrame(self, fg_color="transparent")
        btns.pack(fill="x", padx=2 * SP, pady=2 * SP)
        ctk.CTkButton(btns, text="Save", width=96, height=36, font=font(13, "bold"),
                      fg_color=PRIMARY, hover_color=PRIMARY_HOVER, command=self.save).pack(side="right")
        app.secondary_button(btns, "Cancel", self.destroy, width=96).pack(side="right", padx=(0, SP))
        self.bind("<Escape>", lambda e: self.destroy())

    def save(self):
        config.update(self.app.cfg, **{f"sig_{k}": e.get().strip() for k, e in self.entries.items()})
        brokers.sync_signature(self.app.cfg)
        self.destroy()


class MvrDialog(Panel):
    """Collects the MVR request details and opens a Classic Outlook draft."""


    ATTACHABLE = ["DASH report", "Client consent", "Quote (ARS)"]

    def __init__(self, app, folder):
        super().__init__(app)
        self.app, self.folder = app, folder
        self.title(f"Request MVR - {folder.name.upper()}")
        self.geometry("520x720")
        self.resizable(False, True)
        self.configure(fg_color=BG)
        self.transient(app)
        self.grab_set()

        info = mvr_email.load_client(folder)
        docs = find_docs(folder)
        # Prefill from: saved client details -> consent form -> DASH report -> folder name
        sources = [(info.get("name", ""), info.get("dln", ""))]
        pdfs = lambda files: [f for f in files if f.suffix.lower() == ".pdf"]  # photos can't be read  # noqa: E731
        sources += [read_consent(f) for f in reversed(pdfs(docs["Client consent"]))]
        sources += [read_dash(f) for f in pdfs(docs["DASH report"])[:1]]
        sources = [s for s in sources if s]
        name = next((n for n, _ in sources if n), folder.name).upper()
        dln = next((d for _, d in sources if d), "")
        first, last = mvr_email.split_name(name)

        body = ctk.CTkScrollableFrame(self, fg_color=SURFACE, corner_radius=10,
                                      border_width=1, border_color=BORDER)
        body.pack(fill="both", expand=True, padx=2 * SP, pady=(2 * SP, 0))
        body.grid_columnconfigure((0, 1), weight=1, uniform="c")
        p = 2 * SP

        ctk.CTkLabel(body, text="Client details", font=font(15, "bold"), text_color=TEXT) \
            .grid(row=0, column=0, columnspan=2, sticky="w", padx=p, pady=(p, 0))
        self.first = self._field(body, 1, 0, "First name *", first)
        self.last = self._field(body, 1, 1, "Last name *", last)
        self.dln = self._field(body, 3, 0, "Licence # *", dln, span=2)
        self.phone = self._field(body, 5, 0, "Phone", info.get("phone", ""), placeholder="647-555-0123")
        self.email = self._field(body, 5, 1, "Email", info.get("email", ""), placeholder="client@email.com",
                                 upper=False)

        self.error = ctk.CTkLabel(body, text="", font=font(12), text_color=DANGER, justify="left")
        self.error.grid(row=7, column=0, columnspan=2, sticky="w", padx=p)

        # the household's other members: their MVRs are requested in the same email
        self.hh = household.load(folder)
        self.members = []                     # (ticked, person, licence entry)
        if len(self.hh["people"]) > 1:
            box = ctk.CTkFrame(body, fg_color="transparent")
            box.grid(row=8, column=0, columnspan=2, sticky="ew", padx=p, pady=(SP, 0))
            box.grid_columnconfigure(0, weight=1)
            ctk.CTkLabel(box, text="Household - also request their MVR", font=font(15, "bold"), text_color=TEXT) \
                .grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, SP / 2))
            for i, person in enumerate(self.hh["people"][1:], 1):
                var = tk.BooleanVar(value=True)
                ctk.CTkCheckBox(box, text=shorten(person["name"].title(), 26), variable=var, font=font(13),
                                text_color=TEXT, fg_color=ACCENT, hover_color=ACCENT_HOVER, border_color=MUTED,
                                width=190).grid(row=i, column=0, sticky="w", pady=SP / 2)
                e = ctk.CTkEntry(box, height=34, font=font(13), border_color=BORDER, width=210,
                                 placeholder_text="Licence #  A1234-12345-12345")
                e.grid(row=i, column=1, sticky="e", pady=SP / 2)
                if person.get("dln"):
                    e.insert(0, person["dln"])
                self.members.append((var, person, e))
        ctk.CTkLabel(body, text="Attach", font=font(15, "bold"), text_color=TEXT) \
            .grid(row=9, column=0, columnspan=2, sticky="w", padx=p, pady=(SP, SP / 2))
        self.attach = []
        self.attach_frame = ctk.CTkFrame(body, fg_color="transparent")
        self.attach_frame.grid(row=10, column=0, columnspan=2, sticky="ew", padx=p)
        for label in self.ATTACHABLE:
            for f in docs[label]:
                self._add_attachment(f)
        self.no_files = None
        if not self.attach:
            self.no_files = ctk.CTkLabel(self.attach_frame, font=font(12), text_color=MUTED,
                                         text="No DASH, consent or Quote Information files in this folder yet.")
            self.no_files.pack(anchor="w")
        app.secondary_button(body, "Add file…", self.browse_file, width=100) \
            .grid(row=11, column=0, sticky="w", padx=p, pady=(SP, 0))
        r = 12

        if app.cfg.get("mvr_autosave", True):
            ctk.CTkLabel(body, text="When the reply arrives, click Download on the MVR in Outlook - "
                                    "Client Intake files it into this client's folder automatically.",
                         font=font(12), text_color=SUCCESS, justify="left", wraplength=440) \
                .grid(row=98, column=0, columnspan=2, sticky="w", padx=p, pady=(SP, 0))

        to, cc = app.cfg.get("mvr_to", ""), app.cfg.get("mvr_cc", "")
        if to:
            rcpt = f"To: {to}" + (f"\nCC: {cc}" if cc else "")
            if info.get("mvr_requested"):
                rcpt += f"\nAn MVR request was already made on {info['mvr_requested'][:10]} - you can send it again."
        else:
            rcpt = "No recipient set. Add the branch manager's email in Settings."
        ctk.CTkLabel(body, text=rcpt, font=font(12), text_color=MUTED if to else DANGER,
                     justify="left").grid(row=r, column=0, columnspan=2, sticky="w", padx=p, pady=p)

        btns = ctk.CTkFrame(self, fg_color="transparent")
        btns.pack(fill="x", padx=2 * SP, pady=2 * SP)
        self.go = ctk.CTkButton(btns, text="Create Outlook draft", height=40, font=font(14, "bold"),
                                fg_color=PRIMARY, hover_color=PRIMARY_HOVER, command=self.submit)
        self.go.pack(side="right")
        app.secondary_button(btns, "Cancel", self.destroy, width=96).pack(side="right", padx=(0, SP))
        self.bind("<Escape>", lambda e: self.destroy())
        self.bind("<Return>", lambda e: self.submit())

    def _add_attachment(self, path):
        if any(f == path for _, f in self.attach):
            return
        var = tk.BooleanVar(value=True)
        ctk.CTkCheckBox(self.attach_frame, text=shorten(Path(path).name, 52), variable=var, font=font(13),
                        text_color=TEXT, fg_color=ACCENT, hover_color=ACCENT_HOVER,
                        border_color=MUTED).pack(anchor="w", pady=SP / 2)
        self.attach.append((var, Path(path)))

    def browse_file(self):
        paths = filedialog.askopenfilenames(parent=self, title="Attach files", initialdir=self.folder)
        if paths and self.no_files:
            self.no_files.destroy()
            self.no_files = None
        for p in paths:
            self._add_attachment(Path(p))

    def _field(self, parent, row, col, label, value, span=1, placeholder="", upper=True):
        if span == 2:
            padx = 2 * SP
        else:
            padx = (2 * SP, SP) if col == 0 else (SP, 2 * SP)
        ctk.CTkLabel(parent, text=label, font=font(13, "bold"), text_color=TEXT) \
            .grid(row=row, column=col, columnspan=span, sticky="w", padx=padx, pady=(1.5 * SP, SP / 2))
        e = ctk.CTkEntry(parent, height=38, font=font(14), border_color=BORDER, placeholder_text=placeholder)
        e.grid(row=row + 1, column=col, columnspan=span, sticky="ew", padx=padx)
        if value:
            e.insert(0, value)
        if upper:
            e.bind("<KeyRelease>", lambda ev: self._upper(e))
        return e

    @staticmethod
    def _upper(e):
        t = e.get()
        if t != t.upper():
            pos = e._entry.index("insert")
            e.delete(0, "end")
            e.insert(0, t.upper())
            e._entry.icursor(pos)

    def values(self):
        return dict(first=self.first.get().strip().upper(), last=self.last.get().strip().upper(),
                    dln=format_dln(self.dln.get()), phone=mvr_email.format_phone(self.phone.get()),
                    email=self.email.get().strip().lower())

    def submit(self, display=True):
        v = self.values()
        problems = []
        if not v["first"] or not v["last"]:
            problems.append("Enter first and last name.")
        if not is_valid_dln(v["dln"]):
            problems.append("Licence # must be 1 letter + 14 digits.")
        if v["email"] and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v["email"]):
            problems.append("Email address doesn't look right.")
        others, typed = [], {}
        for var, person, entry in self.members:
            dln = format_dln(entry.get())
            if dln and is_valid_dln(dln):
                typed[person["id"]] = dln
            if var.get():
                if not is_valid_dln(dln):
                    problems.append(f"Licence # for {person['name'].title()} must be 1 letter + 14 digits "
                                    "(or untick them).")
                else:
                    first, last = mvr_email.split_name(person["name"])
                    others.append((first, last, dln))
        if not self.app.cfg.get("mvr_to"):
            problems.append("Set the branch manager's email in Settings first.")
        if problems:
            self.error.configure(text="\n".join(problems))
            return None

        # not marked as requested yet: the draft is only opened, the broker still has to send it
        mvr_email.save_client(self.folder, name=f"{v['first']} {v['last']}", dln=v["dln"],
                              phone=v["phone"], email=v["email"])
        if typed:                              # keep the licence numbers typed here on the household
            try:
                for person in self.hh["people"]:
                    if person["id"] in typed:
                        person["dln"] = typed[person["id"]]
                household.save(self.folder, self.hh)
            except Exception:
                pass
        self.go.configure(state="disabled", text="Opening Outlook…")
        self.update_idletasks()
        email = dict(
            to=self.app.cfg["mvr_to"], cc=self.app.cfg.get("mvr_cc", ""),
            subject=mvr_email.build_subject(v["dln"], v["first"], v["last"], others),
            body_html=mvr_email.build_body_html(v["first"], v["last"], v["dln"], v["phone"], v["email"], others),
            attachments=[f for var, f in self.attach if var.get()])
        classic = self.app.cfg.get("email_app") == "Classic Outlook"
        try:
            if classic:
                mail = mvr_email.create_outlook_draft(
                    display=display, signature_html=mvr_email.build_signature(self.app.cfg), **email)
            else:
                mail = mvr_email.create_new_outlook_draft(
                    self.folder, signature_html=mvr_email.build_signature(self.app.cfg), **email)
        except mvr_email.OutlookNotReady as e:
            self.go.configure(state="normal", text="Create Outlook draft")
            self.error.configure(text=str(e))
            return None
        except Exception as e:
            self.go.configure(state="normal", text="Create Outlook draft")
            self.error.configure(text=f"Could not open {'Classic' if classic else 'New'} Outlook.\n{e}")
            return None
        try:     # the draft is open; "Mark done" on the MVR step confirms it was sent
            mvr_email.save_client(self.folder, mvr_draft=datetime.datetime.now().isoformat(timespec="minutes"))
        except OSError:
            pass
        if display:
            self.destroy()
        return mail


class TemplateEditor(Panel):
    """Change the wording of an email template (to a client, the underwriter or an insurer's billing team).

    The message is plain text: a blank line starts a new paragraph, a line starting with "- " is a bullet,
    **text** is bold. Click a field name to put it into the text where the cursor is. Your version is kept
    on this computer and used from then on; "Reset" brings back the original."""

    AUTO_LABELS = {"first_name": "Client's first name", "client_name": "Client's name",
                   "CLIENT_NAME": "Client's name (capitals)", "broker_name": "Your name"}

    def __init__(self, app, template, values, on_done):
        super().__init__(app)
        self.app, self.template, self.values, self.on_done = app, template, values, on_done
        self.title(f"Edit email - {template.name}")
        self.geometry("1100x700")
        self.configure(fg_color=BG)
        self.transient(app)
        text = emails.html_to_text(template.body)
        self.html_mode = text is None            # special formatting: edited as HTML
        self.known = (set(emails.AUTO_FIELDS) | {k for k, _ in template.fields} | {"payment_options_html"}
                      | set(re.findall(r"\{(\w+)\}", template.subject + template.body)))
        self.grid_columnconfigure(0, weight=3, uniform="cols")
        self.grid_columnconfigure(1, weight=2, uniform="cols")
        self.grid_rowconfigure(0, weight=1)
        p = 2 * SP

        # ----- left: subject and message -----
        left = ctk.CTkFrame(self, fg_color=SURFACE, corner_radius=10, border_width=1, border_color=BORDER)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, SP), pady=(0, SP))
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(3, weight=1)
        ctk.CTkLabel(left, text="Subject", font=font(13, "bold"), text_color=TEXT) \
            .grid(row=0, column=0, sticky="w", padx=p, pady=(p, SP / 2))
        self.subject = ctk.CTkEntry(left, height=38, font=font(14), border_color=BORDER)
        self.subject.grid(row=1, column=0, sticky="ew", padx=p)
        self.subject.insert(0, template.subject)
        self.mode_label = ctk.CTkLabel(left, text="", font=font(13, "bold"), text_color=TEXT)
        self.mode_label.grid(row=2, column=0, sticky="w", padx=p, pady=(1.5 * SP, SP / 2))
        self.body = ctk.CTkTextbox(left, font=font(14), wrap="word", border_width=1, border_color=BORDER,
                                   undo=True, fg_color=SURFACE_ALT, text_color=TEXT)
        self.body.grid(row=3, column=0, sticky="nsew", padx=p)
        self.body.insert("1.0", template.body if self.html_mode else text)
        self.hint = ctk.CTkLabel(left, text="", font=font(12), text_color=MUTED, justify="left", anchor="w",
                                 wraplength=560)
        self.hint.grid(row=4, column=0, sticky="ew", padx=p, pady=(SP / 2, SP))
        self.switch = self.app.secondary_button(left, "", self.switch_mode, width=150, height=30,
                                                font=font(12))
        self.switch.grid(row=5, column=0, sticky="w", padx=p, pady=(0, p))
        self._mode_texts()
        self.body.bind("<KeyRelease>", lambda e: self.refresh_preview())
        self.subject.bind("<KeyRelease>", lambda e: self.refresh_preview())

        # ----- right: fields to insert, preview -----
        right = ctk.CTkScrollableFrame(self, fg_color=SURFACE, corner_radius=10, border_width=1, border_color=BORDER)
        right.grid(row=0, column=1, sticky="nsew", padx=(SP, 0), pady=(0, SP))
        right.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(right, text="Click to add to the message", font=font(13, "bold"), text_color=TEXT) \
            .grid(row=0, column=0, sticky="w", padx=p, pady=(p, SP / 2))
        fields = [(k, self.AUTO_LABELS[k]) for k in ("first_name", "client_name", "broker_name")] + \
            [(k, label.split(" (")[0]) for k, label in template.fields]
        box = ctk.CTkFrame(right, fg_color="transparent")
        box.grid(row=1, column=0, sticky="ew", padx=p - SP / 2)
        for key, label in fields:
            self.app.secondary_button(box, label, lambda k=key: self.insert_field(k), height=30,
                                      font=font(12)).pack(side="top", anchor="w", padx=SP / 2, pady=SP / 4)
        ctk.CTkLabel(right, text="How it will look", font=font(13, "bold"), text_color=TEXT) \
            .grid(row=2, column=0, sticky="w", padx=p, pady=(2 * SP, SP / 2))
        self.preview_subject = ctk.CTkLabel(right, text="", font=font(13, "bold"), text_color=TEXT, anchor="w",
                                            justify="left", wraplength=360)
        self.preview_subject.grid(row=3, column=0, sticky="ew", padx=p)
        self.preview = ctk.CTkTextbox(right, font=font(13), wrap="word", height=300, fg_color=SURFACE_ALT,
                                      border_width=1, border_color=BORDER, text_color=TEXT)
        self.preview.grid(row=4, column=0, sticky="nsew", padx=p, pady=(SP / 2, p))

        # ----- bottom bar -----
        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, SP))
        ctk.CTkButton(bottom, text="Save", height=40, width=130, font=font(14, "bold"), fg_color=PRIMARY,
                      hover_color=PRIMARY_HOVER, command=self.save).pack(side="right")
        app.secondary_button(bottom, "Cancel", self.destroy, width=96).pack(side="right", padx=(0, SP))
        if template.custom:
            app.secondary_button(bottom, "Reset to the original", self.reset, width=170).pack(side="left")
        note = ("You changed this email before; the original has been updated since. Reset to get the new original."
                if template.outdated else "You changed this email. Reset brings back the original wording."
                if template.custom else "")
        self.error = ctk.CTkLabel(bottom, text=note, font=font(12), text_color=WARN if template.outdated else MUTED,
                                  justify="left", anchor="w", wraplength=560)
        self.error.pack(side="left", fill="x", expand=True, padx=2 * SP)
        self.bind("<Escape>", lambda e: self.destroy())
        self.refresh_preview()
        self.body.focus_set()

    # ----- text / HTML -----
    def _mode_texts(self):
        if self.html_mode:
            self.mode_label.configure(text="Message (HTML)")
            self.hint.configure(text="This email uses special formatting, so it is edited as HTML: <p> paragraph, "
                                     "<b> bold, <ul><li> bullets. {{include:name}} adds a shared paragraph.")
            self.switch.configure(text="Edit as plain text")
        else:
            self.mode_label.configure(text="Message")
            self.hint.configure(text="A blank line starts a new paragraph.  A line starting with - is a bullet.  "
                                     "**text** is bold.  Names in {braces} are filled in for each client.")
            self.switch.configure(text="Edit as HTML")

    def current_html(self):
        text = self.body.get("1.0", "end").strip()
        return text if self.html_mode else emails.text_to_html(text)

    def switch_mode(self):
        text = self.body.get("1.0", "end").strip()
        if self.html_mode:
            plain = emails.html_to_text(text)
            if plain is None:
                self.error.configure(text="This message has formatting that plain text can't hold.", text_color=DANGER)
                return
            new = plain
        else:
            new = emails.text_to_html(text)
        self.html_mode = not self.html_mode
        self.body.delete("1.0", "end")
        self.body.insert("1.0", new)
        self._mode_texts()
        self.refresh_preview()

    def insert_field(self, key):
        self.body.insert("insert", "{" + key + "}")
        self.body.focus_set()
        self.refresh_preview()

    def _edited(self):
        t = self.template
        return emails.Template(**{**t.__dict__, "subject": self.subject.get().strip() or t.subject,
                                  "body": self.current_html()})

    def refresh_preview(self):
        try:
            subject, body = emails.render(self._edited(), self.values)
        except Exception:
            return
        self.preview_subject.configure(text=subject)
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        self.preview.insert("1.0", emails.to_text(body))
        self.preview.configure(state="disabled")

    # ----- save / reset -----
    def save(self):
        edited = self._edited()
        if not self.body.get("1.0", "end").strip():
            self.error.configure(text="The message is empty.", text_color=DANGER)
            return
        unknown = sorted(set(re.findall(r"\{(\w+)\}", edited.subject + edited.body)) - self.known)
        if unknown:
            self.error.configure(text="Not a known field: " + ", ".join("{" + u + "}" for u in unknown)
                                 + ". Use the buttons on the right to add fields.", text_color=DANGER)
            return
        try:
            emails.save_custom(self.template, edited.subject, edited.body)
        except OSError as e:
            self.error.configure(text=f"Could not save: {e}", text_color=DANGER)
            return
        self.destroy()
        self.on_done(self.template.file)

    def reset(self):
        from tkinter import messagebox
        if not messagebox.askyesno("Reset", "Go back to the original wording? Your changes to this email "
                                            "will be lost.", parent=self):
            return
        try:
            emails.reset_custom(self.template)
        except OSError as e:
            self.error.configure(text=f"Could not reset: {e}", text_color=DANGER)
            return
        self.destroy()
        self.on_done(self.template.file)


NSF_TEMPLATE = "nsf-notice.html"      # its blanks come from the insurer's notice (nsf_notice)
ADD_CAR_TEMPLATE = "endorsement-add-vehicle-auto.html"      # its blanks come from the new quote
ADD_CAR_KEYS = ("change_effective_date", "new_vehicle", "new_vin", "principal_driver", "vehicle_use",
                "lienholder", "new_premium")


class EndorsementPicker(ctk.CTkFrame):
    """Tick the coverage change forms (OPCF endorsements) a client asked for; `get()` is the email block for them
    (emails.endorsement_html), so the email fills itself. Used for a template field named `endorsements_html`."""

    def __init__(self, master, on_change):
        super().__init__(master, fg_color=SURFACE_ALT, border_color=BORDER, border_width=1, corner_radius=8)
        self.on_change = on_change
        self.vars = {}
        box = ctk.CTkScrollableFrame(self, fg_color="transparent", height=210)
        box.pack(fill="x", padx=SP / 2, pady=SP / 2)
        for code, name, _text, action in emails.ENDORSEMENTS:
            var = tk.BooleanVar(value=False)
            ctk.CTkCheckBox(box, text=f"{code}  -  {name}" + ("   (to sign)" if action == "sign" else ""),
                            variable=var, font=font(13), text_color=TEXT, fg_color=ACCENT, hover_color=ACCENT_HOVER,
                            border_color=MUTED, command=self.on_change).pack(anchor="w", pady=3)
            self.vars[code] = var
        self.other = ctk.CTkEntry(self, height=34, font=font(13), border_color=BORDER,
                                  placeholder_text="Another change or form (typed as one more line)")
        self.other.pack(fill="x", padx=SP, pady=(0, SP))
        self.other.bind("<KeyRelease>", lambda ev: self.on_change())

    def get(self):
        return emails.endorsement_html([c for c, v in self.vars.items() if v.get()], self.other.get())


class EmailDialog(Panel):
    """Write an email from a template (to the client, the underwriter or an insurer's billing team): fill the
    blanks, attach files, open an Outlook draft."""

    ATTACHABLE = {".pdf", ".jpg", ".jpeg", ".png", ".heic", ".doc", ".docx", ".xlsx"}

    def __init__(self, app, folder, template=None):
        super().__init__(app)
        self.app, self.folder = app, folder
        self.title(f"Write email - {folder.name.upper()}")
        self.geometry("1040x720")
        self.minsize(900, 600)
        self.configure(fg_color=BG)
        self.transient(app)
        self.grab_set()

        self.info = mvr_email.load_client(folder)
        self.client = (self.info.get("name") or folder.name).upper()
        self.saved_fields = dict(self.info.get("email_fields", {}))
        self.quote_values, self.carrier_pick, self.touched = None, 0, {}
        self.notice, self.notice_file, self._notice_read, self._notice_ticked = {}, None, False, None
        self._notice_picked = False
        self.addcar, self._addcar_read, self.car_pick = None, False, 0
        # the bound policy's details (Tracker) fill the policy emails before the quote does
        self.policy_values = {**(commercial_risk.email_values(folder) if
                                 app.client_type_of.get(folder) == "Commercial" else {}),
                              **policy_ui.email_values(folder)}
        self.templates = emails.load_templates()
        ctype = app.client_type_of.get(folder, "").lower()
        wanted = (template or "quote-{type}.html").format(type=ctype)
        # Home / Tenant show their own emails only; "Bundle with Auto" adds the auto + home / tenant ones
        self.bundle = tk.BooleanVar(value=bool(template) and ctype in ("home", "tenant")
                                    and "auto" in emails.lines_of(wanted))
        self.by_label = self._labels()

        self.grid_columnconfigure(0, weight=2, uniform="cols")
        self.grid_columnconfigure(1, weight=3, uniform="cols")
        self.grid_rowconfigure(0, weight=1)
        p = 2 * SP

        # ----- left: template, recipient, blanks, attachments -----
        left = ctk.CTkScrollableFrame(self, fg_color=SURFACE, corner_radius=10, border_width=1, border_color=BORDER)
        left.grid(row=0, column=0, sticky="nsew", padx=(2 * SP, SP), pady=(2 * SP, 0))
        left.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(left, text="Template", font=font(13, "bold"), text_color=TEXT) \
            .grid(row=0, column=0, sticky="w", padx=p, pady=(p, SP / 2))
        if ctype in ("home", "tenant"):
            ctk.CTkCheckBox(left, text="Bundle with Auto", variable=self.bundle, font=font(13), text_color=TEXT,
                            fg_color=ACCENT, hover_color=ACCENT_HOVER, command=self.bundle_changed)                 .grid(row=0, column=0, sticky="e", padx=p, pady=(p, SP / 2))
        start = next((l for l, t in self.by_label.items() if t.file == wanted),
                     next((l for l, t in self.by_label.items() if t.file == f"quote-{ctype}.html"),
                          next(iter(self.by_label))))
        self.choice, self.category = tk.StringVar(value=start), tk.StringVar()
        menus = ctk.CTkFrame(left, fg_color="transparent", height=1)
        menus.grid(row=1, column=0, sticky="ew", padx=p)
        menus.grid_columnconfigure(0, weight=1)
        menu = dict(height=36, font=font(13), dropdown_font=font(13), fg_color=SURFACE_ALT, button_color=BORDER,
                    button_hover_color=MUTED, text_color=TEXT, dynamic_resizing=False)
        self.category_menu = ctk.CTkOptionMenu(menus, variable=self.category, command=self._pick_category, **menu)
        self.category_menu.grid(row=0, column=0, sticky="ew")
        self.template_menu = ctk.CTkOptionMenu(menus, variable=self.choice, command=lambda _: self.on_template(), **menu)
        self.template_menu.grid(row=1, column=0, sticky="ew", pady=(SP / 2, 0))
        self._show_menus()

        self.to_label = ctk.CTkLabel(left, text="To (client email) *", font=font(13, "bold"), text_color=TEXT)
        self.to_label.grid(row=2, column=0, sticky="w", padx=p, pady=(1.5 * SP, SP / 2))
        self.to = ctk.CTkEntry(left, height=36, font=font(13), border_color=BORDER,
                               placeholder_text="client@email.com")
        self.to.grid(row=3, column=0, sticky="ew", padx=p)
        if self.info.get("email"):
            self.to.insert(0, self.info["email"])

        ctk.CTkLabel(left, text="Greeting name", font=font(13, "bold"), text_color=TEXT) \
            .grid(row=4, column=0, sticky="w", padx=p, pady=(1.5 * SP, SP / 2))
        self.greeting = ctk.CTkEntry(left, height=36, font=font(13), border_color=BORDER)
        self.greeting.grid(row=5, column=0, sticky="ew", padx=p)
        self.greeting.insert(0, emails.first_name(self.client))
        self.greeting.bind("<KeyRelease>", lambda e: self.refresh_preview())

        self.fields_frame = ctk.CTkFrame(left, fg_color="transparent", height=1)   # no blanks = no gap
        self.fields_frame.grid(row=6, column=0, sticky="ew", padx=p)
        self.fields_frame.grid_columnconfigure(0, weight=1)
        self.field_entries = {}

        ctk.CTkLabel(left, text="Attach", font=font(13, "bold"), text_color=TEXT) \
            .grid(row=7, column=0, sticky="w", padx=p, pady=(2 * SP, 0))
        self.attach_note = ctk.CTkLabel(left, text="", font=font(12), text_color=MUTED,
                                        justify="left", wraplength=340)
        self.attach_note.grid(row=8, column=0, sticky="w", padx=p)
        self.attach_frame = ctk.CTkFrame(left, fg_color="transparent")
        self.attach_frame.grid(row=9, column=0, sticky="ew", padx=p)
        self.attach = []
        for f in sorted(folder.iterdir(), key=lambda f: f.stat().st_mtime, reverse=True):
            if f.is_file() and f.suffix.lower() in self.ATTACHABLE:
                self._add_attachment(f, checked=False)
        app.secondary_button(left, "Add file…", self.browse_file, width=100) \
            .grid(row=10, column=0, sticky="w", padx=p, pady=(SP, p))

        # ----- right: preview -----
        right = ctk.CTkFrame(self, fg_color=SURFACE, corner_radius=10, border_width=1, border_color=BORDER)
        right.grid(row=0, column=1, sticky="nsew", padx=(SP, 2 * SP), pady=(2 * SP, 0))
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(3, weight=1)
        ctk.CTkLabel(right, text="Subject", font=font(12, "bold"), text_color=MUTED) \
            .grid(row=0, column=0, sticky="w", padx=p, pady=(p, 0))
        self.subject_label = ctk.CTkLabel(right, text="", font=font(14, "bold"), text_color=TEXT,
                                          justify="left", anchor="w", wraplength=560)
        self.subject_label.grid(row=1, column=0, sticky="ew", padx=p)
        ctk.CTkLabel(right, text="Preview (your signature is added at the bottom)", font=font(12, "bold"),
                     text_color=MUTED).grid(row=2, column=0, sticky="w", padx=p, pady=(1.5 * SP, SP / 2))
        self.preview = ctk.CTkTextbox(right, font=font(13), wrap="word", fg_color=SURFACE_ALT,
                                      border_width=1, border_color=BORDER, text_color=TEXT)
        self.preview.grid(row=3, column=0, sticky="nsew", padx=p, pady=(0, p))

        # ----- bottom bar -----
        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.grid(row=1, column=0, columnspan=2, sticky="ew", padx=2 * SP, pady=2 * SP)
        # buttons are packed first so a long message can never push them off-screen
        self.go = ctk.CTkButton(bottom, text="Create Outlook draft", height=40, width=200, font=font(14, "bold"),
                                fg_color=PRIMARY, hover_color=PRIMARY_HOVER, command=self.submit)
        self.go.pack(side="right")
        app.secondary_button(bottom, "Cancel", self.destroy, width=96).pack(side="right", padx=(0, SP))
        app.secondary_button(bottom, "Edit this template", self.edit_template, width=150).pack(side="left")
        self.error = ctk.CTkLabel(bottom, text="", font=font(12), text_color=DANGER, justify="left",
                                  anchor="w", wraplength=560)
        self.error.pack(side="left", fill="x", expand=True, padx=2 * SP)
        self.bind("<Escape>", lambda e: self.destroy())

        self.on_template()
        self._read_quote()

    # ----- template + fields -----
    @staticmethod
    def _category_of(t):
        return t.group[3:] if t.group[:1].isdigit() else t.group

    def _show_menus(self):
        """Fill the two menus for the chosen template: its category, and that category's emails."""
        here = self._category_of(self.template)
        self.category.set(here)
        self.category_menu.configure(values=list(dict.fromkeys(self._category_of(t) for t in self.by_label.values())))
        self.template_menu.configure(values=[l for l, t in self.by_label.items() if self._category_of(t) == here])

    def _pick_category(self, name):
        self.choice.set(next(l for l, t in self.by_label.items() if self._category_of(t) == name))
        self._show_menus()
        self.on_template()

    @property
    def template(self):
        return self.by_label[self.choice.get()]

    def _read_quote(self):
        """Read the newest quote in the background, then fill the blanks it knows."""
        result = {}

        def work():
            try:
                result["v"] = client_facts.quote_email_values(self.folder, self.client) or {
                    "common": {}, "carriers": [],
                    "note": 'No quote in the client folder (a PDF with "Quote" in its name) - type the blanks in.'}
            except Exception as e:
                result["v"] = {"common": {}, "carriers": [], "note": f"Could not read the quote: {e!r}"}

        t = threading.Thread(target=work, daemon=True)
        t.start()

        def wait():
            if t.is_alive():
                self.after(100, wait)
            elif self.winfo_exists() and result.get("v"):
                self.quote_values = result["v"]
                self.on_template()
        wait()

    def _read_notice(self):
        """NSF email: read the insurer's notice in the client folder (once, in the background)."""
        if self._notice_read:
            return
        self._notice_read = True
        result = {}

        def work():
            try:
                result["v"] = nsf_notice.find(self.folder)
            except OSError:
                result["v"] = (None, {})

        t = threading.Thread(target=work, daemon=True)
        t.start()

        def wait():
            if t.is_alive():
                self.after(100, wait)
            elif self.winfo_exists() and result.get("v") and not self._notice_picked:
                self.notice_file, self.notice = result["v"]
                self.on_template()
        wait()

    def _picked(self, path, var):
        """A file ticked / added while the NSF email is chosen: fill the blanks from it."""
        if self.template.file != NSF_TEMPLATE or not var.get():
            return
        result = {}
        t = threading.Thread(target=lambda: result.update(v=nsf_notice.read(path)), daemon=True)
        t.start()

        def wait():
            if t.is_alive():
                self.after(100, wait)
            elif not self.winfo_exists() or self.template.file != NSF_TEMPLATE:
                return
            elif result.get("v"):
                for other, f in self.attach:          # one notice: untick the one used before
                    if f == self.notice_file and f != path:
                        other.set(False)
                self.notice_file, self.notice, self._notice_ticked = path, result["v"], path
                self._notice_picked = True
                for key in nsf_notice.KEYS:
                    self.touched.pop(key, None)
                self.on_template()
            else:
                self.error.configure(text=f"No NSF details read in {path.name} - it is attached; check the blanks.",
                                     text_color=MUTED)
        wait()

    def _read_addcar(self):
        """Add-a-vehicle email: read the new quote (once, in the background) and attach it and the car's papers."""
        if self._addcar_read:
            return
        self._addcar_read = True
        result = {}

        def work():
            try:
                result["v"] = policy_ui.added_vehicle(self.folder)
            except Exception as e:
                result["error"] = e

        t = threading.Thread(target=work, daemon=True)
        t.start()

        def wait():
            if t.is_alive():
                self.after(100, wait)
            elif self.winfo_exists():
                self.addcar = result.get("v") or {"file": "", "cars": []}
                self.car_pick = max(len(self.addcar["cars"]) - 1, 0)
                self.on_template()
                self._tick_car_papers()
        wait()

    def _tick_car_papers(self):
        if self.template.file != ADD_CAR_TEMPLATE:
            return
        seen = set()
        for var, f in self.attach:     # newest first
            kind = next((k for k in ("ownership", "bill of sale") if k in f.name.lower()), None)
            if (kind and kind not in seen) or f.name == (self.addcar or {}).get("file"):
                seen.add(kind)
                var.set(True)

    def _add_car_value(self, key):
        a = self.addcar or {}
        if a.get("cars"):
            car = a["cars"][min(self.car_pick, len(a["cars"]) - 1)]
            if key in car:
                return car[key]
        return a.get(key) or ("None" if key == "lienholder" else "")

    def _pick_car(self, name):
        names = [c["new_vehicle"] for c in self.addcar["cars"]]
        self.car_pick = names.index(name) if name in names else 0
        for key in ("new_vehicle", "new_vin", "principal_driver", "vehicle_use"):
            self.touched.pop(key, None)
        self.on_template()

    def _tick_notice(self):
        """Attach the notice while the NSF email is chosen; untick it again on another email."""
        wanted = self.notice_file if self.template.file == NSF_TEMPLATE else None
        if wanted == self._notice_ticked:
            return
        for var, f in self.attach:
            if f in (wanted, self._notice_ticked):
                var.set(f == wanted)
        self._notice_ticked = wanted

    def _quote_value(self, key):
        q = self.quote_values
        if not q:
            return ""
        if key in ("insurer", "quote_number", "premium") and q["carriers"]:
            return q["carriers"][min(self.carrier_pick, len(q["carriers"]) - 1)].get(key, "")
        return q["common"].get(key, "")

    def _pick_carrier(self, name):
        names = [c["insurer"] for c in self.quote_values["carriers"]]
        self.carrier_pick = names.index(name) if name in names else 0
        for key in ("insurer", "quote_number", "premium"):
            self.touched.pop(key, None)
        self.on_template()

    def _typed(self, key):
        self.touched[key] = self.field_entries[key].get()
        self.refresh_preview()

    def on_template(self):
        """Blanks: what you typed here wins, then (underwriter emails) the quote, then what was
        saved for this client, then the quote. Date blanks get a calendar."""
        for w in self.fields_frame.winfo_children():
            w.destroy()
        self.field_entries = {}
        uw = self._for_uw()
        carriers = (self.quote_values or {}).get("carriers") or []
        nsf = self.template.file == NSF_TEMPLATE
        if nsf:
            self._read_notice()
        add_car = self.template.file == ADD_CAR_TEMPLATE
        if add_car:
            self._read_addcar()
        for i, (key, label) in enumerate(self.template.fields):
            ctk.CTkLabel(self.fields_frame, text=label, font=font(13, "bold"), text_color=TEXT, anchor="w") \
                .grid(row=2 * i, column=0, sticky="w", pady=(1.5 * SP, SP / 2))
            from_quote, saved = self._quote_value(key), self.saved_fields.get(key, "")
            value = self.touched.get(key, self.policy_values.get(key)
                                     or ((from_quote or saved) if uw else (saved or from_quote)))
            if nsf:          # the notice wins; last time's amounts and dates must not come back
                stale = key in nsf_notice.KEYS and key not in ("insurer", "policy_number")
                value = self.touched.get(key, self.notice.get(key) or ("" if stale else value))
            if add_car and key in ADD_CAR_KEYS:
                value = self.touched.get(key, self._add_car_value(key))
            cars = (self.addcar or {}).get("cars") or []
            if add_car and key == "new_vehicle" and len(cars) > 1:
                e = ctk.CTkComboBox(self.fields_frame, height=36, font=font(13), dropdown_font=font(13),
                                    border_color=BORDER, button_color=BORDER, button_hover_color=MUTED,
                                    values=[c["new_vehicle"] for c in cars], command=self._pick_car)
                e.set(value)
            elif key == "insurer" and len(carriers) > 1 and not (self.policy_values.get("insurer") or nsf):
                e = ctk.CTkComboBox(self.fields_frame, height=36, font=font(13), dropdown_font=font(13),
                                    border_color=BORDER, button_color=BORDER, button_hover_color=MUTED,
                                    values=[c["insurer"] + (" (declined)" if c["declined"] else "")
                                            for c in carriers],
                                    command=lambda v: self._pick_carrier(v.replace(" (declined)", "")))
                e.set(value)
            elif key == "endorsements_html":
                e = EndorsementPicker(self.fields_frame, on_change=self.refresh_preview)
            elif "date" in key:
                e = tracker_ui.DateField(self.fields_frame, sys.modules[__name__],
                                         on_change=lambda k=key: self._typed(k))
                if value:
                    e.insert(0, value)
            else:
                e = ctk.CTkEntry(self.fields_frame, height=36, font=font(13), border_color=BORDER)
                if value:
                    e.insert(0, value)
            if key != "endorsements_html":
                e.bind("<KeyRelease>", lambda ev, k=key: self._typed(k))
            e.grid(row=2 * i + 1, column=0, sticky="ew")
            self.field_entries[key] = e
        self._set_recipient()
        note = self.template.attach
        self.attach_note.configure(text=f"Suggested: {note}" if note else "Nothing needed for this email.")
        self._tick_notice()
        q = self.quote_values or {}
        if nsf and self.notice_file:
            self.error.configure(text=f"Blanks filled from {self.notice_file.name} - check them.", text_color=MUTED)
        elif nsf:
            self.error.configure(text="No NSF notice PDF in the client folder - type the blanks in.", text_color=MUTED)
        elif add_car:
            a = self.addcar
            self.error.configure(text="Reading the quote…" if a is None else
                                 f"New vehicle filled from {a['file']} - check it." if a["cars"] else
                                 "No new vehicle found on a quote - type the blanks in.", text_color=MUTED)
        elif q.get("note") and self._for_uw():
            self.error.configure(text=q["note"], text_color=DANGER)
        elif q.get("file") and self.template.fields:
            self.error.configure(text=f"Blanks filled from {q['file']} - check them.", text_color=MUTED)
        else:
            self.error.configure(text="")
        self.refresh_preview()

    def _for_uw(self):
        return self.template.to == "underwriter"

    def _for_billing(self):
        return self.template.to == "billing"

    def _for_commercial(self):
        return self.template.to == "commercial"

    def _for_endorsements(self):
        return self.template.to == "endorsements"

    def _set_recipient(self):
        """Underwriter templates go to WellCare's underwriter (address remembered in the settings),
        with the latest quote / DASH / MVR ticked; the others go to the client."""
        uw = self._for_uw()
        mode = ("uw" if uw else "billing" if self._for_billing() else "commercial" if self._for_commercial()
                else "endorsements" if self._for_endorsements() else "client")
        if mode == getattr(self, "_uw_mode", "client"):
            return
        self._uw_mode = mode
        if mode == "billing":
            insurer = self.policy_values.get("insurer", "")
            addr, name = policy_ui.billing_email(self.app.cfg, insurer), ""
            label, hint = f"To ({insurer or 'insurer'} billing) *", "billing email (Carriers & payments page)"
        elif mode == "commercial":
            addr = self.app.cfg.get("commercial_email", "")
            name = emails.first_name(re.split(r"[._@]", addr)[0]) if addr else ""
            label, hint = "To (WellCare commercial team) *", "commercial team email (typed once)"
        elif mode == "endorsements":
            addr, name = self.app.cfg.get("endorsement_email", ""), ""
            label, hint = "To (endorsement team) *", "endorsement team email (typed once)"
        elif uw:
            addr = self.app.cfg.get("uw_email", "")
            name = emails.first_name(re.split(r"[._@]", addr)[0]) if addr else ""
            label, hint = "To (WellCare underwriter) *", "underwriter@wellcareinsurance.ca"
        else:
            addr, name = self.info.get("email", ""), emails.first_name(self.client)
            label, hint = "To (client email) *", "client@email.com"
        self.to_label.configure(text=label)
        self.to.delete(0, "end")
        self.to.configure(placeholder_text=hint)
        if addr:
            self.to.insert(0, addr)
        self.greeting.delete(0, "end")
        self.greeting.insert(0, name)
        if uw:
            seen = set()
            for var, f in self.attach:     # newest first
                kind = next((k for k in ("quote", "dash", "mvr") if k in f.name.lower()), None)
                if kind and kind not in seen:
                    seen.add(kind)
                    var.set(True)

    def values(self):
        greet = self.greeting.get().strip()
        if not greet and self._for_uw() and "@" in self.to.get():
            greet = emails.first_name(re.split(r"[._@]", self.to.get().strip())[0])
        v = {"first_name": greet, "CLIENT_NAME": self.client,
             "client_name": self.client.title(), "broker_name": mvr_email.signature_values(self.app.cfg)["name"],
             "payment_options_html": carriers.wellcare_payment_html(carriers.load(self.app.cfg))
             or "<p>Please call me and I will explain how to pay.</p>"}
        for k, e in self.field_entries.items():
            v[k] = e.get().strip()
            day = records.parse_date(v[k]) if "date" in k else None
            if day:
                v[k] = day.strftime("%B %d, %Y").replace(" 0", " ")
        return v

    def refresh_preview(self):
        if self.error.cget("text").startswith("Fill in"):
            self.error.configure(text="")
        subject, body = emails.render(self.template, self.values())
        self.subject_label.configure(text=subject)
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        self.preview.insert("1.0", emails.to_text(body))
        self.preview.configure(state="disabled")

    # ----- attachments -----
    def _add_attachment(self, path, checked=True):
        if any(f == path for _, f in self.attach):
            return
        var = tk.BooleanVar(value=checked)
        ctk.CTkCheckBox(self.attach_frame, text=shorten(Path(path).name, 46), variable=var, font=font(13),
                        text_color=TEXT, fg_color=ACCENT, hover_color=ACCENT_HOVER,
                        border_color=MUTED,
                        command=lambda p=Path(path), v=var: self._picked(p, v)).pack(anchor="w", pady=SP / 2)
        self.attach.append((var, Path(path)))

    def browse_file(self):
        for p in filedialog.askopenfilenames(parent=self, title="Attach files", initialdir=self.folder):
            self._add_attachment(Path(p))
            var = next(v for v, f in self.attach if f == Path(p))
            var.set(True)
            self._picked(Path(p), var)

    def _labels(self):
        """Dropdown text for each template: "Quote accepted  ·  Auto quote accepted ..." (edited ones marked)."""
        ctype = self.app.client_type_of.get(self.folder, "").lower()
        shown = [t for t in self.templates if emails.fits(t.file, ctype, self.bundle.get())] or self.templates
        return {t.name + ("  (edited)" if t.custom else ""): t for t in shown}

    def bundle_changed(self):
        """"Bundle with Auto" ticked / unticked: refill the template list and keep the same email if it still fits."""
        file = self.template.file
        self.by_label = self._labels()
        ctype = self.app.client_type_of.get(self.folder, "").lower()
        label = next((l for l, t in self.by_label.items() if t.file == file),
                     next((l for l, t in self.by_label.items() if t.file == f"quote-{ctype}.html"),
                          next(iter(self.by_label))))
        self.choice.set(label)
        self._show_menus()
        self.on_template()

    def edit_template(self):
        """Open the editor for the chosen template; this page picks up the new wording when it closes."""
        TemplateEditor(self.app, self.template, self.values(), self.reload_templates)

    def reload_templates(self, file):
        """The templates changed (saved or reset in the editor): reload them and show the same one again."""
        self.templates = emails.load_templates()
        self.by_label = self._labels()
        label = next((l for l, t in self.by_label.items() if t.file == file), next(iter(self.by_label)))
        self.choice.set(label)
        self._show_menus()
        self.on_template()
        self.error.configure(text="✓ Email wording saved." if self.template.custom else "✓ Back to the original wording.",
                             text_color=SUCCESS)

    # ----- create -----
    def submit(self):
        to = self.to.get().strip()
        if not re.fullmatch(r"[^@\s;]+@[^@\s;]+\.[^@\s;]+", to):
            self.error.configure(text="Enter the underwriter's email address." if self._for_uw()
                                 else "Enter the billing team's email address." if self._for_billing()
                                 else "Enter the commercial team's email address." if self._for_commercial()
                                 else "Enter the endorsement team's email address." if self._for_endorsements()
                                 else "Enter the client's email address.", text_color=DANGER)
            self.to.focus_set()
            return
        values = self.values()
        missing = emails.missing_fields(self.template, values)
        if missing:
            labels = dict(self.template.fields)
            names = ", ".join(re.sub(r"\s*\(.*\)", "", labels.get(m, m)) for m in missing)
            self.error.configure(text=f"Fill in: {names}", text_color=DANGER)
            return
        subject, body = emails.render(self.template, values)

        typed = {k: e for k, e in self.field_entries.items() if not k.endswith("_html")}   # the forms picker is not remembered
        once = set(nsf_notice.KEYS) - {"insurer", "policy_number"} if self.template.file == NSF_TEMPLATE else set()
        if self.template.file == ADD_CAR_TEMPLATE:
            once = set(ADD_CAR_KEYS)
        self.saved_fields.update({k: e.get().strip() for k, e in typed.items() if e.get().strip() and k not in once})
        try:                # a policy number typed here is saved on the policy: type it once
            policy_ui.remember_policy_numbers(self.folder, {k: e.get() for k, e in typed.items()})
        except OSError:
            pass
        if self._for_uw() or self._for_billing() or self._for_commercial() or self._for_endorsements():
            if self._for_endorsements() and to.lower() != self.app.cfg.get("endorsement_email", ""):
                config.update(self.app.cfg, endorsement_email=to.lower())
            if self._for_uw() and to.lower() != self.app.cfg.get("uw_email", ""):
                config.update(self.app.cfg, uw_email=to.lower())
            if self._for_commercial() and to.lower() != self.app.cfg.get("commercial_email", ""):
                config.update(self.app.cfg, commercial_email=to.lower())
            mvr_email.save_client(self.folder, email_fields=self.saved_fields)
        else:
            mvr_email.save_client(self.folder, email=to.lower(), email_fields=self.saved_fields)

        self.go.configure(state="disabled", text="Opening Outlook…")
        self.update_idletasks()
        attachments = [f for var, f in self.attach if var.get()]
        try:
            if self.app.cfg.get("email_app") == "Classic Outlook":
                mvr_email.create_outlook_draft(to=to, cc="", subject=subject, body_html=body,
                                               attachments=attachments,
                                               signature_html=mvr_email.build_signature(self.app.cfg))
            else:
                mvr_email.create_new_outlook_draft(
                    self.folder, to=to, cc="", subject=subject, body_html=body, attachments=attachments,
                    signature_html=mvr_email.build_signature(self.app.cfg), label=self.template.name)
        except mvr_email.OutlookNotReady as e:
            self.go.configure(state="normal", text="Create Outlook draft")
            self.error.configure(text=str(e), text_color=DANGER)
            return
        except Exception as e:
            self.go.configure(state="normal", text="Create Outlook draft")
            self.error.configure(text=f"Could not open Outlook.\n{e}", text_color=DANGER)
            return
        self.destroy()
        self.app.show_note(self.folder, f"✓ Draft opened: {self.template.name}", SUCCESS)


class ImportDashDialog(Panel):
    """Pick DASH reports from Downloads and move them into the client folder."""


    def __init__(self, app, folder):
        super().__init__(app)
        self.app, self.folder = app, folder
        self.title(f"Import DASH - {folder.name.upper()}")
        self.geometry("560x520")
        self.configure(fg_color=BG)
        self.transient(app)
        self.grab_set()

        self.downloads = dash_import.downloads_dir()
        reports = dash_import.find_dash_downloads(self.downloads)
        client = (mvr_email.load_client(folder).get("name") or folder.name).upper()
        self.client = client
        self.hh = household.load(folder)
        members = self.hh["people"][1:]            # the household's other people: their DASH belongs here too

        def owner(r):
            """The household member a report is for (by licence # or name), None for the main client / nobody."""
            raw = lambda s: re.sub(r"[^A-Z0-9]", "", (s or "").upper())  # noqa: E731
            return next((m for m in members if (r["dln"] and raw(r["dln"]) == raw(m.get("dln")))
                         or dash_import.names_match(m["name"], r["name"])), None)
        self.owner = owner

        body = ctk.CTkScrollableFrame(self, fg_color=SURFACE, corner_radius=10,
                                      border_width=1, border_color=BORDER)
        body.pack(fill="both", expand=True, padx=2 * SP, pady=(2 * SP, 0))
        body.grid_columnconfigure(0, weight=1)
        p = 2 * SP

        ctk.CTkLabel(body, text="DASH reports in Downloads", font=font(15, "bold"), text_color=TEXT) \
            .grid(row=0, column=0, sticky="w", padx=p, pady=(p, 0))
        who = client.title() + (" and the household (" + ", ".join(m["name"].title() for m in members) + ")"
                                if members else "")
        ctk.CTkLabel(body, text=f"Reports matching {who} are ticked. Tick other drivers on the "
                                "same policy too.\nThey are moved into the client folder and the "
                                "consent form is refilled.",
                     font=font(12), text_color=MUTED, justify="left", wraplength=480) \
            .grid(row=1, column=0, sticky="w", padx=p, pady=(SP / 2, SP))

        self.rows = []
        for i, r in enumerate(reports):
            var = tk.BooleanVar(value=dash_import.names_match(client, r["name"]) or owner(r) is not None)
            when = datetime.datetime.fromtimestamp(r["mtime"]).strftime("%b %d, %I:%M %p")
            row = ctk.CTkFrame(body, fg_color=SURFACE_ALT, corner_radius=8, border_width=1, border_color=BORDER)
            row.grid(row=2 + i, column=0, sticky="ew", padx=p, pady=SP / 2)
            row.grid_columnconfigure(1, weight=1)
            ctk.CTkCheckBox(row, text="", variable=var, width=24, fg_color=ACCENT, hover_color=ACCENT_HOVER,
                            border_color=MUTED).grid(row=0, column=0, rowspan=2, padx=(1.5 * SP, SP))
            ctk.CTkLabel(row, text=r["name"] or r["path"].name, font=font(14, "bold"), text_color=TEXT,
                         anchor="w", height=20).grid(row=0, column=1, sticky="w", pady=(SP, 0))
            member = owner(r)
            ctk.CTkLabel(row, text=f"{r['dln'] or 'Licence # not found'}  ·  downloaded {when}"
                                   + (f"  ·  household: {member['relation'] or 'member'}" if member else ""),
                         font=font(12), text_color=MUTED, anchor="w", height=18) \
                .grid(row=1, column=1, sticky="w", pady=(0, SP))
            self.rows.append((var, r))

        if not reports:
            ctk.CTkLabel(body, text="No DASH reports found in Downloads.\n"
                                    "Download the report from the DASH portal first.",
                         font=font(13), text_color=MUTED, justify="center") \
                .grid(row=2, column=0, pady=5 * SP)
        self.error = ctk.CTkLabel(body, text="", font=font(12), text_color=DANGER)
        self.error.grid(row=99, column=0, sticky="w", padx=p, pady=(SP, p))

        btns = ctk.CTkFrame(self, fg_color="transparent")
        btns.pack(fill="x", padx=2 * SP, pady=2 * SP)
        app.secondary_button(btns, "Open Downloads", lambda: os.startfile(self.downloads), width=130) \
            .pack(side="left")
        self.go = ctk.CTkButton(btns, text="Import selected", height=40, font=font(14, "bold"),
                                fg_color=PRIMARY, hover_color=PRIMARY_HOVER, command=self.submit,
                                state="normal" if reports else "disabled")
        self.go.pack(side="right")
        app.secondary_button(btns, "Cancel", self.destroy, width=96).pack(side="right", padx=(0, SP))
        self.bind("<Escape>", lambda e: self.destroy())

    def submit(self):
        chosen = [r for var, r in self.rows if var.get()]
        if not chosen:
            self.error.configure(text="Tick at least one report.")
            return
        try:
            moved = dash_import.import_reports([r["path"] for r in chosen], self.folder)
        except OSError as e:
            self.error.configure(text=f"Could not move the file (is it open in another program?)\n{e}")
            return
        info = mvr_email.load_client(self.folder)
        # the main client's licence # comes from THEIR report (not a household member's); a member's goes on the household
        mine = next((r for r in chosen if self.owner(r) is None and r["dln"]
                     and dash_import.names_match(self.client, r["name"])), None)
        if mine is None and len(self.hh["people"]) == 1 and chosen[0]["dln"]:
            mine = chosen[0]                  # a one-person file: whatever was ticked, as before
        if not info.get("dln") and mine:
            mvr_email.save_client(self.folder, dln=mine["dln"])
        try:
            changed = False
            for r in chosen:
                m = self.owner(r)
                if m is not None and r["dln"] and not m.get("dln"):
                    m["dln"] = r["dln"]
                    changed = True
            if changed:
                household.save(self.folder, self.hh)
        except Exception:
            pass
        self.destroy()
        n = len(moved)
        self.app.refill(self.folder, prefix=f"✓ Imported {n} DASH report{'s' if n > 1 else ''}.\n")


class ClientDialog(Panel):
    """New client, or edit one (folder given): type, name, licence #, date of birth, phone, email.

    Editing shows what else changes before saving: the folder is renamed / moved, files named
    after the client can be renamed, and the consent form can be refilled with the new name.
    """
    FORM = True  # short page: scrolls inside the window when needed


    def __init__(self, app, folder=None):
        super().__init__(app)
        self.app, self.folder = app, folder
        editing = folder is not None
        info = mvr_email.load_client(folder) if editing else {}
        self.old_name = folder.name if editing else ""
        self.old_type = app.client_type_of.get(folder, "") if editing else ""
        self.title(f"Edit client - {folder.name}" if editing else "New client")
        self.geometry("480x700" if editing else "480x660")
        self.resizable(False, True)
        self.configure(fg_color=BG)
        self.transient(app)
        self.grab_set()
        p = 3 * SP

        body = ctk.CTkFrame(self, fg_color=SURFACE, corner_radius=10, border_width=1, border_color=BORDER)
        body.pack(fill="both", expand=True, padx=2 * SP, pady=(2 * SP, 0))
        body.grid_columnconfigure((0, 1), weight=1, uniform="cols")
        ctk.CTkLabel(body, text="Edit client" if editing else "New client", font=font(18, "bold"),
                     text_color=TEXT).grid(row=0, column=0, columnspan=2, sticky="w", padx=p, pady=(p, 0))
        ctk.CTkLabel(body, text="Change anything and save - the folder and files follow." if editing else
                     "Creates the client's folder and fills the consent form.",
                     font=font(12), text_color=MUTED).grid(row=1, column=0, columnspan=2, sticky="w", padx=p)

        self._label(body, 2, 0, "Type")
        types = app.client_types + ([self.old_type] if self.old_type and self.old_type not in app.client_types else [])
        last = app.cfg.get("last_type")
        self.type_var = tk.StringVar(value=self.old_type or (last if last in types else types[0]))
        ui_kit.Segmented(body, values=types, variable=self.type_var, font=font(13), height=34,
                               selected_color=ACCENT, selected_hover_color=ACCENT_HOVER,
                               command=lambda _: (self.update_changes(), self.type_changed())) \
            .grid(row=3, column=0, columnspan=2, sticky="ew", padx=p)

        self._label(body, 4, 0, "Client name *")
        self.name = self._entry(body, 5, 0, folder.name if editing else "", "e.g. JOHN SMITH", span=2, upper=True)
        self.dln_label = self._label(body, 6, 0, "Driver's licence #" + ("" if editing else " *"))
        self._label(body, 6, 1, "Date of birth")
        self.dln = self._entry(body, 7, 0, format_dln(info.get("dln", "")), "A1234-12345-12345", upper=True, dln=True)
        self.birth = tracker_ui.DateField(body, sys.modules[type(app).__module__], compact=True, height=38)      # date picker
        self.birth.grid(row=7, column=1, sticky="ew", padx=(SP, p))
        if info.get("birth"):
            self.birth.insert(0, info["birth"])
        self.birth.bind("<KeyRelease>", lambda ev: (self.error.configure(text=""), self.update_changes()))
        self._label(body, 8, 0, "Phone")
        self._label(body, 8, 1, "Email")
        self.phone = self._entry(body, 9, 0, info.get("phone", ""), "optional")
        self.email = self._entry(body, 9, 1, info.get("email", ""), "optional", padx=(SP, p))
        self.error = ctk.CTkLabel(body, text="", font=font(12), text_color=DANGER, justify="left", anchor="w",
                                  wraplength=400)
        self.error.grid(row=14, column=0, columnspan=2, sticky="w", padx=p, pady=(SP, 0))
        # Commercial: the owner / contact whose name goes on the commercial consent (new clients only)
        self.contact_label = self._label(body, 12, 0, "Owner / contact name (goes on the consent)")
        self.contact = self._entry(body, 13, 0, "", "e.g. JORDAN EXAMPLE", span=2, upper=True)
        if editing:
            self.contact_label.grid_remove()
            self.contact.grid_remove()

        self.renames, self.rename_var, self.refill_var = [], tk.BooleanVar(value=True), tk.BooleanVar(value=True)
        if editing:
            self.changes = ctk.CTkFrame(body, fg_color=SURFACE_ALT, corner_radius=8)
            self.changes.grid(row=11, column=0, columnspan=2, sticky="ew", padx=p, pady=(SP, 0))
            self.changes.grid_columnconfigure(0, weight=1)
            self.change_text = ctk.CTkLabel(self.changes, text="", font=font(12), text_color=TEXT, justify="left",
                                            anchor="w", wraplength=390)
            self.change_text.grid(row=0, column=0, sticky="w", padx=1.5 * SP, pady=(1.5 * SP, SP / 2))
            self.rename_box = ctk.CTkCheckBox(self.changes, text="", variable=self.rename_var, font=font(12),
                                              text_color=TEXT, fg_color=ACCENT, hover_color=ACCENT_HOVER)
            self.refill_box = ctk.CTkCheckBox(self.changes, text="Refill the consent form with the new name",
                                              variable=self.refill_var, font=font(12), text_color=TEXT,
                                              fg_color=ACCENT, hover_color=ACCENT_HOVER)

        btns = ctk.CTkFrame(self, fg_color="transparent")
        btns.pack(fill="x", padx=2 * SP, pady=2 * SP)
        self.save_btn = ctk.CTkButton(btns, text="Save changes" if editing else "Create client", height=42,
                                      width=160, font=font(14, "bold"), fg_color=PRIMARY, hover_color=PRIMARY_HOVER,
                                      command=self.save)
        self.save_btn.pack(side="right")
        app.secondary_button(btns, "Cancel", self.destroy, width=100).pack(side="right", padx=SP)
        for e in (self.name, self.dln, self.birth, self.phone, self.email):
            e.bind("<Return>", lambda ev: self.save())
        self.bind("<Escape>", lambda e: self.destroy())
        self.update_changes()
        self.type_changed()
        self.after(100, self.name.focus_set)

    def _label(self, parent, row, col, text):
        label = ctk.CTkLabel(parent, text=text, font=font(13, "bold"), text_color=TEXT)
        label.grid(row=row, column=col, sticky="w", padx=(3 * SP, 0) if col == 0 else (SP, 0), pady=(1.5 * SP, SP / 2))
        return label

    def type_changed(self):
        """Commercial: the licence # is optional and an owner / contact name is asked for."""
        commercial = self.type_var.get() == "Commercial"
        self.dln_label.configure(text="Driver's licence #" + (" (optional)" if commercial or self.folder else " *"))
        if self.folder is None:
            for w in (self.contact_label, self.contact):
                w.grid() if commercial else w.grid_remove()

    def _entry(self, parent, row, col, value, placeholder, span=1, upper=False, padx=None, dln=False):
        e = ctk.CTkEntry(parent, height=38, font=font(14), border_color=BORDER, placeholder_text=placeholder)
        e.grid(row=row, column=col, columnspan=span, sticky="ew", padx=padx or ((3 * SP, 3 * SP) if span == 2 else (3 * SP, 0)))
        if value:
            e.insert(0, value)

        def typed(ev):
            if dln and ev.keysym not in ("Return", "Left", "Right", "Home", "End", "Tab"):   # A1234-12345-12345 as you type
                raw = re.sub(r"[^A-Za-z0-9]", "", e.get()).upper()[:15]
                text = "-".join(p for p in (raw[:5], raw[5:10], raw[10:]) if p)
                if text != e.get():
                    e.delete(0, "end")
                    e.insert(0, text)
                    e._entry.icursor("end")
            elif upper and ev.keysym != "Return" and e.get() != e.get().upper():
                pos = e._entry.index("insert")
                text = e.get().upper()
                e.delete(0, "end")
                e.insert(0, text)
                e._entry.icursor(pos)
            e.configure(border_color=BORDER)
            self.error.configure(text="")
            self.update_changes()
        e.bind("<KeyRelease>", typed)
        return e

    def update_changes(self):
        """Edit mode: say what else changes when this is saved."""
        if self.folder is None:
            return
        name, kind = clean_name(self.name.get()), self.type_var.get()
        lines = []
        moved = kind != self.old_type
        if name and name != self.old_name:
            lines.append(f"Folder renamed:  {self.old_name}  ->  {name}" + (f"  (moved to {kind})" if moved else ""))
        elif moved:
            lines.append(f"Folder moved from {self.old_type or 'Other'} to {kind}")
        self.renames = client_edit.plan(self.folder, None, self.old_name, name) if name else []
        self.change_text.configure(text="\n".join(lines) or "Phone, email, licence # and date of birth are saved with the client.")
        if self.renames:
            self.rename_box.configure(text=f"Rename {len(self.renames)} file(s) named after the client")
            self.rename_box.grid(row=1, column=0, sticky="w", padx=1.5 * SP, pady=(0, SP / 2))
        else:
            self.rename_box.grid_remove()
        if name and name != self.old_name and find_docs(self.folder)["Client consent"]:
            self.refill_box.grid(row=2, column=0, sticky="w", padx=1.5 * SP, pady=(0, 1.5 * SP))
        else:
            self.refill_box.grid_remove()
        self.change_text.grid_configure(pady=(1.5 * SP, SP / 2 if (self.renames or self.refill_box.winfo_manager()) else 1.5 * SP))

    def _fail(self, entry, text):
        if entry is not None:
            entry.configure(border_color=DANGER)
            entry.focus_set()
        self.error.configure(text=text)

    def save(self):
        name = clean_name(self.name.get())
        dln = self.dln.get().strip()
        phone = mvr_email.format_phone(self.phone.get())
        email = self.email.get().strip().lower()
        birth = parse_birth(self.birth.get())
        if not name:
            return self._fail(self.name, "Enter the client's name.")
        if self.folder is None and not dln and self.type_var.get() != "Commercial":
            return self._fail(self.dln, "Enter the driver's licence #.")
        if dln and not is_valid_dln(dln):
            return self._fail(self.dln, "Licence # must be 1 letter + 14 digits, e.g. A1234-12345-12345.")
        if birth is None:
            return self._fail(self.birth.entry, "Date of birth: pick it from the calendar (or type it, e.g. Sep 4, 1984).")
        if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            return self._fail(self.email, "That email address doesn't look right.")
        kind = self.type_var.get()
        self.save_btn.configure(state="disabled", text="Saving…")
        self.update_idletasks()
        try:
            if self.folder is None:
                folder, message, ok = self.app.create_client(name, kind, dln, phone, email, birth,
                                                             clean_name(self.contact.get()) if kind == "Commercial" else "")
            else:
                folder, message, ok = self.app.edit_client(
                    self.folder, name, kind, dln, phone, email, birth,
                    self.renames if self.rename_var.get() else [],
                    self.refill_var.get() and bool(self.refill_box.winfo_manager()))
        except Exception as e:
            self.save_btn.configure(state="normal", text="Save changes" if self.folder else "Create client")
            return self._fail(None, str(e))
        self.destroy()
        self.app.select(folder)
        self.app.show_note(folder, message, SUCCESS if ok else DANGER)


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.cfg = config.load()
        SCROLL["factor"] = SCROLL_SPEEDS.get(self.cfg.get("scroll_speed") or "Fast", SCROLL_SPEEDS["Fast"])
        _pick_font(self)                  # Windows 11's own UI font when this PC has it
        ctk.set_appearance_mode(self.cfg["appearance"])
        ctk.set_widget_scaling(TEXT_SIZES.get(self.cfg.get("text_size") or "Large", 1.15))
        icon = Path(__file__).parent / "templates" / "app.ico"
        if icon.exists():
            self.after(250, lambda: self.iconbitmap(str(icon)))  # after CTk sets its own icon
        self.title("Client Intake")
        self.geometry("1120x780")
        self.minsize(980, 720)
        self.configure(fg_color=BG)
        self.selected = None
        self.note = None
        self.client_type_of = {}
        self.rows = {}            # folder -> list row (kept between refreshes)
        self._scan = None         # [(folder, type, modified)] from the last look at the Clients folder
        self._scan_info = {}      # folder -> (type, modified)
        self._scan_time, self._scan_busy, self._scan_again = 0, False, False
        self._refresh_rescan = False
        self._row_cache, self._row_pending = {}, set()    # list lines, worked out in a thread
        self._shown_order = []    # folders in the list, in the order they are placed
        self._bundles = {}        # folder -> last reading of the client's files (instant first draw)
        self._gathering, self._regather = set(), set()
        self._shown_folder, self._shown_stamp, self._loading = None, None, False
        self._applied, self._visible = {}, {}      # what _set() / _show() last did to each widget
        self._next_packed = []
        self._people_docs = []
        self._household_text = ""
        self._tracker_dirty = False
        self._rows_mode = None
        self._refresh_job = None
        self.list_limit = self.PAGE
        self.ui_queue = queue.Queue()  # created before any background thread starts
        self._drain_ui()
        self.row_buttons = {}

        self._build_topbar()
        self._build_setup_bar()
        body = self.clients_view = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=2 * SP, pady=(0, 2 * SP))
        body.grid_columnconfigure(0, weight=1)        # client list (whole width until a client is opened)
        body.grid_columnconfigure(1, weight=0)        # the opened client (whole width, list hidden)
        body.grid_rowconfigure(0, weight=1)

        self._build_client_list(body)
        self._build_details(body)
        self._clients_mode = None
        self._layout_clients(False)
        body.bind("<Configure>", lambda e: self._center_details(e.width), add="+")

        self.bind("<Control-n>", lambda e: self.new_client())
        self.bind("<Control-t>", lambda e: self.show_view("Tracker" if self.view_var.get() == "Clients" else "Clients"))
        self.bind("<Control-f>", lambda e: self.search_entry.focus_set())
        self.bind("<F5>", lambda e: (setattr(self, "_shown_stamp", None), self.refresh_soon(0)))
        self.bind("<FocusIn>", self._on_focus)

        self.after(100, self._startup)
        self.after(6000, self._updates_tick)
        self.after(700, self._prewarm)

    # ---------- helpers ----------
    @property
    def client_types(self):
        return parse_types(self.cfg.get("client_types")) or ["Auto", "Home", "Tenant", "Commercial"]

    @property
    def clients_root(self):
        return Path(self.cfg["clients_root"]) if self.cfg["clients_root"] else None

    def card(self, parent, **grid):
        c = ctk.CTkFrame(parent, fg_color=SURFACE, corner_radius=10, border_width=1, border_color=BORDER)
        c.grid(sticky="nsew", **grid)
        return c

    def secondary_button(self, parent, text, command, **kw):
        kw = {"height": 36, "font": font(13), "corner_radius": 8, **kw}
        return ctk.CTkButton(parent, text=text, command=command,
                             fg_color="transparent", border_width=1, border_color=BORDER,
                             text_color=TEXT, hover_color=SURFACE_ALT, **kw)

    def clear_entry(self, entry):
        entry.delete(0, "end")
        # CTkEntry only redraws its placeholder on focus-out
        if self.focus_get() is not entry._entry:
            entry._activate_placeholder()

    def _on_focus(self, event):
        # Refresh when returning to the app, so files saved elsewhere show up
        if event.widget is self and time.monotonic() - self._scan_time > 8:    # not on every click back
            self.refresh_soon(300)

    def _startup(self):
        """Sign in first, every launch, until a broker is signed in (profiles exist) or one is created."""
        if brokers.names(self.cfg):
            broker_ui.SignInPage(self, on_done=self._after_signin)
        else:
            config.update(self.cfg, broker_prompted=True)
            broker_ui.ProfilePage(self, None, on_done=self._after_signin, first=True)   # make your profile

    def _after_signin(self):
        self._first_run()
        self.show_view("Today")
        self.refresh_setup_bar()
        self.after(700, self._maybe_guide)

    def _maybe_guide(self):
        """A new broker sees the Setup guide once, by itself."""
        if settings_ui.setup_left(self) and not self.cfg.get("setup_seen") and not self.locked():
            settings_ui.SetupGuidePage(self)

    def _build_setup_bar(self):
        """A slim banner under the top bar until the setup is finished (or dismissed)."""
        bar = self.setup_bar = ctk.CTkFrame(self, fg_color=WARN_SOFT, corner_radius=10, border_width=1, border_color=BORDER)
        self.setup_text = ctk.CTkLabel(bar, text="", font=font(13), text_color=TEXT, anchor="w")
        self.setup_text.pack(side="left", padx=(2 * SP, SP), pady=SP)
        ctk.CTkButton(bar, text="Open setup guide", width=150, height=32, font=font(13, "bold"), fg_color=ACCENT,
                      hover_color=ACCENT_HOVER, command=lambda: settings_ui.SetupGuidePage(self)).pack(side="left", pady=SP)
        self.secondary_button(bar, "Not now", self._dismiss_setup, width=90, height=32).pack(side="right", padx=SP, pady=SP)
        self._setup_shown = False

    def _dismiss_setup(self):
        config.update(self.cfg, setup_dismissed=True)
        self.refresh_setup_bar()

    def refresh_setup_bar(self):
        left = settings_ui.setup_left(self)
        show = bool(left) and not self.cfg.get("setup_dismissed") and not self.locked()
        if show:
            self.setup_text.configure(text=f"Finish setting up: {len(left)} thing{'s' if len(left) > 1 else ''} left "
                                           f"({left[0][1].lower()}).")
            if not self._setup_shown:
                self.setup_bar.pack(fill="x", padx=3 * SP, pady=(0, SP), after=self.topbar)
        elif self._setup_shown:
            self.setup_bar.pack_forget()
        self._setup_shown = show
    def start_sign_in(self):
        """Switch broker / sign out."""
        brokers.sign_out(self.cfg)
        panel.close_all(self)            # whatever page was open closes: no client data stays on screen
        self.broker_changed()
        if brokers.names(self.cfg):
            broker_ui.SignInPage(self)
        else:
            broker_ui.ProfilePage(self, None, first=True)

    def broker_changed(self):
        """A broker signed in / out / edited their profile: show who it is."""
        name = self.cfg.get("current_broker") or ""
        if getattr(self, "broker_btn", None) is not None:
            self.broker_btn.configure(text=name or "Sign in")
        if getattr(self, "setup_bar", None) is not None:
            self.refresh_setup_bar()

    def broker_menu(self):
        menu = tk.Menu(self, tearoff=0)
        name = self.cfg.get("current_broker") or ""
        if name:
            menu.add_command(label="My profile", command=lambda: broker_ui.ProfilePage(self, name))
            menu.add_command(label="Switch broker / sign out", command=self.start_sign_in)
        else:
            menu.add_command(label="Sign in", command=self.start_sign_in)
        menu.add_command(label="New broker profile", command=lambda: broker_ui.ProfilePage(self, None))
        x, y = self.broker_btn.winfo_rootx(), self.broker_btn.winfo_rooty() + self.broker_btn.winfo_height()
        menu.tk_popup(x, y)

    def _first_run(self):
        if self.clients_root and self.clients_root.exists():
            self._scan_async()                       # the window is up first; the clients appear when listed
            return
        if self.clients_root:          # set, but not reachable yet (shared drive still connecting): keep it
            self.refresh_list()
            self._wait_for_root()
            return
        p = filedialog.askdirectory(parent=self, title="Choose your Clients folder")
        if p:
            config.update(self.cfg, clients_root=str(Path(p)))
        self.on_settings_changed()

    def _prewarm(self, keys=("Auto", "Home", "Tenant", "Commercial")):
        """customtkinter draws every widget the first time it is shown (~0.4 s for a client page), and the
        Home / Tenant / Commercial pages are only built when first needed. Build and draw them once, off-screen,
        one type at a time while nothing is selected, so the first click on any kind of client is not slow."""
        if self.selected or self._details_showing == "body" or not keys:
            return
        key, rest = keys[0], keys[1:]
        previous = getattr(self, "_active_set", "Auto")
        pages = []
        try:
            pages = self._pageset(key)["pages"]
            for page in pages:
                page.grid()
            width, height = max(self.details.winfo_width(), 600), max(self.details.winfo_height(), 600)
            # CTk's own place() refuses width / height, so use Tk's directly on the scroll frame's outer frame
            tk.Place.place_configure(self.details_body._parent_frame, x=-10 * width, y=0, width=width, height=height)
            self.update_idletasks()
            self.details_body.place_forget()
        except Exception:
            pass                                  # only an optimisation
        finally:
            for page in pages:                    # back to hidden, as _show() believes they are
                page.grid_remove()
        self._use_set(previous)
        if rest:
            self.after(900, lambda: self._prewarm(rest))

    def _wait_for_root(self):
        """Check every few seconds (off the window's thread: a dead network drive can be slow) until the
        Clients folder is reachable, then show the clients."""
        root = self.clients_root
        if not root or getattr(self, "_watching", None) == root:
            return
        self._watching = root

        def work():
            while self.clients_root == root:
                time.sleep(4)
                try:
                    if root.exists():
                        self.ui(self.refresh_list)
                        break
                except OSError:
                    pass
            self._watching = None
        threading.Thread(target=work, daemon=True).start()

    def reload_types(self):
        self.refresh_list()

    def on_settings_changed(self):
        root = self.clients_root
        if self.cfg.get("sample_prev_root") is not None:
            self.root_label.configure(text="Sample clients - not your real files", text_color=DANGER)
            self.sample_btn.pack(side="right", padx=(0, SP))
        else:
            self.root_label.configure(text=shorten_path(root) if root else "No Clients folder set", text_color=MUTED)
            self.sample_btn.pack_forget()
        self.selected = None
        for row in self.rows.values():      # rebuilt with the current Text size
            row.destroy()
        self.rows.clear()
        self._shown_order = []
        self.refresh_list()
        self._wait_for_root() if root and not root.exists() else None
        self.tracker_changed()

    # ---------- sample data ----------
    def use_sample(self):
        import sample_data
        root = sample_data.create()
        config.update(self.cfg, sample_prev_root=self.cfg.get("clients_root", ""), clients_root=str(root))
        self.on_settings_changed()
        self.open_tracker()

    def leave_sample(self):
        prev = self.cfg.get("sample_prev_root") or ""
        config.update(self.cfg, clients_root=prev, sample_prev_root=None)
        self.on_settings_changed()

    def update_updates_badge(self):
        n = company_updates.unreviewed_count()
        self.updates_btn.configure(text="✉   Updates" + (f"   ({n})" if n else ""),
                                   text_color=ACCENT if n else MUTED)

    def open_updates(self):
        if not self.locked():
            updates_ui.UpdatesPage(self)

    def _updates_tick(self):
        """Every 30 minutes while the app is open: read the broker's chosen mail folder / saved-emails folder."""
        self.after(30 * 60 * 1000, self._updates_tick)
        if not self.cfg.get("updates_auto", True) or not (self.cfg.get("updates_folder") or self.cfg.get("updates_files_dir")):
            return

        def work():
            try:
                new, _ = company_updates.sync(self.cfg, launch=False)      # never starts Outlook by itself
            except Exception:
                return
            self.ui(self._updates_synced, new)
        threading.Thread(target=work, daemon=True).start()

    def _updates_synced(self, new):
        self.update_updates_badge()
        if new:
            self.show_toast(f"📬 {new} new company update{'s' if new != 1 else ''}", "Open",
                            lambda: updates_ui.UpdatesPage(self), ok=True)

    def _paint_nav(self):
        for name, nb in self.nav_buttons.items():
            on = name == self.view_var.get()
            nb.configure(fg_color=SELECTED if on else "transparent", text_color=ACCENT if on else MUTED)

    # ---------- sidebar ----------
    def _build_topbar(self):
        # LEFT MENU: logo, the views (Today / Clients / Tracker / Rules / Updates), then broker / Settings at the bottom.
        side = self.sidebar = ctk.CTkFrame(self, fg_color=SURFACE, corner_radius=0, width=216, border_width=0)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        ctk.CTkFrame(self, fg_color=BORDER, width=1, corner_radius=0).pack(side="left", fill="y")
        self.topbar = ctk.CTkFrame(self, fg_color="transparent", height=SP, corner_radius=0)   # anchor for banners
        self.topbar.pack(fill="x")
        logo = ctk.CTkFrame(side, fg_color="transparent")
        logo.pack(fill="x", padx=2 * SP, pady=(2.5 * SP, 2 * SP))
        ctk.CTkLabel(logo, text="CI", font=font(14, "bold"), text_color="#FFFFFF", fg_color=PRIMARY, corner_radius=8,
                     width=36, height=36).pack(side="left", padx=(0, 1.5 * SP))
        titles = ctk.CTkFrame(logo, fg_color="transparent")
        titles.pack(side="left")
        ctk.CTkLabel(titles, text="Client Intake", font=font(17, "bold"), text_color=TEXT, anchor="w", height=22).pack(anchor="w")
        self.root_label = ctk.CTkLabel(titles, text=shorten_path(self.cfg["clients_root"], 20) if self.cfg["clients_root"] else "No Clients folder set",
                                       font=font(11), text_color=MUTED, height=14, anchor="w")
        self.root_label.pack(anchor="w")
        self.view_var = tk.StringVar(value="Today")
        self.nav_buttons = {}
        for name, glyph in (("Today", "◔"), ("Clients", "☰"), ("Tracker", "✓"), ("Rules", "§")):
            nb = ctk.CTkButton(side, text=f"{glyph}   {name}", height=40, corner_radius=8, font=font(15, "bold"), anchor="w",
                               fg_color="transparent", hover_color=SURFACE_ALT, text_color=MUTED,
                               command=lambda n=name: (self.view_var.set(n), self.show_view(n)))
            nb.pack(fill="x", padx=1.5 * SP, pady=1)
            self.nav_buttons[name] = nb
        self.updates_btn = ctk.CTkButton(side, text="✉   Updates", height=40, corner_radius=8, font=font(15, "bold"), anchor="w",
                                         fg_color="transparent", hover_color=SURFACE_ALT, text_color=MUTED,
                                         command=self.open_updates)
        self.updates_btn.pack(fill="x", padx=1.5 * SP, pady=1)
        self.view_var.trace_add("write", lambda *a: self._paint_nav())
        self._paint_nav()
        self.sample_btn = self.secondary_button(side, "Back to my Clients folder", self.leave_sample, height=34, font=font(12))
        self.secondary_button(side, "⚙   Settings", lambda: None if self.locked() else SettingsDialog(self), height=38, anchor="w") \
            .pack(side="bottom", fill="x", padx=1.5 * SP, pady=(SP / 2, 2 * SP))
        self.broker_btn = self.secondary_button(side, self.cfg.get("current_broker") or "Sign in", self.broker_menu,
                                                height=38, anchor="w")
        self.broker_btn.pack(side="bottom", fill="x", padx=1.5 * SP)
        if self.cfg.get("sample_prev_root") is not None:
            self.root_label.configure(text="Sample clients", text_color=DANGER)
            self.sample_btn.pack(side="bottom", fill="x", padx=1.5 * SP, pady=(0, SP))
        self.update_updates_badge()
        self.tracker_win = None
        self.rules_view = None
        self.home_view = None

        # Shown only when a newer version is published
        # (its own full-width row under the top bar: inside the bar it was squeezed out by the tabs and buttons)
        self.update_bar = ctk.CTkFrame(self, fg_color=SUCCESS_BG, corner_radius=10)
        self.update_text = ctk.CTkLabel(self.update_bar, text="", font=font(13), text_color=SUCCESS)
        self.update_text.pack(side="left", padx=(1.5 * SP, SP), pady=SP)
        self.update_btn = ctk.CTkButton(self.update_bar, text="Update now", height=32, width=110,
                                        font=font(13, "bold"), fg_color=SUCCESS, hover_color=SUCCESS,
                                        text_color=("#FFFFFF", "#0F1419"), command=self.install_update)
        self.update_btn.pack(side="left", padx=(0, SP), pady=SP)
        self.pending_update = None
        if updater.is_packaged():
            threading.Thread(target=self._check_update, daemon=True).start()
            threading.Thread(target=self._after_update_cleanup, daemon=True).start()

        # Toast for things that happen in the background (MVR filed)
        self.toast = ctk.CTkFrame(self, fg_color=SUCCESS_BG, corner_radius=10)
        self.toast_text = ctk.CTkLabel(self.toast, text="", font=font(13), text_color=SUCCESS)
        self.toast_text.pack(side="left", padx=(1.5 * SP, SP), pady=SP)
        self.toast_btn = ctk.CTkButton(self.toast, text="Open", height=30, width=80, font=font(13, "bold"),
                                       fg_color=SUCCESS, hover_color=SUCCESS, text_color=("#FFFFFF", "#0F1419"))
        self.toast_btn.pack(side="left", padx=(0, SP / 2), pady=SP)
        ctk.CTkButton(self.toast, text="✕", width=30, height=30, font=font(13), fg_color="transparent",
                      hover_color=SURFACE_ALT, text_color=MUTED, command=self.hide_toast) \
            .pack(side="left", padx=(0, SP / 2))
        self._toast_job = None
        self.mvr_watcher = mvr_watch.Watcher(dash_import.downloads_dir())
        threading.Thread(target=self._watch_mvrs, daemon=True).start()

    # ---------- background threads -> window ----------
    def ui(self, func, *args):
        """Run func on the window's thread. Background threads must not touch widgets."""
        self.ui_queue.put((func, args))

    def _drain_ui(self):
        while True:
            try:
                func, args = self.ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                func(*args)
            except Exception:
                pass
        self.after(40, self._drain_ui)

    # ---------- MVR auto-save ----------
    def _watch_mvrs(self):
        import time
        while True:
            time.sleep(4)
            if not self.cfg.get("mvr_autosave", True):
                continue
            try:
                events = self.mvr_watcher.poll(list(self.client_type_of))
            except Exception:
                continue  # a bad file must never stop the watcher
            # warnings last, so a success message never hides them
            for ev in sorted(events, key=lambda ev: ev[0] == "unmatched"):
                self.ui(lambda ev=ev: self._on_mvr_event(ev))

    def _on_mvr_event(self, ev):
        if ev[0] == "filed":
            _, dest, folder, how = ev
            kind = self.client_type_of.get(folder, "")
            self.show_toast(f"✓ MVR saved for {folder.name}" + (f" ({kind})" if kind else ""),
                            "Open", lambda: os.startfile(dest), ok=True)
            self.client_changed(folder)
            if self.selected == folder:
                self.show_note(folder, f"✓ MVR received and saved: {dest.name}", SUCCESS)
        else:
            _, path, reason = ev
            self.show_toast(f"MVR in Downloads not filed ({reason}): {shorten(path.name, 40)}",
                            "Show", lambda: os.startfile(path.parent), ok=False)

    def show_toast(self, text, button, command, ok=True):
        self.toast.configure(fg_color=SUCCESS_BG if ok else WARN_BG)
        self.toast_text.configure(text=text, text_color=SUCCESS if ok else DANGER)
        self.toast_btn.configure(text=button, command=command,
                                 fg_color=SUCCESS if ok else DANGER, hover_color=SUCCESS if ok else DANGER)
        self.toast.pack(fill="x", padx=3 * SP, pady=(0, SP), after=self.topbar)
        if self._toast_job:
            self.after_cancel(self._toast_job)
        self._toast_job = self.after(20000 if ok else 60000, self.hide_toast)

    def hide_toast(self):
        self.toast.pack_forget()
        self._toast_job = None

    # ---------- tracker ----------
    def open_tracker(self):
        self.view_var.set("Tracker")
        self.show_view("Tracker")

    def show_view(self, name, _from_panel=False):
        """Switch between the Clients, Tracker and Rules views inside this window."""
        if self.locked():                # nobody signed in: nothing opens
            self.view_var.set("Clients")
            return
        if not _from_panel:
            panel.close_all(self)        # an open page (New client, Review quote, ...) closes first
        for view in (self.clients_view, self.tracker_win, self.rules_view, self.home_view):
            if view:
                view.pack_forget()
        if name == "Tracker":
            if not (self.tracker_win and self.tracker_win.winfo_exists()):
                self.tracker_win = tracker_ui.TrackerView(self, self)   # built on first use
            else:
                self.tracker_win.load()
            view = self.tracker_win
        elif name == "Today":
            if not (self.home_view and self.home_view.winfo_exists()):
                self.home_view = home_ui.HomeView(self, self)
            self.home_view.load()
            view = self.home_view
        elif name == "Rules":
            if not (self.rules_view and self.rules_view.winfo_exists()):
                self.rules_view = rules_ui.RulesView(self, self)        # built on first use
            self.rules_view.load()
            view = self.rules_view
        else:
            view = self.clients_view
        view.pack(fill="both", expand=True, padx=3 * SP, pady=(0, 3 * SP))
        self.view_var.set(name)

    def tracker_changed(self):
        """A client record was saved: reload the Tracker if it is showing (it also loads whenever it is
        opened), instead of reading every client's records after each small change."""
        if self.tracker_win and self.tracker_win.winfo_exists() and self.view_var.get() == "Tracker":
            self.tracker_win.load()

    # ---------- updates ----------
    def _after_update_cleanup(self):
        reason = updater.cleanup_after_update()
        if reason:
            if "another process" in reason or "Permission" in reason:    # files in the install folder are open somewhere
                text = ("The update could not be installed: another copy of Client Intake is still open (maybe on "
                        "another computer or a disconnected session using the same folder). Close it everywhere, "
                        "then click Update now again.")
            else:
                text = f"The last update could not be installed: {shorten(reason, 60)}"
            self.ui(lambda: self.show_toast(text, "Details", lambda: os.startfile(updater.update_dir() / "update.log"),
                                            ok=False))

    def _check_update(self):
        try:
            found = updater.check_for_update()
        except Exception:
            return  # offline or GitHub unreachable: try again next launch
        if found:
            self.ui(lambda: self._show_update(found))

    def _show_update(self, found):
        self.pending_update = found
        self.update_text.configure(text=f"Version {found['version']} is available")
        self.update_bar.pack(fill="x", padx=3 * SP, pady=(0, SP), after=self.topbar)

    def install_update(self):
        self.update_btn.configure(state="disabled", text="Downloading…")
        self.update_text.configure(text=f"Updating to {self.pending_update['version']}…")

        def progress(fraction):
            self.ui(lambda: self.update_btn.configure(text=f"{int(fraction * 100)}%"))

        def work():
            try:
                updater.download_and_install(self.pending_update, progress)
            except Exception as e:
                self.ui(lambda: (self.update_text.configure(text=f"Update failed: {e}", text_color=DANGER),
                                       self.update_btn.configure(state="normal", text="Try again")))
                return
            self.ui(self.destroy)  # the update script waits for this window to close

        threading.Thread(target=work, daemon=True).start()

    # ---------- column 1: new client ----------
    # ---------- new / edit client ----------
    def locked(self):
        """Nobody is signed in (no profile created yet, or none chosen): the sign-in page is all that shows."""
        return not self.cfg.get("current_broker")

    def new_client(self):
        if self.locked():
            return
        self.show_view("Clients")
        ClientDialog(self)

    def create_client(self, name, client_type, dln, phone, email, birth="", contact=""):
        """Make the folder (or reuse an existing one), save the details, fill the consent.

        Returns (folder, message, ok). Raises when the Clients folder isn't set.
        """
        root = self.clients_root
        if not root or not root.exists():
            raise FileNotFoundError("Clients folder not found. Set it in Settings.")
        folder = type_folder(root, client_type) / name
        details = dict(name=name, type=client_type, dln=format_dln(dln) if dln else None,
                       phone=phone or None, email=email or None, birth=birth or None)
        if folder.exists():
            info = mvr_email.load_client(folder)
            mvr_email.save_client(folder, **{k: v for k, v in details.items() if v and not info.get(k)})
            self.clear_entry(self.search_entry)
            self.filter_var.set("All")
            self.refresh_list()
            if find_docs(folder)["Client consent"]:
                return folder, f"{name} already exists in {client_type} - opened it.", True
            try:
                if contact:
                    commercial_risk.save_contact(folder, contact)
                fill(folder, dln, self.cfg["consent_template"])
                return folder, f"✓ {name} already existed in {client_type}.\nIt had no consent form - one was filled.", True
            except Exception as e:
                return folder, f"{name} already exists - consent form not filled: {e}", False
        elsewhere = sorted({t for f, t, _ in scan_clients(root, self.client_types)
                            if f.name.upper() == name and t != client_type})
        folder.mkdir(parents=True)
        if self.cfg.get("last_type") != client_type:
            config.update(self.cfg, last_type=client_type)
        mvr_email.save_client(folder, **details)
        lines, ok = [f"✓ Created {name} in {client_type}"], True
        if elsewhere:
            lines.append(f"(also has a folder in {', '.join(elsewhere)})")
        try:
            if contact:
                commercial_risk.save_contact(folder, contact)
            fill(folder, dln, self.cfg["consent_template"])
            lines.append("Consent form filled")
        except Exception as e:
            lines.append(f"Consent form not filled: {e}")
            ok = False
        if dln:
            self.clipboard_clear()
            self.clipboard_append(format_dln(dln))
            lines.append("Licence # copied for DASH")
        self.clear_entry(self.search_entry)
        if self.filter_var.get() not in ("All", client_type):
            self.filter_var.set("All")
        self.refresh_list()
        os.startfile(folder)
        return folder, "\n".join(lines), ok

    def edit_client(self, folder, name, client_type, dln, phone, email, birth, renames, refill_consent):
        """Save edited details; rename / move the folder and files if the name or type changed."""
        root = self.clients_root
        old_type = self.client_type_of.get(folder, "")
        moved = client_type != old_type and client_type in self.client_types
        parent = type_folder(root, client_type) if moved else folder.parent
        new_folder = parent / name
        new_folder, renamed_files = client_edit.apply(
            folder, new_folder, renames,
            dict(name=name, type=client_type if moved or old_type else None, dln=format_dln(dln) if dln else "",
                 phone=phone, email=email, birth=birth))
        lines = ["✓ Client saved"]
        if new_folder != folder:
            lines.append(f"Folder: {new_folder.parent.name} \\ {new_folder.name}")
        if renamed_files:
            lines.append(f"Renamed {len(renamed_files)} file(s)")
        if len(renamed_files) < len(renames):
            lines.append(f"{len(renames) - len(renamed_files)} file(s) kept their name (open in another program?)")
        ok = True
        if refill_consent:
            try:
                fill(new_folder, dln, self.cfg["consent_template"])
                lines.append("Consent form refilled with the new name")
            except Exception as e:
                lines.append(f"Consent form not refilled: {e}")
                ok = False
        self.note = None
        self.selected = new_folder
        self.refresh_list(keep_scroll=True)
        self.tracker_changed()
        return new_folder, "\n".join(lines), ok

    # ---------- column 2: client list ----------
    def _build_client_list(self, parent):
        c = self.list_card = self.card(parent, row=0, column=0)
        c.grid_columnconfigure(0, weight=1)
        c.grid_rowconfigure(3, weight=1)
        p = 2 * SP

        head = ctk.CTkFrame(c, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=p, pady=(2.5 * SP, 0))
        ctk.CTkLabel(head, text="Clients", font=font(17, "bold"), text_color=TEXT).pack(side="left")
        self.count_label = ctk.CTkLabel(head, text="", font=font(13), text_color=MUTED)
        self.count_label.pack(side="left", padx=(SP, 0), pady=(3, 0))
        ctk.CTkButton(head, text="+  New client", height=34, width=120, font=font(13, "bold"), fg_color=PRIMARY,
                      hover_color=PRIMARY_HOVER, command=self.new_client).pack(side="right")

        self.search_entry = ctk.CTkEntry(c, height=38, font=font(14),
                                         border_color=BORDER, placeholder_text="Search clients")
        self.search_entry.grid(row=1, column=0, sticky="ew", padx=p, pady=SP * 1.5)
        self.search_entry.bind("<KeyRelease>", lambda e: self.refresh_soon(150, reset_page=True, rescan=False))

        self.filter_var = tk.StringVar(value="All")
        self.filter_buttons = ui_kit.Chips(c, values=["All"] + self.client_types,
                                                     variable=self.filter_var, font=font(13, "bold"), height=30,
                                                     selected_color=ACCENT, selected_hover_color=ACCENT_HOVER,
                                                     command=lambda _: self.refresh_soon(0, reset_page=True, rescan=False))
        self.filter_buttons.grid(row=2, column=0, sticky="ew", padx=p, pady=(0, 2))

        # the client table: one row per client (name on the left, type / stage / documents on the right)
        board = self.board = ctk.CTkFrame(c, fg_color="transparent")
        board.grid(row=3, column=0, sticky="nsew", padx=SP, pady=(0, SP))
        board.grid_rowconfigure(1, weight=1)
        board.grid_columnconfigure(0, weight=1)
        head = ctk.CTkFrame(board, fg_color="transparent", height=24)
        head.grid(row=0, column=0, sticky="ew", padx=(2 * SP, 2 * SP))
        ctk.CTkLabel(head, text="CLIENT", font=font(11, "bold"), text_color=MUTED).pack(side="left")
        ctk.CTkLabel(head, text="TYPE  ·  UPDATED  ·  STAGE  ·  DOCUMENTS", font=font(11, "bold"), text_color=MUTED).pack(side="right", padx=(0, 20))
        self.board_heads = []
        col = ctk.CTkScrollableFrame(board, fg_color="transparent", corner_radius=0)
        col.grid(row=1, column=0, sticky="nsew")
        col.grid_columnconfigure(0, weight=1)
        self.board_cols = [col]
        self.list_frame = self.board_cols[0]
        self.empty_label = ctk.CTkLabel(self.list_frame, text="", font=font(13), text_color=MUTED, wraplength=260)
        self.more_btn = self.secondary_button(c, "Show more", self.show_more)

    # The list uses plain Tk widgets (much faster than CTk ones) and keeps its rows between
    # refreshes; a refresh only re-orders, shows or hides them. Rows are drawn in pages.
    PAGE = 100

    def _c(self, pair):
        """Pick the light or dark colour of a (light, dark) token for plain Tk widgets."""
        return pair[1] if ctk.get_appearance_mode() == "Dark" else pair[0]

    def _stage_col(self, folder):
        """Which board column a client belongs in (from its list line: "2. Quote", "✓ Policy done"; unknown = Intake)."""
        return 0

    def _make_row(self, folder, col=0):
        row = tk.Frame(self.board_cols[col], cursor="hand2", bd=0, highlightthickness=1)
        row.col = col
        # plain Tk fonts don't follow CTk scaling: size them by the Text size setting
        k = TEXT_SIZES.get(self.cfg.get("text_size") or "Large", 1.15)
        row.name = tk.Label(row, anchor="w", font=(FONT, round(11 * k), "bold"), cursor="hand2")
        row.sub = tk.Label(row, anchor="w", justify="left", font=(FONT, round(10 * k)), cursor="hand2")
        row.name.pack(side="left", padx=round(14 * k), pady=round(11 * k))
        row.sub.pack(side="right", padx=round(14 * k), pady=round(11 * k))
        row.sub_text = None
        for w in (row, row.name, row.sub):
            w.bind("<Button-1>", lambda e, f=folder: self.select(f))
            w.bind("<Double-Button-1>", lambda e, f=folder: os.startfile(f))
            w.bind("<Enter>", lambda e, f=folder: self._paint_row(f, hover=True))
            w.bind("<Leave>", lambda e, f=folder: self._paint_row(f))
        row.name.configure(text=shorten(folder.name, 34))
        self.rows[folder] = row
        self._paint_row(folder)
        return row

    def _paint_row(self, folder, hover=False):
        row = self.rows.get(folder)
        if not row:
            return
        if folder == self.selected:
            bg = self._c(SELECTED)
        elif hover:
            bg = self._c(SURFACE_ALT)
        else:
            bg = self._c(SURFACE)
        for w in (row, row.name, row.sub):
            w.configure(bg=bg)
        row.configure(highlightbackground=self._c(PRIMARY if folder == self.selected else BORDER))
        row.name.configure(fg=self._c(TEXT))
        row.sub.configure(fg=self._c(MUTED))

    # The list is drawn from `self._scan` (one cheap listing of the Clients folder, nothing per client) and
    # `self._row_cache` (each client's "3/9 docs" line, worked out in a background thread and redone only
    # when that client's folder changed). Typing in the search box only redraws: it never touches the disk.

    def _set(self, widget, **kw):
        """configure() only what changed: every CTk configure() redraws the widget, and the client page
        has ~150 of them."""
        applied = self._applied.setdefault(widget, {})
        changed = {k: v for k, v in kw.items() if k not in applied or applied[k] != v}
        if changed:
            widget.configure(**changed)
            applied.update(changed)

    def _show(self, widget, visible):
        """grid() / grid_remove() only when the state changes."""
        if self._visible.get(widget) != visible:
            widget.grid() if visible else widget.grid_remove()
            self._visible[widget] = visible

    def _compute_row(self, folder, kind):
        """(docs found, docs needed, stage like "2. Quote" or "", contact missing) for a client's list line.
        Reads the client's files, so it runs in a thread."""
        data = checklist.load(folder)
        skip = set(data.get("docs_not_needed", [])) if checklist.process(kind) else set()
        found = find_docs(folder, kind)
        docs = {k: v for k, v in found.items() if k not in skip}
        if kind in ("Home", "Tenant", "Commercial"):    # only the extra documents this file needs count
            needed = _docs_needed(kind, data)
            docs = {k: v for k, v in docs.items() if k not in CONDITIONAL_DOCS or k in needed or v}
        info = mvr_email.load_client(folder)
        rows = checklist.status(folder, kind, found, info, skip, read_quote=False, data=data)
        stage = checklist.current_stage(rows, kind) if rows else None
        steps = "" if not rows else "✓ Policy done" if stage is None else \
            f"{stage + 1}. {checklist.stages_for(kind)[stage][0]}"
        missing = [w for w in ("phone", "email") if not info.get(w)] if checklist.process(kind) else []
        return (sum(1 for v in docs.values() if v), len(docs), steps, missing)

    def _row_text(self, folder, ftype, modified):
        text = f"{ftype}  ·  {datetime.datetime.fromtimestamp(modified).strftime('%b %d, %Y')}"
        cached = self._row_cache.get(folder)
        if cached:
            have, need, steps, missing = cached[1]
            text += "  ·  " + (f"{steps}  ·  " if steps else "") + f"{have}/{need} docs"
            if missing:
                text += "  ·  no " + " / ".join(missing)
        return text

    def _paint_row_text(self, folder):
        row, info = self.rows.get(folder), self._scan_info.get(folder)
        if row and info:
            text = self._row_text(folder, *info)
            if row.sub_text != text:
                row.sub.configure(text=text)
                row.sub_text = text

    def _need_rows(self, items):
        """Work out the list lines that are missing or out of date, in one background thread."""
        todo = [(f, t, m) for f, t, m in items
                if f not in self._row_pending and self._row_cache.get(f, (None,))[0] != (m, t)]
        if not todo:
            return
        self._row_pending.update(f for f, _, _ in todo)

        def work():
            for folder, kind, modified in todo:
                try:
                    result = self._compute_row(folder, kind)
                except Exception:
                    result = None
                self.ui(self._row_ready, folder, (modified, kind), result)
        threading.Thread(target=work, daemon=True).start()

    def _row_ready(self, folder, key, result):
        self._row_pending.discard(folder)
        if result is not None:
            self._row_cache[folder] = (key, result)
            row = self.rows.get(folder)
            if row is not None and row.col != self._stage_col(folder):
                self.refresh_soon(0, rescan=False)               # its stage changed: move the card to the other column
            else:
                self._paint_row_text(folder)

    # ----- looking at the Clients folder
    def _scan_clients(self):
        """[(folder, type, modified)] newest first, or None when the Clients folder can't be reached."""
        root = self.clients_root
        try:
            if not root or not root.exists():
                return None
            found = scan_clients(root, self.client_types)
        except OSError:
            return None
        return sorted(found, key=lambda c: c[2], reverse=True)

    def _apply_scan(self, result):
        self._scan = result
        self._scan_time = time.monotonic()
        if result is not None:
            self.client_type_of = {f: t for f, t, _ in result}
            self._scan_info = {f: (t, m) for f, t, m in result}
        self._render()

    def _scan_async(self):
        """Look at the Clients folder in a thread (a shared drive can be slow), then redraw."""
        if self._scan_busy:
            self._scan_again = True
            return
        self._scan_busy = True

        def work():
            result = self._scan_clients()
            self.ui(self._scanned, result)
        threading.Thread(target=work, daemon=True).start()

    def _scanned(self, result):
        self._scan_busy = False
        self._apply_scan(result)
        if self._scan_again:
            self._scan_again = False
            self._scan_async()

    def refresh_soon(self, delay=250, reset_page=False, rescan=True):
        """Coalesce bursts (typing, focus events) into one refresh. rescan=False only redraws the list
        from the last look at the Clients folder."""
        if reset_page:
            self.list_limit = self.PAGE
        self._refresh_rescan = self._refresh_rescan or rescan
        if self._refresh_job:
            self.after_cancel(self._refresh_job)
        self._refresh_job = self.after(delay, self._run_refresh)

    def _run_refresh(self):
        self._refresh_job = None
        rescan, self._refresh_rescan = self._refresh_rescan, False
        if rescan or self._scan is None:
            self._scan_async()
        else:
            self._render()

    def refresh_list(self, keep_scroll=False, rescan=True):
        """Draw the list now. Looks at the Clients folder first unless rescan=False (then it only redraws)."""
        if rescan or self._scan is None:
            self._apply_scan(self._scan_clients())
        else:
            self._render()

    def client_changed(self, folder):
        """Something in this client's folder changed (a tick, a document, a saved record): redo that client
        only - its list line and its page - instead of looking at every client again."""
        try:
            modified = Path(folder).stat().st_mtime
        except OSError:
            modified = None
        if self._scan is not None and modified is not None:
            self._scan = sorted(((f, t, modified if f == folder else m) for f, t, m in self._scan),
                                key=lambda c: c[2], reverse=True)
            self._scan_info = {f: (t, m) for f, t, m in self._scan}
        self._row_cache.pop(folder, None)
        self._bundles.pop(folder, None)
        if folder == self.selected:
            self._shown_stamp = None                  # draw the page again
        self._tracker_dirty = True
        self._render()

    def _render(self):
        """Draw the list from the last look at the Clients folder: filter, sort, show a page of rows."""
        root = self.clients_root
        if self._scan is None:
            for _, f in self._shown_order:
                if f in self.rows:
                    self.rows[f].grid_forget()
            self._shown_order = []
            self.more_btn.grid_forget()
            self._set(self.count_label, text="")
            if self._scan_busy:
                text = "Loading clients…"
            elif root:
                text = (f"Can't reach your Clients folder:\n{root}\nIs the shared drive connected? "
                        "Nothing is lost - the app keeps checking.")
            else:
                text = "Set your Clients folder in Settings."
            self._set(self.empty_label, text=text)
            self.empty_label.grid(row=0, column=0, pady=4 * SP)
            self.row_buttons = {}
            if not self._scan_busy:
                self.show_details(None)
            return

        q = self.search_entry.get().lower().strip()
        types = self.client_types
        clients = self._scan
        values = ["All"] + types + (["Other"] if any(t == "Other" for _, t, _ in clients) else [])
        if list(self.filter_buttons.cget("values")) != values:
            self.filter_buttons.configure(values=values)
        if self.filter_var.get() not in values:
            self.filter_var.set("All")
        kind = self.filter_var.get()
        shown = [c for c in clients if q in c[0].name.lower() and kind in ("All", c[1])]
        filtered = bool(q) or kind != "All"
        self._set(self.count_label, text=f"{len(shown)} of {len(clients)}" if filtered else f"{len(clients)}")

        # forget rows of folders that are gone; restyle everything after a light/dark switch
        for f in [f for f in self.rows if f not in self.client_type_of]:
            self.rows.pop(f).destroy()
        mode = ctk.get_appearance_mode()
        if mode != self._rows_mode:
            self._rows_mode = mode
            for f in self.rows:
                self._paint_row(f)

        if shown:
            self.empty_label.grid_forget()
        else:
            self._set(self.empty_label, text="No clients match your search." if filtered else "No clients yet.")
            self.empty_label.grid(row=0, column=0, pady=4 * SP)

        page = shown[:self.list_limit]
        cols = {f: self._stage_col(f) for f, _, _ in page}
        for folder, ftype, modified in page:
            row = self.rows.get(folder)
            if row is not None and row.col != cols[folder]:      # the client moved to another stage
                row.destroy()
                self.rows.pop(folder)
                row = None
            row = row or self._make_row(folder, cols[folder])
            text = self._row_text(folder, ftype, modified)
            if row.sub_text != text:
                row.sub.configure(text=text)
                row.sub_text = text
        order = [f for f, _, _ in page]
        sig = [(cols[f], f) for f in order]
        if sig != self._shown_order:             # re-place the cards only when the board itself changed
            for _, f in self._shown_order:
                if f in self.rows:
                    self.rows[f].grid_forget()
            counts = [0, 0, 0]
            for c, f in sig:
                self.rows[f].grid(row=counts[c] + 1, column=0, sticky="ew", pady=1, padx=2)
                counts[c] += 1
            self._shown_order = sig
        self.more_btn.grid_forget()
        if len(shown) > len(page):
            self.more_btn.configure(text=f"Show more ({len(shown) - len(page)} left)")
            self.more_btn.grid(row=4, column=0, pady=SP)
        self.row_buttons = {f: self.rows[f] for f in order}
        self._need_rows(page)

        sel = self.selected
        if sel and sel not in self.client_type_of:
            self.selected = None
            self.show_details(None)
        elif sel:
            self._paint_row(sel)
            shown_for, shown_at = self._shown_stamp or (None, 0)
            if shown_for != sel or self._scan_info[sel][1] > shown_at:   # changed on disk since it was drawn
                self.show_details(sel)
        elif self._details_showing != "empty":
            self.show_details(None)

    def show_more(self):
        self.list_limit += self.PAGE
        self._render()

    def _layout_clients(self, detail):
        """Two screens in one view: the client list across the whole width, or one client across the whole width
        (with a Back button). Everything that opens / closes a client goes through show_details, so it lands here."""
        if self._clients_mode == detail:
            return
        self._clients_mode = detail
        body = self.clients_view
        if detail:
            self.list_card.grid_remove()
            body.grid_columnconfigure(0, weight=0)
            body.grid_columnconfigure(1, weight=1)
            self.details.grid()
            self._center_details(body.winfo_width())
        else:
            self.details.grid_remove()
            body.grid_columnconfigure(0, weight=1)
            body.grid_columnconfigure(1, weight=0)
            self.list_card.grid()

    def _center_details(self, width):
        """A client page is easier to read at about 1000 px: spare width becomes margin on both sides."""
        if self._clients_mode:
            m = max(0, (width - 1240) // 2)
            self.details.grid_configure(padx=(self._descale(m), self._descale(m)))

    def close_client(self):
        previous, self.selected = self.selected, None
        self._paint_row(previous)
        self.show_details(None)

    def select(self, folder):
        previous = self.selected
        if folder != previous:
            self.note = None  # result messages belong to one client
        self.selected = folder
        self._paint_row(previous)  # only the two rows that change are repainted
        self._paint_row(folder)
        self.show_details(folder)

    # ---------- column 3: details (built once, then only updated) ----------
    def _build_details(self, parent):
        d = self.details = self.card(parent, row=0, column=1)
        d.configure(fg_color=WARM, border_width=0, corner_radius=10)
        d.grid_rowconfigure(0, weight=1)
        d.grid_columnconfigure(0, weight=1)
        p = 3 * SP

        self.details_empty = ctk.CTkFrame(d, fg_color="transparent")
        ctk.CTkLabel(self.details_empty, text="Select a client", font=font(18, "bold"), text_color=TEXT) \
            .pack(pady=(12 * SP, SP))
        ctk.CTkLabel(self.details_empty, text="Their details, steps and documents show here.", font=font(13),
                     text_color=MUTED).pack()
        ctk.CTkButton(self.details_empty, text="+  New client", height=40, width=170, font=font(14, "bold"),
                      fg_color=PRIMARY, hover_color=PRIMARY_HOVER, command=self.new_client).pack(pady=3 * SP)

        # scrolls when the window is too short for everything
        body = self.details_body = ctk.CTkScrollableFrame(d, fg_color="transparent", corner_radius=0,
                                                          scrollbar_button_color=SURFACE,
                                                          scrollbar_button_hover_color=BORDER)
        body.grid_columnconfigure(0, weight=0, minsize=340)      # left: who the client is
        body.grid_columnconfigure(1, weight=1)                   # right: what to do next
        sel = lambda fn: (lambda: self.selected and fn(self.selected))  # noqa: E731
        self._sel = sel

        # ---- header: name, type, contact details, Edit ----
        topf = ctk.CTkFrame(body, fg_color="transparent")
        topf.grid(row=0, column=0, columnspan=2, sticky="ew", padx=p, pady=(p, SP))
        topf.grid_columnconfigure(0, weight=1)
        head = ctk.CTkFrame(body, fg_color=SURFACE, corner_radius=10, border_width=1, border_color=BORDER)
        head.grid(row=1, column=0, rowspan=8, sticky="new", padx=(p, SP), pady=(0, p))
        body.grid_rowconfigure(8, weight=1)
        head.grid_columnconfigure(0, weight=1)
        title = ctk.CTkFrame(topf, fg_color="transparent")
        title.grid(row=0, column=0, sticky="w")
        self.details_title = ctk.CTkLabel(title, text="", font=font(28, "bold"), text_color=TEXT, anchor="w")
        self.back_btn = self.secondary_button(title, "←  Clients", self.close_client, width=104, height=36)
        self.back_btn.pack(side="left", padx=(0, 1.5 * SP))
        self.details_title.pack(side="left")
        self.details_type = ctk.CTkLabel(title, text="", font=font(12, "bold"), text_color=MUTED,
                                         fg_color=PILL_BG, corner_radius=10, height=26)
        self.details_type.pack(side="left", padx=(1.5 * SP, 0))
        head_btns = ctk.CTkFrame(topf, fg_color="transparent")
        head_btns.grid(row=0, column=1, sticky="e")
        self.secondary_button(head_btns, "Open folder", sel(os.startfile), width=110).pack(side="left", padx=(0, SP))
        self.secondary_button(head_btns, "Edit", sel(lambda f: ClientDialog(self, f)), width=80).pack(side="left")
        self.contact = ctk.CTkFrame(head, fg_color="transparent")
        self.contact.grid(row=1, column=0, columnspan=2, sticky="w", padx=2 * SP, pady=(2 * SP, 0))
        self.contact_labels = {}
        for key, label in (("phone", "Phone"), ("email", "Email"), ("dln", "Licence"), ("birth", "Born")):
            cell = ctk.CTkFrame(self.contact, fg_color="transparent")
            cell.grid(row=0, column=len(self.contact_labels), sticky="w", padx=(0, 2 * SP))
            ctk.CTkLabel(cell, text=label, font=font(12), text_color=MUTED, height=18).pack(anchor="w")
            value = ctk.CTkLabel(cell, text="", font=font(14), text_color=TEXT, height=22, cursor="hand2")
            value.pack(anchor="w")
            # a click copies the value (an empty one - "Add…" - opens Edit)
            value.bind("<Button-1>", lambda e, k=key: self._copy_contact(k))
            self.contact_labels[key] = value
        self._contact_copy = {}
        # two lines of two when the panel is narrow (the last one would be cut off)
        head.bind("<Configure>", lambda e: self._wrap_contact(e.width), add="+")
        # details on the quote / DASH that don't match the profile
        self.facts_warn = ctk.CTkLabel(head, text="", font=font(13), text_color=WARN, fg_color=WARN_SOFT,
                                       corner_radius=8, justify="left", anchor="w", wraplength=280, cursor="hand2")
        self.facts_warn.grid(row=2, column=0, columnspan=2, sticky="ew", padx=SP, pady=(1.5 * SP, 0), ipadx=1.5 * SP,
                             ipady=SP)
        self.facts_warn.bind("<Button-1>", lambda e: self.selected and ClientDialog(self, self.selected))
        self.facts_warn.grid_remove()

        # the details to copy: people (household), cars, policy - one click copies a value
        self.card_box = ctk.CTkFrame(head, fg_color=SURFACE_ALT, corner_radius=10)
        self.card_box.grid(row=3, column=0, columnspan=2, sticky="ew", padx=SP, pady=(1.5 * SP, SP))
        self.card_box.grid_columnconfigure(0, weight=1)
        top = ctk.CTkFrame(self.card_box, fg_color="transparent", height=1)
        top.grid(row=0, column=0, sticky="ew", padx=1.5 * SP, pady=(SP, 0))
        self.card_title = ctk.CTkLabel(top, text="Details to copy", font=font(13, "bold"), text_color=TEXT)
        self.card_title.pack(side="left")
        ctk.CTkLabel(top, text="click to copy", font=font(12), text_color=MUTED).pack(side="left", padx=SP)
        self.copy_note = ctk.CTkLabel(top, text="", font=font(13, "bold"), text_color=SUCCESS)
        self.copy_note.pack(side="left", padx=SP)
        self.card_toggle = self.secondary_button(top, "Hide", self._toggle_card, width=64, height=28, font=font(12))
        self.card_toggle.pack(side="right", padx=(SP, 0))
        self.secondary_button(top, "Copy all", self._copy_all, width=90, height=28, font=font(12)).pack(side="right")
        self.card_body = ctk.CTkFrame(self.card_box, fg_color="transparent", height=1)
        self.card_body.grid(row=1, column=0, sticky="ew", padx=1.5 * SP, pady=(0, SP))
        self.card_box.grid_remove()
        self._card = None
        self._card_sig = None
        self._card_groups = []
        self._card_narrow = False
        self._card_folder = None
        self._card_job = None
        head.bind("<Configure>", lambda e: self._wrap_card(e.width), add="+")

        # ---- the three stages: a strip to switch, then the chosen stage's buttons, steps and documents ----
        self.detail_msg = ctk.CTkLabel(body, text="", font=font(13), text_color=SUCCESS,
                                       justify="left", anchor="w", wraplength=520)
        self.detail_msg.grid(row=1, column=1, sticky="w", padx=(0, p), pady=(0, 0))
        strip = self.stage_strip = ctk.CTkFrame(body, fg_color="transparent")
        strip.grid(row=2, column=1, sticky="ew", padx=(0, p), pady=(SP, 0))
        strip.grid_columnconfigure((0, 1, 2), weight=1, uniform="stage")
        self.stage_tabs = []
        for i, (name, sub, _) in enumerate(checklist.STAGES):
            tab = ctk.CTkFrame(strip, fg_color=PILL_BG, corner_radius=10, border_width=2,
                               border_color=PILL_BG, cursor="hand2")
            tab.grid(row=0, column=i, sticky="ew", padx=(0, SP if i < 2 else 0))
            top = ctk.CTkLabel(tab, text=f"{i + 1}   {name}", font=font(16, "bold"), text_color=TEXT, anchor="w",
                               height=24, cursor="hand2")
            tab.grid_columnconfigure(0, weight=1)
            top.grid(row=0, column=0, sticky="w", padx=(2 * SP, 0), pady=(1.25 * SP, 0))
            count = ctk.CTkLabel(tab, text="", font=font(13), text_color=MUTED, height=24, cursor="hand2")
            count.grid(row=0, column=1, sticky="e", padx=(SP, 2 * SP), pady=(1.25 * SP, 0))
            low = ctk.CTkLabel(tab, text=sub, font=font(12), text_color=MUTED, anchor="w", height=18,
                               cursor="hand2")
            low.grid(row=1, column=0, columnspan=2, sticky="w", padx=2 * SP, pady=(0, 1.25 * SP))
            low.grid_remove()               # simpler: name + count only
            top.grid_configure(pady=1.25 * SP)
            count.grid_configure(pady=1.25 * SP)
            for w in (tab, top, count, low):
                w.bind("<Button-1>", lambda e, s=i: self._pick_stage(s))
            self.stage_tabs.append((tab, top, count, low))

        self._build_next_card(body, row=3, padx=(0, p))
        # document pills: ✓ received / amber missing; a click opens the file or starts adding it
        ctk.CTkLabel(head, text="Documents", font=font(14, "bold"), text_color=TEXT, anchor="w") \
            .grid(row=4, column=0, columnspan=2, sticky="w", padx=2 * SP, pady=(SP, 0))
        self.doc_pills = ctk.CTkFrame(head, fg_color="transparent", height=1)
        self.doc_pills.grid(row=5, column=0, columnspan=2, sticky="ew", padx=SP, pady=(SP / 2, SP))
        self._pills, self._pill_files, self._pill_vis, self._pill_sig = {}, {}, {}, None
        self.doc_pills.bind("<Configure>", lambda e: self._layout_pills(e.width), add="+")

        self._sets = {}
        self._use_set("Auto")
        self._pageset("Auto")           # Home / Tenant / Commercial pages are built the first time they are shown
        self._stage, self._stage_picked = 0, False
        self._check_state = {}
        self._steps_open = False          # the full step list is folded away: the next-step card is the guide
        self._details_showing = None

    def _set_key(self, kind):
        """Which page set shows this client type ("Other" has no steps: Auto's pages with the extras hidden)."""
        return kind if kind in KIND_DOCS else "Auto"

    def _use_set(self, key):
        """Point the page attributes at one type's widgets (each type has its own steps and documents)."""
        ps = self._sets.setdefault(key, {"pages": [], "check_rows": {}, "doc_rows": {}, "docs_head": [],
                                         "steps_head": [], "consent_btn": None, "doc_labels": [], "steps_btns": []})
        self.stage_pages, self.check_rows, self.doc_rows = ps["pages"], ps["check_rows"], ps["doc_rows"]
        self.stage_docs_head, self.stage_steps_head = ps["docs_head"], ps["steps_head"]
        self.consent_btn, self.stage_doc_labels = ps["consent_btn"], ps["doc_labels"]
        self._active_set = key
        return ps

    def _stage_tools(self, key, sel):
        email = ("Write email", sel(lambda f: EmailDialog(self, f)))
        consent = ("consent", sel(self.refill))
        quote_ = ("UW call", sel(lambda f: carriers_ui.UwCallPage(self, f)))
        carriers_ = ("Carriers & payments", sel(lambda f: carriers_ui.CarrierInfoPage(self, f)))
        if key == "Auto":
            return [[consent, ("Household", sel(lambda f: household_ui.HouseholdPage(self, f, on_saved=lambda d: self.client_changed(f)))),
                     ("Import DASH", sel(lambda f: ImportDashDialog(self, f))),
                     ("Request MVR", sel(lambda f: MvrDialog(self, f))), email],
                    [("ARS entry", sel(lambda f: ars_ui.ArsEntryPage(self, f))),
                     ("Review quote", sel(lambda f: eligibility_ui.EligibilityDialog(self, f))), quote_, email],
                    [("Policy details", sel(self.accept_quote)), carriers_, email,
                     ("Client record", sel(lambda f: tracker_ui.ClientRecordDialog(self, f)))]]
        if key in ("Home", "Tenant"):
            return [[("Property details" if key == "Home" else "Tenant details", sel(self.open_property)), consent, email],
                    [("Entry sheet", sel(self.open_entry)), ("Review property", sel(self.open_review)), quote_, email],
                    [("Policy details", sel(self.accept_quote)), ("Entry sheet", sel(self.open_entry)), carriers_, email]]
        if key == "Commercial":
            return [[("Commercial details", sel(self.open_property)),
                     ("Fill application", sel(lambda f: commercial_ui.fill_application(self, f))), consent, email],
                    [quote_, carriers_, email],
                    [("Policy details", sel(self.accept_quote)), carriers_, email]]
        return [[consent, email],
                [quote_, email],
                [("Policy details", sel(self.accept_quote)), carriers_, email]]

    def _pageset(self, key):
        """The three stage pages for one client type: buttons, steps and documents. Built once, the first time
        a client of that type is shown."""
        ps = self._sets.get(key)
        if ps and ps["pages"]:
            return ps
        ps = self._use_set(key)
        body, p, sel = self.details_body, 3 * SP, self._sel
        steps = {st[0]: st for st in checklist.steps_for(key)}
        extras = {label: (name, optional) for label, _, name, optional in KIND_DOCS.get(key, [])}
        stage_docs = STAGE_DOCS[key]
        tools = self._stage_tools(key, sel)
        ps["doc_labels"].extend(stage_docs)
        self.stage_doc_labels = ps["doc_labels"]
        for i, (name, _, ids) in enumerate(checklist.stages_for(key)):
            page = ctk.CTkFrame(body, fg_color="transparent")
            page.grid(row=5, column=1, sticky="ew", padx=(0, p), pady=(2 * SP, p))
            page.grid_columnconfigure(0, weight=1)
            page.grid_remove()
            self._visible[page] = False
            ps["pages"].append(page)
            row = ctk.CTkFrame(page, fg_color="transparent")
            row.grid(row=0, column=0, sticky="ew")
            for text, cmd in tools[i]:
                b = self.secondary_button(row, "Fill consent" if text == "consent" else text, cmd, height=38, corner_radius=8,
                                          font=font(14), width=150 if len(text) > 14 else 120)
                b.grid(row=0, column=len(row.winfo_children()) - 1, padx=(0, SP), pady=(0, SP / 2))
                if text == "consent":
                    ps["consent_btn"] = b
            if i < len(checklist.stages_for(key)) and ids:
                sb = self.secondary_button(row, "More details", self._toggle_steps, height=38, corner_radius=8, font=font(14), width=130)
                sb.grid(row=0, column=len(row.winfo_children()) - 1, padx=(0, SP), pady=(0, SP / 2))
                ps["steps_btns"].append(sb)
            row.bind("<Configure>", lambda e, r=row: self._wrap_buttons(r, e.width), add="+")
            head, box = self._list_box(page, row=1, title="Steps")
            ps["steps_head"].append(head)
            for j, sid in enumerate(ids):
                if sid in steps:
                    self._step_row(box, j, steps[sid])
            if stage_docs[i]:
                head, box = self._list_box(page, row=2, title="Documents")
                ps["docs_head"].append(head)
                for j, label in enumerate(stage_docs[i]):
                    self._doc_row(box, j, label, extras, sel)
            else:
                ps["docs_head"].append(None)
        self._use_set(key)
        return ps

    def _update_pills(self, docs, skip, shown):
        here = self.stage_doc_labels[self._stage] if self.stage_doc_labels else ()     # this stage's documents
        for label, files in docs.items():
            b = self._pills.get(label)
            if b is None:
                b = self._pills[label] = ctk.CTkButton(self.doc_pills, text=label, height=40, corner_radius=8,
                                                      font=font(14, "bold"), border_width=0,
                                                      command=lambda l=label: self._pill_click(l))
            self._pill_files[label] = files
            self._pill_vis[label] = (label in here and label not in skip and (shown is None or label in shown))
            (fill, text) = PILL_OK if files else PILL_NO
            self._set(b, text=("✓  " if files else "") + label, fg_color=fill, hover_color=fill, text_color=text)
        for label in self._pills:                                  # not this client's document
            if label not in docs:
                self._pill_vis[label] = False
        self._pill_sig = None
        self._layout_pills(self.doc_pills.winfo_width())

    def _layout_pills(self, width):
        if width < 50:
            return
        shown = [(l, b) for l, b in self._pills.items() if self._pill_vis.get(l)]
        layout, x, r, c = [], 0, 0, 0
        for l, b in shown:
            w = b.winfo_reqwidth() + SP
            if x + w > width - 2 * SP and x:
                r, c, x = r + 1, 0, 0
            layout.append((l, b, r, c))
            x += w
            c += 1
        sig = (tuple((l, r, c) for l, _, r, c in layout), width // 40)
        if sig == self._pill_sig:
            return
        self._pill_sig = sig
        for l, b in self._pills.items():
            if not self._pill_vis.get(l):
                b.grid_remove()
        for l, b, r, c in layout:
            b.grid(row=r, column=c, padx=(0, SP), pady=(0, SP / 2))

    def _pill_click(self, label):
        files = self._pill_files.get(label)
        if files:
            for f in files:
                os.startfile(f)
            return
        r = self.doc_rows.get(label)
        add = r and r["buttons"].get("add")
        if add:
            add.invoke()

    def _toggle_steps(self):
        """Show / fold the full step list (folded by default)."""
        self._steps_open = not self._steps_open
        ps = self._sets.get(self._active_set) or {}
        for h in ps.get("steps_head", []):
            self._show(h.frame, self._steps_open and bool(self._check_state))
        for h in ps.get("docs_head", []):
            if h:
                self._show(h.frame, self._steps_open)
        for b in ps.get("steps_btns", []):
            self._set(b, text="Hide details" if self._steps_open else "More details")

    def _wrap_buttons(self, row, width):
        """A stage's buttons in as many rows as the width needs (the last one used to be cut off in a narrow window)."""
        buttons = [b for b in row.winfo_children() if isinstance(b, ctk.CTkButton)]
        if not buttons or width < 50:
            return
        layout, x, r, c = [], 0, 0, 0
        for b in buttons:
            w = b.winfo_reqwidth() + SP
            if x + w > width and x:
                r, c, x = r + 1, 0, 0
            layout.append((b, r, c))
            x += w
            c += 1
        sig = tuple((id(b), r, c) for b, r, c in layout)
        if getattr(row, "_wrap_sig", None) == sig:
            return
        row._wrap_sig = sig
        for b, r, c in layout:
            b.grid_configure(row=r, column=c)

    def _wrap_contact(self, width):
        cells = [c for c in self.contact.winfo_children() if self._visible.get(c) is not False]
        need = sum(c.winfo_reqwidth() + int(3 * SP * ctk.ScalingTracker.get_widget_scaling(self)) for c in cells)
        two = True
        for i, c in enumerate(cells):
            c.grid_configure(row=i // 2 if two else 0, column=i % 2 if two else i,
                             pady=(SP / 2 if two and i >= 2 else 0, 0))

    # ---------- details to copy ----------
    def _copy_value(self, text, said=None):
        """Copy a value to the clipboard and say so next to the card's title for a moment."""
        text = str(text or "")
        if not text:
            return
        self.clipboard_clear()
        self.clipboard_append(text)
        self.copy_note.configure(text=f"✓ Copied  {said or shorten(' '.join(text.split()), 36)}")
        if self._card_job:
            self.after_cancel(self._card_job)
        self._card_job = self.after(3000, lambda: self.copy_note.configure(text=""))

    def _copy_contact(self, key):
        text = self._contact_copy.get(key)
        if text:
            self._copy_value(text)
        elif self.selected:
            ClientDialog(self, self.selected)

    def _toggle_card(self):
        """Fold the details card to its title bar (and back); remembered for next time."""
        config.update(self.cfg, details_open=not self.cfg.get("details_open", False))
        self._apply_card_open()

    def _apply_card_open(self):
        opened = self.cfg.get("details_open", False)
        self._show(self.card_body, opened)
        self._set(self.card_toggle, text="Hide" if opened else "Show")

    def _copy_all(self):
        if self._card:
            self._copy_value(client_card.as_text(self._card), said="all the details")

    def _render_card(self, folder, card):
        """Draw the details card from the finished reading (rebuilt only when its content changed)."""
        self._card = card
        shown = bool(card) and (len(card["people"]) > 1 or card["cars"] or card["policy"])
        self._set(self.card_title, text="Details to copy" + (f"   -   {self._household_text}" if self._household_text else ""))
        self._show(self.card_box, shown)
        if not shown:
            return
        self._apply_card_open()
        dark = ctk.get_appearance_mode() == "Dark"
        scale = ctk.ScalingTracker.get_widget_scaling(self)
        self._card_folder = folder
        narrow = (self.card_box.master.winfo_width() or 900) < 700
        self._card_narrow = narrow
        sig = (folder, repr(card), dark, scale, narrow)
        if sig == self._card_sig:
            return
        self._card_sig = sig
        pick = lambda pair: pair[1 if dark else 0]  # noqa: E731
        bg, fg, muted = pick(SURFACE_ALT), pick(TEXT), pick(MUTED)
        chip_bg, hover = pick(SURFACE), pick(BORDER)
        px = lambda n: -int(round(n * scale))  # noqa: E731
        f_name, f_note = (FONT, px(14), "bold"), (FONT, px(12))
        f_value = (FONT, px(14))
        for w in self.card_body.winfo_children():
            w.destroy()
        self._card_groups = []
        cur = {"t": None}                 # the table being filled: people, cars and the policy each have their own columns
        row_no = [0]

        def new_table():
            cur["t"] = tk.Frame(self.card_body, bg=bg)
            cur["t"].pack(fill="x", anchor="w")
            row_no[0] = 0
        new_table()

        def chip(parent, text, copy, label=""):
            """A value that copies on click (soft background on hover)."""
            holder = tk.Frame(parent, bg=chip_bg, cursor="hand2", padx=7, pady=2)
            parts = []
            if label:
                parts.append(tk.Label(holder, text=label, font=f_note, bg=chip_bg, fg=muted, cursor="hand2"))
            parts.append(tk.Label(holder, text=text, font=f_value, bg=chip_bg, fg=fg, cursor="hand2"))
            for i, w in enumerate(parts):
                w.pack(side="left", padx=(0, 6) if i < len(parts) - 1 else 0)
            for w in [holder] + parts:
                w.bind("<Button-1>", lambda e, c=copy: self._copy_value(c))
                w.bind("<Enter>", lambda e, ws=[holder] + parts: [x.configure(bg=hover) for x in ws])
                w.bind("<Leave>", lambda e, ws=[holder] + parts: [x.configure(bg=chip_bg) for x in ws])
            return holder

        def name_cell(name, note, below=""):
            cell = tk.Frame(cur["t"], bg=bg)
            line = tk.Frame(cell, bg=bg)
            line.pack(anchor="w")
            tk.Label(line, text=name, font=f_name, bg=bg, fg=fg).pack(side="left")
            if note:
                tk.Label(line, text="  " + note, font=f_note, bg=bg, fg=muted).pack(side="left")
            if below:
                tk.Label(cell, text=below, font=f_note, bg=bg, fg=muted).pack(anchor="w")
            return cell

        def put(name_widget, chips):
            r = row_no[0]
            row_no[0] += 1
            name_widget.grid(row=r, column=0, sticky="w", padx=(0, 16), pady=2)
            for col, w in enumerate(chips, start=1):
                w.grid(row=r, column=col, sticky="w", padx=(0, 10), pady=2)

        def rule():
            tk.Frame(self.card_body, bg=pick(BORDER), height=1).pack(fill="x", pady=3)
            new_table()

        def chip_of(chips, label):
            return next(((shown_text, copy) for lab, shown_text, copy in chips if lab == label), ("", ""))

        narrow = self._card_narrow
        # ---- people: one line each (name, licence #, born); in a narrow panel the relation goes under the name ----
        if len(card["people"]) > 1:
            for p in card["people"]:
                lic, born = chip_of(p["chips"], "Licence"), chip_of(p["chips"], "Born")
                chips = [chip(cur["t"], lic[0], lic[1]) if lic[0] else tk.Label(cur["t"], text="no licence #", font=f_note, bg=bg, fg=muted)]
                if born[0]:
                    chips.append(chip(cur["t"], born[0], born[1], "Born"))
                rel = "main client" if p["main"] else p["relation"]
                put(name_cell(p["name"].title(), "" if narrow else rel, rel if narrow else ""), chips)
        # ---- cars: name (and who drives it) + VIN ----
        if card["cars"]:
            if card["people"][1:]:
                rule()
            for c in card["cars"]:
                text, copy = chip_of(c["chips"], "VIN")
                roles = c["roles"].replace("   ·   ", "\n" if narrow else "  ·  ")
                put(name_cell(c["label"], "", roles), [chip(cur["t"], text, copy, "VIN")] if text else [])
        # ---- policy: its name, then the values (two per line in a narrow panel) ----
        if card["policy"]:
            rule()
            line = tk.Frame(cur["t"], bg=bg)
            line.grid(row=row_no[0], column=0, columnspan=4, sticky="w", pady=2)
            row_no[0] += 1
            tk.Label(line, text=card["policy"]["title"], font=f_name, bg=bg, fg=fg).grid(row=0, column=0, columnspan=4, sticky="w")
            per_row = 2 if narrow else 4
            for i, (label, shown_text, copy) in enumerate(card["policy"]["chips"]):
                chip(line, shown_text, copy, label).grid(row=1 + i // per_row, column=i % per_row, sticky="w",
                                                         padx=(0, 10), pady=(2, 0))

    def _wrap_card(self, width):
        """The card has a narrow layout for a narrow panel: rebuild it when the panel crosses that width."""
        narrow = (width or 900) < 700
        if narrow != self._card_narrow and self._card and self._card_folder is not None:
            self._card_narrow = narrow
            self._card_sig = None
            self._render_card(self._card_folder, self._card)

    def _descale(self, px):
        return int(px / ctk.ScalingTracker.get_widget_scaling(self))

    def _list_box(self, parent, row, title):
        """A heading and a bordered box under it, for a stage's steps or documents: (heading, box)."""
        frame = ctk.CTkFrame(parent, fg_color="transparent")
        frame.grid(row=row, column=0, sticky="ew", pady=(2.5 * SP, 0))
        frame.grid_columnconfigure(0, weight=1)
        head = ctk.CTkLabel(frame, text=title, font=font(14, "bold"), text_color=MUTED, anchor="w", height=22)
        head.grid(row=0, column=0, sticky="w", pady=(0, SP / 2))
        box = ctk.CTkFrame(frame, fg_color=SURFACE_ALT, corner_radius=10, border_width=1, border_color=BORDER)
        box.grid(row=1, column=0, sticky="ew")
        box.grid_columnconfigure(0, weight=1)
        head.frame = frame
        return head, box

    def _step_row(self, box, j, step):
        sid, title, hint, auto, can_na, action = step
        rowf = ctk.CTkFrame(box, fg_color="transparent")
        rowf.grid(row=j, column=0, sticky="ew", padx=2 * SP)
        rowf.grid_columnconfigure(0, weight=1)
        if j:
            ctk.CTkFrame(rowf, fg_color=BORDER, height=1).grid(row=0, column=0, columnspan=2, sticky="ew")
        var = tk.BooleanVar()
        cb = ctk.CTkCheckBox(rowf, text=title, variable=var, font=font(14), text_color=TEXT,
                             text_color_disabled=MUTED, fg_color=SUCCESS, hover_color=SUCCESS,
                             border_color=MUTED, checkbox_width=22, checkbox_height=22,
                             command=lambda s=sid: self.toggle_step(s))
        cb.grid(row=1, column=0, sticky="w", pady=SP)
        tag = ctk.CTkLabel(rowf, text="", font=font(12, "bold"), text_color=MUTED, height=22)
        tag.grid(row=1, column=1, sticky="e")
        note = ctk.CTkLabel(rowf, text="", font=font(13), text_color=WARN, anchor="w", justify="left",
                            wraplength=560, height=18)
        note.grid(row=2, column=0, columnspan=2, sticky="w", padx=(32, 0), pady=(0, SP))
        self.check_rows[sid] = {"var": var, "cb": cb, "note": note, "tag": tag, "auto": auto, "sub": None, "sub_sig": None}
        if sid in ("dash", "mvr"):       # a household: one line per person under the step
            sub = ctk.CTkFrame(rowf, fg_color="transparent", height=1)
            sub.grid(row=3, column=0, columnspan=2, sticky="ew", padx=(32, 0), pady=(0, SP))
            sub.grid_remove()
            self.check_rows[sid]["sub"] = sub

    def _doc_row(self, box, i, label, auto, sel):
        row = ctk.CTkFrame(box, fg_color="transparent")
        row.grid(row=i, column=0, sticky="ew", padx=SP)
        row.grid_columnconfigure(2, weight=1)
        if i:
            ctk.CTkFrame(row, fg_color=BORDER, height=1).grid(row=0, column=0, columnspan=9, sticky="ew", padx=SP)
        dot = ctk.CTkFrame(row, width=10, height=10, corner_radius=5, fg_color=BORDER)
        dot.grid(row=1, column=0, padx=(SP, 1.5 * SP))
        ctk.CTkLabel(row, text=label, font=font(14), text_color=TEXT, anchor="w", height=42) \
            .grid(row=1, column=1, sticky="w")
        status = ctk.CTkLabel(row, text="", font=font(13), anchor="e", height=22)
        status.grid(row=1, column=2, sticky="e", padx=SP)
        rr = {"frame": row, "dot": dot, "status": status, "state": None, "buttons": {}}
        link = dict(font=font(13), fg_color="transparent", hover_color=SURFACE, height=30)
        # only the buttons that make sense for the row's state are shown (see show_details)
        buttons = {"open": ("Open", TEXT, None)}
        if label in auto:
            name, optional = auto[label]
            buttons["add"] = ("Add…", PRIMARY, lambda l=label, n=name: self.add_doc(l, n))
            if optional:
                buttons["na"] = ("Not needed", MUTED, lambda l=label: self.toggle_doc_needed(l))
                buttons["needed"] = ("Needed", MUTED, lambda l=label: self.toggle_doc_needed(l))
        else:
            shortcut = {"Client consent": ("Fill", sel(self.refill)),
                        "DASH report": ("Import", sel(lambda f: ImportDashDialog(self, f))),
                        "MVR": ("Request", sel(lambda f: MvrDialog(self, f)))}.get(label)
            if shortcut:
                buttons["add"] = (shortcut[0], PRIMARY, shortcut[1])
        for col, (key, (text, color, cmd)) in enumerate(buttons.items(), start=3):
            b = ctk.CTkButton(row, text=text, width=max(52, 8 * len(text) + 12), text_color=color,
                              command=cmd, **link)
            b.grid(row=1, column=col, padx=(0, SP / 2))
            b.grid_remove()
            rr["buttons"][key] = b
        self.doc_rows[label] = rr

    def _step_email(self, folder):
        """The email for the next step (documents to sign, down payment, pink slip...)."""
        name = checklist.email_for(self.client_type_of.get(folder, ""), self._next_id)
        EmailDialog(self, folder, template=name)

    def open_property(self, folder):
        if self.client_type_of.get(Path(folder)) == "Commercial":
            commercial_ui.CommercialDetailsPage(self, folder)
        else:
            property_ui.PropertyDetailsPage(self, folder)

    def open_review(self, folder):
        property_ui.PropertyReviewPage(self, folder)

    def open_entry(self, folder):
        property_ui.PropertyEntryPage(self, folder)

    def accept_quote(self, folder):
        def saved(msg):
            self.client_changed(folder)
            self.show_note(folder, msg, SUCCESS)
        policy_ui.AcceptQuotePage(self, folder, on_saved=saved)

    def _pick_stage(self, stage):
        """Another stage's page: drawn from what was read already, nothing is read again."""
        self._stage, self._stage_picked = stage, True
        bundle = self._bundles.get(self.selected) if self.selected else None
        if bundle:
            self._render_details(self.selected, bundle)

    # ---------- next step card (Auto clients) ----------
    def _build_next_card(self, body, row, padx):
        card = self.next_card = ctk.CTkFrame(body, fg_color=PEACH, corner_radius=10, border_width=1, border_color=BORDER)
        card.grid(row=row, column=1, sticky="ew", padx=padx, pady=(SP, 0))
        card.grid_columnconfigure(1, weight=1)
        self.next_accent = ctk.CTkFrame(card, width=5, height=10, fg_color=PRIMARY, corner_radius=3)
        self.next_accent.grid(row=0, column=0, rowspan=4, sticky="ns", padx=(SP, 0), pady=1.5 * SP)
        self.next_accent.grid_remove()
        self.next_kicker = ctk.CTkLabel(card, text="", font=font(40), text_color=PRIMARY, height=56)   # the icon
        self.next_kicker.grid(row=0, column=1, padx=2 * SP, pady=(2 * SP, 0))
        self.next_title = ctk.CTkLabel(card, text="", font=font(22, "bold"), text_color=TEXT, anchor="center",
                                       justify="center", wraplength=620)
        self.next_title.grid(row=1, column=1, padx=2 * SP)
        self.next_hint = ctk.CTkLabel(card, text="", font=font(14), text_color=MUTED, anchor="center", justify="center",
                                      wraplength=620)
        self.next_hint.grid(row=2, column=1, padx=2 * SP, pady=(2, 0))
        # wrap to the card's real width (CTk wraplength is in unscaled pixels)
        card.bind("<Configure>", lambda e: [w.configure(wraplength=max(200, self._descale(e.width) - 6 * SP))
                                            for w in (self.next_title, self.next_hint)], add="+")
        btns = self.next_btns = ctk.CTkFrame(card, fg_color="transparent")
        btns.grid(row=3, column=1, padx=2 * SP, pady=(SP, 2.5 * SP))
        sel = self._sel
        self.next_buttons = {
            "edit": ctk.CTkButton(btns, text="Edit client", command=sel(lambda f: ClientDialog(self, f))),
            "dash": ctk.CTkButton(btns, text="Import DASH", command=sel(lambda f: ImportDashDialog(self, f))),
            "mvr": ctk.CTkButton(btns, text="Request MVR", command=sel(lambda f: MvrDialog(self, f))),
            "review": ctk.CTkButton(btns, text="Review quote", command=sel(lambda f: eligibility_ui.EligibilityDialog(self, f))),
            "uwcall": ctk.CTkButton(btns, text="Log UW call", command=sel(lambda f: carriers_ui.UwCallPage(self, f))),
            "payments": ctk.CTkButton(btns, text="Payment terms",
                                      command=sel(lambda f: carriers_ui.CarrierInfoPage(self, f))),
            "consent": ctk.CTkButton(btns, text="Fill consent", command=sel(self.refill)),
            "property": ctk.CTkButton(btns, text="Property details", command=sel(self.open_property)),
            "capp": ctk.CTkButton(btns, text="Fill application",
                                  command=sel(lambda f: commercial_ui.fill_application(self, f))),
            "preview": ctk.CTkButton(btns, text="Review property", command=sel(self.open_review)),
            "pentry": ctk.CTkButton(btns, text="Entry sheet", command=sel(self.open_entry)),
            "ars": ctk.CTkButton(btns, text="ARS entry", command=sel(lambda f: ars_ui.ArsEntryPage(self, f))),
            "folder": ctk.CTkButton(btns, text="Open folder", command=sel(os.startfile)),
            "email": ctk.CTkButton(btns, text="Write the email", command=sel(self._step_email)),
            "accept": ctk.CTkButton(btns, text="Quote accepted", command=sel(self.accept_quote)),
            "docs": ctk.CTkButton(btns, text="See documents", command=lambda: self._pick_stage(0)),
        }
        for b in self.next_buttons.values():
            b.configure(height=44, width=170, corner_radius=8, font=font(15, "bold"), fg_color=PRIMARY, hover_color=PRIMARY_HOVER)
        self.next_done = self.secondary_button(btns, "Mark done", lambda: self._next_id and self.set_step(self._next_id, "done"),
                                               width=116, height=44, corner_radius=8, font=font(14))
        self.next_na = self.secondary_button(btns, "Not applicable", lambda: self._next_id and self.set_step(self._next_id, "na"),
                                             width=130, height=44, corner_radius=8, font=font(14))
        self._next_id = None

    def _render_stages(self, folder, kind, docs, skip, rows, by_hand, down_hint="", shown=None):
        """Stage strip, next-step card and the chosen stage's steps / documents. Only touches the widgets
        whose content changed, and reads nothing from the disk."""
        auto_client = bool(rows)
        by_id = {st[0]: (st, s, note) for st, s, note in rows}
        waiting_ids = checklist.waiting_for(kind)
        for other, ps in self._sets.items():             # only this type's pages can show
            if other != self._active_set:
                for page in ps["pages"]:
                    self._show(page, False)
        nxt = checklist.next_step(rows, kind)
        self._next_id = nxt[0][0] if nxt else None
        self._check_state = {st[0]: s for st, s, _ in rows}
        self._by_hand = by_hand
        current = checklist.current_stage(rows, kind) if auto_client else (1 if docs.get("Quote (ARS)") else 0)
        if not self._stage_picked:
            self._stage = 2 if current is None else current
        needed = [k for k in docs if k not in skip]
        have = sum(1 for k in needed if docs[k])

        # the strip: each stage's progress; the chosen one is outlined
        self._show(self.stage_strip, True)
        for i, (name, sub, ids) in enumerate(checklist.stages_for(kind)):
            tab, top, count, low = self.stage_tabs[i]
            if auto_client:
                finished = sum(1 for sid in ids if by_id[sid][1] in ("done", "na"))
                complete = finished == len(ids)
                progress = f"{finished}/{len(ids)}"
            else:
                complete, progress = False, ""
            self._set(top, text=f"{'✓' if complete else i + 1}   {name}",
                      text_color=SUCCESS if complete else TEXT if i == current or not auto_client else MUTED)
            self._set(count, text=progress)
            chosen = i == self._stage
            self._set(tab, fg_color=RAISED if chosen else PILL_BG, border_color=PRIMARY if chosen else PILL_BG)
            self._show(self.stage_pages[i], chosen)
            self._show(self.stage_steps_head[i].frame, auto_client and self._steps_open)
            if self.stage_docs_head[i]:
                self._show(self.stage_docs_head[i].frame, self._steps_open)
            head = self.stage_docs_head[i]
            if head:
                labels = [l for l in self.stage_doc_labels[i] if l in docs and l not in skip
                          and (shown is None or l in shown)]
                got = sum(1 for l in labels if docs[l])
                self._set(head, text=f"Documents   {got}/{len(labels)}")

        # next step card: only on the stage it belongs to
        show_card = auto_client and (nxt is None and self._stage == 2 or nxt is not None and self._stage == current)
        self._show(self.next_card, show_card)
        done, total, _ = checklist.summary(rows, kind) if rows else (0, 0, None)
        wanted = []                  # the buttons on the card: [(widget, padx)]
        if show_card and nxt:
            (sid, title, hint, auto, can_na, action), _, note = nxt
            self._set(self.next_card, fg_color=PEACH)
            self._set(self.next_accent, fg_color=PRIMARY)
            self._show(self.next_kicker, False)
            self.next_title.grid_configure(pady=(2.5 * SP, 0))
            self._set(self.next_title, font=font(22, "bold"), text_color=TEXT, text=title)
            warn = bool(note and ("issing" in note or note.startswith(("Refer", "Waiting"))))
            text = (note if warn else "") or ""           # the how-to sentence is gone: only warnings show
            if down_hint:                                # the carrier's own rule, from the notes
                text = (down_hint + "  " + text).strip()
            self._set(self.next_hint, text=text, text_color=WARN)
            self._show(self.next_hint, bool(text))
            if action:
                if action == "property":
                    self._set(self.next_buttons["property"], text={"Tenant": "Tenant details",
                              "Commercial": "Commercial details"}.get(kind, "Property details"))
                wanted.append((self.next_buttons[action], (0, SP)))
            if not auto or sid == "billing":           # billing: N/A by itself, done by hand
                wanted.append((self.next_done, (0, SP)))
            if can_na:
                wanted.append((self.next_na, 0))
            self.next_hint.grid_configure(pady=(2, 0) if wanted else (2, 2.5 * SP))
        elif show_card:
            self._set(self.next_card, fg_color=SUCCESS_BG)
            self._set(self.next_accent, fg_color=SUCCESS)
            # one short line instead of a big card
            self._show(self.next_kicker, False)
            self._show(self.next_hint, False)
            waiting = [by_id[s][0][1] for s in waiting_ids if s in by_id and by_id[s][1] == "todo"]
            missing = len(needed) - have
            self._set(self.next_title, text="✓  Nothing left to do" + (
                f"  ·  waiting for: {', '.join(waiting).lower()}" if waiting else
                f"  ·  {missing} document{'s' if missing > 1 else ''} missing" if missing else ""),
                font=font(16, "bold"), text_color=SUCCESS)
            self.next_title.grid_configure(pady=(2 * SP, SP if missing else 2 * SP))
            if missing:
                wanted.append((self.next_buttons["docs"], 0))
        if wanted != self._next_packed:                   # re-pack the card's buttons only when they change
            for b in list(self.next_buttons.values()) + [self.next_done, self.next_na]:
                b.pack_forget()
            for b, padx in wanted:
                b.pack(side="left", padx=padx)
            self._next_packed = wanted
        self._show(self.next_btns, bool(wanted))          # an empty CTkFrame is 200 px tall

        for sid, (st, state, note) in by_id.items():
            r = self.check_rows[sid]
            ticked = state in ("done", "na")
            if r["var"].get() != ticked:
                r["var"].set(ticked)
            auto_done = bool(st[3]) and ticked and sid not in by_hand
            is_next = sid == self._next_id
            self._set(r["cb"], state="disabled" if auto_done else "normal",
                      font=font(14, "bold") if is_next else font(14),
                      text_color=TEXT if is_next or state == "todo" else MUTED)
            tag = "NEXT" if is_next else "N/A" if state == "na" else \
                "WAITING" if sid in waiting_ids and state == "todo" else ""
            self._set(r["tag"], text=tag, text_color=PRIMARY if is_next else MUTED)
            warn = note if note and "issing" in note and state != "na" and sid != "documents" else ""
            if r["sub"] is not None and self._people_docs:      # the per-person lines say who is missing
                warn = ""
            self._set(r["note"], text=warn)
            self._show(r["note"], bool(warn))
        self._render_people_steps()
        self._update_pills(docs, skip, shown)

    def _render_people_steps(self):
        """A household: under the DASH and MVR steps, one line per person (done / missing), clickable when missing."""
        people = self._people_docs
        for sid, key, opener, verb in (("dash", "dash", lambda f: ImportDashDialog(self, f), "import"),
                                       ("mvr", "mvr", lambda f: MvrDialog(self, f), "request")):
            r = self.check_rows.get(sid)
            if not r or r["sub"] is None:
                continue
            sig = tuple((p["name"], p[key]) for p in people)
            if sig != r["sub_sig"]:
                r["sub_sig"] = sig
                for w in r["sub"].winfo_children():
                    w.destroy()
                for i, p in enumerate(people):
                    ok = p[key]
                    who = p["name"].title() + (f"  ·  {p['relation']}" if p["relation"] and i else "")
                    label = ctk.CTkLabel(r["sub"], text=(f"✓   {who}" if ok else f"○   {who}  -  missing  (click to {verb})"),
                                         font=font(13), text_color=SUCCESS if ok else WARN, anchor="w", height=22,
                                         cursor="" if ok else "hand2")
                    label.pack(anchor="w")
                    if not ok:
                        label.bind("<Button-1>", lambda e: self.selected and opener(self.selected))
            self._show(r["sub"], bool(people))

    # ----- the client page: files are read in a thread, the page is drawn on the window's thread
    def _gather(self, folder, kind):
        """Read everything the client page shows from the client's files. Runs in a thread: no widgets."""
        info = mvr_email.load_client(folder)
        docs = find_docs(folder, kind)
        # fill missing details from the quote / DASH, and flag the ones that don't match
        try:
            filled, warnings = client_facts.apply(folder, docs, info, mvr_email.save_client)
        except Exception:
            filled, warnings = [], []
        data = checklist.load(folder)
        skip = set(data.get("docs_not_needed", [])) if checklist.process(kind) else set()
        by_hand = set()
        rows = checklist.status(folder, kind, docs, info, skip, by_hand=by_hand, data=data)
        needed = _docs_needed(kind, data) if kind in ("Home", "Tenant", "Commercial") else None
        down_hint = ""
        nxt = checklist.next_step(rows, kind)
        if nxt and nxt[0][0] == "down_payment":
            p = records.bound_policy(data) or {}
            rule = policy_ui.down_payment_rule(self.cfg, p.get("insurer", ""))
            if rule:
                saved = records.money(p.get("down_payment"))
                down_hint = f"{p.get('insurer')} down payment: {rule}" + (f" (${saved:,.2f} saved)" if saved else "") + "."
        try:
            modified = folder.stat().st_mtime
        except OSError:
            modified = 0
        return {"info": info, "docs": docs, "skip": skip, "rows": rows, "by_hand": by_hand, "filled": filled,
                "warnings": warnings, "down_hint": down_hint, "modified": modified, "needed": needed,
                "household": household.summary_raw(data),
                "people_docs": checklist.people_docs(folder, docs, data, info),
                "card": client_card.build(folder.name, info, data, format_dln)}

    def _gather_thread(self, folder, kind):
        try:
            bundle = self._gather(folder, kind)
        except Exception:
            bundle = None
        self.ui(self._gathered, folder, bundle)

    def _gathered(self, folder, bundle):
        self._gathering.discard(folder)
        if bundle is not None:
            self._bundles[folder] = bundle
            while len(self._bundles) > 40:
                self._bundles.pop(next(iter(self._bundles)))
            if folder == self._shown_folder and self._details_showing == "body":
                self._render_details(folder, bundle)
        if folder in self._regather:                       # asked for again while reading: once more
            self._regather.discard(folder)
            if folder == self._shown_folder:
                self._start_gather(folder)

    def _start_gather(self, folder):
        if folder in self._gathering:
            self._regather.add(folder)
            return
        self._gathering.add(folder)
        threading.Thread(target=self._gather_thread, args=(folder, self.client_type_of.get(folder, "")),
                         daemon=True).start()

    def _show_loading(self, folder):
        """The files are slow to read (shared drive): hide the previous client's page, say so."""
        if folder == self._shown_folder and folder not in self._bundles and self._loading:
            for w in (self.stage_strip, self.next_card, self.facts_warn, *self.stage_pages):
                self._show(w, False)
            self._set(self.detail_msg, text="Loading…", text_color=MUTED)
            self._show(self.detail_msg, True)

    def show_details(self, folder, fresh=False):
        """Show a client. The page is drawn at once from the last reading of the client's files (if there is
        one); the files are read again in a thread and the page is updated when that is done."""
        self._layout_clients(bool(folder and folder in self.client_type_of))
        if not folder or folder not in self.client_type_of:
            self._shown_folder, self._shown_stamp = None, None
            if self._details_showing != "empty":
                self.details_body.grid_forget()
                self.details_empty.grid(row=0, column=0, sticky="nsew", padx=2, pady=2)
                self._details_showing = "empty"
            return
        if self._details_showing != "body":
            self.details_empty.grid_forget()
            self.details_body.grid(row=0, column=0, sticky="nsew", padx=2, pady=2)
            self._details_showing = "body"
        first = self._shown_folder != folder
        if first:                                             # another client: stages back to default
            self._shown_folder = folder
            self._stage_picked = False
            kind = self.client_type_of.get(folder, "")
            self._set(self.details_title, text=shorten(folder.name, 34))
            self._set(self.details_type, text=f"  {kind}  " if kind else "")
        bundle = None if fresh else self._bundles.get(folder)
        self._loading = False
        if bundle:
            self._render_details(folder, bundle)
        elif first:                                           # nothing to show yet: say so if it takes a moment
            self._loading = True
            self.after(120, lambda: self._show_loading(folder))
        self._start_gather(folder)

    def _render_details(self, folder, b):
        """Draw the client page from a reading of the client's files. Reads nothing from the disk."""
        self._loading = False
        self._shown_stamp = (folder, b["modified"])
        kind = self.client_type_of.get(folder, "")
        key = self._set_key(kind)
        if key not in self._sets or not self._sets[key]["pages"]:
            self._pageset(key)                          # first client of this type: build its pages
        self._use_set(key)
        self._set(self.details_title, text=shorten(folder.name, 34))
        self._set(self.details_type, text=f"  {kind}  " if kind else "")
        info, docs, skip, warnings = b["info"], b["docs"], b["skip"], b["warnings"]
        if b["filled"]:
            self.note = (folder, "✓ Filled from the documents: " + ", ".join(b["filled"]), SUCCESS)
            b["filled"] = []                                  # said once
            self._row_cache.pop(folder, None)
            self.refresh_soon(100)           # the list line ("no phone / email") follows
        hidden = {"dln": True, "birth": True}    # licence / birth: in "Details to copy" and Edit
        for key, label in self.contact_labels.items():
            value = info.get(key) or ""
            self._contact_copy[key] = (client_card.mdy(value) if key == "birth" else value)   # what a click copies
            if key == "birth" and value:
                value = format_birth(value)
            self._set(label, text=value or "Add…", text_color=TEXT if value else PRIMARY)
            self._show(label.master, not hidden.get(key, False))
        self._wrap_contact(self.contact.master.winfo_width())
        self.after(60, lambda: self._wrap_contact(self.contact.master.winfo_width()))   # once the new texts are measured
        self._household_text = b.get("household") or ""
        self._render_card(folder, b.get("card"))
        self._set(self.facts_warn, text="⚠  Doesn't match the documents - click to edit\n"
                                        + "\n".join("•  " + w for w in warnings))
        self._show(self.facts_warn, bool(warnings))

        needed = b.get("needed")
        shown = None if needed is None else {l for l in docs if l not in CONDITIONAL_DOCS or l in needed or docs[l]}
        for label, r in self.doc_rows.items():
            if label not in docs or (shown is not None and label not in shown):   # not this client's / not needed
                self._show(r["frame"], False)
                continue
            self._show(r["frame"], True)
            files = docs[label]
            if files:
                status, color, dot = (f"{len(files)} files" if len(files) > 1 else
                                      shorten(files[-1].name, 30) if label in dict(base_docs(kind)) else "Received"), \
                                     MUTED, SUCCESS
            elif label in skip:
                status, color, dot = "Not needed", MUTED, BORDER
            else:
                status, color, dot = "Missing", WARN, WARN
            state = (status, tuple(f.name for f in files), label in skip)
            if r["state"] != state:  # only touch widgets whose content changed
                r["dot"].configure(fg_color=dot)
                r["status"].configure(text=status, text_color=color)
                show = {"open"} if files else {"needed"} if label in skip else {"add", "na"}
                for key, btn in r["buttons"].items():
                    btn.grid() if key in show else btn.grid_remove()
                r["buttons"]["open"].configure(command=lambda fs=files: [os.startfile(f) for f in fs])
                r["state"] = state
        self._people_docs = b.get("people_docs") or []
        self._render_stages(folder, kind, docs, skip, b["rows"], b["by_hand"], b["down_hint"], shown)
        # the consent needs only the client's name: fill it any time, DASH or not
        self._set(self.consent_btn, text="Refill consent" if docs["Client consent"] else "Fill consent")
        note = self.note[1:] if self.note and self.note[0] == folder else ("", SUCCESS)
        self._set(self.detail_msg, text=note[0], text_color=note[1])
        self._show(self.detail_msg, bool(note[0]))

    def toggle_step(self, sid):
        """Tick a step, or untick one the broker ticked (or marked N/A)."""
        state = self._check_state.get(sid, "todo")
        self.set_step(sid, "done" if state == "todo" else None)

    def set_step(self, sid, state):
        if not self.selected:
            return
        try:
            checklist.set_tick(self.selected, sid, state)
        except OSError as e:
            self.show_note(self.selected, f"Could not save the checklist: {e}", DANGER)
        self.client_changed(self.selected)

    def add_doc(self, label, name):
        """Copy the chosen photos / PDFs into the client folder under a name the app recognises."""
        folder = self.selected
        if not folder:
            return
        paths = filedialog.askopenfilenames(parent=self, title=f"{label} for {folder.name}",
                                            initialdir=str(dash_import.downloads_dir()),
                                            filetypes=[("Photos and documents", DOC_FILES), ("All files", "*.*")])
        if not paths:
            return
        import shutil
        saved = []
        for src in map(Path, paths):
            dest = folder / f"{name} - {folder.name}{src.suffix.lower()}"
            n = 2
            while dest.exists():
                dest = folder / f"{name} - {folder.name} ({n}){src.suffix.lower()}"
                n += 1
            try:
                shutil.copy2(src, dest)
                saved.append(dest.name)
            except OSError as e:
                self.show_note(folder, f"Could not copy {src.name}: {e}", DANGER)
                return
        if label in records.docs_not_needed(folder):
            records.set_doc_needed(folder, label, True)
        self.client_changed(folder)
        self.show_note(folder, f"✓ {label} saved: " + ", ".join(saved), SUCCESS)

    def toggle_doc_needed(self, label):
        folder = self.selected
        if not folder:
            return
        try:
            records.set_doc_needed(folder, label, label in records.docs_not_needed(folder))
        except OSError as e:
            self.show_note(folder, f"Could not save: {e}", DANGER)
            return
        self.client_changed(folder)

    def refill(self, folder, prefix=""):
        had = bool(find_docs(folder)["Client consent"])
        try:
            _, drivers = fill(folder, template=self.cfg["consent_template"])
        except Exception as e:
            self.show_note(folder, f"{prefix}Could not fill the consent: {e}", DANGER)
            return
        self.client_changed(folder)
        self.select(folder)
        names = "\n".join(n for n, _ in drivers)
        self.show_note(folder, f"{prefix}✓ Consent {'refilled' if had else 'filled'} for:\n{names}", SUCCESS)

    def show_note(self, folder, text, color):
        """Result message under the actions; survives list refreshes."""
        self.note = (folder, text, color)
        if self.selected == folder:
            self.detail_msg.configure(text=text, text_color=color)


def ensure_desktop_shortcut():
    """Packaged exe only: add a desktop shortcut the first time it runs."""
    if not getattr(sys, "frozen", False):
        return
    try:
        import win32com.client
        shell = win32com.client.Dispatch("WScript.Shell")
        lnk = Path(shell.SpecialFolders("Desktop")) / "Client Intake.lnk"
        if lnk.exists():
            return
        sc = shell.CreateShortcut(str(lnk))
        sc.TargetPath = sys.executable
        sc.WorkingDirectory = str(Path(sys.executable).parent)
        sc.IconLocation = sys.executable
        sc.Save()
    except Exception:
        pass  # a missing shortcut must never stop the app


def selftest():
    """`ClientIntake.exe --selftest`: check PDF and email features without the UI or settings.

    Writes the result to %TEMP%\\ClientIntake-selftest.txt.
    """
    import tempfile
    import traceback
    from fill_consent import read_consent
    lines = []
    try:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "TEST CLIENT"
            folder.mkdir()
            out, _ = fill(folder, "A12345678901234")
            lines.append(f"consent: {read_consent(out)}")
            msg = mvr_email.build_signature({"sig_name": "Test"})
            lines.append(f"signature: {len(msg)} chars")
            eml_body = mvr_email.build_body_html("TEST", "CLIENT", "A1234-56789-01234", "", "")
            lines.append(f"email body: {len(eml_body)} chars")
            lines.append(f"downloads: {dash_import.downloads_dir()}")
            for arg in sys.argv[2:]:  # optional DASH report(s) to read
                lines.append(f"dash {Path(arg).name}: {read_dash(Path(arg))}")
        lines.append(f"logo: {(mvr_email.TEMPLATES / 'logo.png').exists()}")
        lines.append(f"version: {__version__}")
        lines.append("OK")
    except Exception:
        lines.append(traceback.format_exc())
    Path(tempfile.gettempdir(), "ClientIntake-selftest.txt").write_text("\n".join(lines), encoding="utf-8")


def run_finish_update(install, old_pid):
    """Small 'Updating…' window while the new version replaces the old files."""
    win = ctk.CTk()
    win.title("Client Intake")
    win.geometry("360x120")
    win.resizable(False, False)
    ctk.CTkLabel(win, text=f"Updating Client Intake to v{__version__}…", font=font(15, "bold")).pack(pady=(28, 6))
    ctk.CTkLabel(win, text="It will reopen by itself in a few seconds.", font=font(12),
                 text_color=MUTED).pack()

    def work():
        try:
            updater.finish_update(install, old_pid)
        finally:
            win.after(0, win.destroy)

    win.after(300, lambda: threading.Thread(target=work, daemon=True).start())
    win.mainloop()


if __name__ == "__main__":
    os.chdir(Path(__file__).parent)
    sys.setswitchinterval(0.002)      # the thread reading a PDF hands over to the window more often
    if "--selftest" in sys.argv:
        selftest()
        sys.exit(0)
    if "--finish-update" in sys.argv:          # started by the previous version
        i = sys.argv.index("--finish-update")
        run_finish_update(sys.argv[i + 1], sys.argv[i + 2])
        sys.exit(0)
    if "--update-from" in sys.argv:            # install a downloaded zip by hand / for testing
        zip_file = Path(sys.argv[sys.argv.index("--update-from") + 1]).resolve()
        updater.download_and_install({"version": "from file", "url": zip_file.as_uri()})
        sys.exit(0)
    ensure_desktop_shortcut()
    App().mainloop()
