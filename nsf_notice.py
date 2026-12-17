"""Reads an insurer's NSF (non-sufficient funds) notice PDF in the client folder, so the NSF email to the
client is filled in without retyping. Written from Economical's "Billing Notification"; another insurer's
wording fills what it can and the rest is typed. Reads PDFs: call it from a thread."""
import os
import re
from pathlib import Path

KEYS = ("insurer", "policy_number", "payment_amount", "missed_date", "nsf_fee", "retry_date")
_DATE = r"((?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+\d{4})"
_MONEY = r"(\$\s*[\d,]+\.\d{2})"


def _first_page(path):
    import pypdfium2
    doc = pypdfium2.PdfDocument(str(path))
    try:
        return doc[0].get_textpage().get_text_range()
    finally:
        doc.close()


def parse(text):
    """{key: value} from the notice's text, or {} when it isn't an NSF notice."""
    t = " ".join((text or "").replace("’", "'").split())
    low = t.lower()
    if not ("non-sufficient funds" in low or "insufficient funds" in low) or \
            not any(w in low for w in ("go through", "another withdrawal", "returned", "special withdrawal", "not honoured")):
        return {}

    def find(pattern):
        m = re.search(pattern, t, re.I)
        return " ".join(m.group(1).split()) if m else ""

    money = lambda v: v.replace(" ", "")
    out = {
        "policy_number": find(r"policy\s*(?:number|#)?\s*:?\s*#?\s*([A-Z]{0,3}\d{5,}[\w-]*)"),
        "payment_amount": money(find(r"payment of\s*" + _MONEY) or find(_MONEY + r"\s*payment")),
        "missed_date": find(r"payment of\s*\$\s*[\d,.]+\s*on\s*" + _DATE),
        "nsf_fee": money(find(_MONEY + r"\s*NSF fee") or find(r"NSF fee of\s*" + _MONEY)),
        "retry_date": find(r"another withdrawal.{0,80}?\bon\s+" + _DATE),     # not the "Special Withdrawal Notice" heading
        "insurer": find(r"Thank you,?\s*((?:[A-Z][\w&'.-]*\s+){0,3}Insurance(?:\s+Company)?)"),
    }
    return {k: v for k, v in out.items() if v}


def find(folder):
    """(path, values) of the newest NSF notice in the folder, else (None, {}). Files with "nsf" in the name
    are tried first, then the newest other PDFs."""
    with os.scandir(folder) as entries:
        pdfs = [(("nsf" not in e.name.lower()), -e.stat().st_mtime, e.path) for e in entries
                if e.is_file() and e.name.lower().endswith(".pdf")]
    for _, _, path in sorted(pdfs)[:12]:
        try:
            values = parse(_first_page(path))
        except Exception:
            continue          # a locked or damaged PDF: try the next one
        if values:
            return Path(path), values
    return None, {}
