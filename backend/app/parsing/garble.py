"""Unreadable text layers: glyph-shifted fonts and CID codes (TRACK03 Step 4).

Some PDFs carry a text layer whose characters are not the printed ones: a broken font map shifts every glyph by a fixed
offset ("3UHSDUHGIRU" for "Prepared for"), or the extractor only sees "(cid:12)" codes. Numbers read from such lines are
garbage, so they are never extracted: the line is marked and the page is OCR'd or reported as unreadable.

Detection is statistical, not a dictionary: share of letter pairs that are common in English (and most Latin-script
procurement text). A shifted line scores low as printed and high once the offset is undone. Model numbers score low
both ways, so they are not flagged.
"""
from __future__ import annotations

import re

_COMMON = frozenset(
    "th he in er an re on at en nd ti es or te of ed is it al ar st to nt ng se ha as ou io le ve co me de hi ri ro ic ne "
    "ea ra ce li ch ll be ma si om ur ca el ta la ns di fo ho pe ec pr no ct us ac ot il tr ly nc et ut ss so rs un lo wa "
    "ge ie wh ee wi em ad ol rt po we na ul ni ts mo ow pa im mi ai sh ir su id os iv ia am fi ci vi pl ig tu ev ld ry mp "
    "fe bl ab gh ty op wo sa ay ex ke fr oo av ag if ap gr od bo sp rd do uc bu ei ov by rm ep tt oc fa ef cu rn sc gi da "
    "yo cr cl du ga qu ue ff ba ey ls va um pp ua up lu go ht ru ug ds lt pi rc rr eg au ck ew mu br bi pt ak pu ui rg ib "
    "tl ny ki rk ys ob mm fu ph og ms ye ud mb ip ub oi rl gu dr hr cc tw ft wn nu".split())
SHIFT = 29                    # the offset seen in broken Type 3 / subset font maps ('e' printed as 'H')
MIN_LETTERS = 8               # shorter lines carry too little signal either way
DECODED_MIN = 0.6             # a garbled line has many common letter pairs once the offset is undone ...
MIN_GAIN = 0.25              # ... and at least this much more than as printed
GARBLED_PAGE_SHARE = 0.3      # a page with this share of garbled lines is OCR'd or reported unreadable
_CID = re.compile(r"\(cid:\d+\)")


def _pair_score(text: str) -> tuple[float, int]:
    """Share of adjacent letter pairs (inside words) that are common, and how many letters there were."""
    words = re.findall(r"[a-z]+", text.lower())
    pairs = [w[i:i + 2] for w in words for i in range(len(w) - 1)]
    letters = sum(len(w) for w in words)
    return (sum(p in _COMMON for p in pairs) / len(pairs) if pairs else 0.0), letters


def _unshift(text: str) -> str:
    """Undo the shift. Digits become gaps: real digits often sit inside shifted lines (amounts, part numbers) and would
    otherwise decode to letters and make model numbers look like words."""
    return "".join(chr(ord(c) + SHIFT) if 33 <= ord(c) <= 97 and not c.isdigit() else " " for c in text)


def is_garbled(text: str) -> bool:
    """True when the line's characters are not the printed text (CID codes, or a fixed glyph shift)."""
    if len(_CID.findall(text)) >= 3:
        return True
    if re.search(r"[a-z]", text):      # a shift maps every character below 'a': shifted text has no lowercase letters
        return False
    plain, _ = _pair_score(text)
    decoded, letters = _pair_score(_unshift(text))
    return letters >= MIN_LETTERS and decoded >= DECODED_MIN and decoded - plain >= MIN_GAIN


def garbled_share(texts: list[str]) -> float:
    """Share of the lines with enough letters to judge that are garbled (0.0 when none can be judged)."""
    judged = [t for t in texts if len(_CID.findall(t)) >= 3 or max(_pair_score(t)[1], _pair_score(_unshift(t))[1]) >= MIN_LETTERS]
    return sum(is_garbled(t) for t in judged) / len(judged) if judged else 0.0
