# Part 2 cloud proof

## Environment

Working directory: `takeoff-pipeline/cloud/`.
Configured default Region: `us-east-2`; actual deployment Region and UTC timestamp will be recorded when deployed.
No AWS resources have been deployed yet.

## Local checks completed

Commands run:

```powershell
terraform fmt
terraform init -backend=false -input=false
terraform fmt -check
terraform validate
```

Observed results:

- Formatting completed; `fmt -check` passed with no output.
- Initialization succeeded with `hashicorp/aws v6.74.0` and `hashicorp/archive v2.8.1`.
- Validation returned: `Success! The configuration is valid.`

These checks validate the local configuration; deployment and runtime behavior remain unverified.

## Deployment — pending

Record the actual Region, UTC timestamp, personal-profile identity check (no credentials), plan review, apply command, successful apply output, and resource identifiers.

## First execution — pending

Record the smoke command, job ID, execution ARN/name, `SUCCEEDED` status, and strongly consistent job query showing exactly pages 1, 2, 3 with areas 10, 20, 30.

## Replay — pending

Record a second successful execution with a different execution name and the same job ID/input. Include the second query proving exactly three unchanged rows.

## Cleanup — pending

Record `terraform destroy` output, empty `terraform state list`, and direct AWS checks confirming the table, Lambda, state machine, IAM roles/policies, and log group are gone. Preserve identifiers before destruction.

## Unverified and next failure test

Deployment, both executions, persisted results, and cleanup are pending.

Proposed next test: lose the Lambda response after a successful write, then retry and verify that no duplicate or changed result appears. This test has not been run.
