# Part 1 investigation report

## Summary

Fixes address incorrect measurements, stuck jobs, excess vision calls, and invalid inputs.

## Test evidence

Saved comparison using identical tests: [original application matching `63d9079`](outputs/tests_original.txt): **31 failed, 42 passed**; [fixed `9e9560f`](outputs/tests_fixed.txt): **73 passed**. Windows, Python 3.13.2, pytest 9.1.1.

## Reproduce

From `takeoff-pipeline`, create a clean original checkout and copy the same tests:

```powershell
python -m pip install pytest
git worktree add --detach ../takeoff-report-original 63d9079
Copy-Item tests\*.py ../takeoff-report-original/tests/ -Force
Push-Location ../takeoff-report-original
git rev-parse HEAD
git diff --exit-code 63d9079 -- takeoff
python -m pytest -v -p no:cacheprovider 2>&1 | Tee-Object ../takeoff-pipeline/outputs/tests_original.txt
Pop-Location
python -m pytest -v -p no:cacheprovider 2>&1 | Tee-Object outputs/tests_fixed.txt
```

Run each test below in both checkouts. Copy evidence scripts into the original checkout if needed. Timings and random failures vary.

## Findings, ranked by impact

### 1. Duplicate results on retries

**Cause/fix:** Receipts based on invocation IDs let retries insert the same page again after a progress failure. Receipts now identify the job/page.

**Evidence:** Forced retry stored **2 results before, 1 after**. A run of 120 pages changed from **127 measurements / 28,808.90 sqft** to **119 / 27,209.57 sqft** ([before](outputs/run_jobs_1.json), [after](outputs/run_jobs_2.json)).

**Test:** `python -m pytest -v tests/test_worker.py::test_publish_failure_is_retried_without_double_counting`

Retries inflated totals, with larger sets more exposed. Original tests mocked progress success and incorrectly required different receipts across invocations; that expectation was corrected.

### 2. Cache identity omitted scale

**Cause/fix:** Sets with different scales shared cache keys. Scale is now included in the fingerprint.

**Evidence:** Cached area at scale 96 was **191.30 sqft** instead of the fresh reference **28.67**. Afterward both equal **28.67**; identical uploads still add **1 cache hit**.

**Test:** `python -m pytest -v tests/test_cache.py::test_shared_cache_returns_correct_measurements_per_scale`  
**Script:** `python -m scripts.check_cache`

Only different scales sharing a warm cache trigger this. Original tests covered identical uploads; separate CLI runs reset the cache.

### 3. Failed pages caused stuck jobs

**Cause/fix:** Completion counted only successful pages. It now includes failed terminal outcomes.

**Evidence:** With **119 done + 1 failed**, status changed **stuck → complete**, elapsed **20.01s → 0.06s**, and area stayed **27,209.57 sqft** ([before](outputs/run_jobs_2.json), [after](outputs/run_jobs_3.json)).

**Test:** `python -m pytest -v tests/test_scheduler.py::test_job_with_a_corrupt_page_completes_instead_of_stuck`

Larger sets encounter more corrupt pages. Original completion coverage used 8 successful pages and missed jobs containing failures.

### 4. Jobs did not share the vision gate

**Cause/fix:** The flag reader used `[flags]`, while configuration used `[vision]`. The dispatcher now reads the vision setting.

**Evidence:** Throttled calls: **146 → 0** for two jobs. Accepted peak stayed **10** because vision rejects excess calls; the regression simulator recorded **20 attempted concurrent calls before**.

**Test:** `python -m pytest -v tests/test_concurrency.py`  
**Script:** `python -m scripts.check_concurrent_jobs`

Overlapping jobs triggered retries. Original tests checked gates individually, not their configuration across jobs.

### 5. Result/counter writes were not atomic

**Cause/fix:** A failure after result storage left the page uncounted. `record_and_count()` now commits both writes together or rolls both back.

**Evidence:** Injected failure previously left **1 result, 0 done**, causing a stuck job. Fixed tests verify **0 results after rollback**, then **1 result, 1 done, 0 failed** after retry.

**Test:** `python -m pytest -v tests/test_worker.py -k counter_failure`

Only failures between writes expose this; original tests checked increments alone. SQL failure injection proves recovery, not historical customer impact.

### 6. Numeric validation changed inputs

**Cause/fix:** Converting floats to integers truncated fractions and leaked overflow errors. Validation now rejects fractional and infinite values.

**Evidence:** **3.9 pages → 3** and **scale 48.9 → 48** were accepted before; both now raise **ValidationError**. Infinity changes from **OverflowError → ValidationError**.

**Test:** `python -m pytest -v tests/test_schemas.py`

Malformed inputs trigger this at any size. Original tests missed fractions/infinity. NaN already failed validation; connection to the complaint is unproven.

## Ruled out

| Suspect | Evidence and conclusion |
| --- | --- |
| Rendering failures | 120 pages: 1 failure; 500: 5. Multiples of 97 intentionally fail. |
| Pool size 24 | Fixed concurrent run: peak 10, throttled 0. Extra threads can wait safely. |
| Lost local increments | 32 threads × 25 increments = 800; individual increments are protected. |
| Basic aggregation | 10.25 + 20.50 + 30.00 = 60.75, count 3. |
| Unit conversion | 100 sqft = 9.290304 sqm; API rounds to 9.29. |
| Basic validation | Page counts 0/501, scale 50, and sheet `bad` are rejected. |

Aggregation/contention: `python -m pytest -v tests/test_totals.py tests/test_storage.py`. Conversion:

```powershell
python -c "from takeoff.core.units import convert; print(convert(100, 'sqm')); print(round(convert(100, 'sqm'), 2))"
```

## Production implications

Separate Lambdas need a shared limiter across jobs/environments, such as ten conditionally acquired DynamoDB slots with safe lease recovery. Map concurrency alone is insufficient. Shared caching and transactional result/counter writes replace local mechanisms. Features remain enabled; vision.py is unchanged.

## Customer success note

We corrected duplicate counting, reuse of measurements from different drawing scales, and delays affecting finished or overlapping jobs. Tests cover these cases. Damaged pages remain separately reported. Historical jobs have not been reprocessed; potentially affected results should be reviewed.

## Confidence and next steps

The reproduced causes have strong evidence, but completeness and historical production impact remain unproven.

Next: investigate duplicate submission races, fix the deferred cache isolation issue across databases, and review numeric precision, timestamps, and coordination across processes. These are not linked to the complaint; morning timing needs production evidence.

Progress exhaustion was also fixed: **1 done + 1 failed → 1 done + 0 failed**. A warning/metric records undelivered progress; later delivery is not guaranteed. Test: `python -m pytest -v tests/test_worker.py::test_exhausted_progress_retries_do_not_fail_a_measured_page`.

I would change my diagnosis if an empty cache, no retries, and one result per page still produced totals inconsistent with direct vision measurements.

