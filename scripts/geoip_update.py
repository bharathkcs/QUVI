"""`make geoip-update`: download a local GeoIP city database (spec 22.5).

- With MAXMIND_LICENSE_KEY: MaxMind GeoLite2-City (free licence).
- Otherwise: DB-IP "IP to City Lite" (free, CC BY 4.0, attribution required).
Writes data/geoip/GeoLite2-City.mmdb (or GEOIP_DB_PATH). Lookups never leave the server."""
from __future__ import annotations

import datetime as dt
import gzip
import io
import os
import sys
import tarfile
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
out = ROOT / os.getenv("GEOIP_DB_PATH", "data/geoip/GeoLite2-City.mmdb")
key = os.getenv("MAXMIND_LICENSE_KEY")


def dbip_months(today: dt.date) -> list[str]:
    """This month's DB-IP Lite file, then last month's: a new month's file is not always published on day one."""
    last = today.replace(day=1) - dt.timedelta(days=1)
    return [today.strftime("%Y-%m"), last.strftime("%Y-%m")]


def fetch_dbip() -> bytes:
    for month in dbip_months(dt.date.today()):
        r = httpx.get(f"https://download.db-ip.com/free/dbip-city-lite-{month}.mmdb.gz", timeout=120, follow_redirects=True)
        if r.status_code == 404:
            continue
        r.raise_for_status()
        return gzip.decompress(r.content)
    raise RuntimeError("no DB-IP Lite file for this month or the last")


def main() -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        if key:
            r = httpx.get("https://download.maxmind.com/app/geoip_download",
                          params={"edition_id": "GeoLite2-City", "license_key": key, "suffix": "tar.gz"}, timeout=120,
                          follow_redirects=True)
            r.raise_for_status()
            with tarfile.open(fileobj=io.BytesIO(r.content)) as t:
                m = next(x for x in t.getmembers() if x.name.endswith(".mmdb"))
                f = t.extractfile(m)
                if f is None:
                    raise RuntimeError("the MaxMind archive has no readable .mmdb")
                data = f.read()
        else:
            data = fetch_dbip()
            print("Using DB-IP Lite: show 'IP Geolocation by DB-IP' (https://db-ip.com) where locations are displayed.")
        # write beside the target, then swap in one step: a running server never opens a half-written file
        tmp = out.with_name(out.name + ".part")
        tmp.write_bytes(data)
        os.replace(tmp, out)
    except Exception as e:  # noqa: BLE001 -- operator script: any failure is reported and exits non-zero
        sys.exit(f"GeoIP download failed: {e}")
    print(f"wrote {out} ({out.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
