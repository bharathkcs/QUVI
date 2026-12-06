"""Behaviour of the small infrastructure modules: event bus, rate limiter, LLM cache, storage and the Celery tasks.

Redis is replaced by a tiny in-memory stand-in with the same methods the code calls; the modules' own logic runs for real.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from app import ratelimit
from app.conductor import events
from app.llm import cache


class FakeRedis:
    """Just enough of redis-py for the event bus, rate limiter and LLM cache."""

    def __init__(self) -> None:
        self.kv: dict[str, Any] = {}
        self.expiry: dict[str, int] = {}
        self.published: list[tuple[str, str]] = []

    def incr(self, k: str) -> int:
        self.kv[k] = int(self.kv.get(k, 0)) + 1
        return int(self.kv[k])

    def expire(self, k: str, seconds: int) -> None:
        self.expiry[k] = seconds

    def get(self, k: str) -> Any:
        return self.kv.get(k)

    def setex(self, k: str, ttl: int, raw: str) -> None:
        self.kv[k] = raw
        self.expiry[k] = ttl

    def scan_iter(self, pattern: str) -> list[str]:
        prefix = pattern.rstrip("*")
        return [k for k in list(self.kv) if k.startswith(prefix)]

    def delete(self, k: str) -> None:
        self.kv.pop(k, None)

    def publish(self, channel: str, raw: str) -> None:
        self.published.append((channel, raw))


class BrokenRedis(FakeRedis):
    def _boom(self, *a: Any, **k: Any) -> Any:
        raise RedisConnectionError("down")

    incr = get = setex = publish = scan_iter = _boom  # type: ignore[assignment]


# ------------------------------------------------------------------ rate limiter
def test_hit_blocks_after_limit_and_reports_seconds_until_reset() -> None:
    # Arrange / Act
    results = [ratelimit.hit("k1", 2, window_s=60, now=125.0) for _ in range(3)]

    # Assert
    assert [r[0] for r in results] == [True, True, False]
    assert results[0][1] == 56                                  # window 2 ends at 180: 55 s left, rounded up by one


def test_token_key_is_short_hash_not_the_raw_token() -> None:
    k = ratelimit.token_key("secret-token")
    assert len(k) == 16 and "secret" not in k


def test_hit_counts_in_redis_and_sets_expiry_on_first_request(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeRedis()
    monkeypatch.setattr(ratelimit, "_r", lambda: fake)

    allowed = [ratelimit.hit("bid", 2, now=60.0)[0] for _ in range(3)]

    assert allowed == [True, True, False]
    (key,) = fake.kv
    assert key == "pdesk:rl:bid:1" and fake.expiry[key] == 65  # expiry set once, window + 5 s


def test_hit_falls_back_to_in_process_counting_when_redis_is_down(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ratelimit, "_r", lambda: BrokenRedis())

    allowed = [ratelimit.hit("k2", 1, now=60.0)[0] for _ in range(2)]

    assert allowed == [True, False]                             # still limited, never unlimited


def test_local_counter_drops_stale_windows_when_it_grows_too_large(monkeypatch: pytest.MonkeyPatch) -> None:
    for i in range(50_001):
        ratelimit._local[f"old{i}"] = (0, 1)

    ratelimit.hit("fresh", 5, now=600.0)

    assert "old0" not in ratelimit._local and "fresh" in ratelimit._local


def test_redis_client_is_built_lazily_from_the_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ratelimit, "_redis", None)
    monkeypatch.delenv("REDIS_URL", raising=False)
    assert ratelimit._r() is None

    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    client = ratelimit._r()
    assert client is not None and ratelimit._r() is client      # created once, then reused
    monkeypatch.setattr(ratelimit, "_redis", None)


# ------------------------------------------------------------------ LLM cache
@pytest.fixture
def clean_cache() -> Any:
    cache.flush()
    yield
    cache.flush()


def test_cache_key_changes_with_every_part(clean_cache: None) -> None:
    base = cache.key("r", "m", "v1", "h")
    assert base.startswith("pdesk:llm:")
    assert len({base, cache.key("r2", "m", "v1", "h"), cache.key("r", "m2", "v1", "h"),
                cache.key("r", "m", "v2", "h"), cache.key("r", "m", "v1", "h2")}) == 5


def test_cache_round_trips_a_value_in_process(clean_cache: None) -> None:
    k = cache.key("r", "m", "v", "h")
    assert cache.get(k) is None

    cache.put(k, {"answer": 42})

    assert cache.get(k) == {"answer": 42}


def test_cache_entry_expires_after_the_ttl(clean_cache: None, monkeypatch: pytest.MonkeyPatch) -> None:
    k = cache.key("r", "m", "v", "h")
    cache.put(k, {"a": 1})
    monkeypatch.setattr(cache.time, "time", lambda: 1e12)

    assert cache.get(k) is None
    assert k not in cache._local


def test_cache_evicts_the_oldest_entry_past_its_bound(clean_cache: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cache, "_MAX_LOCAL", 2)
    for name in ("a", "b", "c"):
        cache.put(name, {"n": name})

    assert cache.get("a") is None and cache.get("b") == {"n": "b"} and cache.get("c") == {"n": "c"}


def test_cache_uses_redis_when_configured_and_flush_counts_keys(clean_cache: None, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeRedis()
    monkeypatch.setattr(cache, "_r", lambda: fake)

    cache.put("pdesk:llm:x", {"v": 1})

    assert fake.expiry["pdesk:llm:x"] == cache.TTL_SECONDS
    assert cache.get("pdesk:llm:x") == {"v": 1}
    assert cache.get("pdesk:llm:missing") is None
    assert cache.flush() == 1 and fake.kv == {}


def test_cache_treats_a_corrupt_redis_entry_as_a_miss(clean_cache: None, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeRedis()
    fake.kv["bad"] = "{not json"
    monkeypatch.setattr(cache, "_r", lambda: fake)

    assert cache.get("bad") is None


def test_cache_degrades_to_process_memory_when_redis_is_down(clean_cache: None, monkeypatch: pytest.MonkeyPatch) -> None:
    broken = BrokenRedis()
    monkeypatch.setattr(cache, "_r", lambda: broken)

    cache.put("k", {"v": 2})                                    # write falls back to the local dict
    assert cache.get("k") is None                               # read from broken redis is a miss, not an error
    assert cache.flush() == 1                                   # the flush still clears the local copy


def test_cache_builds_the_redis_client_lazily(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cache, "_redis", None)
    monkeypatch.delenv("REDIS_URL", raising=False)
    assert cache._r() is None
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    assert cache._r() is cache._r() is not None
    monkeypatch.setattr(cache, "_redis", None)


# ------------------------------------------------------------------ event bus
@pytest.fixture
def bus() -> Any:
    events._subscribers.clear()
    events._recent.clear()
    yield events
    events._subscribers.clear()
    events._recent.clear()


def test_sse_format_names_the_event_and_carries_json() -> None:
    out = events.sse_format({"type": "package.updated", "id": 3})

    assert out.startswith("event: package.updated\n")
    assert json.loads(out.split("data: ", 1)[1]) == {"type": "package.updated", "id": 3}
    assert out.endswith("\n\n")


def test_publish_without_redis_reaches_subscribers_and_the_recent_buffer(bus: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("REDIS_URL", raising=False)
    q = bus.subscribe()

    bus.publish("hello", {"n": 1})

    assert q.get_nowait() == {"type": "hello", "n": 1}
    assert list(bus._recent) == [{"type": "hello", "n": 1}]


def test_unsubscribe_stops_delivery(bus: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("REDIS_URL", raising=False)
    q = bus.subscribe()
    bus.unsubscribe(q)

    bus.publish("hello", {})

    assert q.empty()


def test_a_full_subscriber_queue_drops_the_event_without_breaking_others(bus: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("REDIS_URL", raising=False)
    full, healthy = bus.subscribe(), bus.subscribe()
    for i in range(full.maxsize):
        full.put_nowait({"type": "filler", "i": i})

    bus.publish("next", {})

    assert full.qsize() == full.maxsize
    assert healthy.get_nowait() == {"type": "next"}


def test_config_changed_event_evicts_cached_runtime_config(bus: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from app import runtime_config
    monkeypatch.delenv("REDIS_URL", raising=False)
    runtime_config._cache["some.key"] = ("v", 0)

    bus.publish("config.changed", {"keys": ["some.key", "unknown"]})

    assert "some.key" not in runtime_config._cache


def test_publish_goes_through_redis_when_configured(bus: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeRedis()
    monkeypatch.setattr(bus, "_r", lambda: fake)
    monkeypatch.setattr(bus, "start_listener", lambda: None)
    q = bus.subscribe()

    bus.publish("x", {"a": 1})

    assert fake.published == [(events.CHANNEL, json.dumps({"type": "x", "a": 1}))]
    assert q.empty()                                            # delivery happens via the pub/sub listener


def test_publish_delivers_locally_when_redis_publish_fails(bus: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bus, "_r", lambda: BrokenRedis())
    monkeypatch.setattr(bus, "start_listener", lambda: None)
    q = bus.subscribe()

    bus.publish("x", {"a": 1})

    assert q.get_nowait() == {"type": "x", "a": 1}


def test_listener_delivers_pubsub_messages_and_skips_bad_ones(bus: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    class PubSub:
        def subscribe(self, channel: str) -> None:
            self.channel = channel

        def listen(self) -> list[dict[str, Any]]:
            return [{"type": "subscribe"}, {"type": "message", "data": b"not json"},
                    {"type": "message", "data": json.dumps({"type": "ok", "v": 1})}]

    class R:
        def pubsub(self) -> PubSub:
            return PubSub()

    monkeypatch.setattr(bus, "_r", lambda: R())
    monkeypatch.setattr(bus, "start_listener", lambda: None)
    q = bus.subscribe()

    bus._listen()

    assert q.get_nowait() == {"type": "ok", "v": 1} and q.empty()


def test_listen_without_redis_returns_at_once(bus: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bus, "_r", lambda: None)
    bus._listen()


def test_start_listener_launches_one_thread_only_once(bus: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[str] = []

    class T:
        def __init__(self, target: Any, daemon: bool, name: str) -> None:
            started.append(name)

        def start(self) -> None:
            pass

    monkeypatch.setattr(bus, "_r", lambda: object())
    monkeypatch.setattr(bus, "_listener_started", False)
    monkeypatch.setattr(bus.threading, "Thread", T)

    bus.start_listener()
    bus.start_listener()

    assert started == ["redis-events"]
    monkeypatch.setattr(bus, "_listener_started", False)


def test_events_redis_client_is_built_lazily(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(events, "_redis", None)
    monkeypatch.delenv("REDIS_URL", raising=False)
    assert events._r() is None
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    assert events._r() is events._r() is not None
    monkeypatch.setattr(events, "_redis", None)


def test_subscriber_on_a_running_loop_receives_events_thread_safely(bus: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("REDIS_URL", raising=False)

    async def scenario() -> dict[str, Any]:
        q = bus.subscribe()
        await asyncio.to_thread(bus.publish, "from.thread", {"k": 1})
        return await asyncio.wait_for(q.get(), 2)

    assert asyncio.run(scenario()) == {"type": "from.thread", "k": 1}


# ------------------------------------------------------------------ storage
def test_local_storage_round_trips_bytes_and_reports_health(tmp_path: Path) -> None:
    from app.storage import LocalStorage

    s = LocalStorage(tmp_path / "root")
    assert s.health() == "ok"                                   # root missing but its parent exists is still fine

    s.put("ab/cd/key.bin", b"payload")

    assert s.get("ab/cd/key.bin") == b"payload"
    assert s.path("ab/cd/key.bin").read_bytes() == b"payload"
    assert LocalStorage(tmp_path / "no" / "such" / "root").health() == "missing"


def test_storage_factory_picks_local_without_a_bucket(monkeypatch: pytest.MonkeyPatch) -> None:
    from app import storage

    monkeypatch.delenv("S3_BUCKET", raising=False)
    storage.storage.cache_clear()
    try:
        assert storage.storage().name == "local"
    finally:
        storage.storage.cache_clear()


def test_s3_storage_creates_the_bucket_and_caches_objects_locally(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from moto import mock_aws

    from app import storage

    monkeypatch.setenv("S3_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("S3_ACCESS_KEY", "testing")
    monkeypatch.setenv("S3_SECRET_KEY", "testing")
    monkeypatch.delenv("S3_ENDPOINT_URL", raising=False)
    monkeypatch.delenv("S3_ENDPOINT", raising=False)
    with mock_aws():
        s3 = storage.S3Storage("unit-bucket")                  # head_bucket fails -> the bucket is created
        s3.put("h/1", b"one")

        assert s3.health() == "ok"
        assert s3.get("h/1") == b"one"
        p = s3.path("h/1")
        assert p.read_bytes() == b"one" and p.parent == tmp_path / "cache" / "h"
        assert storage.S3Storage("unit-bucket").get("h/1") == b"one"   # existing bucket is reused

    assert s3.health().startswith("error")                      # outside the mock the endpoint is unreachable


def test_storage_ignores_copied_s3_settings_unless_storage_backend_asks(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression (Railway): a .env copied from docker-compose (S3_BUCKET + http://minio:9000) must not switch storage
    to an unreachable host; only STORAGE_BACKEND=s3|minio does."""
    from app import storage

    monkeypatch.setenv("S3_BUCKET", "pdesk-docs")
    monkeypatch.setenv("S3_ENDPOINT_URL", "http://minio:9000")
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    storage.storage.cache_clear()
    try:
        assert storage.storage().name == "local"
    finally:
        storage.storage.cache_clear()


def test_object_backend_without_a_bucket_is_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    from app import storage

    monkeypatch.setenv("STORAGE_BACKEND", "minio")
    monkeypatch.delenv("S3_BUCKET", raising=False)
    storage.storage.cache_clear()
    try:
        with pytest.raises(RuntimeError, match="S3_BUCKET"):
            storage.storage()
    finally:
        storage.storage.cache_clear()


def test_readyz_reports_unreachable_object_storage_as_not_ready(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Regression (Railway): an unreachable S3 endpoint made /readyz raise a 500; it must answer not-ready with a reason."""
    from app import storage
    from app.observability import probes

    monkeypatch.setenv("STORAGE_BACKEND", "s3")
    monkeypatch.setenv("S3_BUCKET", "pdesk-docs")
    monkeypatch.setenv("S3_ENDPOINT_URL", "http://127.0.0.1:9")      # discard port: nothing listens
    monkeypatch.setenv("S3_ACCESS_KEY", "x")
    monkeypatch.setenv("S3_SECRET_KEY", "y")
    monkeypatch.setenv("S3_CACHE_DIR", str(tmp_path / "c"))
    monkeypatch.setenv("AWS_MAX_ATTEMPTS", "1")
    storage.storage.cache_clear()
    try:
        check = probes.check_storage()
        assert not check.ok and "STORAGE_BACKEND" in (check.detail or "")
    finally:
        storage.storage.cache_clear()


def test_storage_factory_picks_s3_when_storage_backend_says_so(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from moto import mock_aws

    from app import storage

    monkeypatch.setenv("STORAGE_BACKEND", "s3")
    monkeypatch.setenv("S3_BUCKET", "factory-bucket")
    monkeypatch.setenv("S3_CACHE_DIR", str(tmp_path / "c"))
    monkeypatch.setenv("S3_ACCESS_KEY", "testing")
    monkeypatch.setenv("S3_SECRET_KEY", "testing")
    storage.storage.cache_clear()
    try:
        with mock_aws():
            assert storage.storage().name == "s3"
    finally:
        storage.storage.cache_clear()


# ------------------------------------------------------------------ celery tasks
@pytest.fixture(scope="module")
def schema_ready() -> Any:
    """Starting the app runs its lifespan, which creates the tables the tasks read."""
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app):
        yield


def test_celery_app_registers_the_beat_schedule() -> None:
    from app.conductor import tasks

    assert set(tasks.celery.conf.beat_schedule) == {"tick-every-minute", "watch-poll", "mail-poll", "daily-risk", "weekly-digest"}
    assert tasks.celery.conf.task_acks_late is True


def test_tick_watch_poll_daily_and_digest_run_against_the_database(schema_ready: None) -> None:
    from app.conductor import tasks

    assert isinstance(tasks.tick(), dict)
    assert isinstance(tasks.watch_poll(), int)
    assert isinstance(tasks.daily(), int)
    assert isinstance(tasks.digest(), int)


def test_mail_poll_task_polls_the_mailbox_without_error(schema_ready: None) -> None:
    from app.conductor import tasks

    assert tasks.mail_poll() is None


def test_dispatch_event_reports_missing_for_an_unknown_event(schema_ready: None) -> None:
    from app.conductor import tasks

    assert tasks.dispatch_event.run("no-such-event") == "missing"


def test_dispatch_event_processes_an_outbox_event_and_commits() -> None:
    from sqlalchemy import select

    from app.conductor import tasks
    from app.db import get_engine
    from app.models import OutboxEvent
    from sqlalchemy.orm import sessionmaker

    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        c.post("/api/v1/identify", json={"name": "Priya", "email": "infra@example.com"})
        pid = c.post("/api/v1/projects/demo").json()["id"]
    with sessionmaker(get_engine(), expire_on_commit=False)() as db:
        ev = OutboxEvent(event="no.such.handler", project_id=pid, payload={})
        db.add(ev)
        db.commit()
        event_id = ev.id

    status = tasks.dispatch_event.run(event_id)

    assert status == "skipped"
    with sessionmaker(get_engine())() as db:
        assert db.scalar(select(OutboxEvent.status).where(OutboxEvent.id == event_id)) == "skipped"
