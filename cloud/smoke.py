import argparse
from datetime import datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
import subprocess
import sys
import time
import uuid

import boto3
from boto3.dynamodb.conditions import Key
from botocore.config import Config


def emit(value):
    def encode(item):
        if isinstance(item, Decimal):
            return int(item) if item == item.to_integral_value() else str(item)
        raise TypeError(f"Cannot serialize {type(item).__name__}")

    print(json.dumps(value, indent=2, default=encode), flush=True)


def read_outputs():
    result = subprocess.run(
        ["terraform", "output", "-json"],
        cwd=Path(__file__).resolve().parent,
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    return {key: entry["value"] for key, entry in json.loads(result.stdout).items()}


def run_execution(client, arn, payload, name, timeout):
    execution = client.start_execution(
        stateMachineArn=arn, name=name, input=json.dumps(payload)
    )["executionArn"]
    emit({"execution_name": name, "execution_arn": execution, "status": "STARTED"})
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            result = client.describe_execution(executionArn=execution)
        except client.exceptions.ExecutionDoesNotExist:
            time.sleep(1)
            continue
        status = result["status"]
        if status != "RUNNING":
            emit({
                "execution_name": name,
                "execution_arn": execution,
                "status": status,
                "error": result.get("error"),
                "cause": result.get("cause"),
            })
            if status != "SUCCEEDED":
                raise RuntimeError(f"Execution {execution} ended with {status}")
            return
        time.sleep(1)
    raise TimeoutError(
        f"Stopped waiting after {timeout}s for {execution}; "
        "the AWS execution may still be running."
    )


def query_results(table, job_id):
    options = {
        "KeyConditionExpression": Key("job_id").eq(job_id),
        "ConsistentRead": True,
    }
    rows = []
    while True:
        response = table.query(**options)
        rows.extend(response["Items"])
        if not response.get("LastEvaluatedKey"):
            return rows
        options["ExclusiveStartKey"] = response["LastEvaluatedKey"]


def check_results(rows, job_id, count):
    expected = [
        {"job_id": job_id, "page_no": page, "area_sqft": page * 10}
        for page in range(1, count + 1)
    ]
    if rows != expected:
        raise AssertionError(f"Expected exactly {count} ordered job/page results with area page_no * 10")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pages", type=int, default=3)
    parser.add_argument("--profile", help="AWS profile; otherwise use the normal AWS credential chain")
    parser.add_argument("--timeout", type=int, default=180, help="Wait limit per execution in seconds")
    args = parser.parse_args()
    if not 1 <= args.pages <= 1000:
        parser.error("--pages must be between 1 and 1000 for this small demo")
    if args.timeout <= 0:
        parser.error("--timeout must be positive")

    outputs = read_outputs()
    region = outputs["region"]
    session = boto3.Session(profile_name=args.profile, region_name=region)
    config = Config(connect_timeout=5, read_timeout=10, retries={"mode": "standard", "total_max_attempts": 3})
    client = session.client("stepfunctions", config=config)
    table = session.resource("dynamodb", config=config).Table(outputs["table_name"])
    job_id = f"smoke-{uuid.uuid4().hex}"
    payload = {"job_id": job_id, "pages": list(range(1, args.pages + 1))}
    emit({
        "utc_timestamp": datetime.now(timezone.utc).isoformat(),
        "region": region,
        "table_name": outputs["table_name"],
        "state_machine_arn": outputs["state_machine_arn"],
        "job_id": job_id,
        "page_count": args.pages,
    })

    first_rows = None
    for attempt in (1, 2):
        run_execution(client, outputs["state_machine_arn"], payload,
                      f"{job_id}-run-{attempt}", args.timeout)
        rows = query_results(table, job_id)
        emit({"run": attempt, "row_count": len(rows), "query_results": rows})
        check_results(rows, job_id, args.pages)
        if attempt == 1:
            first_rows = rows
        elif rows != first_rows:
            raise AssertionError("Replay changed the saved results")

    emit({"result": "PASS", "exact_results_passed": True,
          "replay_unchanged_passed": True, "page_count": args.pages})


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"FAIL: {error}", file=sys.stderr, flush=True)
        sys.exit(1)
