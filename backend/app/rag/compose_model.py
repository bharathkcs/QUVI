"""Long-answer composer, part 2: the project as the composer sees it.

`ProjectModel` groups the decision-record sentences (rag/records.py) per agent and per vendor and parses their
fields with the same patterns the renderer writes them with. Every parsed value keeps the record chunk it came from
(a `Fact`), so each composed statement can be verified against its source. Document lines are searched on demand."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.rag.chunking import Chunk
from app.rag.compose_facts import Fact, line_facts, record_fact

MIN_EVIDENCE_CHARS = 28
_NUM = r"[\d,]+(?:\.\d+)?"
_NOT_VENDOR = ("Longest", "Shortest", "Lowest", "Recommended", "Leveled", "Delivery", "Price validity", "Bids", "Leveling", "Comparable", "Award",
    "Suspicious")
_V_START = re.compile(r"^(?P<v>.+?) (?:quoted price|is not comparable|Quoted price)")
_TRUST_LABEL = re.compile(r"^Vendor trust label for (?P<v>.+?): (?P<label>[A-Z_]+) \((?P<pct>\d+)% of checks completed\)")
_TRUST_CHECK = re.compile(r"(?P<type>[a-z][a-z ]*?) check: (?P<res>pass|fail|not checked|warn\w*|review) \((?P<ev>.*?)\)\.?$")
_CHECK = re.compile(r"submittal check (?P<code>\S+) (?P<param>.+?): (?P<verdict>[A-Z_]+)\. Spec requires (?P<spec>.+?); "
                    r"submittal states (?P<sub>.+?); rule (?P<rule>.+?)\.?$")
_RANGE = re.compile(r"Delivery range for (?P<item>\S+) \(method (?P<method>\w+)\): P10 (?P<w10>[\d.]+) weeks \((?P<d10>[\d-]+)\), "
                    r"P50 (?P<w50>[\d.]+) weeks \((?P<d50>[\d-]+)\), P90 (?P<w90>[\d.]+) weeks \((?P<d90>[\d-]+)\) after release on (?P<rel>[\d-]+)")
_RISK = re.compile(r"Delivery risk for (?P<item>\S+): (?P<p>\d+)% chance of missing required-on-site date (?P<req>[\d-]+); "
                   r"arrival P10 (?P<a10>[\d-]+), P50 (?P<a50>[\d-]+), P90 (?P<a90>[\d-]+)")
_EVENT = re.compile(r"Watch event at (?P<loc>.+?): (?P<cat>.+?), severity (?P<sev>\d+), status (?P<st>\w+), (?P<n>\d+) source\(s\), "
                    r"first seen (?P<fs>\S+)\. (?P<msg>.*)")
_ALT = re.compile(r"Alternative product from datasheet (?P<ds>\S+): (?P<prod>.+?) by (?P<mfr>.+?), meets (?P<m>\d+) of (?P<t>\d+) requirements")
_READY = re.compile(r"^Award readiness: (?P<s>[A-Z_ ]+?)\.(?P<rest>.*)$")
_REC = re.compile(r"^Recommended vendor: (?P<v>.+?) at (?P<amt>INR [\d.,]+ \w+)\. Reason: (?P<why>.*?)\.?$")


@dataclass
class Rec:
    """A decision-record sentence with its chunk."""

    chunk: Chunk

    @property
    def text(self) -> str:
        return self.chunk.text

    @property
    def fact(self) -> Fact:
        return record_fact(self.chunk)

    def match(self, rx: re.Pattern[str]) -> re.Match[str] | None:
        return rx.search(self.chunk.text)


@dataclass
class VendorView:
    name: str
    a3: list[Rec] = field(default_factory=list)
    a2: list[Rec] = field(default_factory=list)

    def find(self, *markers: str) -> Rec | None:
        low = [m.lower() for m in markers]
        return next((r for r in self.a3 if any(m in r.text.lower() for m in low)), None)

    def value(self, rx: str, *markers: str) -> tuple[str, Rec] | None:
        """First capture group of `rx` in the first record containing one of `markers`."""
        for r in self.a3:
            if markers and not any(m.lower() in r.text.lower() for m in markers):
                continue
            m = re.search(rx, r.text, re.I)
            if m:
                return m.group(1), r
        return None

    @property
    def comparable(self) -> bool:
        return not any("is not comparable" in r.text for r in self.a3)

    def trust(self) -> tuple[re.Match[str], Rec] | None:
        for r in self.a2:
            m = _TRUST_LABEL.match(r.text)
            if m:
                return m, r
        return None


@dataclass
class ProjectModel:
    chunks: list[Chunk]
    vendors: list[VendorView] = field(default_factory=list)
    by_agent: dict[str, list[Rec]] = field(default_factory=dict)
    docs: list[Chunk] = field(default_factory=list)

    def agent(self, prefix: str) -> list[Rec]:
        return self.by_agent.get(prefix, [])

    def aggregate(self, marker: str) -> Rec | None:
        return next((r for r in self.agent("A3") if r.text.startswith(marker)), None)

    def vendor(self, name: str) -> VendorView | None:
        return next((v for v in self.vendors if v.name == name), None)

    def doc_lines(self, filename_rx: str | None = None, kinds: tuple[str, ...] = ()) -> list[Fact]:
        out: list[Fact] = []
        for c in self.docs:
            if filename_rx and not re.search(filename_rx, str(c.meta.get("filename", "")), re.I):
                continue
            if kinds and c.meta.get("kind") not in kinds:
                continue
            out += line_facts(c)
        return out

    def vendor_docs(self, v: VendorView) -> list[Chunk]:
        """Bid or submittal chunks of the file(s) whose text names this vendor."""
        core = re.sub(r"\s*\(.*?\)", "", v.name).strip().lower()
        files = {c.meta.get("filename") for c in self.docs
                 if c.meta.get("vendor") == v.name or (core and core in c.text.lower())}
        return [c for c in self.docs if c.meta.get("filename") in files and c.meta.get("kind") not in ("spec", "datasheet")]

    def vendor_lines(self, v: VendorView, rx: str) -> list[Fact]:
        """Document lines (bid first) of a vendor matching `rx`."""
        pat = re.compile(rx, re.I)
        facts = [f for c in self.vendor_docs(v) for f in line_facts(c) if pat.search(f.quote) and len(f.quote) >= MIN_EVIDENCE_CHARS]
        return sorted(facts, key=lambda f: 0 if f.chunk.meta.get("kind") == "bid" else 1)

    def spec_lines(self, rx: str) -> list[Fact]:
        pat = re.compile(rx, re.I)
        return [f for c in self.docs if c.meta.get("kind") == "spec" for f in line_facts(c) if pat.search(f.quote)]

    def clean(self) -> list[Rec]:
        return [r for rs in self.by_agent.values() for r in rs]


def _vendor_names(a3: list[Rec]) -> list[str]:
    names: list[str] = []
    for r in a3:
        m = _V_START.match(r.text)
        if m and not r.text.startswith(_NOT_VENDOR) and m.group("v") not in names:
            names.append(m.group("v"))
    return names


def build_model(chunks: list[Chunk]) -> ProjectModel:
    """Group the record chunks of one project (already scoped) and attach each vendor's records."""
    pm = ProjectModel(chunks=chunks)
    for c in chunks:
        if c.kind == "record":
            code = str(c.meta.get("agent", ""))[:2]
            pm.by_agent.setdefault(code, []).append(Rec(c))
        else:
            pm.docs.append(c)
    for code in pm.by_agent:
        pm.by_agent[code].sort(key=lambda r: (str(r.chunk.meta.get("run_id", "")), int(r.chunk.meta.get("sentence", 0))))
    a3 = pm.agent("A3")
    for name in _vendor_names(a3):
        v = VendorView(name, [r for r in a3 if r.text.startswith(name + " ")],
                       [r for r in pm.agent("A2") if r.text.startswith((name + " ", f"Vendor trust label for {name}:"))])
        pm.vendors.append(v)
    return pm


# ---------------------------------------------------------------------------------------------- parsed record fields
def parse(rx: re.Pattern[str], r: Rec) -> dict[str, str] | None:
    m = rx.search(r.text)
    return m.groupdict() if m else None


def checks(pm: ProjectModel) -> list[tuple[dict[str, str], Rec]]:
    return [(d, r) for r in pm.agent("A4") if (d := parse(_CHECK, r))]


def overall_verdict(pm: ProjectModel) -> tuple[str, Rec] | None:
    for r in pm.agent("A4"):
        m = re.search(r"submittal overall verdict: (\w+)", r.text)
        if m:
            return m.group(1), r
    return None


def trust_checks(v: VendorView) -> list[tuple[dict[str, str], Rec]]:
    return [(d, r) for r in v.a2 if (d := parse(_TRUST_CHECK, r))]


def trust_reasons(v: VendorView) -> list[tuple[str, Rec]]:
    return [(m.group(1), r) for r in v.a2 if (m := re.search(r" reason: (.*?)\.?$", r.text))]


def lead_time(pm: ProjectModel) -> tuple[dict[str, str], Rec] | None:
    return next(((d, r) for r in pm.agent("A5") if (d := parse(_RANGE, r))), None)


def delivery_risk(pm: ProjectModel) -> tuple[dict[str, str], Rec] | None:
    return next(((d, r) for r in pm.agent("A7") if (d := parse(_RISK, r))), None)


def drivers(pm: ProjectModel, code: str) -> list[tuple[str, Rec]]:
    out = []
    for r in pm.agent(code):
        m = re.search(r"(?:Lead-time|Delivery risk) driver for \S+: (.*?)\.?$", r.text)
        if m:
            out.append((m.group(1), r))
    return out


def events(pm: ProjectModel) -> list[tuple[dict[str, str], Rec]]:
    return [(d, r) for r in pm.agent("A6") if (d := parse(_EVENT, r))]


def alternatives(pm: ProjectModel) -> list[tuple[dict[str, str], Rec]]:
    return [(d, r) for r in pm.agent("A8") if (d := parse(_ALT, r))]


def readiness(pm: ProjectModel) -> tuple[dict[str, str], Rec] | None:
    for r in pm.agent("A3"):
        m = _READY.match(r.text)
        if m:
            return m.groupdict(), r
    return None


def recommended(pm: ProjectModel) -> tuple[dict[str, str], Rec] | None:
    for r in pm.agent("A3"):
        m = _REC.match(r.text)
        if m:
            return m.groupdict(), r
    return None


def plain(text: str) -> str:
    """Display text: the synthetic marker is dropped, spacing normalised."""
    return re.sub(r"\s+", " ", text.replace(" (synthetic)", "")).strip()


def short(name: str) -> str:
    """"Vendor A Switchgear Pvt Ltd (synthetic)" -> "Vendor A Switchgear Pvt Ltd"."""
    return plain(name)


def label(name: str) -> str:
    """Compact vendor label: "Vendor A" for names that start so, else the full cleaned name."""
    m = re.match(r"(Vendor [A-Z0-9])\b", name)
    return m.group(1) if m else plain(name)
