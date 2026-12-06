"""Long-answer composer, part 5: submittal, schedule, watch events, vendor trust, alternatives and the project overview."""
from __future__ import annotations

import re
from typing import Any

from app.rag.compose_bid import GUIDANCE, bid_plan, mentions
from app.rag.compose_model import (
    ProjectModel,
    Rec,
    alternatives,
    checks,
    delivery_risk,
    drivers,
    events,
    label,
    lead_time,
    overall_verdict,
    plain,
    readiness,
    recommended,
    trust_checks,
    trust_reasons,
)
from app.rag.compose_facts import Statement
from app.rag.compose_plan import Plan, Table, compare_question, flags_of, row, stmt, words

_TOKEN = re.compile(r"[a-z0-9]{4,}")
_GENERIC = {"what", "does", "require", "requires", "spec", "specification", "submittal", "which", "value", "this", "that", "with", "have", "from"}


def _delivery_question(pm: ProjectModel) -> str:
    """A delivery follow-up that names an item this project actually has (never a fixed demo code)."""
    lt = lead_time(pm)
    return f"What is the delivery risk for {lt[0]['item']}?" if lt else "What is the delivery risk?"

TOPICS = [
    ("alternatives", r"alternative|datasheet|substitut|equivalent product|other products?"),
    ("watch", r"\bwatch\b|hormuz|suez|bab[- ]el|chokepoint|supply[- ]chain|shipping|\broute|red sea|geopolit|disruption|\bevents?\b"),
    ("overview",
        r"\boverall\b|where do we stand|the project\b|everything|big picture|what should i do next|next step on this package|what should we do"),
    ("submittal", r"submittal|complian|\bcomply|deviat|clause|type[- ]test|certificate|ambient|enclosure|rated voltage|short[- ]circuit|"
                  r"bus (?:continuous|current)|o&m|\bspec(?:ification)?\b|requirement|resubmit"),
    ("schedule", r"lead[- ]time|delivery (?:risk|range|estimate|date)|\blate\b|delay|required[- ]on[- ]site|arriv|\bp(?:10|50|90)\b|on time"),
    ("trust", r"\btrust|unverified|verified|debar|registration|reliab|blacklist|forensic"),
    ("bids", r"vendor|\bbids?\b|quote|price|cost|cheap|lowest|freight|warrant|validity|payment|\bgst\b|award|recommend|rank|compar|leveled|package"),
]


def detect(q: str, pm: ProjectModel) -> list[str]:
    """Topic candidates in priority order. A vendor named with a bid attribute makes it a bid question."""
    hits = [t for t, rx in TOPICS if re.search(rx, q, re.I)]
    named = any(mentions(v, q) for v in pm.vendors)
    if named and "submittal" not in hits and "alternatives" not in hits:
        hits = [t for t in hits if t not in ("submittal", "schedule", "overview")]
        hits = (["trust"] if re.search(r"\bchecks?\b|trust|verified", q, re.I) else ["bids"]) + hits
    elif re.search(r"\bvendors?\b|\bbids?\b|quoted", q, re.I) and "schedule" in hits and "bids" in hits and not re.search(r"risk|late|p\d\d", q,
        re.I):
        hits.remove("schedule")
    return list(dict.fromkeys(hits))


# ------------------------------------------------------------------------------------------------ submittal
def _focus(q: str, rows: list[tuple[dict[str, str], Rec]]) -> list[tuple[dict[str, str], Rec]]:
    want = {t for t in _TOKEN.findall(q.lower())} - _GENERIC
    found = [(d, r) for d, r in rows if want & set(_TOKEN.findall(d["param"].lower()))]
    return found


def _submittal_risks_next(p: Plan, pm: ProjectModel, bad: list[Any], focus: list[Any], ov: Any) -> None:
    for line in pm.agent("A4"):
        if "not stated in the" in line.text:
            p.risks.append(stmt(plain(line.text), line))
    for text, r in drivers(pm, "A7"):
        if "submittal" in text.lower():
            p.risks.append(stmt(f"Delivery risk driver: {text}.", r))
    for d, r in bad[:4]:
        p.risks.append(stmt(f"{d['param']} {words(d['verdict'])}: it cannot be approved as submitted.", r))
    if bad:
        params = ", ".join(d["param"] for d, _ in bad)
        p.nxt.append(stmt(f"Ask the vendor to correct {params} and resubmit; the verdict stays {words(ov[0]) if ov else 'open'} until then.",
                          *[r for _, r in bad][:6], *(([ov[1]]) if ov else [])))
    for d, r in bad:
        if d["verdict"] == "MISSING":
            p.nxt.append(stmt(f"Request the missing item for clause {d['code']} {d['param']}: {d['sub']}.", r))


def submittal_plan(q: str, pm: ProjectModel, fl: set[str]) -> Plan | None:
    rows = checks(pm)
    if not rows:
        return None
    ov = overall_verdict(pm)
    focus = _focus(q, rows)
    shown = focus or rows
    bad = [(d, r) for d, r in rows if d["verdict"] != "COMPLIES"]
    first = next((r.text.split(" submittal check")[0] for _, r in rows if " submittal check" in r.text), "")
    who = f"{label(first)}'s " if first else ""
    p = Plan("submittal")
    if focus:
        for d, r in focus[:3]:
            p.direct.append(stmt(f"Clause {d['code']} {d['param']}: {words(d['verdict'])}. The spec requires {d['spec']}; the "
                f"submittal states {d['sub']}.", r))
    elif ov:
        names = ", ".join(d["param"] for d, _ in bad) or "none"
        p.direct.append(stmt(f"{who or 'The '}submittal overall verdict: {words(ov[0])}. Items that deviate or are missing: {names}.",
                             ov[1], *[r for _, r in bad]))
    t = Table("Submittal against the spec", ["Clause", "Requirement", "Spec requires", "Submittal states", "Verdict"])
    for d, r in shown:
        spec_line = pm.spec_lines(rf"^{re.escape(d['code'])}\b")
        t.rows.append(row([d["code"], d["param"], d["spec"], d["sub"], words(d["verdict"]).capitalize()], r,
            *(spec_line[:1])))
    p.table = t
    for d, r in (bad if not focus else focus)[:6]:
        p.why.append(stmt(f"{d['param']} (clause {d['code']}): the spec requires {d['spec']}, the submittal states {d['sub']}; rule {d['rule']}.",
            r))
    if ov and ov[1] and not p.why:
        p.why.append(stmt(f"The overall verdict is {words(ov[0])}.", ov[1]))
    p.numbers = [stmt(f"Clause {d['code']} {d['param']}: spec {d['spec']}, submittal {d['sub']}.", r) for d, r in shown[:6]]
    _submittal_risks_next(p, pm, bad, focus, ov)
    p.evidence = [stmt(f"The spec says: \"{plain(f.quote)}\"", f) for d, _ in shown[:3] for f in pm.spec_lines(rf"^{re.escape(d['code'])}\b")[:1]]
    p.followups = [f"Why is the submittal verdict {words(ov[0])}?" if ov else "Which clauses deviate from the spec?", _delivery_question(pm),
        *(["Which alternatives meet every requirement?"] if pm.agent("A8") else [])]
    p.guidance = "Submittal approval is a human decision; use the Approve or Reject button on the submittal screen."
    return p


# ------------------------------------------------------------------------------------------------ schedule
def schedule_plan(q: str, pm: ProjectModel, fl: set[str]) -> Plan | None:
    lt, rk = lead_time(pm), delivery_risk(pm)
    if not lt and not rk:
        return None
    p = Plan("schedule")
    if rk and (fl & {"risk", "why", "next"} or not lt or re.search(r"risk|late|delay|required", q, re.I)):
        d, r = rk
        p.direct.append(stmt(f"There is a {d['p']}% chance of missing the required-on-site date {d['req']}; arrival is "
            f"expected around {d['a50']} (P50).", r))
    if lt:
        d, r = lt
        p.direct.append(stmt(f"Delivery of {d['item']} is estimated at {d['w50']} weeks (P50), within a range of {d['w10']} "
            f"to {d['w90']} weeks (P10 to P90); "
                             "this is a range, not a promise.", r))
    if rk and not any("chance of missing" in s.text for s in p.direct):
        d, r = rk
        p.direct.append(stmt(f"There is a {d['p']}% chance of missing the required-on-site date {d['req']}.", r))
    t = Table("Delivery estimate", ["Measure", "P10", "P50", "P90"])
    if lt:
        d, r = lt
        t.rows.append(row(["Delivery time (weeks)", d["w10"], d["w50"], d["w90"]], r))
        t.rows.append(row([f"Delivery date (release {d['rel']})", d["d10"], d["d50"], d["d90"]], r))
    if rk:
        d, r = rk
        t.rows.append(row([f"Arrival at site (required {d['req']})", d["a10"], d["a50"], d["a90"]], r))
    p.table = t
    p.why = [stmt(f"{text}.", r) for text, r in drivers(pm, "A5") + drivers(pm, "A7")][:6]
    if rk:
        p.numbers.append(stmt(f"Required on site {rk[0]['req']}; chance of missing it {rk[0]['p']}%.", rk[1]))
    if lt:
        p.numbers.append(stmt(f"P10 {lt[0]['w10']} weeks, P50 {lt[0]['w50']} weeks, P90 {lt[0]['w90']} weeks after release on {lt[0]['rel']}.",
            lt[1]))
    if rk and int(rk[0]["p"]) >= 50:
        p.risks.append(stmt(f"The required-on-site date {rk[0]['req']} is likely to be missed: even the earliest arrival (P10 "
            f"{rk[0]['a10']}) is later.", rk[1]))
    for text, r in drivers(pm, "A7"):
        p.risks.append(stmt(f"{text}.", r))
    if any("submittal" in t.lower() for t, _ in drivers(pm, "A7")):
        r = next(r for t, r in drivers(pm, "A7") if "submittal" in t.lower())
        p.nxt.append(stmt("Get the submittal corrected and approved first; its review and resubmittal cycles add to the delivery time.", r))
    if rk and int(rk[0]["p"]) >= 50:
        p.nxt.append(stmt(f"Agree a revised required-on-site date or ask vendors whether a shorter delivery period is "
            f"possible; the current date is {rk[0]['req']}.", rk[1]))
    if lt and not p.nxt:
        p.nxt.append(stmt("Plan to the range and re-check it when a vendor confirms its delivery period.", lt[1]))
    p.followups = ["Why is the delivery risk so high?", "Are there any active watch events?", "What is the status of the submittal?"]
    p.guidance = ""
    return p


# ------------------------------------------------------------------------------------------------ watch
def watch_plan(q: str, pm: ProjectModel, fl: set[str]) -> Plan | None:
    ev = events(pm)
    if not ev:
        return None
    ev.sort(key=lambda x: -int(x[0]["sev"]))
    p = Plan("watch")
    top = ev[0]
    want = [e for e in ev if e[0]["loc"].lower().split()[-1] in q.lower() or e[0]["loc"].lower() in q.lower()] or ev
    for d, r in want[:2] if want is not ev else [top]:
        p.direct.append(stmt(f"{d['loc']}: {d['cat']} (severity {d['sev']}, {d['st']}). {plain(d['msg'])}", r))
    t = Table("Global watch events", ["Location", "Category", "Severity", "Status", "Sources", "First seen", "Impact"])
    for d, r in ev:
        t.rows.append(row([d["loc"], d["cat"], d["sev"], d["st"], d["n"], d["fs"], plain(d["msg"].split(". ", 1)[-1])], r))
    p.table = t
    for d, r in ev:
        m = re.search(r"Severity \d+: (.*?)(?: \(\d+ sources?\))?\.", d["msg"])
        p.why.append(stmt(f"{d['loc']}: {m.group(1) if m else plain(d['msg'])}.", r))
    for d, r in ev:
        aff = re.search(r"Affects (\S+?)\.", d["msg"])
        exp = re.search(r"Expected extra ([\d-]+ days)", d["msg"])
        if aff:
            p.risks.append(stmt(f"{d['loc']} affects {aff.group(1)}" + (f"; expected extra delay {exp.group(1)}." if exp else "."), r))
        p.numbers.append(stmt(f"{d['loc']}: severity {d['sev']}, {d['n']} source(s), first seen {d['fs']}.", r))
    for d, r in ev:
        aff = re.search(r"Affects (\S+?)\.", d["msg"])
        if aff:
            p.nxt.append(stmt(f"Check {aff.group(1)} with its supplier for a different route or a revised delivery date, "
                f"because of the event at {d['loc']}.", r))
    p.followups = [_delivery_question(pm), *([compare_question(len(pm.vendors))] if pm.vendors else []), "What should I do next on this package?"]
    return p


# ------------------------------------------------------------------------------------------------ trust
def trust_plan(q: str, pm: ProjectModel, fl: set[str]) -> Plan | None:
    named = [v for v in pm.vendors if mentions(v, q)]
    scope = [(v, tt[0], tt[1]) for v in (named or pm.vendors) if (tt := v.trust())]
    if not scope:
        return None
    p = Plan("trust")
    for v, m, r in scope:
        p.direct.append(stmt(f"{label(v.name)} is {m.group('label')}: {m.group('pct')}% of trust checks were completed.", r))
    if len(scope) == 1:
        t = Table(f"Trust checks for {label(scope[0][0].name)}", ["Check", "Result", "Evidence"])
        for d, r in trust_checks(scope[0][0]):
            t.rows.append(row([d["type"].capitalize(), d["res"], plain(d["ev"].split("; source")[0])], r))
    else:
        t = Table("Vendor trust labels", ["Vendor", "Label", "Checks completed", "Failed checks", "Checks not done"])
        for v, m, r in scope:
            tc = trust_checks(v)
            fails = [x for x in tc if x[0]["res"] == "fail"]
            nots = [x for x in tc if x[0]["res"] == "not checked"]
            t.rows.append(row([label(v.name), m.group("label"), f"{m.group('pct')}%", ", ".join(d["type"] for d, _ in fails) or "none",
                               ", ".join(d["type"] for d, _ in nots) or "none"], r, *[x[1] for x in fails + nots]))
    p.table = t
    for v, _, _ in scope:
        p.why += [stmt(f"{label(v.name)}: {plain(txt)}.", r) for txt, r in trust_reasons(v)][:3]
    for v, m, r in scope:
        for d, rr in trust_checks(v):
            if d["res"] == "fail":
                p.risks.append(stmt(f"{label(v.name)} failed the {d['type']} check ({plain(d['ev'].split('; source')[0])}).", rr))
        n = [d["type"] for d, _ in trust_checks(v) if d["res"] == "not checked"]
        if n and m.group("label") != "VERIFIED":
            p.risks.append(stmt(f"{label(v.name)} has checks that could not be done: {', '.join(n[:5])}.", r))
        if m.group("label") != "VERIFIED":
            p.nxt.append(stmt(f"Ask {label(v.name)} for the documents behind the unchecked items so Vendor trust can finish its checks.", r))
    if not p.nxt:
        p.nxt.append(stmt("No trust follow-up is needed; re-run Vendor trust if a vendor's documents change.", scope[0][2]))
    p.numbers = [stmt(f"{label(v.name)}: {m.group('label')}, {m.group('pct')}% of checks completed.", r) for v, m, r in scope]
    vendor = label(scope[0][0].name)
    p.followups = [f"What are the risks in {vendor}'s bid?", compare_question(len(pm.vendors)), f"What should we ask {vendor} before proceeding?"]
    return p


# ------------------------------------------------------------------------------------------------ alternatives
def alternatives_plan(q: str, pm: ProjectModel, fl: set[str]) -> Plan | None:
    alts = alternatives(pm)
    if not alts:
        return None
    best = alts[0]
    p = Plan("alternatives")
    p.direct = [stmt(f"{plain(best[0]['prod'])} by {plain(best[0]['mfr'])} meets {best[0]['m']} of {best[0]['t']} requirements and leads the list.",
        best[1])]
    t = Table("Alternative products", ["Product", "Manufacturer", "Requirements met", "Datasheet"])
    for d, r in alts:
        ds = pm.doc_lines(re.escape(d["ds"]))
        t.rows.append(row([plain(d["prod"]), plain(d["mfr"]), f"{d['m']} of {d['t']}", d["ds"]], r, *(ds[:1])))
    p.table = t
    p.why = [stmt("The list is ordered by how many of the spec requirements each datasheet meets.", best[1])]
    for d, r in alts[1:]:
        if d["m"] != d["t"]:
            p.risks.append(stmt(f"{plain(d['prod'])} meets {d['m']} of {d['t']} requirements, so at least one requirement is not met.", r))
    p.numbers = [stmt(f"{plain(d['prod'])}: {d['m']} of {d['t']} requirements met.", r) for d, r in alts]
    p.nxt = [stmt(f"Ask {plain(best[0]['mfr'])} for a formal submittal of {plain(best[0]['prod'])} and run it through "
        f"Submittal check before treating it as equal.", best[1])]
    p.evidence = [stmt(f"The datasheet says: \"{plain(f.quote)}\"", f) for d, _ in alts[:2] for f in pm.doc_lines(re.escape(d["ds"]))[:1]]
    p.followups = ["Compare the submittal values against the spec requirements.", "What is the status of the submittal?",
        "What should I do next on this package?"]
    p.guidance = "Alternatives come only from your own datasheet library; none is approved until its submittal passes."
    return p


# ------------------------------------------------------------------------------------------------ overview
def overview_plan(q: str, pm: ProjectModel, fl: set[str]) -> Plan | None:
    bp = bid_plan("recommended vendor and award readiness", pm, set())
    rows: list[Statement] = []
    p = Plan("overview")
    rec, rd = recommended(pm), readiness(pm)
    if rec:
        p.direct.append(stmt(f"The recommended vendor is {label(rec[0]['v'])} at {rec[0]['amt']}.", rec[1]))
        rows.append(row(["Bids",
            f"Recommended: {label(rec[0]['v'])} at {rec[0]['amt']}; award readiness {rd[0]['s'].lower() if rd else 'not recorded'}"],
                        rec[1], *([rd[1]] if rd else [])))
    if rd:
        p.direct.append(stmt(f"Bid leveling's award readiness is: {rd[0]['s'].replace('_', ' ').lower()}.", rd[1]))
    ov = overall_verdict(pm)
    if ov:
        p.direct.append(stmt(f"The submittal overall verdict is {words(ov[0])}.", ov[1]))
        rows.append(row(["Submittal check", words(ov[0]).capitalize()], ov[1]))
    rk, lt = delivery_risk(pm), lead_time(pm)
    if rk:
        p.direct.append(stmt(f"There is a {rk[0]['p']}% chance of missing the required-on-site date {rk[0]['req']}.", rk[1]))
        rows.append(row(["Delivery risk", f"{rk[0]['p']}% chance of missing {rk[0]['req']}"], rk[1]))
    if lt:
        rows.append(row(["Lead time", f"P50 {lt[0]['w50']} weeks (P10 {lt[0]['w10']}, P90 {lt[0]['w90']})"], lt[1]))
    ev = sorted(events(pm), key=lambda x: -int(x[0]["sev"]))
    if ev:
        rows.append(row(["Global watch", f"{ev[0][0]['loc']}: {ev[0][0]['cat']}, severity {ev[0][0]['sev']}"], ev[0][1]))
    labels = [(v, tt[0], tt[1]) for v in pm.vendors if (tt := v.trust())]
    if labels:
        rows.append(row(["Vendor trust", "; ".join(f"{label(v.name)} {m.group('label')}" for v, m, _ in labels)], *[r for _, _, r in labels]))
    al = alternatives(pm)
    if al:
        rows.append(row(["Alternatives", f"{plain(al[0][0]['prod'])} meets {al[0][0]['m']} of {al[0][0]['t']} requirements"], al[0][1]))
    if not rows:
        return None
    p.table = Table("Project status by area", ["Area", "Status"], rows)
    if bp:
        p.why, p.risks, p.nxt = bp.why, bp.risks, bp.nxt
        p.numbers = bp.numbers
    sp = submittal_plan("submittal", pm, set())
    if sp:
        p.risks += sp.risks[:3]
        p.nxt += sp.nxt[:1]
    for d, r in ev[:1]:
        p.risks.append(stmt(f"{d['loc']}: {d['cat']} (severity {d['sev']}, {d['st']}).", r))
    p.followups = [compare_question(len(pm.vendors)), "Why is the delivery risk so high?",
        "What clarifications should we request before awarding?"]
    p.guidance = GUIDANCE
    return p


BUILDERS = {"alternatives": alternatives_plan, "watch": watch_plan, "overview": overview_plan, "submittal": submittal_plan, "schedule": schedule_plan,
            "trust": trust_plan, "bids": bid_plan}


def plan_for(q: str, pm: ProjectModel) -> Plan | None:
    fl = flags_of(q)
    for topic in detect(q, pm):
        plan = BUILDERS[topic](q, pm, fl)
        if plan and plan.direct:
            return plan
    return None
