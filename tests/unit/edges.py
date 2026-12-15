"""Shared by the tests of the command-line `main()`s and real-service builders (#335, D-110).

`fake_aws` starts moto's S3 with a private and a public bucket, and swaps `boto3.Session` for a
recorder that notes the profile and region it was asked for and hands out moto's client. A
test reads the buckets afterwards, so "which bucket" is checked by where bytes landed, not by a
store's private field. No socket opens and no real AWS session starts.

The settings use a profile, a region and a zone unlike the real ones, so a builder that drops
any of them shows.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any, ClassVar
from zoneinfo import ZoneInfo

import boto3
import httpx
import pytest
from moto import mock_aws

from airwatch import config
from airwatch.config import Settings

PRIVATE_BUCKET = "test-private-bucket"
PUBLIC_BUCKET = "test-public-bucket"
PROFILE = "pm25-test"
REGION = "eu-west-2"
TOKYO = ZoneInfo("Asia/Tokyo")


def settings(**extra: Any) -> Settings:
    return Settings(
        _env_file=None,
        data_bucket=PRIVATE_BUCKET,
        public_bucket=PUBLIC_BUCKET,
        aws_profile=PROFILE,
        aws_region=REGION,
        city_tz=TOKYO,
        **extra,
    )


def use_settings(monkeypatch: pytest.MonkeyPatch, chosen: Settings) -> None:
    """Every `main()` imports `get_settings` inside itself, so the swap applies at call time."""
    monkeypatch.setattr(config, "get_settings", lambda: chosen)


class FakeAws:
    """moto's S3 behind a `boto3.Session` recorder."""

    def __init__(self, client: Any) -> None:
        self.client = client
        self.sessions: list[dict[str, Any]] = []

    def objects(self, bucket: str) -> dict[str, bytes]:
        listed = self.client.list_objects_v2(Bucket=bucket).get("Contents", [])
        return {
            item["Key"]: self.client.get_object(Bucket=bucket, Key=item["Key"])["Body"].read()
            for item in listed
        }


@contextmanager
def fake_aws(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeAws]:
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    real_session = boto3.Session
    with mock_aws():
        client = real_session(region_name="us-east-1").client("s3")
        for bucket in (PRIVATE_BUCKET, PUBLIC_BUCKET):
            client.create_bucket(Bucket=bucket)
        fake = FakeAws(client)

        class RecordedSession:
            def __init__(self, **kwargs: Any) -> None:
                fake.sessions.append(kwargs)

            def client(self, name: str) -> Any:
                assert name == "s3"
                return client

        monkeypatch.setattr(boto3, "Session", RecordedSession)
        yield fake


class FakeClient:
    """Stands in for `httpx.Client`: records how it was made and whether it was closed."""

    made: ClassVar[list[FakeClient]] = []

    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.closed = False
        FakeClient.made.append(self)

    def __enter__(self) -> FakeClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.closed = True


def fake_httpx(monkeypatch: pytest.MonkeyPatch) -> None:
    FakeClient.made = []
    monkeypatch.setattr(httpx, "Client", FakeClient)


def frozen_datetime(at: datetime) -> type[datetime]:
    """A `datetime` whose `now` is `at`, to swap into a module that calls `datetime.now(UTC)`."""

    class Frozen(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> Frozen:
            assert tz is UTC
            return cls.fromtimestamp(at.timestamp(), UTC)

    return Frozen
