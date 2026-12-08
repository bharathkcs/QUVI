"""Step 3 (TRACK03 gap plan): upload wherever a user expects it.

Bulk bids get a suggested supplier name from the letterhead; a revised bid is the same supplier's next version; XLSX bids
are accepted; the package Documents tab adds a spec or a datasheet (only known kinds); the downloadable CSV templates are
read by the project upload; a schedule uploaded again updates the existing items instead of duplicating them."""
from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.config import REPO_ROOT
from app.db import get_engine
from app.main import app
from app.models import Bid, Document, Item

D = REPO_ROOT / "sample_docs"
TEMPLATES = REPO_ROOT / "web" / "public" / "templates"


@pytest.fixture(scope="module")
def c() -> Iterator[TestClient]:
    with TestClient(app) as client:
        client.post("/api/v1/identify", json={"name": "Step3 Tester", "email": "step3@example.com"})
        yield client


@pytest.fixture(scope="module")
def pk(c: TestClient) -> dict[str, Any]:
    p = c.post("/api/v1/projects", json={"name": "Uploads", "site_city": "Austin"}).json()
    k = c.post(f"/api/v1/projects/{p['id']}/packages", json={"code": "TRF-S3", "title": "Transformer"}).json()
    return {"project": p, "package": k}


def _session() -> Any:
    return sessionmaker(get_engine(), expire_on_commit=False)()


def test_suggest_name_reads_the_letterhead_with_its_line(c: TestClient, pk: dict[str, Any]) -> None:
    files = [("files", ("a.pdf", (D / "bid_vendor_A.pdf").read_bytes(), "application/pdf")),
             ("files", ("d.xlsx", (D / "xlsx" / "bid_vendor_D_synthetic.xlsx").read_bytes(),
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))]
    r = c.post(f"/api/v1/packages/{pk['package']['id']}/bids/suggest-name", files=files)
    assert r.status_code == 200, r.text
    rows = {x["filename"]: x for x in r.json()}
    assert rows["a.pdf"]["vendor_name"] and "Vendor A" in rows["a.pdf"]["vendor_name"]
    assert rows["a.pdf"]["source"]["page"] >= 1                   # where the name was read
    assert "vendor_name" in rows["d.xlsx"]                          # XLSX is read too (name may be null: then the user types it)


def test_suggest_name_refuses_files_it_cannot_read(c: TestClient, pk: dict[str, Any]) -> None:
    exe = ("files", ("x.exe", b"MZ\x90\x00binary", "application/octet-stream"))
    r = c.post(f"/api/v1/packages/{pk['package']['id']}/bids/suggest-name", files=[exe])
    assert r.status_code == 200
    assert r.json()[0]["vendor_name"] is None and r.json()[0]["error"]


def test_revised_bid_is_the_next_version(c: TestClient, pk: dict[str, Any]) -> None:
    pid = pk["package"]["id"]
    for name in ("bid_vendor_A.pdf", "bid_vendor_B.pdf"):
        r = c.post(f"/api/v1/packages/{pid}/bids/upload", data={"vendor_name": "Revising Co"},
                   files={"file": (name, (D / name).read_bytes(), "application/pdf")})
        assert r.status_code == 200, r.text
    assert r.json()["version"] == 2


def test_xlsx_bid_is_accepted(c: TestClient, pk: dict[str, Any]) -> None:
    data = (D / "xlsx" / "bid_vendor_D_synthetic.xlsx").read_bytes()
    r = c.post(f"/api/v1/packages/{pk['package']['id']}/bids/upload", data={"vendor_name": "Vendor D (synthetic)"},
               files={"file": ("d.xlsx", data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    assert r.status_code == 200, r.text
    with _session() as db:
        assert db.scalar(select(Bid).where(Bid.vendor_name == "Vendor D (synthetic)")) is not None


def test_documents_tab_adds_a_datasheet_to_the_package(c: TestClient, pk: dict[str, Any]) -> None:
    p, k = pk["project"], pk["package"]
    r = c.post(f"/api/v1/projects/{p['id']}/documents", data={"kind": "datasheet", "package_code": k["code"]},
               files={"file": ("ds.pdf", (D / "submittal_vendor_C.pdf").read_bytes(), "application/pdf")})
    assert r.status_code == 200, r.text
    with _session() as db:
        assert db.get(Document, r.json()["id"]).package_id == k["id"]


def test_documents_refuse_an_unknown_kind(c: TestClient, pk: dict[str, Any]) -> None:
    r = c.post(f"/api/v1/projects/{pk['project']['id']}/documents", data={"kind": "../../etc"},
               files={"file": ("ds.pdf", (D / "submittal_vendor_C.pdf").read_bytes(), "application/pdf")})
    assert r.status_code == 422


def _template(name: str, row: str) -> bytes:
    text = (TEMPLATES / name).read_text(encoding="utf-8")
    assert text.endswith("\n")
    return (text + row + "\n").encode()


def test_templates_have_the_documented_columns() -> None:
    assert (TEMPLATES / "schedule.csv").read_text(encoding="utf-8").splitlines()[0] == \
        "activity_id,activity_name,item_code,required_on_site,total_float_days"
    assert (TEMPLATES / "procurement_log.csv").read_text(encoding="utf-8").splitlines()[0] == \
        "item_code,item_name,package,vendor,po_date,quoted_lead_time_weeks,submittal_status,origin_country,origin_city,ship_mode,route"


def test_filled_templates_create_items_and_a_second_upload_updates_them(c: TestClient) -> None:
    p = c.post("/api/v1/projects", json={"name": "Tracker", "site_city": "Austin"}).json()

    def upload(date: str) -> None:
        files = [("files", ("schedule.csv", _template("schedule.csv", f"A-1,Energise transformer,TRF-T1,{date},12"), "text/csv")),
                 ("files", ("procurement_log.csv", _template("procurement_log.csv",
                  "TRF-T1,Pad-mount transformer 500 kVA,TRF-T1,Example Supplier,2026-11-01,24,pending,USA,Houston,road,Houston>Site"), "text/csv"))]
        assert c.post(f"/api/v1/projects/{p['id']}/files", files=files).status_code == 200
        assert c.post(f"/api/v1/projects/{p['id']}/proposals/confirm", json={}).status_code == 200

    upload("2027-03-01")
    upload("2027-04-15")
    with _session() as db:
        items = list(db.scalars(select(Item).where(Item.project_id == p["id"], Item.code == "TRF-T1")))
        assert len(items) == 1 and str(items[0].required_on_site) == "2027-04-15"
        assert db.scalar(select(func.count()).select_from(Item).where(Item.project_id == p["id"])) == 1
