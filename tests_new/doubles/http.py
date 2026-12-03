# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
HTTP services that privacyIDEA calls with ``requests``, such as SMS gateways.

A request to a URL without a registered response fails with ``ConnectionError``, like an unreachable service.
"""
from collections.abc import Iterator

import pytest
import responses


@pytest.fixture
def http_service() -> Iterator[responses.RequestsMock]:
    """
    Answers the requests of ``requests``: ``http_service.post(url, body="ID 1")``. ``http_service.calls`` lists the
    requests that were sent.

    A registered response that is never requested does not fail the test. A test that expects a request checks
    ``calls``.
    """
    with responses.RequestsMock(assert_all_requests_are_fired=False) as mock:
        yield mock
