from unittest.mock import patch

from takeoff.api.schemas import build_job
from takeoff.cache import memo
from takeoff.cache.ttl import TTLCache
from takeoff.core.models import Measurement
from takeoff.scheduler.orchestrator import run_job
from takeoff.services import vision
from takeoff.storage import repo_results
from takeoff.workers import render


def test_ttl_cache_expires():
    now = [100.0]
    cache = TTLCache(ttl_s=1.0, clock=lambda: now[0])
    cache.put("k", "v")
    assert cache.get("k") == "v"
    now[0] += 1.5
    assert cache.get("k") is None


def test_memo_round_trip():
    job = build_job("c-1", 10)
    page = render.render_page(job, 3)
    key = memo.key_for(job, page)
    assert memo.get(key) is None
    memo.put(key, Measurement(42.0))
    assert memo.get(key).area_sqft == 42.0
    assert memo.stats() == {"hits": 1, "misses": 1, "size": 1}


def test_memo_key_is_stable_for_a_re_upload():
    first = build_job("c-2", 10)
    again = build_job("c-3", 10)
    page = render.render_page(first, 7)
    assert memo.key_for(first, page) == memo.key_for(again, page)


def test_fingerprint_differs_by_scale():
    assert build_job("c-4", 10, scale=48).fingerprint != build_job("c-5", 10, scale=96).fingerprint


def _true_area(page):
    """What the vision service returns for this page, retrying its random
    timeouts."""
    while True:
        try:
            return vision.analyze_page(page.data)["area_sqft"]
        except TimeoutError:
            continue


def test_shared_cache_returns_correct_measurements_per_scale(db):
    """Regression: a scale-96 job run after a scale-48 job of the same set
    used to be served the scale-48 measurements from the memo."""
    with patch("takeoff.workers.page_worker.progress.publish"):
        run_job(db, "c-48", 10, scale=48)
        run_job(db, "c-96", 10, scale=96)

    for job_id, scale in (("c-48", 48), ("c-96", 96)):
        job = build_job(job_id, 10, scale=scale)
        stored = dict(repo_results.rows(db, job_id))
        expected = {p: _true_area(render.render_page(job, p)) for p in range(1, 11)}
        assert stored == expected
    assert dict(repo_results.rows(db, "c-48")) != dict(repo_results.rows(db, "c-96"))


def test_memo_key_differs_by_scale():
    """Regression: the same set at a different scale must not reuse cached
    measurements."""
    at_48 = build_job("c-6", 10, scale=48)
    at_96 = build_job("c-7", 10, scale=96)
    assert memo.key_for(at_48, render.render_page(at_48, 7)) != memo.key_for(
        at_96, render.render_page(at_96, 7)
    )
