from collections.abc import Iterator

import pytest
from moto import mock_aws

from tests.unit.watchdog.moto_aws import Aws, Inbox, drop_inbox, make_aws, make_inbox, tear_down


@pytest.fixture(scope="module")
def _moto() -> Iterator[None]:
    with mock_aws():
        yield


@pytest.fixture(scope="module")
def _inbox(_moto: None) -> Iterator[Inbox]:
    inbox = make_inbox()
    yield inbox
    drop_inbox(inbox)


@pytest.fixture
def aws(_inbox: Inbox) -> Iterator[Aws]:
    made = make_aws(_inbox)
    yield made
    tear_down(made)
