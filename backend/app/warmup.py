"""HANDOFF 2.B: heavy libraries are imported in a background thread at server start, not on someone's first click.

scikit-learn, scipy and onnxruntime take seconds to import on a cold disk. The request that first needs them (a model
score, the OCR path, Ask) used to pay for it. A daemon thread imports them while the server is already answering;
Python's import lock makes a request that needs one meanwhile wait for the same import instead of repeating it.
WARMUP=off skips it."""
from __future__ import annotations

import importlib
import importlib.util
import logging
import os
import threading
import time

log = logging.getLogger("pdesk")
HEAVY_MODULES = ("numpy", "pandas", "scipy.stats", "sklearn.ensemble", "sklearn.linear_model", "sklearn.isotonic",
                 "onnxruntime")


def import_heavy(modules: tuple[str, ...] = HEAVY_MODULES) -> dict[str, float]:
    """Import each module that is installed; returns seconds per module (missing or broken ones are skipped, logged)."""
    took: dict[str, float] = {}
    for name in modules:
        if importlib.util.find_spec(name.split(".")[0]) is None:
            continue
        start = time.perf_counter()
        try:
            importlib.import_module(name)
        except Exception:  # boundary: a library that fails to import must not stop the server (logged)
            log.exception("warm-up import of %s failed", name)
            continue
        took[name] = round(time.perf_counter() - start, 3)
    return took


def start() -> threading.Thread | None:
    if os.getenv("WARMUP", "on").lower() in ("off", "0", "false"):
        return None

    def run() -> None:
        took = import_heavy()
        log.info("warm-up imports done: %s", took)
    t = threading.Thread(target=run, name="warmup-imports", daemon=True)
    t.start()
    return t
