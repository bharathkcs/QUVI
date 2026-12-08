"""Step 5 (TRACK03 gap plan): every specialist callable on its own, with no QUVI project and no setup.

Stateless MCP tools + REST twins under /api/v1/agents/*, JSON Schemas for every input / output (GET /api/v1/schemas),
and model / cost / latency on every envelope. Synthetic sample documents only."""
from __future__ import annotations

import base64
from collections.abc import Iterator
from typing import Any

import jsonschema
import pytest
from fastapi.testclient import TestClient

from app.agents import stateless
from app.config import REPO_ROOT
from app.main import app

D = REPO_ROOT / "sample_docs"


def _doc(name: str) -> dict[str, str]:
    return {"name": name, "base64": base64.b64encode((D / name).read_bytes()).decode()}


@pytest.fixture(scope="module")
def c() -> Iterator[TestClient]:
    with TestClient(app) as client:
        client.post("/api/v1/identify", json={"name": "Step5 Tester", "email": "step5@example.com"})
        yield client


@pytest.fixture(scope="module")
def schemas(c: TestClient) -> dict[str, Any]:
    r = c.get("/api/v1/schemas")
    assert r.status_code == 200
    return dict(r.json())


def _valid(schemas: dict[str, Any], name: str, value: Any) -> None:
    jsonschema.validate(value, schemas[name], cls=jsonschema.Draft202012Validator)


# ---------------------------------------------------------------- core functions (what MCP and REST both call)
def test_level_bids_from_documents_needs_no_project(schemas: dict[str, Any]) -> None:
    env = stateless.level_bids_from_documents([_doc("bid_vendor_A.pdf"), _doc("bid_vendor_B.pdf")],
                                              spec=_doc("spec_26_13_00_MV_switchgear.pdf"), currency="INR",
                                              category="switchgear")
    assert env["agent"].startswith("A3") and len(env["result"]["vendors"]) == 2
    assert {"model", "cost_usd", "latency_ms"} <= set(env)
    assert env["model"] == "rules" and env["cost_usd"] == 0.0 and env["latency_ms"] >= 0
    _valid(schemas, "level_bids_from_documents.output", env)


def test_extract_bid_returns_values_with_their_source(schemas: dict[str, Any]) -> None:
    out = stateless.extract_bid(_doc("bid_vendor_A.pdf"))
    assert out["supplier"]["value"] and out["total"]["value"] is not None
    src = out["total"]["source"]
    assert src["document"] == "bid_vendor_A.pdf" and src["page"] >= 1 and src["line"] >= 1 and src["text"]
    _valid(schemas, "extract_bid.output", out)


def test_check_submittal_from_documents(schemas: dict[str, Any]) -> None:
    env = stateless.check_submittal_from_documents(_doc("spec_26_13_00_MV_switchgear.pdf"), _doc("submittal_vendor_C.pdf"))
    assert env["agent"].startswith("A4") and env["result"]
    _valid(schemas, "check_submittal_from_documents.output", env)


def test_predict_lead_time_for(schemas: dict[str, Any]) -> None:
    env = stateless.predict_lead_time_for("MV switchgear", rating="15kV", region="India", quantity=1, vendor_quote_weeks=40)
    assert env["agent"].startswith("A5")
    _valid(schemas, "predict_lead_time_for.output", env)
    none = stateless.predict_lead_time_for("MV switchgear", rating="15kV", region="India", quantity=1)
    assert none["status"] == "insufficient_data"          # no quote: says so, never invents a number


def test_assess_vendor_by_name(schemas: dict[str, Any]) -> None:
    env = stateless.assess_vendor_by_name("Example Switchgear Pvt Ltd (synthetic)", "IN")
    assert env["agent"].startswith("A2")
    _valid(schemas, "assess_vendor_by_name.output", env)


# ---------------------------------------------------------------- input limits
def test_url_documents_are_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AGENT_URL_FETCH", raising=False)
    with pytest.raises(ValueError, match="AGENT_URL_FETCH"):
        stateless.extract_bid({"name": "a.pdf", "url": "https://example.com/a.pdf"})


@pytest.mark.parametrize("doc, msg", [
    ({"name": "a.pdf", "base64": "%%% not base64"}, "base64"),
    ({"name": "a.pdf"}, "base64 or url"),
    ({"name": "a.exe", "base64": base64.b64encode(b"MZ\x90\x00").decode()}, "not accepted|PDF or Excel"),
])
def test_bad_documents_get_a_plain_message(doc: dict[str, str], msg: str) -> None:
    with pytest.raises(ValueError, match=msg):
        stateless.extract_bid(doc)


def test_at_most_ten_documents() -> None:
    with pytest.raises(ValueError, match="at most"):
        stateless.level_bids_from_documents([_doc("bid_vendor_A.pdf")] * 11)


def test_two_bids_are_needed_to_level() -> None:
    with pytest.raises(ValueError, match="two"):
        stateless.level_bids_from_documents([_doc("bid_vendor_A.pdf")])


# ---------------------------------------------------------------- MCP tools: same functions, no project id
def test_mcp_tools_are_registered_and_stateless() -> None:
    from app import mcp_server
    for name in ("level_bids_from_documents", "check_submittal_from_documents", "predict_lead_time_for",
                 "assess_vendor_by_name", "extract_bid"):
        assert callable(getattr(mcp_server, name)), name
    env = mcp_server.level_bids_from_documents([_doc("bid_vendor_A.pdf"), _doc("bid_vendor_B.pdf")])
    assert len(env["result"]["vendors"]) == 2


# ---------------------------------------------------------------- REST twins
def test_rest_twin_needs_sign_in() -> None:
    with TestClient(app) as anon:
        r = anon.post("/api/v1/agents/extract-bid", json={"document": _doc("bid_vendor_A.pdf")})
    assert r.status_code == 401


def test_rest_level_bids(c: TestClient, schemas: dict[str, Any]) -> None:
    r = c.post("/api/v1/agents/level-bids", json={"documents": [_doc("bid_vendor_A.pdf"), _doc("bid_vendor_B.pdf")]})
    assert r.status_code == 200, r.text
    _valid(schemas, "level_bids_from_documents.output", r.json())


def test_rest_bad_input_is_a_400_with_the_reason(c: TestClient) -> None:
    r = c.post("/api/v1/agents/extract-bid", json={"document": {"name": "a.pdf", "base64": "%%%"}})
    assert r.status_code == 400 and "base64" in r.json()["detail"]


def test_schemas_cover_every_tool_and_the_shared_types(schemas: dict[str, Any]) -> None:
    for tool in ("level_bids_from_documents", "check_submittal_from_documents", "predict_lead_time_for",
                 "assess_vendor_by_name", "extract_bid"):
        assert f"{tool}.input" in schemas and f"{tool}.output" in schemas
    for shared in ("Envelope", "Source", "Document", "Vendor", "Bid", "ScopeLine"):
        assert shared in schemas


def test_published_schema_files_match_the_api(schemas: dict[str, Any]) -> None:
    import json
    folder = REPO_ROOT / "docs" / "schemas"
    files = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in folder.glob("*.json")}
    assert files == schemas, "run: python scripts/write_schemas.py"


def test_findings_name_the_callers_file_not_a_temp_file() -> None:
    import pymupdf
    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_text((50, 60), "Widget Works Inc. (synthetic)  Total INR 1,000", fontsize=10)
    page.insert_text((50, 80), "hidden note", fontsize=10, color=(1, 1, 1))     # white on white: flagged
    doc, _ = stateless.parse_document({"name": "my_bid.pdf", "base64": base64.b64encode(pdf.tobytes()).decode()})
    assert doc.filename == "my_bid.pdf"
    assert doc.suspicious and all(f["document"] == "my_bid.pdf" for f in doc.suspicious)


def test_url_documents_go_through_the_ssrf_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_URL_FETCH", "on")
    with pytest.raises(ValueError, match="https"):
        stateless.extract_bid({"name": "a.pdf", "url": "http://example.com/a.pdf"})
    with pytest.raises(ValueError, match="a.pdf"):              # loopback is refused before any request is made
        stateless.extract_bid({"name": "a.pdf", "url": "https://127.0.0.1/a.pdf"})
