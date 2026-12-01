# Part 1 investigation report

## Summary

Six fixes address incorrect measurements, stuck jobs, excess vision calls, and invalid inputs. All **72 tests pass**.

## Test evidence

Same tests: [original `63d9079`](outputs/tests_original.txt): **30 failed, 42 passed**; [fixed `588378d`](outputs/tests_fixed.txt): **72 passed**. Windows, Python 3.13.2, pytest 9.1.1.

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

Run each finding's test command in both directories. Scripts can likewise be copied into the original checkout. Random failure counts and timings vary.

## Findings, ranked by impact

### 1. Duplicate results on retries

**Cause/fix:** Receipts based on invocation IDs let retries insert the same page again after a progress failure. Receipts now identify the job/page.

**Evidence:** Forced retry stored **2 results before, 1 after**. A run of 120 pages changed from **127 measurements / 28,808.90 sqft** to **119 / 27,209.57 sqft** ([before](outputs/run_jobs_1.json), [after](outputs/run_jobs_2.json)).

**Test:** `python -m pytest -v tests/test_worker.py::test_publish_failure_is_retried_without_double_counting`

Customers encountering retries received inflated totals; more pages increase exposure. Original tests mocked progress failures away and incorrectly required unique receipts per invocation. That expectation was replaced with stable page identity.

### 2. Cache identity omitted scale

**Cause/fix:** Sets with different scales shared cache keys. Scale is now included in the fingerprint.

**Evidence:** Cached area at scale 96 was **191.30 sqft** instead of the fresh reference **28.67**. Afterward both equal **28.67**; identical uploads still add **1 cache hit**.

**Test:** `python -m pytest -v tests/test_cache.py::test_shared_cache_returns_correct_measurements_per_scale`  
**Script:** `python -m scripts.check_cache`

This affects uploads with different scales sharing a warm cache. Original tests checked repeated identical uploads, not different scales. Separate CLI runs reset the cache and hide the issue.

### 3. Failed pages caused stuck jobs

**Cause/fix:** Completion counted only successful pages. It now includes failed terminal outcomes.

**Evidence:** With **119 done + 1 failed**, status changed **stuck → complete**, elapsed **20.01s → 0.06s**, and area stayed **27,209.57 sqft** ([before](outputs/run_jobs_2.json), [after](outputs/run_jobs_3.json)).

**Test:** `python -m pytest -v tests/test_scheduler.py::test_job_with_a_corrupt_page_completes_instead_of_stuck`

Larger sets encounter deliberately corrupt pages more often. The original completion test used 8 successful pages; tests for permanent errors did not check overall completion.

### 4. Jobs did not share the vision gate

**Cause/fix:** The flag reader used `[flags]`, while configuration used `[vision]`. The dispatcher now reads the vision setting.

**Evidence:** Two concurrent jobs produced **146 throttled calls before, 0 after**. Peak accepted calls remained **10** because vision rejects excess requests. The simulated regression recorded **20 attempted concurrent calls before**, above the limit of 10.

**Test:** `python -m pytest -v tests/test_concurrency.py`  
**Script:** `python -m scripts.check_concurrent_jobs`

Only overlapping jobs exposed the shared limit failure. Original tests verified gates individually, not configuration wiring across jobs.

### 5. Result/counter writes were not atomic

**Cause/fix:** Result storage committed before the counter update. `record_and_count()` now commits both together or rolls both back.

**Evidence:** Injected failure previously left **1 result, 0 done**, causing a stuck job. Fixed tests verify **0 results after rollback**, then **1 result, 1 done, 0 failed** after retry.

**Test:** `python -m pytest -v tests/test_worker.py -k counter_failure`

This requires failure between writes. Existing contention tests checked increments alone, not the combined invariant. Failure injection using a SQL trigger proves recovery; it does not establish a historical customer incident.

### 6. Numeric validation changed inputs

**Cause/fix:** Converting floats to integers truncated fractions and leaked overflow errors. Validation now rejects fractional and infinite values.

**Evidence:** **3.9 pages → 3** and **scale 48.9 → 48** were accepted before; both now raise **ValidationError**. Infinity changes from **OverflowError → ValidationError**.

**Test:** `python -m pytest -v tests/test_schemas.py`

Malformed API inputs trigger this independently of job size. Existing tests covered unsupported integer scales, not fractions or infinity. NaN was already rejected. This issue is not linked to the original complaint.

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

These conclusions cover the checked cases, not entire components.

## Production implications

A local semaphore cannot coordinate separate Lambdas. All jobs and environments need a shared limiter, such as ten DynamoDB slots with conditional acquisition and safe lease recovery. A Map concurrency setting alone is insufficient.

Use shared caching and DynamoDB transactions for result deduplication and counter updates. These are production proposals; local caching and progress features remain enabled, and vision.py is unchanged.

## Customer success note

We found cases where retried pages were counted twice and results from a different drawing scale could be reused. We corrected those behaviors and problems that delayed finished or overlapping jobs. Tests now cover these scenarios. Damaged pages can still fail and are reported separately. Historical jobs have not been reprocessed; potentially affected earlier results should be reviewed.

## Confidence and next steps

I am confident in the reproduced mechanisms, but cannot claim completeness or confirm historical production impact without customer job IDs and release telemetry. The passing suite covers the tested cases, not every failure mode.

Unproven concerns: repeated progress failures exhausting retries may count a page as both done and failed; float parsing may round precise fractional strings. Next I would test these and inspect timestamp serialization, API caching/submission concurrency, and coordination across processes. Production evidence does not yet explain why slowness occurred on some mornings.

I would change my diagnosis if a run with an empty cache, no retries, and exactly one result per successful page still disagreed with direct vision measurements of the same bytes.

