from collections.abc import Iterator

import pytest
from moto import mock_aws

from tests.unit.watchdog.moto_aws import Aws, make_aws, tear_down


@pytest.fixture(scope="module")
def _moto() -> Iterator[None]:
    with mock_aws():
        yield


@pytest.fixture
def aws(_moto: None) -> Iterator[Aws]:
    made = make_aws()
    yield made
    tear_down(made)
