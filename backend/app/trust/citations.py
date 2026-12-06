"""Citation verifier (spec 12.1): a quote is only shown if it is found on the page it is attributed
to. `match_score` works on whole tokens (X-08 `trust/text.py`): an exact token match scores 1.0, a
near match (OCR noise) is scored over aligned token windows, and a window whose numbers differ from the
quote's numbers scores 0 ("15 kV" never matches inside "150 kV")."""
from __future__ import annotations
from typing import cast
from typing import Any

import re
from decimal import Decimal

from rapidfuzz import fuzz

from app.config import get_settings
from app.parsing.pdf import Line, ParsedDocument
from app.trust.evidence import Evidence, Source as EvidenceSource, VerifyResult, find_value_text, verify
from app.trust.text import normalise_text, token_in

_TOKEN = re.compile(r"[^\W_]+(?:[.,][0-9]+)*|[^\w\s]", re.UNICODE)
_NUMERIC = re.compile(r"\d")


def normalise(text: str) -> str:
    text = text.replace("­", "")                 # soft hyphen
    text = re.sub(r"-\s*\n\s*", "", text)             # hyphenation at line breaks
    return re.sub(r"\s+", " ", text).strip().lower()


def _tokens(text: str) -> list[str]:
    return _TOKEN.findall(normalise_text(text))


def match_score(quote: str, page_text: str) -> float:
    """1.0 when `quote` occurs on the page as whole tokens; otherwise the best fuzzy ratio over page
    token windows of the quote's length (+/- 1), where every number must match exactly."""
    q, p = normalise(quote), normalise(page_text)
    if not q or not p:
        return 0.0
    if token_in(quote, page_text):
        return 1.0
    qt, pt = _tokens(quote), _tokens(page_text)
    if not qt or not pt:
        return 0.0
    q_nums = sorted(t for t in qt if _NUMERIC.search(t))
    q_join = " ".join(qt)
    best = 0.0
    for size in {max(1, len(qt) - 1), len(qt), len(qt) + 1}:
        for i in range(0, max(1, len(pt) - size + 1)):
            win = pt[i:i + size]
            if sorted(t for t in win if _NUMERIC.search(t)) != q_nums:
                continue
            best = max(best, fuzz.ratio(q_join, " ".join(win)) / 100.0)
            if best == 1.0:
                return best
    return best


def verify_quote(quote: str, doc: ParsedDocument, page: int) -> tuple[bool, float]:
    pg = next((p for p in doc.pages if p.number == page), None)
    if pg is None:
        return False, 0.0
    score = match_score(quote, pg.clean_text)       # suspicious text can never be cited
    return score >= get_settings().citation_match_threshold, round(score, 3)


def source_for_line(source_id: str, doc: ParsedDocument, line: Line, quote: str | None = None,
                    value: float | Decimal | None = None) -> dict[str, Any]:
    """Build an envelope `sources[]` entry through the two-step verifier (X-01).

    Step 1 checks the quote against the stored page text (whole-token). When the caller passes the
    `value` it extracted, step 2 also checks that the value is printed inside the quote. `checks`
    lists which steps ran; a source with no `value` is only quote-checked."""
    quote = quote if quote is not None else (getattr(line, "quote", None) or line.text)
    value_dec = None if value is None else Decimal(str(value))
    value_text = (find_value_text(quote, value_dec) or "") if value_dec is not None else ""
    src_kind = cast("EvidenceSource", getattr(line, "source", "text") or "text")
    conf = getattr(line, "ocr_confidence", None)
    bbox = cast("tuple[float, float, float, float]", tuple(line.bbox)) if line.bbox else None   # pdf.Line bbox is (x0, y0, x1, y1)
    ev = Evidence(doc.sha256[:16], line.page, quote, value_text, value_dec, None, bbox, src_kind, conf)
    status = verify(ev, doc)
    _, score = verify_quote(quote, doc, line.page)
    out = {
        "id": source_id, "type": "document", "document_id": doc.sha256[:16], "filename": doc.filename,
        "page": line.page, "line_start": line.n, "line_end": line.n_end or line.n, "bbox": list(line.bbox),
        "quote": quote, "verified": status is VerifyResult.VERIFIED, "match_score": score,
        "verify_status": status.value, "checks": ["quote", "value"] if value_dec is not None else ["quote"],
        "source": src_kind, "ocr_confidence": conf,
    }
    if value_dec is not None:
        out["value_text"] = value_text
    return out


def computation_source(description: str, inputs: list[dict[str, Any]]) -> dict[str, Any]:
    """A number with no printed quote (X-01 rule 5): flagged `computed=True` with every input listed
    (vendor / amount / source id, or a dated config value), so the UI and Ask can show how it was made."""
    return {"type": "computation", "computed": True, "description": description, "inputs": list(inputs)}
