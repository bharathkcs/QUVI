"""R-06: structured logs carry the request id; unsafe caller ids are replaced."""
import json
import logging

from fastapi.testclient import TestClient

from app.logctx import RequestIdFilter, accept_request_id, reset_request_id, set_request_id
from app.main import JsonLog, app


def test_safe_request_id_is_kept_and_unsafe_one_replaced():
    assert accept_request_id("abc-123") == "abc-123"
    new = accept_request_id('x"\n{"level":"CRITICAL"}')
    assert new != 'x"\n{"level":"CRITICAL"}' and len(new) == 16
    assert accept_request_id(None)
    assert accept_request_id("a" * 65) != "a" * 65


def test_filter_puts_request_id_on_every_record():
    rec = logging.LogRecord("llm", logging.INFO, __file__, 1, "model call", None, None)
    tok = set_request_id("req-42")
    try:
        RequestIdFilter().filter(rec)
    finally:
        reset_request_id(tok)
    line = json.loads(JsonLog().format(rec))
    assert line["request_id"] == "req-42" and line["msg"] == "model call"


def test_response_echoes_request_id():
    with TestClient(app) as c:
        r = c.get("/health", headers={"X-Request-ID": "judge-1"})
        assert r.headers["X-Request-ID"] == "judge-1"
        r2 = c.get("/health", headers={"X-Request-ID": "bad id with spaces"})
        assert r2.headers["X-Request-ID"] != "bad id with spaces"
