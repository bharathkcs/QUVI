"""Download the real public-record documents used by scripts/eval_real_public.py (TRACK03 Step 4).

    python scripts/fetch_real_public.py <target folder>

NOT run by tests or CI: it makes outbound HTTP requests, so the owner runs it by hand. Each file is checked against the
SHA-256 recorded when it was first read; a changed or missing file is reported and not saved. The PDFs are public
records (council agendas, bid packets) and stay out of git (see .gitignore). Nothing is uploaded anywhere.
"""
from __future__ import annotations

import hashlib
import sys
import urllib.request
from pathlib import Path

TIMEOUT_S = 60
MAX_BYTES = 40 * 1024 * 1024
# (id, what it is, public URL, SHA-256 of the copy that was read)
DOCUMENTS = [
    ("01", "Empire (Caterpillar) 350 kW quote, Flagstaff AZ",
     "https://public.destinyhosted.com/flagsdocs/2019/CCMTG/20191001_884/4231_Exibit_A_Empire_Quote.pdf",
     "34f8e4031756c9b4397e1cd20905756cc5795f80866ae61133e657a761a02b1b"),
    ("02", "Cummins 450 kW bid, Lake City CO",
     "https://www.townoflakecityco.gov/files/a9064df59/Cummins+Town+of+Lake+City+WWTP+Generator+Bid.pdf",
     "24fde20d1a16ddc528c8913f8c361d03126be98443dba6b9440216fb080ad2dc"),
    ("03", "Kohler (Steiner) 45 kW quote, Des Plaines IL",
     "https://play.champds.com/ATT/desplainesil/2021-02/5b7cf060b9afc8bd6d7f2f6023dd21b16d48ba19.pdf",
     "edd7083ac263da19fc9c024334e6120b41455b4b7e414f09670e38cf5511d08b"),
    ("04", "Generac 100 kW quote, Sanger TX",
     "https://mccmeetingspublic.blob.core.usgovcloudapi.net/sangertx-meet-58a162cf5d8744e9b2689b52b9e7c9d7/ITEM-Attachment-001-51005d270f784070bf22116ff079ab60.pdf",
     "59745ca16b61abf8b0c1ffa499e64b1b90b0cd4bd34616bff0b7aee0c3fd0d7c"),
    ("05", "Cummins 900 kW submittal (garbled font), Southcentral Foundation AK",
     "https://www.southcentralfoundation.com/wp-content/uploads/2026/05/Cummins-Submittal-SCF-ITB24-1135-Faclities-New-Generator.pdf",
     "e897ce0c6855304018d41cbe8a8e7c4842f53fc70c95670f40fb3169f1935c6a"),
    ("06", "Emerald Transformer quote, Green Cove Springs FL",
     "https://mccmeetingspublic.blob.core.usgovcloudapi.net/greencove-meet-859ded7439af49788ad0300a1daf2add/ITEM-Attachment-001-46c7591e93d84f3d980916c2349867bc.pdf",
     "1d7b80594b36bbed3af7e9b4726b0f3cdfa3665f017a6e75748af572ec596877"),
    ("07", "UTB Transformers quote, Mountain Regional Water UT",
     "https://www.mtnregionalwaterutah.gov/files/8170ec46d/4.d.iii+UTB+Transformers+-+signed+PO+MRW2026-0212+-+NEEDS+ACB+signature.pdf",
     "3a018e4603fa4844d8429dcf94f13b928b1705e567e1e55dcdaa193b5aa32af8"),
    ("08", "Eaton transfer switch BOM, Juneau AK",
     "https://juneau.org/wp-content/uploads/2019/10/20140606041703-5.pdf",
     "50b6bcf5bc9c26569e5322dbc3a971a425ca19bdd3a1a1a03107611ed8913d14"),
    ("09", "Generator bid results (7 bidders), Erie PA",
     "https://www3.erie.gov/dsm/sites/www3.erie.gov.dsm/files/bids/64dhollandgenerator.pdf",
     "8d27c4d375398838361311c72e2b8a74b7b0bcb588ba6eb856c5a0d479562d29"),
    ("10", "Generator bid results (2 bids), Illinois CDB",
     "https://cdb.illinois.gov/content/dam/soi/en/web/cdb/content-fragments/unofficial-solicitation-results/630-000-301%20Unofficial%20Results%20-%20Electrical.pdf",
     "55cb7714e27827ee3abafdf8c8282ba328b610ee32a624c9155fe7b7c9719059"),
    ("11", "6 generator offers compared, Centre Township",
     "https://centretownshipin.gov/wp-content/uploads/2025/11/Generator-Quote-Comparisons.pdf",
     "d52586e6c815c0b1952985a84a1325b08e213d0e8fa744a70506d78434648d9f"),
    ("12", "Kohler 300 kW spec (IFB), Tulsa OK",
     "https://www.cityoftulsa.org/media/21068/ifb-23-311-kohler-stationary-emergency-generator-300kw.pdf",
     "28de15a1d110ebedaeeb1c468847d465032b84ae71077d38ed6aeca27828c524"),
    ("13", "Generator ITB, Norman OK",
     "https://www.normanok.gov/sites/default/files/documents/2024-03/bid_2324-50_-_generator_-_201.pdf",
     "bce8c4ea83fd5f7b087764eea53f5da1fac96ab5571087096c9330bab2dd105f"),
    ("14", "15 kV padmount switch RFP, Burlington VT",
     "https://www.burlingtonelectric.com/wp-content/uploads/028-26-15KV-PADMOUNT-SWITCH-1.pdf",
     "586466ebdfa8ba11c8d90d958bb2e9029bb7783e21aa1e9ec5360e4fb7ab0c1e"),
    ("15", "15 kV padmount switchgear spec, Tacoma WA",
     "https://cityoftacoma.org/UserFiles/Servers/Server_6/File/cms/Purchasing/FormalBids/PT24-0117F.pdf",
     "371e1bec47e396d4e94043474cdc91fe83c1963f220282eb1efe7554b6374e1e"),
    ("16", "Generator purchasing notes, Savannah GA",
     "https://agenda.savannahga.gov/content/files/exhibit-2-purchasing-notes-emergency-generator-replacement_1.pdf",
     "fb8dbf0ae3b2f32889189c02de8c7e93374c4c777e4a6a7e19fb4d1c65d47203"),
]


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "procurement-eval-fetch/1.0"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:  # noqa: S310 (fixed https URLs above)
        return bytes(r.read(MAX_BYTES + 1))


def main(target: Path) -> int:
    target.mkdir(parents=True, exist_ok=True)
    bad = 0
    for doc_id, title, url, sha in DOCUMENTS:
        out = target / f"{doc_id}.pdf"
        if out.exists() and hashlib.sha256(out.read_bytes()).hexdigest() == sha:
            print(f"{doc_id} ok (already present)")
            continue
        try:
            data = fetch(url)
        except OSError as e:
            print(f"{doc_id} FAILED to download ({title}): {e}")
            bad += 1
            continue
        if len(data) > MAX_BYTES or hashlib.sha256(data).hexdigest() != sha:
            print(f"{doc_id} CHANGED at the source ({title}); not saved. Re-read it and update expected.yaml first.")
            bad += 1
            continue
        out.write_bytes(data)
        print(f"{doc_id} saved")
    return 1 if bad else 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        raise SystemExit(2)
    raise SystemExit(main(Path(sys.argv[1])))
