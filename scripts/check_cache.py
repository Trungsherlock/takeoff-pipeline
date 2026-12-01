"""Check cache isolation across scales and reuse for identical sets.

Run from takeoff-pipeline: python -m scripts.check_cache
Run this same file against original and fixed application code for evidence.
"""

import json
from unittest.mock import patch

from takeoff.cache import memo
from takeoff.reporting import totals
from takeoff.scheduler.orchestrator import run_job
from takeoff.storage.db import Database


def main():
    db = Database()
    memo.clear()
    try:
        # Isolate cache behavior from simulated random timeouts/progress errors.
        # vision and progress use Python's shared random module; 0.5 exceeds
        # both failure thresholds. Real rendering and measurement still run.
        with patch("takeoff.services.vision.random.random", return_value=0.5):
            def measure(job_id, scale):
                row = run_job(db, job_id, 1, scale=scale, sheet_size="ARCH_D")
                assert row["status"] == "complete", row
                assert row["pages_done"] == 1 and row["pages_failed"] == 0, row
                assert totals.measured_pages(db, job_id) == 1
                return totals.job_total(db, job_id)

            scale_48 = measure("cache-48", 48)
            cached_96 = measure("cache-96", 96)
            hits_before = memo.stats()["hits"]
            repeated_96 = measure("cache-96-repeat", 96)
            repeat_hits = memo.stats()["hits"] - hits_before

            memo.clear()
            fresh_96 = measure("fresh-96", 96)

        evidence = {
            "command": "python -m scripts.check_cache",
            "note": "Random timeout/progress failures suppressed; real measurements used.",
            "scale_48_area_sqft": scale_48,
            "cached_scale_96_area_sqft": cached_96,
            "fresh_scale_96_area_sqft": fresh_96,
            "repeated_scale_96_area_sqft": repeated_96,
            "repeat_cache_hits": repeat_hits,
            "cache_isolation_passed": cached_96 == fresh_96,
            "identical_set_reuse_passed": repeat_hits == 1 and repeated_96 == cached_96,
        }
        print(json.dumps(evidence, indent=2))
        return 0 if all((evidence["cache_isolation_passed"],
                         evidence["identical_set_reuse_passed"])) else 1
    finally:
        db.close()
        memo.clear()


if __name__ == "__main__":
    raise SystemExit(main())
