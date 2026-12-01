from unittest.mock import patch

from takeoff.api.schemas import build_job
from takeoff.core.errors import RenderError, VisionUnavailable
from takeoff.core.models import Measurement
from takeoff.core.retry import RetryPolicy
from takeoff.scheduler import backoff, completion, dispatcher
from takeoff.scheduler.orchestrator import run_job
from takeoff.services import limiter
from takeoff.storage import repo_jobs, repo_results


def test_small_job_completes(db):
    # Keep this starter smoke test independent of transient dependency failures.
    with patch("takeoff.workers.page_worker.vision_client.analyze", return_value=Measurement(10.0)), patch(
        "takeoff.workers.page_worker.progress.publish"
    ):
        row = run_job(db, "s-1", 8)
    assert row["status"] == "complete"
    assert row["pages_done"] == 8


def test_is_settled_counts_failed_pages():
    assert completion.is_settled({"pages_done": 9, "pages_failed": 1, "total_pages": 10})
    assert completion.is_settled({"pages_done": 10, "pages_failed": 0, "total_pages": 10})
    assert not completion.is_settled({"pages_done": 8, "pages_failed": 1, "total_pages": 10})


def test_job_with_a_corrupt_page_completes_instead_of_stuck(db):
    """Regression: page 97 always fails to render; the job used to wait for
    pages_done == total_pages and time out as 'stuck'."""
    with patch("takeoff.workers.page_worker.vision_client.analyze", return_value=Measurement(10.0)), patch(
        "takeoff.workers.page_worker.progress.publish"
    ):
        row = run_job(db, "s-4", 100)
    assert row["status"] == "complete"
    assert row["pages_done"] == 99
    assert row["pages_failed"] == 1


def test_page_counts_match_corrupt_and_good_pages(db):
    """Pages 97 and 194 are corrupt: exactly those fail, every other page
    succeeds, and each success has exactly one stored result."""
    with patch("takeoff.workers.page_worker.vision_client.analyze", return_value=Measurement(10.0)), patch(
        "takeoff.workers.page_worker.progress.publish"
    ):
        row = run_job(db, "s-6", 200)
    assert row["status"] == "complete"
    assert row["pages_failed"] == 2
    assert row["pages_done"] == 198
    assert repo_results.count(db, "s-6") == 198
    stored_pages = {p for p, _ in repo_results.rows(db, "s-6")}
    assert stored_pages == set(range(1, 201)) - {97, 194}


def test_unsettled_job_is_marked_stuck(db):
    job = build_job("s-5", 3)
    repo_jobs.create(db, job)
    repo_jobs.increment_done(db, "s-5")
    row = completion.wait_for_settle(db, "s-5", timeout_s=0.05, poll_s=0.01)
    assert row["status"] == "stuck"


def test_backoff_grows_and_is_capped():
    policy = RetryPolicy(max_attempts=6, base_s=0.1, cap_s=0.5, jitter=False)
    delays = [backoff.delay(policy, a) for a in range(1, 7)]
    assert delays == [0.1, 0.2, 0.4, 0.5, 0.5, 0.5]


def test_permanent_errors_are_not_retried(db):
    job = build_job("s-2", 1)
    repo_jobs.create(db, job)
    policy = RetryPolicy(max_attempts=4, base_s=0.0, cap_s=0.0, jitter=False)
    with patch("takeoff.scheduler.dispatcher.handler.invoke", side_effect=RenderError("bad")) as invoke:
        ok = dispatcher.run_page(db, job, 1, limiter.local(1), policy)
    assert ok is False
    assert invoke.call_count == 1
    assert repo_jobs.get(db, "s-2")["pages_failed"] == 1


def test_transient_errors_are_retried_then_succeed(db):
    job = build_job("s-3", 1)
    repo_jobs.create(db, job)
    policy = RetryPolicy(max_attempts=4, base_s=0.0, cap_s=0.0, jitter=False)
    with patch(
        "takeoff.scheduler.dispatcher.handler.invoke",
        side_effect=[VisionUnavailable("429"), VisionUnavailable("429"), Measurement(1.0)],
    ) as invoke:
        ok = dispatcher.run_page(db, job, 1, limiter.local(1), policy)
    assert ok is True
    assert invoke.call_count == 3
