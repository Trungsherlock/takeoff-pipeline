import os
import boto3


TABLE_NAME = os.environ["TABLE_NAME"]
dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table(TABLE_NAME)


def _parse(event):
    if not isinstance(event, dict):
        raise ValueError("event must be JSON object")
    
    job_id = event.get("job_id")
    page_no = event.get("page_no")
    
    if not isinstance(job_id, str) or not job_id.strip():
        raise ValueError("job_id must be a nonempty string")
    
    if isinstance(page_no, bool) or not isinstance(page_no, int) or page_no <= 0:
        raise ValueError("page_no must be a positive integer")
    
    return job_id, page_no

def handler(event, context):
    job_id, page_no = _parse(event)
    area_sqft = page_no * 10
    
    try:
        table.put_item(
            Item={
                "job_id": job_id,
                "page_no": page_no,
                "area_sqft": area_sqft,
            },
            ConditionExpression="attribute_not_exists(job_id)"
        )
    except table.meta.client.exceptions.ConditionalCheckFailedException:
        pass
    return {"job_id": job_id, "page_no": page_no, "area_sqft": area_sqft}
