"""Company updates learned from the broker's OWN work emails (carrier bulletins, regulation changes, head-office notes).

Privacy rules (the app is used by the whole company, each broker on their own computer):
- Only the signed-in broker's own mailbox is ever opened (the default Outlook store of this Windows user, never a
  shared or someone else's mailbox), and only ONE folder the broker chose, or .eml / .txt files they dropped in a
  folder, or text they pasted. Read-only: nothing is moved, marked read, deleted or sent.
- What is kept is a short summary + a 700-character excerpt, in %APPDATA%\\ClientIntake\\company_updates.json on this
  computer. Never in the repo, never on the shared drive, never uploaded. (No online / paid AI: emails are sorted by
  keyword and carrier name.)
Classic Outlook is needed to read a folder (New Outlook has no automation); with New Outlook, drop .eml files instead.
"""
import datetime
import email
import email.policy
import email.utils
import hashlib
import json
import os
import re
import uuid
from pathlib import Path

FILE = Path(os.environ.get("APPDATA", Path.home())) / "ClientIntake" / "company_updates.json"
EXCERPT = 700

CATEGORIES = {
    "Regulation": ("fsra", "ribo", "regulation", "regulatory", "bulletin", "superintendent", "compliance", "legislation",
                   "legislative", "ministry of finance", "rate filing", "licensing", "cpd ", "continuing education",
                   "statutory", "ab reform", "bill 2", "bill 1", "amendment to", "fair treatment", "privacy"),
    "Carrier": ("underwriting", "appetite", "rate change", "rate increase", "rate decrease", "no longer", "will not accept",
                "discontinu", "guideline", "new program", "opcf", "endorsement", "new form", "portal", "commission",
                "pricing", "surcharge", "ratebook", "binding authority", "moratorium", "now accepting", "restriction"),
    "Internal": ("wellcare", "head office", "branch", "procedure", "process", "reminder", "training", "please note",
                 "going forward", "effective immediately", "checklist", "policy change", "new requirement", "all brokers"),
}
CARRIERS = ("Intact", "Jevco", "Echelon", "Aviva", "Economical", "Definity", "Wawanesa", "Pembridge", "Travelers",
            "Co-operators", "Gore Mutual", "Coachman", "Belair", "Optimum", "Northbridge", "Kingsway",
            "Security National", "Dominion", "Desjardins", "Allstate", "Aviva Traders", "Sonnet", "Gore")
TOPICS = {
    "Auto": ("auto", "vehicle", "opcf", "driver", "mvr", "dash", "g1", "g2", "collision", "licence", "license"),
    "Home": ("home", "habitational", "dwelling", "homeowner", "property", "water", "sewer", "roof", "knob", "aluminum wiring"),
    "Tenant": ("tenant", "renter", "condo"),
    "Commercial": ("commercial", "cgl", "business", "liability", "contractor", "restaurant", "fleet"),
    "Ride sharing": ("uber", "lyft", "turo", "ride shar", "car shar", "delivery"),
    "Rates": ("rate", "premium", "pricing", "surcharge", "discount"),
    "Billing": ("payment", "nsf", "billing", "invoice", "pac", "down payment", "cancel"),
    "Claims": ("claim", "loss", "dcpd", "accident benefit", "ab "),
    "Licensing": ("ribo", "fsra", "licen", "cpd", "e&o", "errors and omissions"),
}
_MONTH = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
_DATE = re.compile(r"(?:effective|starting|as of|beginning|on or after)\s*(?:date)?:?\s*(" + _MONTH + r"\.?\s+\d{1,2},?\s+\d{4}|\d{4}-\d{2}-\d{2}|\d{1,2}\s+" + _MONTH + r"\.?,?\s+\d{4})", re.I)
_NOISE = re.compile(r"^(from|sent|to|cc|subject|date):\s", re.I)
_SIGN = re.compile(r"^(--+|best regards|kind regards|regards|thanks|thank you|sincerely|sent from)\b", re.I)


# ---------- storage ----------
def load():
    try:
        data = json.loads(FILE.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        data = {}
    data.setdefault("items", [])
    return data


def _save(data):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_name(f".{FILE.name}.{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, FILE)


def unreviewed_count():
    return sum(1 for i in load()["items"] if not i.get("reviewed") and i.get("category") != "Other")


def set_reviewed(item_id, value=True):
    data = load()
    for i in data["items"]:
        if i["id"] == item_id:
            i["reviewed"] = value
    _save(data)


def forget(item_id):
    data = load()
    data["items"] = [i for i in data["items"] if i["id"] != item_id]
    _save(data)


# ---------- reading an email's text ----------
def _clean(body):
    """The new part of an email: no quoted replies, headers or signature."""
    lines = []
    for raw in (body or "").replace("\r", "").split("\n"):
        line = raw.strip()
        if line.startswith(">") or _NOISE.match(line) and lines:
            if lines:
                break
            continue
        if _SIGN.match(line) and lines:
            break
        if line:
            lines.append(line)
    return re.sub(r"\s+", " ", " ".join(lines)).strip()


def _html_text(html):
    html = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
    html = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</li>", "\n", html)
    text = re.sub(r"<[^>]+>", " ", html)
    for a, b in (("&nbsp;", " "), ("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"), ("&#39;", "'"), ("&quot;", '"')):
        text = text.replace(a, b)
    return re.sub(r"[ \t]+", " ", text)


def _summary(text, limit=320):
    out = ""
    for s in re.split(r"(?<=[.!?])\s+", text):
        if len(s) < 25:
            continue
        if len(out) + len(s) > limit and out:
            break
        out += (" " if out else "") + s
    return (out or text)[:limit].strip()


def _carrier_names(cfg):
    names = list(CARRIERS)
    try:
        import carriers
        for name, c in carriers.load(cfg).get("carriers", {}).items():
            names.append(name)
            names.extend(a for a in c.get("aliases", []) if len(a) > 3)
    except Exception:
        pass
    return names


def classify(subject, body, cfg=None):
    """Offline sorting: category, carriers named, topics, effective date and a short summary."""
    text = f"{subject}\n{body}"
    low = text.lower()
    scores = {c: sum(low.count(w) for w in words) for c, words in CATEGORIES.items()}
    category = max(scores, key=scores.get) if any(scores.values()) else "Other"
    found = []
    for n in _carrier_names(cfg or {}):
        if re.search(r"\b" + re.escape(n.lower()) + r"\b", low) and not any(n.lower() in f.lower() or f.lower() in n.lower() for f in found):
            found.append(n)
    topics = [t for t, words in TOPICS.items() if sum(1 for w in words if w in low) >= 2 or any(w in subject.lower() for w in words if len(w) > 3)]
    m = _DATE.search(text)
    effective = m.group(1) if m else ""
    clean = _clean(body)
    return {"category": category, "carriers": found[:4], "topics": topics[:4], "effective": effective,
            "summary": _summary(clean), "excerpt": clean[:EXCERPT]}


def _make_item(uid, subject, sender, when, body, source, cfg):
    item = {"id": hashlib.sha1(uid.encode("utf-8", "replace")).hexdigest()[:16], "subject": (subject or "(no subject)").strip()[:200],
            "sender": (sender or "")[:80], "date": when, "source": source, "reviewed": False}
    item.update(classify(subject or "", body or "", cfg))
    return item


def _merge(new_items):
    data = load()
    have = {i["id"] for i in data["items"]}
    added = [i for i in new_items if i["id"] not in have]
    data["items"] = sorted(data["items"] + added, key=lambda i: i.get("date", ""), reverse=True)[:1500]
    data["last_sync"] = datetime.datetime.now().isoformat(timespec="minutes")
    _save(data)
    return len(added)


# ---------- sources ----------
class OutlookNotReady(Exception):
    pass


_NEW_OUTLOOK = ("Reading a mailbox folder needs Classic Outlook (New Outlook has no automation). "
                "With New Outlook, drag the update emails to a folder on your computer (they save as .eml files) "
                "and choose that folder here instead.")


def _namespace(launch):
    try:
        import win32com.client
        app = win32com.client.Dispatch("Outlook.Application") if launch else win32com.client.GetActiveObject("Outlook.Application")
        return app.GetNamespace("MAPI")
    except Exception as e:
        raise OutlookNotReady(_NEW_OUTLOOK if launch else "Outlook is not open.") from e


def _own_root(ns):
    """The root of THIS user's own default mailbox (not shared mailboxes, not other accounts)."""
    return ns.GetDefaultFolder(6).Parent      # 6 = Inbox; its parent is the mailbox root


def list_folders(max_depth=3):
    """['Inbox', 'Inbox\\Updates', ...] in the user's own mailbox."""
    import pythoncom
    pythoncom.CoInitialize()
    try:
        root = _own_root(_namespace(True))
        out = []

        def walk(folder, prefix, depth):
            for f in folder.Folders:
                path = prefix + f.Name
                out.append(path)
                if depth < max_depth:
                    walk(f, path + "\\", depth + 1)
        walk(root, "", 1)
        return out
    finally:
        pythoncom.CoUninitialize()


def read_outlook(cfg, folder_path, days=120, limit=300, launch=False):
    """Items of one folder of the user's own mailbox (read-only). Returns the number of NEW updates saved."""
    import pythoncom
    pythoncom.CoInitialize()
    try:
        ns = _namespace(launch)
        folder = _own_root(ns)
        for part in [p for p in folder_path.split("\\") if p]:
            folder = folder.Folders[part]
        items = folder.Items
        items.Sort("[ReceivedTime]", True)
        cutoff = datetime.datetime.now() - datetime.timedelta(days=days)
        found = []
        for n, item in enumerate(items):
            if n >= limit:
                break
            try:
                if item.Class != 43:                    # mail items only
                    continue
                received = item.ReceivedTime
                when = datetime.datetime(received.year, received.month, received.day, received.hour, received.minute)
                if when < cutoff:
                    break
                found.append(_make_item("outlook:" + str(item.EntryID), item.Subject, item.SenderName,
                                        when.isoformat(timespec="minutes"), item.Body or "", "Outlook", cfg))
            except Exception:
                continue                                 # one unreadable item must not stop the rest
        return _merge(found)
    finally:
        pythoncom.CoUninitialize()


def read_files(cfg, folder, limit=300):
    """.eml and .txt files in a folder the broker chose (the first line of a .txt is the subject)."""
    found = []
    folder = Path(folder)
    if not folder.is_dir():
        raise OSError("That folder is not available.")
    files = sorted((p for p in folder.iterdir() if p.suffix.lower() in (".eml", ".txt")),
                   key=lambda p: p.stat().st_mtime, reverse=True)[:limit]
    return read_paths(cfg, files)


def read_paths(cfg, files):
    """Read these .eml / .txt files (picked one by one, or from the chosen folder). Returns the number of new updates."""
    found = []
    for p in map(Path, files):
        try:
            when = datetime.datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="minutes")
            if p.suffix.lower() == ".eml":
                msg = email.message_from_binary_file(open(p, "rb"), policy=email.policy.default)
                part = msg.get_body(("plain", "html"))
                body = part.get_content() if part else ""
                if part is not None and part.get_content_type() == "text/html":
                    body = _html_text(body)
                if msg["date"]:
                    try:
                        when = email.utils.parsedate_to_datetime(str(msg["date"])).replace(tzinfo=None).isoformat(timespec="minutes")
                    except (TypeError, ValueError):
                        pass
                found.append(_make_item("file:" + str(p), str(msg["subject"] or p.stem), str(msg["from"] or ""), when, body, "File", cfg))
            else:
                text = p.read_text(encoding="utf-8-sig", errors="replace")
                subject, _, body = text.partition("\n")
                found.append(_make_item("file:" + str(p), subject or p.stem, "", when, body, "File", cfg))
        except Exception:
            continue
    return _merge(found)


RULES_NOTE = "43 Company updates - rules learned.md"


def _notes_file(cfg):
    import notes_search
    return Path(notes_search.notes_dir(cfg)) / RULES_NOTE


def apply_rule(item_id, cfg):
    """The broker confirmed this update is a rule to follow: mark it (quote Review shows it as a warning) and add it
    to the Rules notes (a note in the broker's own notes folder, never the repo), so Rules search finds it."""
    data = load()
    item = next((i for i in data["items"] if i["id"] == item_id), None)
    if not item:
        return ""
    item["applied"] = True
    item["reviewed"] = True
    item["applied_on"] = datetime.date.today().isoformat()
    _save(data)
    path = _notes_file(cfg)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        text = path.read_text(encoding="utf-8-sig") if path.exists() else \
            "# Company updates - rules learned\n\nRules from the broker's own emails (insurers, head office, regulators), confirmed in the app.\n"
        marker = f"- Update id: {item_id}"
        if marker not in text:
            lines = [f"\n## {item['subject'][:110]}", f"- Source: {', '.join(item.get('carriers') or []) or item.get('category', '')} ({item.get('category', '')}), email of {str(item.get('date', ''))[:10]}"]
            if item.get("effective"):
                lines.append(f"- Effective: {item['effective']}")
            if item.get("topics"):
                lines.append(f"- Topics: {', '.join(item['topics'])}")
            lines.append(f"- What it says: {item.get('summary', '').replace(chr(10), ' ')}")
            lines.append(f"- Confirmed in the app: {item['applied_on']}")
            lines.append(marker)
            text = text.rstrip("\n") + "\n" + "\n".join(lines) + "\n"
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, path)
    except OSError:
        return "Marked as a rule in the app, but the notes folder could not be written."
    return "Applied: quote reviews now warn about it, and Rules search can find it."


def unapply_rule(item_id):
    data = load()
    for i in data["items"]:
        if i["id"] == item_id:
            i["applied"] = False
    _save(data)


def add_pasted(cfg, text):
    text = (text or "").strip()
    if not text:
        return 0
    subject, _, body = text.partition("\n")
    now = datetime.datetime.now().isoformat(timespec="minutes")
    return _merge([_make_item("paste:" + text[:200] + now, subject, "", now, body or subject, "Pasted", cfg)])


def sync(cfg, launch=False):
    """Read every source the broker set up. Returns (new updates, message)."""
    new, problems = 0, []
    folder, files = cfg.get("updates_folder"), cfg.get("updates_files_dir")
    if not folder and not files:
        return 0, "No source chosen yet."
    if folder:
        try:
            new += read_outlook(cfg, folder, launch=launch)
        except OutlookNotReady as e:
            problems.append(str(e))
        except Exception as e:
            problems.append(f"Outlook folder '{folder}' could not be read ({e.__class__.__name__}).")
    if files:
        try:
            new += read_files(cfg, files)
        except Exception as e:
            problems.append(str(e))
    return new, " ".join(problems)


# ---------- using what was learned ----------
def for_review(carriers=(), topics=(), days=240, limit=4):
    """Recent updates about these carriers / topics (not marked as dealt with and hidden), newest first."""
    cutoff = (datetime.datetime.now() - datetime.timedelta(days=days)).isoformat(timespec="minutes")
    wanted_c = {c.lower() for c in carriers}
    wanted_t = {t.lower() for t in topics}
    out = []
    for i in load()["items"]:
        if i.get("category") == "Other" or i.get("date", "") < cutoff or i.get("hidden"):
            continue
        by_carrier = any(any(w in c.lower() or c.lower() in w for w in wanted_c) for c in i.get("carriers", []))
        by_topic = bool(wanted_t & {t.lower() for t in i.get("topics", [])}) and i["category"] == "Regulation"
        if by_carrier or by_topic:
            out.append(i)
    out.sort(key=lambda i: not i.get("applied"))      # confirmed rules first
    return out[:limit]


def comment(item):
    """One line for a review page: 'Aug 4 - Intact: <subject> (effective ...)'."""
    try:
        d = datetime.datetime.fromisoformat(item["date"]).strftime("%b %d")
    except (KeyError, ValueError):
        d = ""
    who = ", ".join(item.get("carriers", [])) or item.get("category", "")
    eff = f" - effective {item['effective']}" if item.get("effective") and item["effective"] not in item["subject"] else ""
    subject = item["subject"]
    if subject.lower().startswith(who.lower() + ":"):
        subject = subject[len(who) + 1:].strip()
    return f"{d} · {who}: {subject}{eff}"
