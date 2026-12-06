"""Long-answer composer, part 3: the plan data classes, question flags and small statement helpers shared by the
topic builders (compose_bid.py, compose_topics.py)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.rag.compose_facts import Fact, Statement
from app.rag.compose_model import Rec, plain

FLAGS = {
    "why": r"\bwhy\b|\breason|how come|explain|\bcause",
    "compare": r"\bcompar|\bversus\b|\bvs\b|differen|side by side|\btable\b|\brank|\beach\b|\bevery\b|"
               r"\ball (?:the )?(?:bids|vendors)|\bwhich\b.*\band\b",
    "status": r"\bstatus\b|where do we stand|\bstate of\b|summar|overview|\bready\b|\bsituation\b",
    "risk": r"\brisk|concern|go wrong|danger|problem|\bissue|watch out|delay|\blate\b|exposure|could affect|threat",
    "next": r"next step|what should|what do (?:i|we) (?:do|need)|\bresolve\b|clarification|\bask\b|how can we|how do we|how to |"
            r"before (?:we |i )?(?:proceed|award)|\bshould we\b|\bto do\b|action",
    "cheapest": r"cheap|lowest|least expensive|lowest[- ]priced|best price",
}


def flags_of(question: str) -> set[str]:
    return {k for k, rx in FLAGS.items() if re.search(rx, question, re.I)}


@dataclass
class Table:
    title: str
    headers: list[str]
    rows: list[Statement] = field(default_factory=list)


@dataclass
class Plan:
    topic: str
    direct: list[Statement] = field(default_factory=list)
    why: list[Statement] = field(default_factory=list)
    table: Table | None = None
    numbers: list[Statement] = field(default_factory=list)
    risks: list[Statement] = field(default_factory=list)
    nxt: list[Statement] = field(default_factory=list)
    evidence: list[Statement] = field(default_factory=list)  # document lines that back the answer
    followups: list[str] = field(default_factory=list)
    guidance: str = ""


def stmt(text: str, *facts: Fact | Rec | None) -> Statement:
    """A statement over record facts (Rec) or document-line facts (Fact); missing facts are skipped."""
    fs = [f.fact if isinstance(f, Rec) else f for f in facts if f is not None]
    return Statement(plain(text), _unique(fs))


def row(cells: list[str], *facts: Fact | Rec | None) -> Statement:
    s = stmt(" | ".join(cells), *facts)
    s.cells = [plain(c) for c in cells]
    return s


def _unique(facts: list[Fact]) -> list[Fact]:
    seen: set[tuple[str, str]] = set()
    out = []
    for f in facts:
        if f.key not in seen:
            seen.add(f.key)
            out.append(f)
    return out


def words(verdict: str) -> str:
    """"REVISE_AND_RESUBMIT" -> "revise and resubmit"."""
    return verdict.replace("_", " ").lower()


def sentence_split(text: str) -> list[str]:
    """Split a record into sentences at ". " (decimal points and "No." style stops are left alone)."""
    parts = re.split(r"(?<=[A-Za-z0-9\)])\.\s+(?=[A-Z])", text.strip())
    return [p.strip().rstrip(".") + "." for p in parts if p.strip()]


_COUNT_WORDS = {2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine"}


def compare_question(vendor_count: int) -> str:
    """The "compare the bids" follow-up, naming the real number of bids ("three" for the sample project)."""
    word = _COUNT_WORDS.get(vendor_count)
    return f"Compare the {word} bids side by side." if word else "Compare the bids side by side."
