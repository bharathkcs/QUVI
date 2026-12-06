"""A7-01..A7-08: latest safe PO date, expected delay beyond float, project network (CPM + joint Monte Carlo,
delay caused), recovery re-simulation, Suez/Cape mixture, plant-city events, separate RNG streams, po_date and
delivered basis. The 5-package numbers are worked by hand in tests/fixtures/schedule/README.md."""
import json
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pytest

from app.agents.a7_delivery_risk import network as net
from app.agents.a7_delivery_risk.agent import DeliveryRiskAgent, RiskInputs

FIX = json.loads((Path(__file__).parent / "fixtures/schedule/five_packages.json").read_text(encoding="utf-8"))
EXP = FIX["expected"]
TODAY = date(2026, 12, 4)


def _nodes():
    return [net.Node(n["code"], n["procure_days"], n["install_days"]) for n in FIX["nodes"]]


def _links():
    return [net.Link(x["pred"], x["succ"], x["lag_days"]) for x in FIX["links"]]


def _samples():
    return {k: np.asarray(v, float) for k, v in FIX["samples"].items()}


# ------------------------------------------------------------------ A7-03 hand case
def test_cpm_matches_hand_exactly():
    c = net.cpm(_nodes(), _links())
    assert c["finish"] == EXP["cpm_finish_day"]
    assert c["critical_path"] == EXP["critical_path"]
    for k in ("early_start", "early_finish", "late_start", "total_float"):
        assert {code: v[k] for code, v in c["nodes"].items()} == EXP[k], k
    assert net.day_to_date(FIX["start_date"], c["finish"]) == EXP["cpm_finish_date"]


def test_mc_finish_and_delay_caused_ranking_match_hand():
    s = _samples()
    fin = net.finish_samples(_nodes(), _links(), s)
    assert list(fin) == EXP["mc_finish_samples"]
    assert net.p80(fin) == EXP["mc_finish_p80"]
    ranked = net.delay_caused(_nodes(), _links(), s)
    assert [r["item"] for r in ranked] == EXP["ranking"]
    assert {r["item"]: r["delay_caused_days"] for r in ranked} == EXP["delay_caused"]


def test_project_summary_shape():
    out = net.project_network(_nodes(), _links(), _samples(), start=FIX["start_date"])
    assert out["cpm"]["finish_date"] == EXP["cpm_finish_date"] and out["mc"]["finish_p80_days"] == 155
    assert out["mc"]["finish_p80_date"] == net.day_to_date(FIX["start_date"], 155)
    assert out["ranking"][0]["item"] == "E" and out["method"]["p80"].startswith("nearest-rank")


def test_cycle_is_rejected():
    with pytest.raises(ValueError, match="cycle"):
        net.cpm(_nodes(), _links() + [net.Link("E", "C", 0)])


def test_unknown_link_node_rejected():
    with pytest.raises(ValueError, match="unknown"):
        net.cpm(_nodes(), [net.Link("A", "Z", 0)])


# ------------------------------------------------------------------ A7-04 recovery through the network
def test_recovery_resimulated_through_network():
    s = _samples()
    faster_e = s["E"] - 20                                 # e.g. air freight on E: 20 days earlier in every draw
    r = net.recovery_effect(_nodes(), _links(), s, "E", faster_e, action="air_freight", cost=1_200_000)
    # draws become 160, 135, 145, 142, 130 -> P80 = 145; saved 155 - 145 = 10
    assert r["finish_p80_before"] == 155 and r["finish_p80_after"] == 145 and r["project_days_saved_p80"] == 10
    assert r["cost"] == 1_200_000 and r["cost_per_day_saved"] == 120_000
    none = net.recovery_effect(_nodes(), _links(), s, "C", s["C"] - 10, action="expedite", cost=50_000)
    assert none["project_days_saved_p80"] == 0 and none["cost_per_day_saved"] is None


def test_recovery_options_via_agent_inputs():
    """Recovery options rerun the item's own Monte Carlo (same draws) and then the network."""
    inputs = {n.code: _ri(n.code, lead={"p10": n.procure_days / 7 * 0.9, "p50": n.procure_days / 7, "p90": n.procure_days / 7 * 1.4})
              for n in _nodes()}
    out = net.recovery_options(_nodes(), _links(), inputs, n=2000, seed=7,
                               options=[{"item": "A", "action": "expedite", "over": {"expedite_pct": 20}, "cost": 300000},
                                        {"item": "C", "action": "expedite", "over": {"expedite_pct": 20}, "cost": 10000}])
    by = {(o["item"], o["action"]): o for o in out}
    assert by[("A", "expedite")]["project_days_saved_p80"] > 0
    assert by[("A", "expedite")]["project_days_saved_p80"] >= by[("C", "expedite")]["project_days_saved_p80"]
    assert out == sorted(out, key=lambda o: -o["project_days_saved_p80"])


def _ri(code, lead, **kw):
    a = dict(item_code=code, required_on_site=date(2027, 9, 1), total_float_days=10, lead_weeks=lead,
             submittal_state="approved", release_date=TODAY, ship_mode="road", today=TODAY,
             fixed={"transport": 0, "customs": 0, "last_mile": 0, "disruption": 0})
    a.update(kw)
    return RiskInputs(**a)


# ------------------------------------------------------------------ A7-01 / A7-02
def _fixed_inp(**kw):
    a = dict(item_code="A", required_on_site=date.fromisoformat(EXP["need_by_A"]), total_float_days=0,
             lead_weeks={"p10": 12, "p50": 12, "p90": 12}, submittal_state="approved", ship_mode="road", today=TODAY,
             fixed={"transport": 4, "customs": 0, "last_mile": 2, "disruption": 0})
    a.update(kw)
    return RiskInputs(**a)


def test_latest_safe_po_date_matches_hand():
    r = DeliveryRiskAgent().run(_fixed_inp()).result
    assert r["latest_safe_po_date"] == EXP["latest_safe_po_date_A"]
    assert r["po_to_site_p80_days"] == 90
    assert r["place_po_text"] == "Place PO by 14 Jan 2027 (P80)" and r["po_overdue"] is False


def test_latest_safe_po_date_red_when_past():
    r = DeliveryRiskAgent().run(_fixed_inp(today=date(2027, 2, 1))).result
    assert r["po_overdue"] is True and r["flag"] == "red"
    placed = DeliveryRiskAgent().run(_fixed_inp(today=date(2027, 2, 1), po_date=date(2027, 1, 10))).result
    assert placed["po_overdue"] is False                                  # PO already placed before the deadline


def test_expected_delay_beyond_float():
    inp = _fixed_inp(release_date=date(2027, 1, 1), lead_weeks={"p10": 40, "p50": 40, "p90": 40},
                     required_on_site=date(2027, 10, 4), total_float_days=5)
    r = DeliveryRiskAgent().run(inp).result
    # arrival = 1 Jan 2027 + 280 + 4 + 2 = day 286; need-by is day 276; float 5 -> 286 - 281 = 5 days
    assert r["expected_delay_days"] == 10.0 and r["expected_delay_beyond_float_days"] == 5.0


# ------------------------------------------------------------------ A7-08
def test_po_date_sets_start_and_delivered_skips_transit():
    r = DeliveryRiskAgent().run(_fixed_inp(po_date=date(2027, 3, 1), fixed={})).result
    assert r["start_date"] == "2027-03-01"
    sim = DeliveryRiskAgent().simulate(_fixed_inp(quote_basis="delivered", ship_mode="sea", is_import=True, fixed={}), n=500)
    assert np.all(sim["components"]["transport"] == 0) and np.all(sim["components"]["customs"] == 0)
    sea = DeliveryRiskAgent().simulate(_fixed_inp(ship_mode="sea", is_import=True, fixed={}), n=500)
    assert np.all(sea["components"]["transport"] > 0)


# ------------------------------------------------------------------ A7-05
SUEZ = {"id": "S", "status": "confirmed", "delay_low": 10, "delay_high": 14, "location": "Suez Canal"}
CAPE = {"id": "C", "status": "confirmed", "delay_low": 20, "delay_high": 30, "location": "Cape of Good Hope"}


def _sea(events, lane="HAM-SUEZ-MAA"):
    return _fixed_inp(ship_mode="sea", lane_code=lane, sea_base_days=24, is_import=True, events=events,
                      fixed={"transport": 24, "customs": 0, "last_mile": 2})


def test_suez_and_cape_never_stack():
    ag = DeliveryRiskAgent()
    s = ag.simulate(_sea([SUEZ]), n=4000, seed=1)["components"]["disruption"]
    sc = ag.simulate(_sea([SUEZ, CAPE]), n=4000, seed=1)["components"]["disruption"]
    c = ag.simulate(_sea([CAPE]), n=4000, seed=1)["components"]["disruption"]
    stay = ag.simulate(_sea([SUEZ], lane=None), n=4000, seed=1)["components"]["disruption"]   # the Suez delay itself
    cape_alone = ag.simulate(_sea([CAPE], lane=None), n=4000, seed=1)["components"]["disruption"]
    assert np.all(sc <= stay + 1e-9) and np.all(s <= stay + 1e-9)       # one route per draw: never more than staying
    assert np.all(sc < stay + cape_alone + 12 + 1e-9) and sc.mean() < stay.mean() + cape_alone.mean()   # never the sum
    assert np.all(c == 0)                                                # Cape is not on the route unless the cargo diverts


def test_long_suez_closure_diverts_via_cape():
    long_suez = {**SUEZ, "delay_low": 60, "delay_high": 90}
    ag = DeliveryRiskAgent()
    d = ag.simulate(_sea([long_suez, CAPE]), n=4000, seed=1)["components"]["disruption"]
    stay = ag.simulate(_sea([long_suez], lane=None), n=4000, seed=1)["components"]["disruption"]
    diverted = d < stay - 1e-9
    assert 0.3 < diverted.mean() < 0.6                                   # about half divert (route_divert_probability 0.5)
    assert np.all(d[diverted] <= 12 + 30 + 1e-9)                          # Cape branch: 12 extra days + Cape delay
    assert np.all(d <= stay + 1e-9) and d.max() < 90 + 30                 # never Suez + Cape


def test_exclusive_group_without_lane_takes_max_not_sum():
    d = DeliveryRiskAgent().simulate(_sea([SUEZ, CAPE], lane=None), n=4000, seed=1)["components"]["disruption"]
    assert d.max() <= 30 + 1e-9


# ------------------------------------------------------------------ A7-07
def test_separate_rng_streams():
    ag = DeliveryRiskAgent()
    a, b = ag._uniforms(5000, 11, 1), ag._uniforms(5000, 11, 4)
    for k in ("fab", "ship", "cus", "site", "rev_now"):
        assert np.array_equal(a[k], b[k]), k                             # adding events does not shift other factors
    r = np.corrcoef(a["rev_r"][:, 0], a["rev_r"][:, 1])[0, 1]
    assert abs(r) < 0.05
    assert abs(np.corrcoef(a["rev_now"], a["rev_r"][:, 1])[0, 1]) < 0.05


def test_joint_draw_correlation_matches_config():
    from app.config import load_yaml
    rho = load_yaml("risk.yaml")["joint"]["fabrication_correlation"]
    U = net.joint_uniforms(["X", "Y", "Z"], lanes={"X": "L1", "Y": "L1", "Z": "L2"}, event_ids={}, n=40000, seed=3)
    from scipy.stats import norm  # noqa: F401  (scipy ships with scikit-learn)
    zx, zy = norm.ppf(U["X"]["fab"]), norm.ppf(U["Y"]["fab"])
    assert abs(np.corrcoef(zx, zy)[0, 1] - rho) < 0.03
    assert np.array_equal(U["X"]["ship"], U["Y"]["ship"])                 # same lane -> same draw
    assert abs(np.corrcoef(U["X"]["ship"], U["Z"]["ship"])[0, 1]) < 0.03


def test_joint_samples_reproducible():
    inputs = {n.code: _ri(n.code, lead={"p10": 10, "p50": 12, "p90": 16}) for n in _nodes()}
    a = net.joint_samples(inputs, n=500, seed=5, start=TODAY)
    b = net.joint_samples(inputs, n=500, seed=5, start=TODAY)
    assert all(np.array_equal(a[k], b[k]) for k in a)


# ------------------------------------------------------------------ A7-06
def test_active_events_include_plant_city():
    from sqlalchemy.orm import sessionmaker

    from app import models as M
    from app.conductor.workflow import active_events_for
    from app.db import get_engine
    M.Base.metadata.create_all(get_engine())
    with sessionmaker(get_engine())() as db:
        db.add(M.WatchEventRow(group_id="t-a706-plant", location="Testpur (synthetic)", category="factory_fire", severity_final=7,
                               status="confirmed", data={"status": "confirmed", "expected_delay_days_low": 14,
                                                         "expected_delay_days_high": 30}))
        db.add(M.WatchEventRow(group_id="t-a706-cape", location="Cape of Good Hope", category="weather", severity_final=5,
                               status="reported", data={"status": "reported", "expected_delay_days_low": 3,
                                                        "expected_delay_days_high": 6}))
        db.flush()
        it = M.Item(code="T-A706", name="x", origin_city="Testpur (synthetic)", route=["Port of Hamburg", "Suez Canal"],
                    lane_code="HAM-SUEZ-MAA")
        ev = {e["id"]: e for e in active_events_for(db, it)}
        assert ev["t-a706-plant"]["kind"] == "plant" and ev["t-a706-plant"]["location"] == "Testpur (synthetic)"
        assert ev["t-a706-cape"]["kind"] == "route_alternative"
        db.rollback()


def test_plant_event_hits_fabrication_even_by_air():
    plant = {"id": "P", "status": "confirmed", "delay_low": 20, "delay_high": 20, "location": "Testpur", "kind": "plant"}
    d = DeliveryRiskAgent().simulate(_fixed_inp(ship_mode="air", events=[plant], fixed={}), n=2000, seed=2)["components"]
    assert d["disruption"].max() == 20 and d["disruption"].mean() > 15


def test_risk_inputs_carry_po_date_and_basis():
    assert "po_date" in RiskInputs.__dataclass_fields__ and "quote_basis" in RiskInputs.__dataclass_fields__
    assert timedelta(days=1)


# ------------------------------------------------------------------ API
def test_critical_path_endpoint():
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import sessionmaker

    from app import models as M
    from app.db import get_engine
    from app.main import app
    with TestClient(app) as c:
        assert c.post("/api/v1/identify", json={"name": "Asha Test", "email": "asha.a7@example.com"}).status_code == 200
        pid = c.post("/api/v1/projects/demo").json()["id"]
        with sessionmaker(get_engine())() as db:
            db.add(M.ScheduleLink(project_id=pid, pred="SWG-01", succ="TX-02", lag_days=7))
            db.commit()
        r = c.get(f"/api/v1/projects/{pid}/critical-path")
        assert r.status_code == 200
        body = r.json()
        assert {"cpm", "mc", "ranking", "excluded", "links"} <= set(body)
        assert body["links"] == [{"pred": "SWG-01", "succ": "TX-02", "lag_days": 7.0}]
        assert body["cpm"]["critical_path"] and body["mc"]["finish_p80_date"]
        codes = {n["code"] for n in body["cpm"]["nodes"]} | {e["code"] for e in body["excluded"]}
        assert {"SWG-01", "CH-03", "GEN-02", "TX-02"} <= codes
        assert c.get("/api/v1/projects/nope/critical-path").status_code == 404
