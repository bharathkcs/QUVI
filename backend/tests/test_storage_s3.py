"""S3 / MinIO backend against a local S3-compatible server (moto)."""
import os
import socket
import subprocess
import sys
import tempfile
import time

import pytest

MOTO_READY_TIMEOUT_S = 30.0


def _moto_log(log_path: str) -> str:
    with open(log_path, encoding="utf-8", errors="replace") as f:
        return f.read()[-3000:]


def _wait_for_port(port: int, srv: subprocess.Popen, log_path: str, timeout_s: float = MOTO_READY_TIMEOUT_S) -> None:
    """The moto server can take several seconds to start under load; a fixed sleep made this test flaky. If moto dies
    (e.g. the free port was taken between bind and start) fail at once with its exit code and log."""
    until = time.monotonic() + timeout_s
    while time.monotonic() < until:
        if srv.poll() is not None:
            pytest.fail(f"moto server exited with code {srv.returncode} before listening on {port}:\n{_moto_log(log_path)}")
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.2)
    pytest.fail(f"moto server did not start on port {port} within {timeout_s:.0f} s:\n{_moto_log(log_path)}")


def test_demo_on_s3_storage():
    pytest.importorskip("moto")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    tmp = tempfile.mkdtemp()
    log_path = os.path.join(tmp, "moto.log")
    log = open(log_path, "w", encoding="utf-8")
    srv = subprocess.Popen([sys.executable, "-m", "moto.server", "-p", str(port)], stdout=log, stderr=subprocess.STDOUT)
    env = {**os.environ, "STORAGE_BACKEND": "s3",
           "S3_BUCKET": "pdesk-test", "S3_ENDPOINT": f"http://127.0.0.1:{port}", "S3_ACCESS_KEY": "x", "S3_SECRET_KEY": "y",
           "S3_CACHE_DIR": f"{tmp}/cache", "DATABASE_URL": f"sqlite:///{tmp}/s3.db", "STORAGE_DIR": f"{tmp}/unused", "OUTBOX_DIR": f"{tmp}/o"}
    try:
        _wait_for_port(port, srv, log_path)
        code = r'''
import boto3, os, shutil
from fastapi.testclient import TestClient
from app.main import app
with TestClient(app) as c:
    c.post("/api/v1/identify", json={"name": "S3 T", "email": "s3@example.com"})
    pid = c.post("/api/v1/projects/demo").json()["id"]
    pk = c.get(f"/api/v1/projects/{pid}/packages").json()[0]
    lev = c.get(f"/api/v1/packages/{pk['id']}/leveling").json()["result"]["recommended"]["vendor"]
    shutil.rmtree(os.environ["S3_CACHE_DIR"])                      # force a re-download from S3
    d = c.get(f"/api/v1/documents/by-name/{pid}/bid_vendor_B.pdf").json()
    png = c.get(f"/api/v1/documents/{d['id']}/page/2.png").status_code
    ready = c.get("/api/v1/readyz").json()
s3 = boto3.client("s3", endpoint_url=os.environ["S3_ENDPOINT"], aws_access_key_id="x", aws_secret_access_key="y", region_name="us-east-1")
n = s3.list_objects_v2(Bucket="pdesk-test")["KeyCount"]
print("RESULT", lev, png, ready["storage"], ready["storage_backend"], n, os.path.exists(os.environ["STORAGE_DIR"]))
'''
        proc = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=180)
        assert "RESULT Vendor C Power Systems (synthetic) 200 ok s3 9 False" in proc.stdout, proc.stdout + proc.stderr[-3000:]
    finally:
        srv.kill()
        srv.wait(timeout=10)
        log.close()
