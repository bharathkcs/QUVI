"""Step 6 (TRACK03 gap plan): pre-qualification scorecard on top of Vendor trust.

Five areas (licensing, safety, financial, legal, references), each pass / flag / fail / not_checked with evidence, source,
time and reason; an overall verdict with reasons and confidence. Mock data is labelled as mock. Nothing is guessed: an
area with no source is not_checked with the reason. Synthetic vendors only."""
from __future__ import annotations

from typing import Any

import pytest

from app.agents.a2_vendor_trust.agent import Check, RegistryProvider, VendorTrustAgent
from app.agents.a2_vendor_trust.scorecard import AREAS, build_scorecard

NOW = "2026-12-07T10:00:00+00:00"


def _check(t: str, result: str, src: str | None = "registry (test)", url: str | None = "https://example.test/r") -> dict[str, Any]:
    return {"type": t, "result": result, "evidence": f"{t} {result}", "source_name": src, "source_url": url,
            "checked_at": NOW, "provider": "test"}


ALL_PASS = [_check(t, "pass") for t in ("tax_registration", "company_registration", "bank_name_match", "price_sanity",
                                         "debarment", "court_cases", "references")]


def _card(checks: list[dict[str, Any]], certs: list[dict[str, Any]] | None = None, mode: str = "live") -> dict[str, Any]:
    return build_scorecard(checks, certs or [], {"mode": mode, "name": mode, "checked_at": NOW})


def test_five_areas_each_with_status_evidence_source_time_reason() -> None:
    card = _card(ALL_PASS)
    assert set(card["areas"]) == set(AREAS) == {"licensing", "safety", "financial", "legal", "references"}
    for area in card["areas"].values():
        assert {"status", "evidence", "source_url", "sources", "checked_at", "reason"} <= set(area)
        assert area["status"] in ("pass", "flag", "fail", "not_checked")


def test_all_checked_and_passed_except_safety_is_a_flag_not_a_pass() -> None:
    card = _card(ALL_PASS)
    assert card["areas"]["licensing"]["status"] == "pass"
    assert card["areas"]["safety"]["status"] == "not_checked"           # no safety source: never a guess
    assert "safety" in card["areas"]["safety"]["reason"].lower()
    assert card["overall"] == "flag" and any("safety" in r.lower() for r in card["reasons"])
    assert card["confidence"] == pytest.approx(0.8)                     # 4 of 5 areas checked


def test_a_valid_safety_certificate_passes_safety() -> None:
    certs = [{"kind": "iso", "number": "ISO45001-SYN-01", "status": "VALID", "valid_to": "2028-01-01", "reason": None}]
    card = _card(ALL_PASS, certs)
    assert card["areas"]["safety"]["status"] == "pass" and card["overall"] == "pass"
    assert card["confidence"] == 1.0


def test_any_fail_fails_its_area_and_the_overall() -> None:
    checks = [c if c["type"] != "debarment" else _check("debarment", "fail") for c in ALL_PASS]
    card = _card(checks)
    assert card["areas"]["legal"]["status"] == "fail" and card["overall"] == "fail"
    assert any("legal" in r.lower() for r in card["reasons"])


def test_not_found_is_a_flag() -> None:
    checks = [c if c["type"] != "tax_registration" else _check("tax_registration", "not_found") for c in ALL_PASS]
    assert _card(checks)["areas"]["licensing"]["status"] == "flag"


def test_nothing_checked_is_never_a_pass() -> None:
    card = _card([_check(t, "not_checked", None, None) for t in ("tax_registration", "debarment", "references")])
    assert all(a["status"] == "not_checked" for a in card["areas"].values())
    assert card["overall"] == "not_checked" and card["confidence"] == 0.0


def test_mock_mode_is_labelled() -> None:
    card = _card(ALL_PASS, mode="mock")
    assert card["mode"] == "mock" and "sample" in card["label"].lower() and "not a real check" in card["label"].lower()
    live = _card(ALL_PASS, mode="live")
    assert live["mode"] == "live" and "sample" not in live["label"].lower()


# ---------------------------------------------------------------- inside the Vendor trust envelope
class _Empty(RegistryProvider):
    name = "live"

    def lookup(self, identity: dict[str, Any]) -> dict[str, Any] | None:
        return None

    def debarment(self) -> dict[str, Any]:
        return {"names": [], "source": "no lists", "url": None, "entries": [], "loaded": False}


def test_vendor_trust_result_carries_the_scorecard() -> None:
    env = VendorTrustAgent().run("Vendor A Switchgear Pvt Ltd (synthetic)", form={"gstin": "33XXXXX0000X1Z0"})
    card = env.result["scorecard"]
    assert card["mode"] == "mock" and set(card["areas"]) == set(AREAS)
    assert card["areas"]["licensing"]["status"] in ("pass", "flag")


def test_no_provider_answers_not_checked_with_reasons() -> None:
    env = VendorTrustAgent(provider=_Empty()).run("Unknown Example Works (synthetic)")
    card = env.result["scorecard"]
    assert card["overall"] in ("not_checked", "flag")
    for name in ("licensing", "legal", "safety"):
        assert card["areas"][name]["status"] == "not_checked" and card["areas"][name]["reason"]


def test_check_result_error_counts_as_not_checked() -> None:
    assert Check("debarment", "error").result == "error"
    card = _card([_check("debarment", "error", None, None), _check("court_cases", "error", None, None)])
    assert card["areas"]["legal"]["status"] == "not_checked"


def test_mcp_prequalify_vendor_tool() -> None:
    from app import mcp_server
    from app.db import init_db
    init_db()                                                    # as mcp_server.main() does at start-up
    out = mcp_server.prequalify_vendor("Vendor A Switchgear Pvt Ltd (synthetic)", "IN", {"gstin": "33XXXXX0000X1Z0"})
    assert out["mode"] == "mock" and set(out["areas"]) == set(AREAS) and out["vendor"]
