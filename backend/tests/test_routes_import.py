"""Real-data importers (workstream A): CSV and XLSX, validated whole-file first, row-numbered refusals, dry run, roles."""
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import routes_import as ri
from app.db import get_engine
from app.main import app
from app.models import AuditLog, Bid, Item, Package, Vendor

RFQ = ("package_code,package_title,item_code,item_name,category,quoted_lead_time_weeks\n"
       "PK-IMP,Imported package,IMP-01,Imported switchgear (SYNTHETIC),MV switchgear,40\n"
       "PK-IMP,Imported package,IMP-02,Imported cable (SYNTHETIC),MV cable,16\n")


@pytest.fixture
def project():
    with TestClient(app) as c:
        assert c.post("/api/v1/identify", json={"name": "Imp", "email": f"imp-{uuid.uuid4().hex[:6]}@example.com"}).status_code == 200
        pid = c.post("/api/v1/projects", json={"name": "Import test (SYNTHETIC)"}).json()["id"]
        yield c, pid


def _post(c, pid, kind, text, name="f.csv", **params):
    return c.post(f"/api/v1/projects/{pid}/import/{kind}", params=params, files={"file": (name, text.encode(), "text/csv")})


def _xlsx(rows):
    from tests.test_xlsx import make_xlsx
    xml = []
    for i, r in enumerate(rows, 1):
        cells = "".join(f'<c r="{chr(65 + j)}{i}" t="inlineStr"><is><t>{v}</t></is></c>' for j, v in enumerate(r))
        xml.append(f'<row r="{i}">{cells}</row>')
    return make_xlsx({"Sheet1": xml})


def test_read_table_csv_and_xlsx_agree():
    csv_rows = ri.read_table(b"\xef\xbb\xbfName,Email\nA Ltd,a@x.example\n", "v.csv")
    xl_rows = ri.read_table(_xlsx([["Name", "Email"], ["A Ltd", "a@x.example"]]), "v.xlsx")
    assert csv_rows[0]["name"] == xl_rows[0]["name"] == "A Ltd" and csv_rows[0]["email"] == xl_rows[0]["email"]


@pytest.mark.parametrize("data, name", [(b"", "e.csv"), (b"a,b\n", "e.csv"), (b"\xff\xfe\x00bad", "e.csv"), (b"PK\x03\x04junk", "e.xlsx")])
def test_unreadable_or_empty_files_are_refused_not_crashed(data, name):
    with pytest.raises(ri.ImportRefused):
        ri.read_table(data, name)


def test_rfq_import_creates_package_and_items_and_is_additive(project):
    c, pid = project
    dry = _post(c, pid, "rfq", RFQ, dry_run=True)
    assert dry.status_code == 200 and dry.json()["dry_run"] and dry.json()["rows"] == 2
    with Session(get_engine()) as db:
        assert db.scalar(select(Package).where(Package.project_id == pid, Package.code == "PK-IMP")) is None
    r = _post(c, pid, "rfq", RFQ)
    assert r.status_code == 200 and r.json()["written"] == {"packages": 1, "items": 2, "skipped_existing": 0}
    again = _post(c, pid, "rfq", RFQ).json()["written"]
    assert again == {"packages": 0, "items": 0, "skipped_existing": 2}
    with Session(get_engine()) as db:
        assert db.scalar(select(Item).where(Item.project_id == pid, Item.code == "IMP-01")).quoted_lead_time_weeks == 40
        assert db.scalar(select(AuditLog).where(AuditLog.action == "import.rfq", AuditLog.target == pid)) is not None


def test_bad_rows_refuse_the_whole_file_with_row_numbers(project):
    c, pid = project
    bad = RFQ + "PK-IMP,Imported package,IMP-03,Late item,MV cable,not-a-number\n"
    r = _post(c, pid, "rfq", bad)
    assert r.status_code == 422 and "row 4" in r.text
    with Session(get_engine()) as db:
        assert db.scalar(select(Package).where(Package.project_id == pid, Package.code == "PK-IMP")) is None      # nothing half loaded


def test_vendor_registry_validates_gstin_and_fills_blanks_only(project):
    c, pid = project
    ok = "name,email,gstin\nRegistry Vendor (SYNTHETIC),rv@example.com,27AAAAA0000A1Z5\n"
    assert _post(c, pid, "vendors", ok).json()["written"] == {"created": 1, "updated": 0}
    assert _post(c, pid, "vendors", "name,email\nRegistry Vendor (SYNTHETIC),other@example.com\n").json()["written"]["updated"] == 1
    with Session(get_engine()) as db:
        v = db.scalar(select(Vendor).where(Vendor.project_id == pid, Vendor.name == "Registry Vendor (SYNTHETIC)"))
        assert v.email == "rv@example.com" and v.gstin == "27AAAAA0000A1Z5"
    assert _post(c, pid, "vendors", "name,gstin\nX,12345\n").status_code == 422
    assert _post(c, pid, "vendors", "name,email\nX,not-an-email\n").status_code == 422


def test_bids_import_makes_sealed_bids_that_level(project):
    c, pid = project
    _post(c, pid, "rfq", RFQ)
    bids = ("package_code,vendor,total,currency,delivery_weeks\nPK-IMP,Alpha Works (SYNTHETIC),41235000,INR,30\n"
            "PK-IMP,Beta Works (SYNTHETIC),43000000,INR,28\n")
    r = _post(c, pid, "bids", bids)
    assert r.status_code == 200 and r.json()["written"] == {"bids": 2}
    with Session(get_engine()) as db:
        got = list(db.scalars(select(Bid).join(Package, Bid.package_id == Package.id).where(Package.project_id == pid)))
        assert {b.vendor_name for b in got} == {"Alpha Works (SYNTHETIC)", "Beta Works (SYNTHETIC)"} and all(b.status == "sealed" for b in got)
    assert _post(c, pid, "bids", "package_code,vendor,total\nNOPE,V,1\n").status_code == 422
    assert _post(c, pid, "bids", "package_code,vendor,total,currency\nPK-IMP,V,1,XXX\n").status_code == 422


def test_purchase_orders_update_items_and_record_deliveries(project):
    c, pid = project
    _post(c, pid, "rfq", RFQ)
    pos = ("item_code,vendor,po_date,quoted_weeks,delivered_on\nIMP-01,Alpha Works (SYNTHETIC),2025-01-06,20,2025-06-30\n"
           "IMP-02,Alpha Works (SYNTHETIC),2025-02-03,10,\n")
    r = _post(c, pid, "purchase-orders", pos)
    assert r.json()["written"] == {"purchase_orders": 2, "deliveries_recorded": 1}
    with Session(get_engine()) as db:
        from app.agents.a5_lead_time import delivery_history as dh
        hist = dh.history_for(db, "Alpha Works (SYNTHETIC)", project_id=pid)
        assert len(hist) == 1 and hist[0]["actual_weeks"] == pytest.approx(25.0, abs=0.2)
    late = "item_code,vendor,po_date,quoted_weeks,delivered_on\nIMP-01,V,2025-05-01,10,2025-04-01\n"
    assert _post(c, pid, "purchase-orders", late).status_code == 422
    assert _post(c, pid, "purchase-orders", "item_code,vendor,po_date,quoted_weeks\nNOPE,V,2025-05-01,10\n").status_code == 422


def test_xlsx_upload_works_through_the_route(project):
    c, pid = project
    data = _xlsx([["name", "email"], ["Sheet Vendor (SYNTHETIC)", "sv@example.com"]])
    r = c.post(f"/api/v1/projects/{pid}/import/vendors", files={"file": ("v.xlsx", data, "application/octet-stream")})
    assert r.status_code == 200 and r.json()["written"]["created"] == 1


def test_a_stranger_cannot_import_into_someone_elses_project(project):
    _, pid = project
    with TestClient(app) as other:
        other.post("/api/v1/identify", json={"name": "Other", "email": f"o-{uuid.uuid4().hex[:6]}@example.com"})
        assert _post(other, pid, "vendors", "name\nX\n").status_code == 404


def test_debarment_table_import_needs_an_administrator(project):
    c, _ = project
    r = c.post("/api/v1/imports/debarment", files={"file": ("d.csv", b"name,source,date\nBad Co,Test list,2025-01-01\n", "text/csv")})
    assert r.status_code == 403
