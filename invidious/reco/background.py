"""Background lifecycle helpers for the recommendation sidecar."""
from __future__ import annotations

import threading
import time
from collections.abc import Callable


def _run_supervised(job: Callable[[], None], name: str) -> None:
    """Keep a background job alive after an unexpected startup/runtime failure."""
    while True:
        try:
            job()
            return
        except Exception as exc:
            print(f"[Reco] {name} stopped: {exc}", flush=True)
            time.sleep(2.0)


def start_workers(worker: Callable[[], None], warmer: Callable[[], None]) -> tuple[threading.Thread, threading.Thread]:
    """Start long-running jobs with daemon semantics and crash recovery."""
    worker_thread = threading.Thread(
        target=_run_supervised, args=(worker, "worker"), name="reco-worker", daemon=True
    )
    warmer_thread = threading.Thread(
        target=_run_supervised, args=(warmer, "channel-warmer"), name="reco-ch-warmer", daemon=True
    )
    worker_thread.start()
    warmer_thread.start()
    return worker_thread, warmer_thread
