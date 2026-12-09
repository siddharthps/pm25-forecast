"""moto's fake S3, SSM and SNS for the watchdog's tests, with an SQS inbox that reads the emails."""

import json
from dataclasses import dataclass
from typing import Any

import boto3

REGION = "us-east-1"
BUCKET = "pm25-forecast-data-test"
PARAM = "/pm25-forecast/prefect-api-key"
KEY = "pnu_" + "x" * 36
GH_PARAM = "/pm25-forecast/github-lock-token"
GH_TOKEN = "github_pat_" + "y" * 40
ISSUES_PARAM = "/pm25-forecast/github-issues-token"
ISSUES_TOKEN = "github_pat_" + "z" * 40


@dataclass
class Aws:
    s3: Any
    ssm: Any
    sns: Any
    topic: str
    queue: Any
    queue_url: str

    def emails(self) -> list[dict[str, str]]:
        """Every message the topic delivered, read back through an SQS subscriber."""
        out: list[dict[str, str]] = []
        while True:
            got = self.queue.receive_message(QueueUrl=self.queue_url, MaxNumberOfMessages=10)
            batch = got.get("Messages", [])
            if not batch:
                return out
            for m in batch:
                note = json.loads(m["Body"])
                out.append({"subject": note.get("Subject", ""), "message": note["Message"]})
                self.queue.delete_message(QueueUrl=self.queue_url, ReceiptHandle=m["ReceiptHandle"])

    def keys(self, prefix: str = "") -> list[str]:
        listing = self.s3.list_objects_v2(Bucket=BUCKET, Prefix=prefix)
        return sorted(o["Key"] for o in listing.get("Contents", []))


def make_aws() -> Aws:
    s3 = boto3.client("s3", region_name=REGION)
    s3.create_bucket(Bucket=BUCKET)
    s3.put_bucket_versioning(Bucket=BUCKET, VersioningConfiguration={"Status": "Enabled"})
    ssm = boto3.client("ssm", region_name=REGION)
    for name, value in ((PARAM, KEY), (GH_PARAM, GH_TOKEN), (ISSUES_PARAM, ISSUES_TOKEN)):
        ssm.put_parameter(Name=name, Value=value, Type="SecureString", Overwrite=True)
    sns = boto3.client("sns", region_name=REGION)
    topic = sns.create_topic(Name="pm25-forecast-alerts")["TopicArn"]
    sqs = boto3.client("sqs", region_name=REGION)
    queue_url = sqs.create_queue(QueueName="alerts-inbox")["QueueUrl"]
    queue_arn = sqs.get_queue_attributes(QueueUrl=queue_url, AttributeNames=["QueueArn"])
    sns.subscribe(TopicArn=topic, Protocol="sqs", Endpoint=queue_arn["Attributes"]["QueueArn"])
    return Aws(s3, ssm, sns, topic, sqs, queue_url)


def tear_down(aws: Aws) -> None:
    listing = aws.s3.list_object_versions(Bucket=BUCKET)
    for v in listing.get("Versions", []) + listing.get("DeleteMarkers", []):
        aws.s3.delete_object(Bucket=BUCKET, Key=v["Key"], VersionId=v["VersionId"])
    aws.s3.delete_bucket(Bucket=BUCKET)
    aws.queue.delete_queue(QueueUrl=aws.queue_url)
    aws.sns.delete_topic(TopicArn=aws.topic)
