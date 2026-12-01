from concurrent.futures import ThreadPoolExecutor
from takeoff.scheduler.orchestrator import run_job
from takeoff.storage.db import Database
from takeoff.services import vision

db = Database()
vision.SERVICE.reset_counters()

with ThreadPoolExecutor(max_workers=2) as pool:
    futures = [
        pool.submit(run_job, db, "job-a", 120, scale=48),
        pool.submit(run_job, db, "job-b", 120, scale=96),
    ]
    for future in futures:
        row = future.result()
        print(row["job_id"], row["status"],
              row["pages_done"], row["pages_failed"])

print("Peak vision calls:", vision.SERVICE.peak_in_flight)
print("Throttled calls:", vision.SERVICE.throttled_count)