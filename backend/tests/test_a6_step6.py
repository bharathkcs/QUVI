"""A6 Step 6: window_hours enforced (A6-01), near-duplicate stories (A6-02), event state machine (A6-03), chokepoints
(A6-04), same-name cities (A6-05), several locations per article (A6-06), world version + "why" chain (A6-07).
Synthetic articles only."""
import random

import pytest

from app.agents.a6_global_watch.agent import GlobalWatchAgent, match_location, match_locations, points, world_version

ITEMS = [{"code": "TX-02", "package": "TX-PKG", "route": ["Jebel Ali", "Strait of Hormuz", "Chennai Port"]},
         {"code": "CH-03", "route": ["Port of Hamburg", "Suez Canal", "Chennai Port"]},
         {"code": "SWG-01", "route": [], "plant_city": "Hyderabad (India)"}]


def art(i, title, ts, domain=None, desc=""):
    return {"url": f"https://{domain or f'site{i}.example'}/a/{i}", "source": domain or f"S{i}", "published_at": ts,
            "title": title, "description": desc}


def ev_at(env, code):
    return [e for e in env.result["events"] if e["location_code"] == code]


# ------------------------------------------------------------------ A6-01
def test_window_hours_limits_corroboration():
    arts = [art(1, "Suez Canal closed indefinitely", "2026-12-01T00:00:00Z"),
            art(2, "Suez Canal shut to all traffic until further notice", "2026-12-02T06:00:00Z")]      # 30 h later
    e = GlobalWatchAgent().run(arts, ITEMS).result["events"][0]
    assert e["sources_count"] == 1 and e["severity_final"] == 7                                     # default window 24 h
    a = GlobalWatchAgent()
    e48 = a.process(arts, ITEMS, window_hours=48)[0]
    assert e48.sources_count == 2 and e48.severity_final == 10


# ------------------------------------------------------------------ A6-02
def test_syndicated_story_counts_once():
    t = "Strait of Hormuz closed to commercial shipping indefinitely after naval incident"
    arts = [art(1, t, "2026-12-04T10:00:00Z", "news-one.example.com"),
            art(2, t.replace("after", "following") + ".", "2026-12-04T10:30:00Z", "wire-copy.example.org")]
    e = GlobalWatchAgent().run(arts, ITEMS).result["events"][0]
    assert e["sources_count"] == 1 and e["capped_single_source"] and e["syndicated_sources"] == 1


def test_same_first_12_words_is_duplicate_but_different_story_counts():
    head = "All commercial transits through the Strait of Hormuz suspended by authorities until further notice"
    arts = [art(1, head + " say officials", "2026-12-04T10:00:00Z", "alpha.example"),
            art(2, head + " according to shipping lines and insurers in London today", "2026-12-04T10:10:00Z", "beta.example")]
    assert GlobalWatchAgent().run(arts, ITEMS).result["events"][0]["sources_count"] == 1
    arts[1] = art(2, "Hormuz shut: tankers turned back as navy blocks the strait", "2026-12-04T10:10:00Z", "beta.example")
    assert GlobalWatchAgent().run(arts, ITEMS).result["events"][0]["sources_count"] == 2


# ------------------------------------------------------------------ A6-03
SEQ = [("Suez Canal closed indefinitely", "2026-12-04T01:00:00Z"),
       ("Suez Canal closure lifted; traffic resumes", "2026-12-04T05:00:00Z"),
       ("Suez Canal shut again to all traffic", "2026-12-04T09:00:00Z")]


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_closed_after_reopened_is_active_latest_report_wins(seed):
    arts = [art(i, t, ts) for i, (t, ts) in enumerate(SEQ)]
    random.Random(seed).shuffle(arts)                                    # arrival order must not matter
    e = ev_at(GlobalWatchAgent().run(arts, ITEMS), "SUEZ")
    assert len(e) == 1
    e = e[0]
    assert e["lifecycle"] == "reopened" and e["status"] != "resolved" and e["alert_channels"]
    assert [h["state"] for h in e["lifecycle_history"]] == ["open", "resolved", "reopened"]


def test_resolved_again_after_reopen():
    arts = [art(i, t, ts) for i, (t, ts) in enumerate(SEQ + [("Suez Canal reopened, back to normal", "2026-12-04T15:00:00Z")])]
    e = ev_at(GlobalWatchAgent().run(arts, ITEMS), "SUEZ")[0]
    assert e["status"] == "resolved" and e["lifecycle"] == "resolved" and e["alert_channels"] == []
    assert [h["state"] for h in e["lifecycle_history"]] == ["open", "resolved", "reopened", "resolved"]


# ------------------------------------------------------------------ A6-04
def test_chokepoints_present():
    codes = {p["code"]: p for p in points()}
    for c in ("CAPE", "SALALAH", "SUNDA", "LOMBOK", "BAB"):
        assert c in codes, c
    assert codes["CAPE"]["kind"] == "chokepoint" and codes["SALALAH"]["kind"] == "port"
    assert match_location("Carriers divert around the Cape of Good Hope")["code"] == "CAPE"
    assert match_location("Ships queue at the Sunda Strait")["code"] == "SUNDA"


# ------------------------------------------------------------------ A6-05
def test_same_name_city_uses_country_context():
    assert match_location("Fire at transformer plant in Hyderabad, Telangana")["code"] == "HYD_IN"
    assert match_location("Fire at factory in Hyderabad, Sindh province, Pakistan")["code"] == "HYD_PK"
    locs, amb = match_locations("Major fire guts transformer factory in Hyderabad")
    assert locs == [] and amb == ["Hyderabad"]


def test_ambiguous_place_flagged_not_mapped():
    arts = [art(1, "Major fire guts transformer factory in Hyderabad", "2026-12-04T10:00:00Z")]
    env = GlobalWatchAgent().run(arts, ITEMS)
    assert env.result["events"] == []
    assert env.result["unmapped"][0]["place"] == "Hyderabad" and env.result["unmapped"][0]["reason"] == "ambiguous_place"


def test_plant_city_event_maps_with_country():
    arts = [art(1, "Major fire guts transformer factory in Hyderabad, Telangana", "2026-12-04T10:00:00Z")]
    e = GlobalWatchAgent().run(arts, ITEMS).result["events"][0]
    assert e["location_code"] == "HYD_IN" and e["category"] == "factory_fire" and e["affected_items"] == ["SWG-01"]


# ------------------------------------------------------------------ A6-06
def test_several_locations_severity_per_exposure():
    arts = [art(1, "Strait of Hormuz closed indefinitely; Jebel Ali port closed", "2026-12-04T10:00:00Z")]
    env = GlobalWatchAgent().run(arts, ITEMS)
    h, j = ev_at(env, "HORMUZ")[0], ev_at(env, "JEA")[0]
    assert h["category"] == "chokepoint_closure" and h["severity_raw"] == 10
    assert j["category"] == "port_closure" and j["severity_raw"] == 8


# ------------------------------------------------------------------ A6-07
def test_world_version_stable_and_sensitive():
    arts = [art(1, "Suez Canal closed indefinitely", "2026-12-04T01:00:00Z")]
    a, b = GlobalWatchAgent().run(arts, ITEMS), GlobalWatchAgent().run(list(arts), ITEMS)
    wv = a.result["world_version"]
    assert len(wv) == 64 and wv == b.result["world_version"] == world_version(a.result["events"])
    c = GlobalWatchAgent().run(arts + [art(2, "Suez Canal closure lifted; traffic resumes", "2026-12-04T05:00:00Z")], ITEMS)
    assert c.result["world_version"] != wv
    assert GlobalWatchAgent().run([], ITEMS).result["world_version"] == world_version([])


def test_why_chain_event_to_a7_delay():
    arts = [art(1, "Strait of Hormuz closed to commercial shipping indefinitely", "2026-12-04T10:00:00Z")]
    e = GlobalWatchAgent().run(arts, ITEMS, delay_caused={"TX-02": 12.5}).result["events"][0]
    (w,) = e["why"]
    assert w["item"] == "TX-02" and w["package"] == "TX-PKG" and w["exposure"] == "route" and w["place"] == "Strait of Hormuz"
    assert w["days_at_risk"] == {"low": 21, "high": 60} and w["a7_delay_caused_days"] == 12.5
    assert w["chain"] == ["event: Strait of Hormuz chokepoint_closure", "route: Strait of Hormuz", "package: TX-PKG",
                          "days at risk: 21-60", "A7 delay caused: 12.5 days"]
    e2 = GlobalWatchAgent().run(arts, ITEMS).result["events"][0]
    assert e2["why"][0]["a7_delay_caused_days"] is None and e2["why"][0]["chain"][-1] == "A7 delay caused: not computed yet"


def test_world_version_recorded_on_agent_run():
    import os

    from sqlalchemy.orm import sessionmaker

    from app.conductor.workflow import record
    from app.db import get_engine, init_db
    from app.models import AgentRun, Project, User
    init_db()
    env = GlobalWatchAgent().run([art(1, "Suez Canal closed indefinitely", "2026-12-04T01:00:00Z")], ITEMS)
    with sessionmaker(get_engine(), expire_on_commit=False)() as db:
        u = User(name="A6 s6", email=f"a6s6{os.urandom(4).hex()}@example.com")
        db.add(u)
        db.flush()
        p = Project(name="A6 step 6 (SYNTHETIC)", created_by=u.id)
        db.add(p)
        db.flush()
        run = record(db, p, env, "watch", "watch_polled", "user")
        assert db.get(AgentRun, run.id).world_version == env.result["world_version"]


def test_a7_world_chain():
    from app.agents.a6_global_watch.agent import a7_world_chain
    evs = [{"id": "HORMUZ-chokepoint_closure-2026-12-04", "status": "confirmed", "category": "chokepoint_closure",
            "location": "Strait of Hormuz", "kind": "route", "delay_low": 21, "delay_high": 60}]
    wv, chain = a7_world_chain(evs, 9.5)
    assert len(wv) == 64 and wv == a7_world_chain(list(evs), 1.0)[0] and wv != a7_world_chain([], 9.5)[0]
    assert chain[0]["exposure"] == "route" and chain[0]["a7_expected_delay_days"] == 9.5
