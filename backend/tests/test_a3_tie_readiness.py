"""ADR 0007: a package decided inside the tie band is READY_WITH_CONDITIONS; sensitivity findings become conditions."""
from app.agents.a3_bid_leveling.analysis import DECISION_SENSITIVE, award_readiness


def _vendor():
    return {"vendor": "A", "review": [], "anomalies": [], "adders": []}


def test_tie_with_decision_sensitive_check_is_ready_with_conditions():
    rec = {"vendor": "A", "tie_band": True, "gap_text": "Tie within 1%", "buyer_decision": "buyer decides"}
    sens = [{"status": DECISION_SENSITIVE, "message": "tax basis flips the winner"}]
    out = award_readiness(rec, [_vendor()], sens, [], [], {"A": "VERIFIED"})
    assert out["status"] == "READY_WITH_CONDITIONS" and not out["blockers"]
    assert any("tax basis flips the winner" in c for c in out["conditions"])


def test_non_tie_decision_sensitive_check_still_blocks():
    rec = {"vendor": "A", "tie_band": False}
    sens = [{"status": DECISION_SENSITIVE, "message": "tax basis flips the winner"}]
    out = award_readiness(rec, [_vendor()], sens, [], [], {"A": "VERIFIED"})
    assert out["status"] == "NOT_READY"


def test_tie_with_unverified_total_on_winner_is_still_blocked():
    rec = {"vendor": "A", "tie_band": True, "gap_text": "Tie", "buyer_decision": None}
    v = {**_vendor(), "review": ["TOTAL_UNVERIFIED"]}
    assert award_readiness(rec, [v], [], [], [], {"A": "VERIFIED"})["status"] == "NOT_READY"
