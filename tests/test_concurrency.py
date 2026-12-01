import threading
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from takeoff.api.schemas import build_job
from takeoff.config import settings
from takeoff.scheduler import dispatcher
from takeoff.scheduler.orchestrator import run_job
from takeoff.services import limiter, vision


def _shared_gate(value):
    return patch.dict(settings._data["vision"], {"shared_gate": value})


class _FakeVision(object):
    """Deterministic stand-in for the vision service: fixed latency, no
    random timeouts, and it records peak concurrency instead of throttling.
    The fixed latency keeps calls overlapping however threads are scheduled."""

    def __init__(self, latency_s=0.01):
        self.latency_s = latency_s
        self._lock = threading.Lock()
        self._in_flight = 0
        self.peak = 0

    def __call__(self, page_bytes):
        with self._lock:
            self._in_flight += 1
            self.peak = max(self.peak, self._in_flight)
        try:
            time.sleep(self.latency_s)
            return {"area_sqft": 10.0}
        finally:
            with self._lock:
                self._in_flight -= 1


def _run_two_jobs(db):
    fake = _FakeVision()
    with patch("takeoff.services.vision_client.vision.analyze_page", side_effect=fake), patch(
        "takeoff.workers.page_worker.progress.publish"
    ):
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [
                pool.submit(run_job, db, "c-a", 60, scale=48),
                pool.submit(run_job, db, "c-b", 60, scale=96),
            ]
            rows = [f.result() for f in futures]
    return fake, rows


def test_jobs_share_one_gate_with_repo_settings():
    """Regression: with the settings as shipped, two jobs must get the same
    gate. Reading shared_gate from the wrong section gave each job its own."""
    limiter.reset_registry()
    a = dispatcher.gate_for(build_job("g-0a", 5))
    b = dispatcher.gate_for(build_job("g-0b", 5))
    assert a is b


def test_jobs_share_one_gate_when_enabled():
    limiter.reset_registry()
    with _shared_gate(True):
        a = dispatcher.gate_for(build_job("g-1", 5))
        b = dispatcher.gate_for(build_job("g-2", 5))
    assert a is b
    assert a.capacity == settings.vision.max_in_flight


def test_jobs_get_their_own_gate_when_disabled():
    with _shared_gate(False):
        a = dispatcher.gate_for(build_job("g-3", 5))
        b = dispatcher.gate_for(build_job("g-4", 5))
    assert a is not b


def test_concurrent_jobs_stay_within_vision_limit(db):
    """Regression: two jobs at once used to each get a 10-slot gate and push
    the vision service past its shared limit."""
    limiter.reset_registry()
    fake, rows = _run_two_jobs(db)
    for row in rows:
        assert row["status"] == "complete"
        assert row["pages_done"] == 60
    assert fake.peak <= vision.MAX_CONCURRENT


def test_without_shared_gate_concurrent_jobs_exceed_vision_limit(db):
    """Control: proves the fake overlaps enough to expose the bug, so the
    test above is not passing by luck of scheduling."""
    with _shared_gate(False):
        fake, _ = _run_two_jobs(db)
    assert fake.peak > vision.MAX_CONCURRENT
