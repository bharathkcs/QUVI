"""Replay LLM provider and recorded runs (IMPROVEMENT_PLAN X-04).

`LLM_MODE` values: `off` (default) | `replay` | `live` (plus the older cloud / local / hybrid).

- replay: every call is keyed by sha256(model, messages, response schema) and answered from
  `<LLM_REPLAY_DIR>/<LLM_REPLAY_ID>/<key>.json`. A miss raises `ReplayMiss`; nothing is ever sent to a
  provider in this mode, and no provider key is needed.
- record (developer use only, needs an approved provider and a key in a local `.env`): `recording_transport`
  wraps a real transport, calls through and saves each response. It is never used in tests.

A recorded file holds `{"key", "model", "schema", "data", "usage"}`. The demo run shipped in
`data/replays/demo/` is synthetic (`_SYNTHETIC`): it was produced from the hand-written golden fixtures, not from
a real model, and says so in its `RUN.json`.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable

from app.config import get_settings
from app.llm.router import LLMFailed

ROOT = Path(__file__).resolve().parents[3]


class ReplayMiss(LLMFailed):
    """A replay-mode call had no recorded response. The message names the key, prompt model and directory."""


def call_key(model: str, messages: list[dict[str, Any]], schema: str | None) -> str:
    """Deterministic key of one call: the same model, messages and schema always give the same key."""
    blob = json.dumps({"model": model, "messages": messages, "schema": schema or ""}, sort_keys=True,
                      ensure_ascii=False, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def replay_dir(replay_id: str | None = None) -> Path:
    s = get_settings()
    base = Path(getattr(s, "llm_replay_dir", "") or ROOT / "data" / "replays")
    if not base.is_absolute():
        base = ROOT / base
    rid = replay_id or getattr(s, "llm_replay_id", "") or "demo"
    if not rid.replace("-", "").replace("_", "").isalnum():          # a run id is a folder name, never a path
        raise ValueError(f"invalid replay id {rid!r}")
    return base / rid


def _schema_name(response_model: Any) -> str | None:
    return getattr(response_model, "__name__", None) if response_model is not None else None


def replay_transport(replay_id: str | None = None) -> Callable[..., Any]:
    """A router transport that only reads recorded responses."""
    from app.llm.router import Usage

    folder = replay_dir(replay_id)

    def transport(model: str, messages: list[dict[str, Any]], response_model: Any, params: dict[str, Any]) -> tuple[Any, Any]:
        key = call_key(model, messages, _schema_name(response_model))
        path = folder / f"{key}.json"
        if not path.is_file():
            raise ReplayMiss(f"No recorded response for this call (key {key[:16]}, model {model}) in {folder}. "
                             "The prompt or its inputs changed since the run was recorded; record it again "
                             "or switch LLM_MODE to off.")
        rec = json.loads(path.read_text(encoding="utf-8"))
        data = rec["data"]
        if response_model is not None:
            data = response_model.model_validate(data)
        u = rec.get("usage") or {}
        return data, Usage(int(u.get("tokens_in", 0)), int(u.get("tokens_out", 0)), int(u.get("cached_tokens", 0)))

    return transport


def recording_transport(inner: Callable[..., Any], replay_id: str | None = None) -> Callable[..., Any]:
    """Wrap a transport: call through, then save the response under its key (developer use only)."""
    folder = replay_dir(replay_id)

    def transport(model: str, messages: list[dict[str, Any]], response_model: Any, params: dict[str, Any]) -> tuple[Any, Any]:
        data, usage = inner(model, messages, response_model, params)
        folder.mkdir(parents=True, exist_ok=True)
        key = call_key(model, messages, _schema_name(response_model))
        payload = data.model_dump() if hasattr(data, "model_dump") else data
        rec = {"key": key, "model": model, "schema": _schema_name(response_model), "data": payload,
               "usage": {"tokens_in": usage.tokens_in, "tokens_out": usage.tokens_out, "cached_tokens": usage.cached_tokens}}
        (folder / f"{key}.json").write_text(json.dumps(rec, indent=1, sort_keys=True, ensure_ascii=False), encoding="utf-8")
        return data, usage

    return transport


def run_info(replay_id: str | None = None) -> dict[str, Any]:
    """What the recorded run is (shown by the UI badge, J-02). Empty dict when nothing is recorded."""
    folder = replay_dir(replay_id)
    info_path = folder / "RUN.json"
    info: dict[str, Any] = json.loads(info_path.read_text(encoding="utf-8")) if info_path.is_file() else {}
    calls = [p for p in folder.glob("*.json") if p.name != "RUN.json"] if folder.is_dir() else []
    if not calls and not info:
        return {}
    return {**info, "replay_id": folder.name, "calls": len(calls)}
