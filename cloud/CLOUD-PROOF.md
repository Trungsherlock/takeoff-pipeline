# Part 2 cloud proof

- **Region:** `us-east-2`
- **UTC:** `2026-12-02T07:40:00Z`
- **Account:** `097083345582`

## 1. Format, validate, apply

```powershell
terraform init
terraform fmt -check
terraform validate
terraform apply | Tee-Object -FilePath apply.txt
terraform output -json | Tee-Object -FilePath resources.json
```

```text
(terraform fmt -check: no output, exit code 0)
Success! The configuration is valid.
Apply complete! Resources: 8 added, 0 changed, 0 destroyed.
state_machine_arn = "arn:aws:states:us-east-2:097083345582:stateMachine:revailo-demo-workflow"
table_name = "revailo-demo-results"
```

## 2. Execution and replay

```powershell
python smoke.py --profile personal | Tee-Object -FilePath smoke-3.txt
```

[smoke.py](smoke.py) runs the job twice under the same job ID (`smoke-cd65b0ccc099403fb8237b63957a0914`), using two different execution names. After each run it queries the table by `job_id`, using a strongly consistent read. If the rows aren't exactly as expected, the script exits with a nonzero status.

| Execution | Status | Rows (page_no → area_sqft) |
| --- | --- | --- |
| `...-run-1` | `SUCCEEDED` | 1 → 10, 2 → 20, 3 → 30 |
| `...-run-2` (replay) | `SUCCEEDED` | 1 → 10, 2 → 20, 3 → 30 |

Query output from `smoke-3.txt`, condensed to one row per line (both runs returned the same rows):

```text
run 1 — row_count: 3
{"job_id": "smoke-cd65b0ccc099403fb8237b63957a0914", "page_no": 1, "area_sqft": 10}
{"job_id": "smoke-cd65b0ccc099403fb8237b63957a0914", "page_no": 2, "area_sqft": 20}
{"job_id": "smoke-cd65b0ccc099403fb8237b63957a0914", "page_no": 3, "area_sqft": 30}

run 2 (replay, same job_id) — row_count: 3
{"job_id": "smoke-cd65b0ccc099403fb8237b63957a0914", "page_no": 1, "area_sqft": 10}
{"job_id": "smoke-cd65b0ccc099403fb8237b63957a0914", "page_no": 2, "area_sqft": 20}
{"job_id": "smoke-cd65b0ccc099403fb8237b63957a0914", "page_no": 3, "area_sqft": 30}

{"result": "PASS", "exact_results_passed": true, "replay_unchanged_passed": true, "page_count": 3}
```

The script printed `"result": "PASS"`. Full output: [smoke-3.txt](smoke-3.txt).

## 3. Destroy and verify

```powershell
terraform destroy | Tee-Object -FilePath destroy.txt
terraform state list
aws dynamodb describe-table --table-name revailo-demo-results --region us-east-2
aws lambda get-function --function-name revailo-demo-worker --region us-east-2
aws stepfunctions describe-state-machine --state-machine-arn arn:aws:states:us-east-2:097083345582:stateMachine:revailo-demo-workflow --region us-east-2
aws iam get-role --role-name revailo-demo-worker-role
aws iam get-role --role-name revailo-demo-workflow-role
aws logs describe-log-groups --log-group-name-prefix /aws/lambda/revailo-demo-worker --region us-east-2
```

```text
Destroy complete! Resources: 8 destroyed.
(terraform state list: no output)
An error occurred (ResourceNotFoundException) when calling the DescribeTable operation: Requested resource not found: Table: revailo-demo-results not found
An error occurred (ResourceNotFoundException) when calling the GetFunction operation: Function not found: arn:aws:lambda:us-east-2:097083345582:function:revailo-demo-worker
An error occurred (StateMachineDoesNotExist) when calling the DescribeStateMachine operation: State Machine Does Not Exist: 'arn:aws:states:us-east-2:097083345582:stateMachine:revailo-demo-workflow'
An error occurred (NoSuchEntity) when calling the GetRole operation: The role with name revailo-demo-worker-role cannot be found.
An error occurred (NoSuchEntity) when calling the GetRole operation: The role with name revailo-demo-workflow-role cannot be found.
{ "logGroups": [] }
```

## 4. Not verified, and next test

**Not verified:**
- The Lambda retry path never ran, because no transient Lambda errors occurred.
- IAM scoping was not tested with a denied call.
- Conflicting existing values are not checked; deterministic measurements do not guarantee that a previously stored row is correct.

**Next proposed failure test:** make the DynamoDB write succeed but lose the Lambda response. Check which error Step Functions receives and whether the configured retry handles it, then verify that a retry leaves exactly one unchanged row per page. This test has not been run; retry behavior depends on the injected error.




