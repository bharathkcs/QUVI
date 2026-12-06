"""Long-answer composer, part 4: bids and vendors (Bid leveling and Vendor trust records plus the bid documents)."""
from __future__ import annotations

import re

from app.rag.compose_facts import Statement
from app.rag.compose_model import (
    ProjectModel,
    Rec,
    VendorView,
    label,
    plain,
    readiness,
    recommended,
    trust_checks,
    trust_reasons,
)
from app.rag.compose_plan import Plan, Table, compare_question, row, sentence_split, stmt

ATTRS: list[tuple[str, str]] = [
    ("delivery", r"deliver|lead[- ]time|weeks"),
    ("validity", r"validity|valid\b"),
    ("warranty", r"warrant"),
    ("payment", r"payment|advance|retention"),
    ("scope", r"freight|transport|carriage|exclu|includ|scope|testing|commission|spares|\bfat\b|factory acceptance"),
    ("gst", r"\bgst\b|\btax"),
    ("escalation", r"escalat|variation|ieema"),
    ("trust", r"trust|verified|unverified|debar|reliab"),
    ("price", r"price|cost|total|quoted|amount|cheap|lowest|expens|leveled|levelled|rank"),
]
DOC_RX = {"delivery": r"deliver", "validity": r"valid", "warranty": r"warrant", "payment": r"payment",
    "scope": r"freight|transport|testing|commission",
          "gst": r"gst|tax", "escalation": r"variation|escalat", "price": r"(?:INR|Rs\.?)\s*[\d,]{4,}", "trust": r"gstin|registration"}
GUIDANCE = "Awards and approvals are made with the Confirm award button on the comparison screen; chat cannot change them."


def attrs_of(question: str) -> list[str]:
    return [k for k, rx in ATTRS if re.search(rx, question, re.I)]


def mentions(v: VendorView, question: str) -> bool:
    ql = question.lower()
    m = re.match(r"vendor ([a-z0-9])\b", v.name.lower())
    core = re.sub(r"\s*\(.*?\)|^vendor\s+", "", v.name, flags=re.I).strip().lower()
    if m:
        return bool(re.search(rf"\bvendor {m.group(1)}\b", ql)) or (len(core) > 6 and core in ql)
    word = next((w for w in core.split() if len(w) >= 4), "")
    return bool(core and core in ql) or bool(word and re.search(rf"\b{re.escape(word)}\b", ql))


def _val(v: VendorView, rx: str, *markers: str) -> tuple[str, Rec] | None:
    return v.value(rx, *markers)


def _money(v: VendorView) -> tuple[tuple[str, str, Rec] | None, tuple[str, Rec] | None]:
    q = re.search(r"[Qq]uoted price (\w+) ([\d,]+)", " ".join(r.text for r in v.a3 if re.search(r"[Qq]uoted price", r.text)))
    qrec = next((r for r in v.a3 if re.search(r"[Qq]uoted price", r.text)), None)
    lv = _val(v, r"Leveled total price[^:]*: INR ([\d,]+)", "leveled total price")
    return ((q.group(1), q.group(2), qrec) if q and qrec else None), lv


def _delivery(v: VendorView) -> tuple[str, Rec] | None:
    return _val(v, r"delivery ([\d.]+) weeks", "delivery ")


def _validity(v: VendorView) -> tuple[str, Rec] | None:
    return _val(v, r"validity ([\d.]+) days", "validity:")


def _warranty(v: VendorView) -> tuple[str, Rec] | None:
    return _val(v, r"warranty: warranty ([^.]*?)\.?$", "warranty:") or _val(v, r"warranty ([\d][^.]*)", "warranty")


def _payment(v: VendorView) -> tuple[str, Rec] | None:
    return _val(v, r"payment terms: (?:Payment: )?(.*?)\.*$", "payment terms:")


def attr_statement(v: VendorView, attr: str) -> Statement | None:
    """One sentence about one vendor attribute, over its decision record."""
    n = label(v.name)
    if attr == "delivery" and (d := _delivery(v)):
        return stmt(f"{n} quotes delivery in {d[0]} weeks from approved drawings.", d[1])
    if attr == "validity" and (d := _validity(v)):
        short = " That is short." if "(short)" in d[1].text else ""
        return stmt(f"{n}'s price is valid for {d[0]} days.{short}", d[1])
    if attr == "warranty" and (d := _warranty(v)):
        return stmt(f"{n} offers a warranty of {d[0]}.", d[1])
    if attr == "payment" and (d := _payment(v)):
        return stmt(f"{n}'s payment terms: {d[0]}.", d[1])
    if attr == "price":
        q, lv = _money(v)
        if q and lv:
            return stmt(f"{n} quoted {q[0]} {q[1]}; the leveled total including freight, testing and excluded items is INR {lv[0]}.", q[2], lv[1])
        if q:
            return stmt(f"{n} quoted {q[0]} {q[1]} as printed and is not ranked.", q[2])
    if attr == "scope":
        inc, exc = v.find("includes in its price"), v.find("excluded:")
        if exc:
            return stmt(plain(exc.text), exc)
        if inc:
            return stmt(plain(inc.text), inc)
    if attr == "escalation" and (r := v.find("price escalation")):
        return stmt(f"{n}: {plain(r.text.split(': ', 1)[1]).rstrip('.')}.", r) if ": " in r.text else None
    if attr == "gst" and (r := v.find("taxes:", "gst")):
        return stmt(plain(r.text), r)
    if attr == "trust" and (t := v.trust()):
        m, r = t
        return stmt(f"{n} is {m.group('label')} for trust: {m.group('pct')}% of checks completed.", r)
    return None


def vendor_table(pm: ProjectModel, scope: list[VendorView], attrs: list[str]) -> Table:
    cols = ["delivery", "validity", "warranty"] if not [a for a in attrs if a not in ("price",)] else [
        a for a in ("delivery", "validity", "warranty", "payment", "scope", "trust") if a in attrs]
    heads = {"delivery": "Delivery", "validity": "Price validity", "warranty": "Warranty", "payment": "Payment terms", "scope": "Excluded from price",
             "trust": "Trust label"}
    t = Table("Bid comparison", ["Vendor", "Status", "Quoted price", "Leveled total"] + [heads[c] for c in cols])
    for v in scope:
        q, lv = _money(v)
        facts: list[Rec | None] = [q[2] if q else None, lv[1] if lv else None]
        cells = [label(v.name), "Comparable" if v.comparable else "Not comparable and not ranked", f"{q[0]} {q[1]}" if q else "not stated",
                 f"INR {lv[0]}" if lv else "not ranked"]
        for c in cols:
            cell, f = _cell(v, c)
            cells.append(cell)
            facts.append(f)
        if not v.comparable:
            facts.append(v.find("is not comparable"))
        t.rows.append(row(cells, *facts))
    return t


def _cell(v: VendorView, col: str) -> tuple[str, Rec | None]:
    if col == "delivery" and (d := _delivery(v)):
        return f"{d[0]} weeks", d[1]
    if col == "validity" and (d := _validity(v)):
        return f"{d[0]} days" + (" (short)" if "(short)" in d[1].text else ""), d[1]
    if col == "warranty" and (d := _warranty(v)):
        return d[0], d[1]
    if col == "payment" and (d := _payment(v)):
        return d[0], d[1]
    if col == "scope":
        exc = v.find("excluded:")
        return (plain(exc.text.split("excluded: ", 1)[1]).rstrip("."), exc) if exc else ("nothing excluded", None)
    if col == "trust" and (t := v.trust()):
        return f"{t[0].group('label')} ({t[0].group('pct')}% of checks)", t[1]
    return "not stated", None


# ------------------------------------------------------------------------------------------------ sections
def vendor_state(v: VendorView, pm: ProjectModel) -> Statement | None:
    """Where one vendor stands: not comparable (and why), or comparable with its leveled total."""
    n = label(v.name)
    if nc := v.find("is not comparable"):
        m = re.search(r"Unpriced scope: (.*?)\.", nc.text)
        return stmt(f"{n} is not comparable and is not ranked" + (f": its price leaves out {m.group(1)}." if m else "."), nc)
    lv = _money(v)[1]
    rec = recommended(pm)
    if not lv:
        return None
    facts = [lv[1]]
    tail = ""
    if rec:
        tail = " It is the recommended vendor." if label(rec[0]["v"]) == n else f" The recommended vendor is {label(rec[0]['v'])}."
        facts.append(rec[1])
    return stmt(f"{n} is comparable with a leveled total of INR {lv[0]}.{tail}", *facts)


def _direct(q: str, pm: ProjectModel, scope: list[VendorView], named: list[VendorView], attrs: list[str], fl: set[str]) -> list[Statement]:
    out: list[Statement] = []
    rec = recommended(pm)
    agg = pm.aggregate
    if len(named) == 1 and (a := next((x for x in attrs if x != "price" or "compare" not in fl), None)):
        s = attr_statement(named[0], a)
        if s:
            out.append(s)
            if a != "price" and (p := attr_statement(named[0], "price")) and "why" in fl:
                out.append(p)
    if not out and named and fl & {"why", "status", "risk", "next", "compare"} and not (fl & {"cheapest"}):
        out += [x for v in named[:3] if (x := vendor_state(v, pm))]
    if not out and "cheapest" in fl and (r := agg("Lowest leveled total")):
        out.append(stmt(plain(r.text), r))
        if (lq := agg("Lowest quoted total")) and lq.text != r.text:
            out.append(stmt(plain(lq.text) + " That bid is not ranked, so it is not the cheapest comparable offer.", lq))
    if not out and re.search(r"ready|award readiness|resolve|before (?:the )?(?:award|proceed)", q, re.I) and (rd := readiness(pm)):
        out.append(stmt(f"Bid leveling's award readiness is: {rd[0]['s'].replace('_', ' ').lower()}.", rd[1]))
    if not out and "status" in fl and (r := agg("Leveling status of each")):
        out.append(stmt(plain(r.text), r))
    if not out:
        out += _aggregate_direct(pm, attrs)
    if not out and rec:
        out.append(stmt(f"The recommended vendor is {label(rec[0]['v'])} at {rec[0]['amt']}. Reason: {rec[0]['why']}.", rec[1]))
    if "why" in fl and rec and not any("recommended" in s.text.lower() for s in out) and not named:
        out.insert(0, stmt(f"The recommended vendor is {label(rec[0]['v'])} at {rec[0]['amt']}.", rec[1]))
    if not out and scope:
        out += [s for v in scope[:3] if (s := attr_statement(v, "price"))]
    return out


def _aggregate_direct(pm: ProjectModel, attrs: list[str]) -> list[Statement]:
    marks = {"delivery": "Delivery period of each", "validity": "Price validity of each", "price": "Leveled total of each", "scope": "Bids received"}
    for a in attrs:
        r = pm.aggregate(marks.get(a, "\0"))
        if r:
            return [stmt(plain(r.text), r)]
    return []


def _why(pm: ProjectModel, scope: list[VendorView], named: list[VendorView], fl: set[str]) -> list[Statement]:
    out: list[Statement] = []
    rec = recommended(pm)
    named_only = bool(named) and "why" in fl
    comp = sorted((v for v in pm.vendors if v.comparable and _money(v)[1]), key=lambda v: int((_money(v)[1] or ("0", None))[0].replace(",", "")))
    if rec and (not named or any(label(v.name) == label(rec[0]["v"]) for v in named) or "why" in fl) and not (named_only and not any(
            label(v.name) == label(rec[0]["v"]) for v in named)):
        out.append(stmt(f"{label(rec[0]['v'])} is recommended: {rec[0]['why']}.", rec[1]))
    if len(comp) >= 2 and (not named or any(v in comp[:2] for v in named)):
        a, b = comp[0], comp[1]
        la, lb = _money(a)[1], _money(b)[1]
        if la and lb:
            out.append(stmt(f"{label(a.name)}'s leveled total (INR {la[0]}) is lower than {label(b.name)}'s (INR {lb[0]}).", la[1], lb[1]))
    for v in scope:
        nc = v.find("is not comparable")
        if nc:
            m = re.search(r"Unpriced scope: (.*?)\.", nc.text)
            why = f"its price leaves out {m.group(1)}" if m else "its price cannot be put on the same basis as the others"
            out.append(stmt(f"{label(v.name)} is not ranked because {why}.", nc))
        if (w := _warranty(v)) and "below" in w[0]:
            out.append(stmt(f"{label(v.name)}'s warranty is {w[0]}.", w[1]))
        if (t := v.trust()) and t[0].group("label") == "UNVERIFIED":
            out.append(stmt(f"{label(v.name)} is UNVERIFIED for trust: only {t[0].group('pct')}% of checks could be completed.", t[1]))
    if named_only and rec and not any(label(v.name) == label(rec[0]["v"]) for v in named):
        out.append(stmt(f"For context, {label(rec[0]['v'])} is recommended: {rec[0]['why']}.", rec[1]))
    return out[:8]


def _numbers(scope: list[VendorView]) -> list[Statement]:
    out = []
    for v in scope:
        q, lv = _money(v)
        parts, facts = [], []
        if q:
            parts.append(f"quoted {q[0]} {q[1]}")
            facts.append(q[2])
        if lv:
            parts.append(f"leveled total INR {lv[0]}")
            facts.append(lv[1])
        if d := _delivery(v):
            parts.append(f"delivery {d[0]} weeks")
            facts.append(d[1])
        if d := _validity(v):
            parts.append(f"price valid {d[0]} days")
            facts.append(d[1])
        if parts:
            out.append(stmt(f"{label(v.name)}: " + ", ".join(parts) + ".", *facts))
    return out


def _risks(pm: ProjectModel, scope: list[VendorView]) -> list[Statement]:
    out: list[Statement] = []
    for v in scope:
        n = label(v.name)
        if (d := _validity(v)) and "(short)" in d[1].text:
            out.append(stmt(f"{n}'s price is valid for only {d[0]} days, so it can lapse before a decision is made.", d[1]))
        if r := v.find("price escalation"):
            out.append(stmt(f"{n}'s price is not fixed: it has a price variation clause, so the final price can change.", r))
        if r := v.find("taxes:"):
            out.append(stmt(f"{n}: {plain(r.text.split(': ', 1)[1]).rstrip('.')}, so the totals are not on the same tax basis.", r))
        if (w := _warranty(v)) and "below" in w[0]:
            out.append(stmt(f"{n}'s warranty is {w[0]}.", w[1]))
        if (p := _payment(v)) and "advance" in p[0]:
            out.append(stmt(f"{n} asks for an advance: {p[0]}, which puts cash at risk before delivery.", p[1]))
        if exc := v.find("excluded:"):
            out.append(stmt(plain(exc.text).rstrip(".") + ", so these costs are added on top of the quoted price.", exc))
        if v.find("is not comparable"):
            out.append(stmt(f"{n} cannot be ranked until its missing scope is priced.", v.find("is not comparable")))
        if (t := v.trust()) and t[0].group("label") == "UNVERIFIED":
            fails = [d for d, _ in trust_checks(v) if d["res"] == "fail"]
            extra = f" Failed check: {fails[0]['type']} ({fails[0]['ev']})." if fails else ""
            out.append(stmt(f"{n} is UNVERIFIED for trust.{extra}", t[1], *[r for d, r in trust_checks(v) if d["res"] == "fail"][:1]))
    for r in pm.agent("A3") if len(scope) == len(pm.vendors) else []:
        if r.text.startswith("Suspicious content"):
            out.append(stmt(plain(r.text), r))
    return out[:10]


def _next(pm: ProjectModel, scope: list[VendorView]) -> list[Statement]:
    out: list[Statement] = []
    rd = readiness(pm)
    if rd:
        for s in sentence_split(rd[0]["rest"].strip()):
            if len(scope) == len(pm.vendors) or any(label(v.name) in s or v.name in s for v in scope):
                out.append(stmt(s, rd[1]))
    for v in scope:
        if (nc := v.find("is not comparable")) and (m := re.search(r"Unpriced scope: (.*?)\.", nc.text)):
            out.append(stmt(f"Ask {label(v.name)} to price {m.group(1)} so its bid can be compared.", nc))
        if (t := v.trust()) and t[0].group("label") == "UNVERIFIED":
            out.append(stmt(f"Ask {label(v.name)} for the documents behind the unchecked items so Vendor trust can finish its checks.", t[1]))
        if (d := _validity(v)) and "(short)" in d[1].text:
            out.append(stmt(f"Ask {label(v.name)} to extend the price validity (now {d[0]} days) before any decision.", d[1]))
    return out[:8]


def _evidence(pm: ProjectModel, scope: list[VendorView], attrs: list[str], named: list[VendorView]) -> list[Statement]:
    out: list[Statement] = []
    targets = named or scope[:3]
    for v in targets:
        for a in (attrs or ["price"])[:2]:
            lines = pm.vendor_lines(v, DOC_RX.get(a, DOC_RX["price"]))
            if lines:
                f = lines[0]
                out.append(stmt(f"{label(v.name)}'s bid says: \"{plain(f.quote)}\"", f))
    return out[:5]


def _followups(pm: ProjectModel, scope: list[VendorView], named: list[VendorView]) -> list[str]:
    rec = recommended(pm)
    other = (named or scope)[0] if (named or scope) else None
    cands = []
    if rec:
        cands.append(f"Why is {label(rec[0]['v'])} recommended?")
    cands += [compare_question(len(pm.vendors)), "What are the main risks before awarding?", "What is the award readiness status?"]
    if other:
        cands += [f"What is the status of {label(other.name)}'s trust checks?", f"What are the risks in {label(other.name)}'s bid?"]
    return cands


def bid_plan(q: str, pm: ProjectModel, fl: set[str]) -> Plan | None:
    if not pm.vendors:
        return None
    named = [v for v in pm.vendors if mentions(v, q)]
    scope = named or pm.vendors
    attrs = attrs_of(q)
    p = Plan("bids")
    p.direct = _direct(q, pm, scope, named, attrs, fl)
    if not p.direct:
        return None
    p.why = _why(pm, scope, named, fl)
    if "trust" in attrs and named:
        p.why += [stmt(f"{label(v.name)} trust note: {plain(t)}.", r) for v in named for t, r in trust_reasons(v)][:4]
    p.table = vendor_table(pm, scope, attrs)
    p.numbers = _numbers(scope)
    p.risks = _risks(pm, scope)
    p.nxt = _next(pm, scope)
    p.evidence = _evidence(pm, scope, attrs, named)
    p.followups = _followups(pm, scope, named)
    p.guidance = GUIDANCE
    return p
