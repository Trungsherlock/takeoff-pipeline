import sqlite3

from ..core import clock
from ..core.errors import PermanentError, StorageBusy


def record_and_count(db, receipt, job_id, page_no, area_sqft, source="vision"):
    """Commit a new result and its completion increment together.

    Repeated receipts do neither operation. A failed counter update rolls
    back the insert, so a later delivery can safely retry both operations.
    """
    try:
        with db.tx() as cur:
            cur.execute(
                "INSERT INTO results (receipt, job_id, page_no, area_sqft, source) "
                "VALUES (?, ?, ?, ?, ?) ON CONFLICT(receipt) DO NOTHING",
                (receipt, job_id, page_no, area_sqft, source),
            )
            if cur.rowcount == 0:
                return False
            cur.execute(
                "UPDATE jobs SET pages_done = pages_done + 1, updated_at = ? "
                "WHERE job_id = ?",
                (clock.stamp(), job_id),
            )
            if cur.rowcount != 1:
                # Permanent so the dispatcher marks the page failed instead of
                # the pool thread dying and the job ending up stuck.
                raise PermanentError("Cannot count result for missing job {!r}".format(job_id))
        return True
    except sqlite3.OperationalError as exc:
        raise StorageBusy(str(exc)) from exc


def rows(db, job_id):
    return db.query(
        "SELECT page_no, area_sqft FROM results WHERE job_id = ? ORDER BY page_no", (job_id,)
    )


def count(db, job_id):
    return db.query_one("SELECT COUNT(*) FROM results WHERE job_id = ?", (job_id,))[0]


def sum_area(db, job_id):
    return db.query_one(
        "SELECT COALESCE(SUM(area_sqft), 0) FROM results WHERE job_id = ?", (job_id,)
    )[0]
