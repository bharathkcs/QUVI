"""Shared text normalisation (X-08).

One place, tested once. Used by the evidence verifier (X-01), the submittal
checks (A4), Ask and the injection checks. Nothing here calls a model.

- `normalise_text`  NFKC, invisible-character removal, homoglyph folding,
  dash / quote unification, whitespace collapse, lower case.
- `parse_number` / `format_indian`  Indian digit grouping and lakh / crore.
- `token_pattern` / `token_in`  whole-token matching ("15" never matches
  inside "150", "1.15" or "1,15,000").
"""
from __future__ import annotations

import re
import unicodedata
from decimal import Decimal, InvalidOperation

# Cyrillic and Greek letters that are visually identical to a Latin letter.
_HOMOGLYPHS = {
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "х": "x", "у": "y", "і": "i", "ј": "j",
    "ѕ": "s", "һ": "h", "ԁ": "d", "ԛ": "q", "ԝ": "w",
    "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H", "О": "O", "Р": "P", "С": "C",
    "Т": "T", "Х": "X", "І": "I", "Ј": "J", "Ѕ": "S",
    "ο": "o", "ν": "v", "α": "a", "ρ": "p", "Α": "A", "Β": "B", "Ε": "E", "Ζ": "Z", "Η": "H",
    "Ι": "I", "Κ": "K", "Μ": "M", "Ν": "N", "Ο": "O", "Ρ": "P", "Τ": "T", "Υ": "Y", "Χ": "X",
}
_HOMOGLYPH_TABLE = str.maketrans(_HOMOGLYPHS)

_DASHES = dict.fromkeys(map(ord, "‐‑‒–—―−﹘﹣－"), "-")
_QUOTES = {ord(c): "'" for c in "‘’‚‛′`´"} | {ord(c): '"' for c in "“”„‟″"}
_UNIFY_TABLE = _DASHES | _QUOTES

_MULTIPLIER = {"cr": Decimal(10_000_000), "crore": Decimal(10_000_000), "crores": Decimal(10_000_000),
               "lakh": Decimal(100_000), "lakhs": Decimal(100_000), "lac": Decimal(100_000), "lacs": Decimal(100_000)}


def strip_invisible(text: str) -> str:
    """Remove zero-width, bidi and other format (Cf) characters, including the soft hyphen."""
    return "".join(ch for ch in text if unicodedata.category(ch) != "Cf")


def fold_homoglyphs(text: str) -> str:
    return text.translate(_HOMOGLYPH_TABLE)


def normalise_text(text: str) -> str:
    """Canonical form for matching: NFKC, no invisible characters, Latin look-alikes
    folded, dashes and quotes unified, whitespace collapsed, lower case."""
    text = unicodedata.normalize("NFKC", text or "")
    text = strip_invisible(text)
    text = fold_homoglyphs(text)
    text = text.translate(_UNIFY_TABLE)
    return re.sub(r"\s+", " ", text).strip().lower()


# ---- numbers -------------------------------------------------------------
_AMOUNT = re.compile(
    r"^\s*(?:₹|rs\.?|inr|usd|eur|\$|€)?\s*(\d[\d,]*(?:\.\d+)?)\s*(crores?|cr|lakhs?|lacs?)?\s*$", re.I)
_WESTERN_GROUPS = re.compile(r"^\d{1,3}(,\d{3})+$")
_INDIAN_GROUPS = re.compile(r"^\d{1,2}(,\d{2})*,\d{3}$")


def _valid_grouping(whole: str) -> bool:
    if "," not in whole:
        return True
    return bool(_WESTERN_GROUPS.match(whole) or _INDIAN_GROUPS.match(whole))


def parse_number(text: str) -> Decimal | None:
    """'4,00,00,000' -> 40000000 ; '4.2 Cr' -> 42000000 ; unreadable -> None (never a guess)."""
    m = _AMOUNT.match(normalise_text(text))
    if not m:
        return None
    digits, mult = m.group(1), m.group(2)
    whole = digits.split(".")[0]
    if not _valid_grouping(whole):
        return None
    try:
        value = Decimal(digits.replace(",", ""))
    except InvalidOperation:
        return None
    return value * _MULTIPLIER[mult.lower()] if mult else value


def format_indian(value: Decimal) -> str:
    """Decimal -> Indian grouping, e.g. 40000000 -> '4,00,00,000'."""
    text = format(value, "f")
    sign = "-" if text.startswith("-") else ""
    whole, _, frac = text.lstrip("-").partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        parts: list[str] = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        whole = ",".join(parts + [tail])
    return f"{sign}{whole}.{frac}" if frac else f"{sign}{whole}"


# ---- token-boundary matching ---------------------------------------------
# A match may not touch a letter or digit on either side, and may not sit inside a
# longer number ("15" in "1.15" or "1,15,000").
_LEFT = r"(?<![0-9a-z])(?<![0-9][.,])"
_RIGHT = r"(?![0-9a-z])(?![.,][0-9])"
_NUMBER_RIGHT = r"(?![0-9])(?![.,][0-9])"
_BARE_NUMBER = re.compile(r"[0-9][0-9,]*(?:\.[0-9]+)?")


def token_pattern(needle: str) -> re.Pattern[str]:
    """Compiled whole-token pattern for `needle`. Apply it to `normalise_text(haystack)`
    (or use `token_in`). Whitespace inside the needle matches any whitespace run."""
    words = normalise_text(needle).split(" ")
    body = r"\s+".join(re.escape(w) for w in words if w)
    # a bare number may run straight into its unit ("200kW", "480V"); the left edge stays strict, so "200" never
    # matches inside "X200" and "20" never inside "200"
    right = _NUMBER_RIGHT if _BARE_NUMBER.fullmatch(normalise_text(needle)) else _RIGHT
    return re.compile(_LEFT + body + right, re.I)


def token_in(needle: str, haystack: str) -> bool:
    if not normalise_text(needle):
        return False
    return token_pattern(needle).search(normalise_text(haystack)) is not None
