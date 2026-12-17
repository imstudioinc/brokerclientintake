"""Reads an insurer's NSF (non-sufficient funds) notice PDF in the client folder, so the NSF email to the
client is filled in without retyping. Written from Economical's "Billing Notification"; another insurer's
wording fills what it can and the rest is typed. Reads PDFs: call it from a thread."""
import os
import re
from pathlib import Path

KEYS = ("insurer", "policy_number", "payment_amount", "missed_date", "nsf_fee", "retry_date")
_MONTH = r"(?:Jan(?:uary|\.)?|Feb(?:ruary|\.)?|Mar(?:ch|\.)?|Apr(?:il|\.)?|May|June?|July?|Aug(?:ust|\.)?|" \
         r"Sep(?:t(?:ember|\.)?|\.)?|Oct(?:ober|\.)?|Nov(?:ember|\.)?|Dec(?:ember|\.)?)"
_DATE = r"(" + _MONTH + r"\s+\d{1,2},?\s+\d{4}|\d{4}-\d{2}-\d{2})"
_MONEY = r"(\$\s*\d[\d,]*(?:\.\d{2})?)"


def _first_page(path):
    import pypdfium2
    doc = pypdfium2.PdfDocument(str(path))
    try:
        return doc[0].get_textpage().get_text_range()
    finally:
        doc.close()


def parse(text, picked=False):
    """{key: value} from the notice's text, or {} when it isn't an NSF notice.
    `picked`: the broker chose this file as the notice, so any mention of NSF is enough."""
    t = " ".join((text or "").replace("’", "'").split())
    low = t.lower()
    nsf = "non-sufficient funds" in low or "insufficient funds" in low or (picked and re.search(r"\bnsf\b", low))
    if not nsf or not (picked or any(w in low for w in ("go through", "another withdrawal", "returned",
                                                        "special withdrawal", "not honoured"))):
        return {}

    def find(pattern):
        m = re.search(pattern, t, re.I)
        return " ".join(m.group(1).split()) if m else ""

    money = lambda v: v.replace(" ", "")
    out = {
        "policy_number": find(r"policy\s*(?:number|#)?\s*:?\s*#?\s*([A-Z]{0,3}\d{5,}[\w-]*)"),
        "payment_amount": money(find(r"(?:payment|withdrawal|premium)(?: amount)?(?: of| for|:)\s*" + _MONEY)
                                or find(_MONEY + r"\s*(?:payment|withdrawal)")
                                or find(r"(?<!fee )(?<!charge )amount(?: of|:)?\s*" + _MONEY)),
        "missed_date": find(r"payment of\s*\$\s*[\d,.]+\s*on\s*" + _DATE),
        "nsf_fee": money(find(_MONEY + r"\s*(?:NSF|non-sufficient funds)\s*(?:service )?(?:fee|charge)")
                         or find(r"(?:NSF|non-sufficient funds)\)?\s*(?:service )?(?:fee|charge)[^$]{0,40}" + _MONEY)),
        # "Special Withdrawal Notice" is only a heading: these all need wording about a NEW attempt
        "retry_date": find(r"(?:another|new|second) (?:withdrawal|attempt|debit).{0,80}?\bon\s+" + _DATE)
        or find(r"(?:next|new|special) withdrawal(?: date)?\s*(?::|is|will be|on)\s*(?:on\s+)?" + _DATE)
        or find(r"(?:withdraw|withdrawn|debit|debited|process|processed|attempt|attempted|re-?submit\w*)"
                r"(?:(?!\bNSF\b).){0,60}?\bagain\b.{0,40}?\bon\s+" + _DATE)
        or find(r"(?:re-?attempt|re-?process|re-?submit|re-?draw|re-?withdraw)\w*.{0,80}?\bon\s+" + _DATE),
        "insurer": find(r"Thank you,?\s*((?:[A-Z][\w&'.-]*\s+){0,3}Insurance(?:\s+Company)?)"),
    }
    return {k: v for k, v in out.items() if v}


def _text(path):
    """First page's text; a scan, photo or screenshot is read with Windows OCR."""
    import ocr
    if not ocr.is_image(path):
        text = _first_page(path)
        if len(text.strip()) > 80:
            return text
    words = ocr.words(ocr.page_images(path)[0])
    return "\n".join(" ".join(w for _, w in sorted(row[1])) for row in ocr.rows(words))


def read(path):
    """The values from a file the broker picked as the notice; {} when it can't be read."""
    try:
        return parse(_text(path), picked=True)
    except Exception:
        return {}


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
