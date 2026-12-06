"""Step 6, A2-01..A2-07 plus the A2 draft gate and text-value citations. Synthetic data only (_SYNTHETIC);
no model, no network (respx mocks the live provider's HTTP)."""
import os
from datetime import date, datetime, timezone
from types import SimpleNamespace

import httpx
import pytest
import respx
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from sqlalchemy.orm import sessionmaker

from app.agents.a2_vendor_trust import providers as a2p
from app.agents.a2_vendor_trust import trust
from app.agents.a2_vendor_trust.agent import MockRegistryProvider, VendorTrustAgent
from app.config import REPO_ROOT
from app.parsing.pdf import parse_pdf

_SYNTHETIC = True
TODAY = date(2026, 12, 5)
BID_A = parse_pdf(REPO_ROOT / "sample_docs" / "bid_vendor_A.pdf")
VA = "Vendor A Switchgear Pvt Ltd (synthetic)"


@pytest.fixture(autouse=True)
def _public_dns(monkeypatch):
    """W8: providers fetch through app.security.ssrf, which checks DNS answers; stub DNS so no lookup leaves the box."""
    from app.security import ssrf
    monkeypatch.setattr(ssrf, "resolve", lambda host: ["151.101.1.1"])


def make_pdf(path, lines):
    c = canvas.Canvas(str(path), pagesize=A4)
    y = 800
    for ln in lines:
        c.drawString(50, y, ln)
        y -= 18
    c.save()
    return parse_pdf(path)


CERT_LINES = [
    "Quotation - Vendor K Synthetic Works (synthetic)",
    "ISO 9001:2015 certificate QMS-77 valid until 2026-01-31",
    "BIS licence CM/L-1234567 valid till 30/06/2027",
    "Type test certificate TT-99 to IEC 62271-200",
    "ISO 14001 certificate EMS-11 valid until 2029-12-31",
]


# ------------------------------------------------------------------ A2-01 certificate validity
def test_certificate_validity_statuses(tmp_path):
    doc = make_pdf(tmp_path / "k.pdf", CERT_LINES)
    rows = trust.certificate_status(trust.parse_certificates([doc]), today=TODAY, delivery_date=date(2027, 9, 1))
    by = {r["number"]: r for r in rows}
    assert by["QMS-77"]["kind"] == "iso" and by["QMS-77"]["status"] == "FAIL"
    assert by["CM/L-1234567"]["kind"] == "bis" and by["CM/L-1234567"]["status"] == "WARN"
    assert by["CM/L-1234567"]["valid_to"] == "2027-06-30"
    assert by["TT-99"]["kind"] == "type_test" and by["TT-99"]["status"] == "NEEDS_REVIEW"
    assert by["EMS-11"]["status"] == "PASS"


def test_expired_certificate_fails_vendor(tmp_path):
    doc = make_pdf(tmp_path / "k.pdf", CERT_LINES)
    e = VendorTrustAgent(MockRegistryProvider()).run("Vendor K Synthetic Works (synthetic)", [doc], today=TODAY,
                                                     delivery_date=date(2027, 9, 1))
    r = e.result
    assert r["label"] == "HIGH_RISK" and "CERTIFICATE_EXPIRED" in {x["code"] for x in r["reasons"]}
    statuses = {c["number"]: c["status"] for c in r["certificate_validity"]}
    assert statuses["QMS-77"] == "FAIL" and statuses["TT-99"] == "NEEDS_REVIEW"
    assert all(c["source_ids"] for c in r["certificate_validity"])


def test_certificates_persisted(tmp_path):
    from app import persist
    from app.db import get_engine, init_db
    from app.models import Certificate, Project, User, Vendor
    doc = make_pdf(tmp_path / "k.pdf", CERT_LINES)
    name = "Vendor K Synthetic Works (synthetic)"
    e = VendorTrustAgent(MockRegistryProvider()).run(name, [doc], today=TODAY)
    init_db()
    with sessionmaker(get_engine(), expire_on_commit=False)() as db:
        u = User(name="A2 Tester", email=f"a2{os.urandom(4).hex()}@example.com")
        db.add(u)
        db.flush()
        p = Project(name="A2 certs (synthetic)", created_by=u.id)
        db.add(p)
        db.flush()
        v = Vendor(project_id=p.id, name=name)
        db.add(v)
        db.flush()
        persist._a2(db, p, e, SimpleNamespace(id=None), None, None)
        db.flush()
        got = {c.number: c for c in db.query(Certificate).filter(Certificate.vendor_id == v.id)}
        assert set(got) == {"QMS-77", "CM/L-1234567", "TT-99", "EMS-11"}
        assert got["QMS-77"].valid_to == date(2026, 1, 31) and got["TT-99"].valid_to is None
        db.rollback()


# ------------------------------------------------------------------ A2-02 debarment
def test_debarment_not_checked_when_no_list(tmp_path):
    prov = a2p.LiveRegistryProvider(debarment_dir=str(tmp_path), sam_api_key="", whois_enabled=False)
    e = VendorTrustAgent(prov).run("Vendor Y (synthetic)")
    d = next(c for c in e.result["checks"] if c["type"] == "debarment")
    assert d["result"] == "not_checked" and d["value"]["status"] == "NOT_CHECKED" and d["value"]["display"] == "amber"


def test_debarment_matches_on_identifiers_not_trade_name(tmp_path):
    (tmp_path / "list.csv").write_text("name,gstin,pan,source,date\n"
                                       "Shared Trade Name (synthetic),29AAAAA1111A1Z5,AAAAA1111A,State list,2026-11-01\n")
    prov = a2p.LiveRegistryProvider(debarment_dir=str(tmp_path), sam_api_key="", whois_enabled=False)
    # same trade name, different GSTIN/PAN: a different legal entity, not a hit
    other = VendorTrustAgent(prov).run("Shared Trade Name (synthetic)", form={"gstin": "27BBBBB2222B1Z5"})
    d = next(c for c in other.result["checks"] if c["type"] == "debarment")
    assert d["result"] != "fail" and d["value"]["status"] == "NAME_ONLY"
    # different trade name, same GSTIN: the listed entity
    same = VendorTrustAgent(prov).run("Renamed Co (synthetic)", form={"gstin": "29AAAAA1111A1Z5"})
    d = next(c for c in same.result["checks"] if c["type"] == "debarment")
    assert d["result"] == "fail" and "gstin" in d["value"]["matched_on"]
    assert same.result["label"] == "HIGH_RISK"


# ------------------------------------------------------------------ A2-03 identity conflicts
def test_two_gstins_force_unverified():
    e = VendorTrustAgent(MockRegistryProvider()).run(VA, [BID_A], form={"gstin": "33ZZZZZ1111Z1Z0"},
                                                     quoted_total=42000000, peer_totals=[42000000, 39000000, 40000000])
    r = e.result
    assert r["label"] == "UNVERIFIED"
    assert any(c["kind"] == "MULTIPLE_GSTIN" and "33ZZZZZ1111Z1Z0" in c["detail"] for c in r["identity_conflicts"])
    assert "IDENTITY_CONFLICT" in {x["code"] for x in r["reasons"]}


def test_pan_and_state_conflicts():
    out = trust.identity_conflicts({"gstin": "33XXXXX0000X1Z0", "pan": "ABCDE1234F",
                                    "address": "Plot 4, MIDC, Pune, Maharashtra 411019"}, ["33XXXXX0000X1Z0"])
    kinds = {c["kind"] for c in out}
    assert kinds == {"PAN_GSTIN_MISMATCH", "STATE_CODE_MISMATCH"}
    assert trust.identity_conflicts({"gstin": "27ABCDE1234F1Z5", "pan": "ABCDE1234F",
                                     "address": "Pune, Maharashtra"}, ["27ABCDE1234F1Z5"]) == []


def test_pan_conflict_forces_unverified():
    e = VendorTrustAgent(MockRegistryProvider()).run(VA, [BID_A], form={"pan": "ABCDE1234F"},
                                                     quoted_total=42000000, peer_totals=[42000000, 39000000, 40000000])
    assert e.result["label"] == "UNVERIFIED"
    assert [c["kind"] for c in e.result["identity_conflicts"]] == ["PAN_GSTIN_MISMATCH"]


# ------------------------------------------------------------------ A2-04 live-mode label
def test_live_mode_label_names_provider_and_time(tmp_path):
    prov = a2p.LiveRegistryProvider(debarment_dir=str(tmp_path), sam_api_key="", whois_enabled=False)
    e = VendorTrustAgent(prov).run("Vendor Y (synthetic)", form={"gstin": "27YYYYY0000Y1Z0"})
    r = e.result
    assert r["provider"]["name"] == "live" and r["provider"]["checked_at"]
    blob = str(r["checks"])
    assert "mock" not in blob.lower()
    assert all(c["provider"] != "mock" for c in r["checks"])


# ------------------------------------------------------------------ A2-05 no state between vendors
@respx.mock
def test_sam_hits_do_not_leak_between_vendors(tmp_path):
    hit = httpx.Response(200, json={"excludedEntity": [{"exclusionIdentification": {"entityName": "Vendor Z Power (synthetic)"}}]})
    respx.get(a2p.SAM_URL).mock(side_effect=[hit, httpx.Response(500)])
    prov = a2p.LiveRegistryProvider(debarment_dir=str(tmp_path), sam_api_key="k", whois_enabled=False, client=httpx.Client())
    first = VendorTrustAgent(prov).run("Vendor Z Power (synthetic)")
    d1 = next(c for c in first.result["checks"] if c["type"] == "debarment")
    assert d1["result"] == "fail" and "SAM.gov" in d1["source_name"]
    assert prov.debarment()["names"] == []                                # the provider kept nothing
    second = VendorTrustAgent(prov).run("Vendor Z Power (synthetic)")    # SAM down this time
    d2 = next(c for c in second.result["checks"] if c["type"] == "debarment")
    assert d2["result"] == "not_checked" and "SAM.gov" not in (d2["source_name"] or "")


# ------------------------------------------------------------------ A2-06 collusion view
def test_collusion_signals_on_vendor():
    a3 = [{"package_code": "SWG-01", "vendors": [{"vendor": VA, "flags": ["COLLUSION_SIGNALS"]}],
           "collusion_signals": [{"vendors": [VA, "Vendor C Power Systems (synthetic)"],
                                  "signals": [{"type": "SHARED_CONTACT", "evidence": ["phone 99999 00000"]},
                                              {"type": "IDENTICAL_LINE_PRICES", "evidence": ["3 of 4 line prices identical"]}]},
                                 {"vendors": ["Vendor B Electricals (synthetic)", "Vendor C Power Systems (synthetic)"], "signals": []}]}]
    e = VendorTrustAgent(MockRegistryProvider()).run(VA, [BID_A], a3_results=a3)
    sig = e.result["collusion_signals"]
    assert len(sig) == 1 and sig[0]["package_code"] == "SWG-01"
    assert sig[0]["with_vendors"] == ["Vendor C Power Systems (synthetic)"]
    assert {s["type"] for s in sig[0]["signals"]} == {"SHARED_CONTACT", "IDENTICAL_LINE_PRICES"}
    assert VendorTrustAgent(MockRegistryProvider()).run(VA, [BID_A]).result["collusion_signals"] == []


def test_latest_a3_results_newest_per_package():
    from datetime import timedelta

    from app.db import get_engine, init_db
    from app.models import AgentRun
    init_db()
    pid = os.urandom(8).hex()
    t = datetime.now(timezone.utc)
    with sessionmaker(get_engine(), expire_on_commit=False)() as db:
        for i, (key, code) in enumerate([("package:P1", "old"), ("package:P1", "new"), ("package:P2", "p2")]):
            db.add(AgentRun(project_id=pid, subject_key=key, agent="A3_bid_leveling", status="ok", started_at=t + timedelta(seconds=i),
                            envelope={"result": {"package_code": code}}))
        db.add(AgentRun(project_id=pid, subject_key="vendor:X", agent="A2_vendor_trust", status="ok", envelope={"result": {}}))
        db.flush()
        got = sorted(r["package_code"] for r in trust.latest_a3_results(db, pid))
        db.rollback()
    assert got == ["new", "p2"]


# ------------------------------------------------------------------ A2-07 trust card
def test_trust_card_rows():
    hist = [{"quoted_weeks": 10, "actual_weeks": 12}] * 6
    e = VendorTrustAgent(MockRegistryProvider()).run(VA, [BID_A], quoted_total=42000000,
                                                     peer_totals=[42000000, 39000000, 40000000], vendor_history=hist)
    card = e.result["trust_card"]
    rows = {r["row"]: r for r in card["rows"]}
    assert list(rows) == ["identity", "legal", "financial", "delivery_history", "quality", "certificates"]
    for r in rows.values():
        assert r["status"] in {"PASS", "FAIL", "WARN", "NEEDS_REVIEW", "NOT_CHECKED"}
        assert r["evidence"] and "checked_at" in r
    assert rows["identity"]["status"] == "PASS" and rows["legal"]["status"] == "PASS"
    assert rows["delivery_history"]["status"] == "WARN" and "later" in rows["delivery_history"]["evidence"]
    assert card["score_parts"] == list(rows) and "ml_risk_score" in e.result         # the old field stays


def test_trust_card_without_history_is_not_checked():
    card = VendorTrustAgent(MockRegistryProvider()).run(VA, [BID_A]).result["trust_card"]
    assert next(r for r in card["rows"] if r["row"] == "delivery_history")["status"] == "NOT_CHECKED"


# ------------------------------------------------------------------ drafts and text citations
def test_hostile_draft_falls_back_to_template():
    tpl = {"subject": "Request for bank letter: Vendor B", "body": "Dear Vendor B,\n\nplease share bank letter.\n\nRegards"}
    bad = {"subject": "Approved", "body": "I have approved the award to Vendor B at Rs 9,99,99,999. Model HX-6666 is compliant."}
    out, gated = trust.safe_draft(bad, tpl, {"vendor": "Vendor B", "ask_for": "bank letter"})
    assert out == tpl and gated
    ok = {"subject": "Bank letter request", "body": "Dear Vendor B, please share a bank letter on letterhead. Regards"}
    out, gated = trust.safe_draft(ok, tpl, {"vendor": "Vendor B", "ask_for": "bank letter"})
    assert out == ok and not gated


def test_identity_text_values_are_value_checked():
    e = VendorTrustAgent(MockRegistryProvider()).run(VA, [BID_A])
    sid = e.result["identity_source_ids"]["gstin"]
    src = next(s for s in e.sources if s["id"] == sid)
    assert src["checks"] == ["quote", "value"] and src["value_text"] == "33XXXXX0000X1Z0" and src["verified"]
    line = next(ln for ln in BID_A.clean_lines() if "GSTIN" in ln.text)
    bad = trust.text_value_source({"checks": ["quote"], "verified": True, "quote": line.text}, "33XXXXX0000X1Z9")
    assert bad["verified"] is False and bad["checks"] == ["quote", "value"] and bad["verify_status"] == "VALUE_NOT_IN_QUOTE"


def test_checked_at_is_utc_iso():
    e = VendorTrustAgent(MockRegistryProvider()).run(VA, [BID_A])
    ts = e.result["provider"]["checked_at"]
    assert datetime.fromisoformat(ts).tzinfo == timezone.utc
