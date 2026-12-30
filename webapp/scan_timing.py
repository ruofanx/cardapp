"""Per-stage timings for one scan or card search.

The app never configures the root logger, so ordinary `log.info` lines are
dropped under uvicorn. Timings go through uvicorn's own logger so they show
up locally and in the Railway logs. Search text is deliberately not logged.
"""
from __future__ import annotations

import logging
import time
from contextlib import contextmanager

log = logging.getLogger("uvicorn.error")


class ScanTimer:
    def __init__(self, kind: str):
        self.kind = kind
        self.stages: dict[str, int] = {}
        self._start = time.perf_counter()

    @contextmanager
    def stage(self, name: str):
        """Time a block. Recorded even when the block raises."""
        t0 = time.perf_counter()
        try:
            yield
        finally:
            ms = round((time.perf_counter() - t0) * 1000)
            self.stages[name] = self.stages.get(name, 0) + ms

    def finish(self, **facts) -> dict[str, int]:
        """Log one line and return the timings, in ms, with the total."""
        timings = {**self.stages, "total": round((time.perf_counter() - self._start) * 1000)}
        parts = [f"{k}={v}ms" for k, v in timings.items()]
        parts += [f"{k}={v}" for k, v in facts.items()]
        log.info("scan-timing %s %s", self.kind, " ".join(parts))
        return timings
