import threading
from unittest.mock import patch

import pytest

from takeoff.api.schemas import build_job
from takeoff.core.errors import PermanentError
from takeoff.core.models import Measurement
from takeoff.core.retry import RetryPolicy
from takeoff.scheduler import dispatcher
from takeoff.services import limiter
from takeoff.storage import repo_jobs, repo_pages, repo_results


def test_increment_done_is_exact_under_contention(db):
    repo_jobs.create(db, build_job("st-1", 1))
    threads = [
        threading.Thread(target=lambda: [repo_jobs.increment_done(db, "st-1") for _ in range(25)])
        for _ in range(32)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert repo_jobs.get(db, "st-1")["pages_done"] == 800


def test_duplicate_receipt_is_not_stored_or_counted_twice(db):
    repo_jobs.create(db, build_job("st-2", 1))
    assert repo_results.record_and_count(db, "r1", "st-2", 1, 10.0) is True
    assert repo_results.record_and_count(db, "r1", "st-2", 1, 10.0) is False
    assert repo_results.count(db, "st-2") == 1
    assert repo_jobs.get(db, "st-2")["pages_done"] == 1


def test_result_for_missing_job_is_a_permanent_error_and_rolls_back(db):
    with pytest.raises(PermanentError):
        repo_results.record_and_count(db, "r2", "no-such-job", 1, 10.0)
    assert repo_results.count(db, "no-such-job") == 0


def test_missing_job_marks_page_failed_instead_of_killing_the_thread(db):
    job = build_job("st-4", 1)
    repo_jobs.create(db, job)
    policy = RetryPolicy(max_attempts=4, base_s=0.0, cap_s=0.0, jitter=False)
    with patch("takeoff.workers.page_worker.vision_client.analyze", return_value=Measurement(10.0)), patch(
        "takeoff.storage.repo_results.record_and_count",
        side_effect=PermanentError("missing job"),
    ) as record:
        ok = dispatcher.run_page(db, job, 1, limiter.local(1), policy)
    assert ok is False
    assert record.call_count == 1
    assert repo_jobs.get(db, "st-4")["pages_failed"] == 1


def test_page_rows_are_created_with_the_job(db):
    repo_jobs.create(db, build_job("st-3", 5))
    assert repo_pages.count_by_status(db, "st-3") == {"pending": 5}
    repo_pages.set_status(db, "st-3", 2, "done")
    assert repo_pages.count_by_status(db, "st-3") == {"pending": 4, "done": 1}
