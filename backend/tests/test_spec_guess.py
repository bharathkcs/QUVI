"""Real-world specs (city bid packets, RFPs) have no "Section 26 13 00 - ..." heading, so "Upload and propose" used to
suggest nothing for them. The equipment line near the top ("GENERATOR FOR BUILDING 201", "15KV PADMOUNT SWITCHGEAR")
now gives a package proposal with a code, a title, a category and the line it came from. Synthetic text only."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from app.agents.a1_intake.spec_guess import guess_package
from app.main import app


def _pdf(path: Path, lines: list[str]) -> bytes:
    c = canvas.Canvas(str(path), pagesize=A4)
    y = 800
    for ln in lines:
        c.drawString(50, y, ln)
        y -= 18
    c.save()
    return path.read_bytes()


@pytest.mark.parametrize(("lines", "prefix", "category", "words"), [
    (["City of Example (SYNTHETIC)", "Invitation to Bid # 11-22", "GENERATOR FOR BUILDING 201", "Rated 300 kW standby"],
     "GEN", "generator", ["Generator", "300 kW"]),
    (["Example Power (SYNTHETIC)", "REQUEST FOR BIDS", "15KV PADMOUNT SWITCHGEAR", "Specification No. X-1"],
     "SWG", "switchgear", ["Switchgear", "15 kV"]),
    (["Utility (SYNTHETIC)", "Seeking quotes on the following", "15 kV, 600 Amp, Outdoor, Padmount Switch"],
     "SWG", "switchgear", ["Switch"]),
    (["Water District (SYNTHETIC)", "Quote request", "Pad-mount transformer, 750 kVA"], "TRF", "transformer", ["Transformer", "750 kVA"]),
    (["Airport (SYNTHETIC)", "Bid for automatic transfer switches", "Four 400 A transfer switches"],
     "ATS", "transfer_switch", ["Transfer switch"]),
])
def test_equipment_line_gives_a_package(lines: list[str], prefix: str, category: str, words: list[str]) -> None:
    g = guess_package(lines)
    assert g is not None and g["prefix"] == prefix and g["category"] == category
    assert all(w.lower() in g["title"].lower() for w in words), g["title"]
    assert lines[g["line_index"]] and g["line_index"] >= 1


def test_no_equipment_means_no_guess() -> None:
    assert guess_package(["Meeting minutes (SYNTHETIC)", "Attendees: A, B", "Next meeting on Friday"]) is None


def test_boilerplate_far_down_the_page_is_not_read_as_equipment() -> None:
    lines = ["Office supplies tender (SYNTHETIC)"] + [f"Clause {i}: general terms" for i in range(60)] + ["generator"]
    assert guess_package(lines) is None


@pytest.fixture
def client() -> Any:
    with TestClient(app) as c:
        c.post("/api/v1/identify", json={"name": "Spec Guess", "email": "spec-guess@example.com"})
        yield c


def test_upload_and_propose_reads_a_real_style_spec_and_confirm_keeps_the_category(client: TestClient, tmp_path: Path) -> None:
    # Arrange
    p = client.post("/api/v1/projects", json={"name": "Real style specs", "currency": "USD"}).json()
    gen = _pdf(tmp_path / "gen.pdf", ["City of Example (SYNTHETIC)", "Invitation to Bid # 11-22", "GENERATOR FOR BUILDING 201",
                                      "Rated 300 kW standby"])
    swg = _pdf(tmp_path / "swg.pdf", ["Example Power (SYNTHETIC)", "REQUEST FOR BIDS", "15KV PADMOUNT SWITCHGEAR"])
    gen2 = _pdf(tmp_path / "gen2.pdf", ["Town (SYNTHETIC)", "Standby generator, 60 kW"])
    files = [("files", (n, b, "application/pdf")) for n, b in (("gen.pdf", gen), ("swg.pdf", swg), ("gen2.pdf", gen2))]
    # Act
    prop = client.post(f"/api/v1/projects/{p['id']}/files", files=files).json()["proposals"]
    made = client.post(f"/api/v1/projects/{p['id']}/proposals/confirm", json={}).json()
    pkgs = {x["code"]: x for x in client.get(f"/api/v1/projects/{p['id']}/packages").json()}
    # Assert
    codes = [x["code"] for x in prop["packages"]]
    assert codes == ["GEN-01", "SWG-01", "GEN-02"]                       # unique codes, one per spec
    assert prop["packages"][0]["source"]["page"] == 1 and prop["packages"][0]["source"]["line"] >= 1
    assert set(made["packages"]) == {"GEN-01", "SWG-01", "GEN-02"}
    assert pkgs["GEN-01"]["category"] == "generator" and pkgs["SWG-01"]["category"] == "switchgear"
