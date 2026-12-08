"""Who sent the quote (TRACK03 Step 4): letterhead, 'Proposal of X', 'Division of X', the sign-off block or a footer that
repeats on several pages. Never the addressee ('To:', 'Attn:', 'Dear ...', 'City of ...'). Returns None when the document
does not say; the caller then falls back to the file name rather than guessing."""
from __future__ import annotations

import re
from collections import Counter

from app.parsing.pdf import Line, ParsedDocument

_OF = re.compile(r"\b(?i:proposal|quotation|quote|bid|offer)\s+of\s+([A-Z][\w&.,' -]{2,60}?)\s*(?:\(|,|;|$)")
_DIVISION = re.compile(r"^\s*(?:a\s+)?division\s+of\s+([A-Z][\w&.,' -]{2,60}?)\s*$", re.I)
_SIGN_OFF = re.compile(r"^(?:sincerely|regards|best regards|kind regards|respectfully|yours (?:truly|faithfully))\b[\w ]*[,:]?$", re.I)
ADDRESSEE = re.compile(r"^(?:to|attn|attention|dear|ship to|bill to|sold to|customer|reference|re|cc|from)\b\s*[:,(]?|"
                       r"\b(?:city|town|county|village|district|department|state|university|school) of\b|"
                       r"\b(?:agenda|memorandum|project|identification)\b", re.I)
_LEGAL_FORM = re.compile(r"\b(?:inc|llc|ltd|limited|corp|corporation|company|co|gmbh|plc|pvt|ag|sa)\b\.?$", re.I)
_TITLE = re.compile(r"\b(?:bill of materials?|quotation|quote|proposal|terms|conditions|schedule|specification|submittal|"
                    r"data ?sheet|section|page|price list|general order|notes?)\b", re.I)
_PLAIN_NAME = re.compile(r"^[A-Z][A-Za-z&.' -]{2,48}[A-Za-z.]$")
SIGN_OFF_LINES = 4
FOOTER_EDGE = 2            # lines from the top / bottom of a page that count as letterhead / footer
MIN_REPEAT = 2


def _proposal_of(doc: ParsedDocument, head: list[str]) -> str | None:
    tops = [l.text for p in doc.pages for l in [x for x in p.lines if not x.suspicious][:FOOTER_EDGE + 2]]
    for text in head + tops:
        m = _OF.search(text) or _DIVISION.match(text)
        if m:
            return m.group(1).strip(" ,.")
    return None


def _plain(text: str) -> bool:
    """A short company-looking string: letters only, 1-6 words, no address / phone / e-mail / buyer words."""
    t = text.strip()
    return bool(_PLAIN_NAME.match(t)) and len(t.split()) <= 6 and not ADDRESSEE.search(t) and not _TITLE.search(t) \
        and "@" not in t


def _sign_off(lines: list[Line], doc_text: str) -> str | None:
    """The company line under 'Sincerely,' (after the person's name): one the document names again elsewhere."""
    for i, ln in enumerate(lines):
        if not _SIGN_OFF.match(ln.text.strip()):
            continue
        for nxt in lines[i + 2:i + 2 + SIGN_OFF_LINES]:
            t = nxt.text.strip()
            if _plain(t) and doc_text.count(t.lower()) >= MIN_REPEAT:
                return t
    return None


def _edge_segments(doc: ParsedDocument) -> Counter[str]:
    """First segment ('Kestrel Transformers' of 'Kestrel Transformers, PO Box 12 ...') of the top / bottom lines of each
    page, counted once per page."""
    seen: Counter[str] = Counter()
    for p in doc.pages:
        clean = [l for l in p.lines if not l.suspicious]
        idx = list(range(min(FOOTER_EDGE, len(clean)))) + list(range(max(0, len(clean) - FOOTER_EDGE), len(clean)))
        edge = [clean[i] for i in dict.fromkeys(idx) if not (i and clean[i - 1].text.rstrip().endswith(":"))]  # no field values
        segs = {re.split(r",|\||\s{2,}", l.text.strip())[0].strip() for l in edge}
        seen.update(s for s in segs if _plain(s))
    return seen


def _repeated_edge(doc: ParsedDocument) -> str | None:
    if len(doc.pages) < MIN_REPEAT:
        return None
    best = [s for s, n in _edge_segments(doc).most_common() if n >= MIN_REPEAT]
    legal = [s for s in best if _LEGAL_FORM.search(s)]          # 'Kestrel Ltd.' before a repeated slogan
    pick = legal or best
    return pick[0] if pick else None


def supplier_name(doc: ParsedDocument, head: list[str]) -> str | None:
    """'Proposal of X' / 'Division of X' near the top, else the sign-off company, else a repeated letterhead or footer."""
    lines = doc.clean_lines()
    text = "\n".join(l.text for l in lines).lower()
    return _proposal_of(doc, head) or _sign_off(lines, text) or _repeated_edge(doc)
