import sqlite3
from unittest.mock import patch

import pytest

from takeoff.api.schemas import build_job
from takeoff.core.errors import ProgressPublishError, RenderError, StorageBusy
from takeoff.core.models import Measurement, PageContext
from takeoff.core.retry import RetryPolicy
from takeoff.scheduler import completion, dispatcher
from takeoff.services import limiter, metrics
from takeoff.storage import repo_jobs, repo_pages, repo_results
from takeoff.workers import handler, render
from takeoff.workers.page_worker import process_page


def _ctx(job, page_no, attempt=1, rid="rid-1"):
    return PageContext(job=job, page_no=page_no, attempt=attempt, invocation_id=rid, gate=limiter.local(4))


def test_single_page_produces_a_result(db):
    job = build_job("w-1", 1)
    repo_jobs.create(db, job)
    with patch("takeoff.workers.page_worker.progress.publish"):
        measurement = process_page(db, _ctx(job, 1))
    assert measurement.area_sqft > 0
    assert len(repo_results.rows(db, "w-1")) == 1
    assert repo_jobs.get(db, "w-1")["pages_done"] == 1


def test_corrupt_page_is_rejected(db):
    job = build_job("w-2", 100)
    repo_jobs.create(db, job)
    with pytest.raises(RenderError):
        process_page(db, _ctx(job, 97))


def test_render_is_stable_for_the_same_page():
    job = build_job("w-3", 10)
    assert render.render_page(job, 4).data == render.render_page(job, 4).data


def test_receipt_is_stable_across_invocations():
    """Redeliveries of the same page must share a receipt so the results
    table's primary key deduplicates them."""
    job = build_job("w-4", 10)
    a = _ctx(job, 5, attempt=1, rid="aaa").receipt
    b = _ctx(job, 5, attempt=2, rid="bbb").receipt
    assert a == b
    assert len(a) == 24


def test_receipt_differs_per_page_and_job():
    job = build_job("w-6", 10)
    other = build_job("w-7", 10)
    assert _ctx(job, 1).receipt != _ctx(job, 2).receipt
    assert _ctx(job, 1).receipt != _ctx(other, 1).receipt


def test_redelivered_page_is_stored_and_counted_once(db):
    """Regression: a second delivery of a page (new invocation id) used to
    insert a duplicate row and double-count pages_done."""
    job = build_job("w-8", 3)
    repo_jobs.create(db, job)
    with patch("takeoff.workers.page_worker.progress.publish"):
        process_page(db, _ctx(job, 2, attempt=1, rid="first"))
        process_page(db, _ctx(job, 2, attempt=2, rid="second"))
    assert repo_results.count(db, "w-8") == 1
    assert repo_jobs.get(db, "w-8")["pages_done"] == 1


def test_publish_failure_is_retried_without_double_counting(db):
    """Regression: progress.publish fails after the result is stored; the
    dispatcher's retry must not store or count the page a second time."""
    job = build_job("w-9", 3)
    repo_jobs.create(db, job)
    policy = RetryPolicy(max_attempts=4, base_s=0.0, cap_s=0.0, jitter=False)
    with patch("takeoff.workers.page_worker.vision_client.analyze", return_value=Measurement(10.0)), patch(
        "takeoff.workers.page_worker.progress.publish",
        side_effect=[ProgressPublishError("down"), None],
    ) as publish:
        ok = dispatcher.run_page(db, job, 2, limiter.local(1), policy)
    assert ok is True
    assert publish.call_count == 2
    assert repo_results.count(db, "w-9") == 1
    row = repo_jobs.get(db, "w-9")
    assert row["pages_done"] == 1
    assert row["pages_failed"] == 0


def test_handler_builds_a_context_with_a_request_id(db):
    job = build_job("w-5", 2)
    repo_jobs.create(db, job)
    with patch("takeoff.workers.page_worker.progress.publish"):
        measurement = handler.invoke(db, job, 2, 1, limiter.local(2))
    assert measurement.area_sqft > 0


def test_exhausted_progress_retries_do_not_fail_a_measured_page(db):
    """A notification outage must not count a saved page as both done and failed."""
    job = build_job("w-progress-outage", 1)
    repo_jobs.create(db, job)
    policy = RetryPolicy(max_attempts=4, base_s=0.0, cap_s=0.0, jitter=False)

    with patch(
        "takeoff.workers.page_worker.vision_client.analyze",
        return_value=Measurement(10.0),
    ), patch(
        "takeoff.workers.page_worker.progress.publish",
        side_effect=ProgressPublishError("persistent progress outage"),
    ) as publish:
        ok = dispatcher.run_page(db, job, 1, limiter.local(1), policy)

    assert publish.called, "Progress publication must still be attempted"
    assert publish.call_count == policy.max_attempts
    assert ok is True
    assert metrics.counter("progress.exhausted") == 1
    assert repo_results.count(db, job.job_id) == 1
    assert repo_results.sum_area(db, job.job_id) == 10.0
    row = repo_jobs.get(db, job.job_id)
    assert row["pages_done"] == 1
    assert row["pages_failed"] == 0, "Notification failure must not also fail a measured page"
    assert repo_pages.count_by_status(db, job.job_id) == {"done": 1}
    assert completion.is_settled(row)


@pytest.mark.parametrize("retry_through_dispatcher", [False, True])
def test_counter_failure_after_result_save_recovers_on_retry(db, retry_through_dispatcher):
    """A transient counter-write failure must not leave a stored page uncounted.
    """
    job = build_job("w-atomic", 1)
    repo_jobs.create(db, job)
    policy = RetryPolicy(max_attempts=4, base_s=0.0, cap_s=0.0, jitter=False)
    counter_calls = []

    def fail_first_update():
        counter_calls.append(True)
        if len(counter_calls) == 1:
            raise sqlite3.OperationalError("injected counter-write failure")
        return 0

    # Inject at the SQL boundary so the same failure applies to the old
    # separate writes and the new atomic operation, without mocking either.
    db._conn.create_function("fail_counter_once", 0, fail_first_update)
    db.execute(
        "CREATE TEMP TRIGGER fail_counter_update BEFORE UPDATE OF pages_done ON jobs "
        "BEGIN SELECT fail_counter_once(); END"
    )

    with patch(
        "takeoff.workers.page_worker.vision_client.analyze",
        return_value=Measurement(10.0),
    ), patch("takeoff.workers.page_worker.progress.publish"):
        if retry_through_dispatcher:
            ok = dispatcher.run_page(db, job, 1, limiter.local(1), policy)
            assert ok is True
        else:
            with pytest.raises(StorageBusy):
                process_page(db, _ctx(job, 1))
            assert repo_results.count(db, job.job_id) == 0, "Failed write must roll back result"
            assert repo_jobs.get(db, job.job_id)["pages_done"] == 0
            process_page(db, _ctx(job, 1, attempt=2, rid="retry"))

    assert len(counter_calls) == 2, "Counter update must be retried after rollback"
    assert repo_results.count(db, job.job_id) == 1
    assert repo_results.sum_area(db, job.job_id) == 10.0
    assert repo_pages.count_by_status(db, job.job_id) == {"done": 1}
    row = repo_jobs.get(db, job.job_id)
    assert row["pages_done"] == 1, "Stored page was never counted after retry"
    assert row["pages_failed"] == 0
    assert completion.is_settled(row)
