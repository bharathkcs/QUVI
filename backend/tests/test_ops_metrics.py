"""W9: Prometheus text exposition (stdlib only) behind an internal flag."""
from __future__ import annotations

import re
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.db import get_engine
from app.main import app
from app.models import AgentRun, LlmCall, OutboxEvent, now
from app.observability import metrics

PROM_CONTENT_TYPE = "text/plain; version=0.0.4"


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    monkeypatch.delenv("METRICS_TOKEN", raising=False)
    with TestClient(app) as c:
        yield c


def _sample(body: str, name: str, **labels: str) -> float:
    want = ",".join(f'{k}="{v}"' for k, v in sorted(labels.items()))
    pattern = rf"^{re.escape(name)}\{{{re.escape(want)}\}} ([0-9.eE+-]+)$" if labels else rf"^{re.escape(name)} ([0-9.eE+-]+)$"
    found = re.search(pattern, body, flags=re.MULTILINE)
    assert found, f"{name}{{{want}}} missing"
    return float(found.group(1))


def test_metrics_hidden_when_flag_off(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "false")
    with TestClient(app) as c:
        assert c.get("/metrics").status_code == 404


def test_metrics_token_required_when_configured(client, monkeypatch):
    monkeypatch.setenv("METRICS_TOKEN", "scrape-secret-0123456789")
    assert client.get("/metrics").status_code == 404
    assert client.get("/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 404
    ok = client.get("/metrics", headers={"Authorization": "Bearer scrape-secret-0123456789"})
    assert ok.status_code == 200


def test_request_counter_uses_route_template_not_raw_ids(client):
    client.get("/api/v1/projects/abc123def456")          # 401 without login; the label must be the template
    body = client.get("/metrics").text
    assert 'route="/api/v1/projects/{project_id}"' in body
    assert "abc123def456" not in body
    assert _sample(body, "pdesk_http_requests_total", method="GET", route="/api/v1/projects/{project_id}", status="401") >= 1


def test_latency_histogram_has_buckets_sum_and_count(client):
    client.get("/healthz")
    r = client.get("/metrics")
    assert r.headers["content-type"].startswith(PROM_CONTENT_TYPE)
    body = r.text
    assert "# TYPE pdesk_http_request_duration_seconds histogram" in body
    assert _sample(body, "pdesk_http_request_duration_seconds_bucket", le="+Inf", method="GET", route="/healthz") >= 1
    assert _sample(body, "pdesk_http_request_duration_seconds_count", method="GET", route="/healthz") >= 1


def test_agent_llm_and_outbox_series_come_from_the_database(client):
    factory = sessionmaker(get_engine(), expire_on_commit=False)
    with factory() as db:
        before = metrics.outbox_depth(db)
        db.add(AgentRun(agent="ZZ_TEST", status="failed", latency_ms=1500, started_at=now(), ended_at=now() + timedelta(seconds=1)))
        db.add(LlmCall(purpose="t", role="FAST", model="zz/test-model", request_hash="x" * 64, cost_usd=0.25, response_ok=True))
        db.add(OutboxEvent(event="ZZ_TEST", project_id="p", payload={}, status="pending"))
        db.commit()
    body = client.get("/metrics").text
    assert _sample(body, "pdesk_agent_runs_total", agent="ZZ_TEST", status="failed") == 1
    assert _sample(body, "pdesk_agent_run_duration_seconds_sum", agent="ZZ_TEST") == pytest.approx(1.5)
    assert _sample(body, "pdesk_llm_calls_total", model="zz/test-model", ok="true") == 1
    assert _sample(body, "pdesk_llm_cost_usd_total", model="zz/test-model") == pytest.approx(0.25)
    assert _sample(body, "pdesk_outbox_depth", table="outbox_events") >= before.get("outbox_events", 0) + 1


def test_label_values_are_escaped():
    reg = metrics.Registry()
    reg.inc("x_total", {"path": 'a"b\\c\nd'})
    assert 'x_total{path="a\\"b\\\\c\\nd"} 1' in reg.render()


def test_metrics_scrape_survives_database_error(client, monkeypatch):
    def boom(_db):
        raise RuntimeError("db gone")
    monkeypatch.setattr(metrics, "collect_db_series", boom)
    body = client.get("/metrics").text
    assert _sample(body, "pdesk_metrics_db_scrape_ok") == 0


def test_unknown_paths_share_one_label(client):
    client.get("/no/such/page-123")
    body = client.get("/metrics").text
    assert "page-123" not in body
    assert 'route="other"' in body
