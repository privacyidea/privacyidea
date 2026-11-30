# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Assertions on API responses. Each checks the whole result, so a test cannot forget the status code or ``status``.
"""
from typing import Any

from werkzeug.test import TestResponse

from privacyidea.lib.utils import AUTH_RESPONSE


def _result(response: TestResponse) -> dict[str, Any]:
    return response.get_json()["result"]


def assert_accepted(response: TestResponse) -> dict[str, Any]:
    """The authentication succeeded. Returns ``detail`` for further checks, empty if the response has none."""
    assert (response.status_code, _result(response)) == (
        200, {"status": True, "value": True, "authentication": AUTH_RESPONSE.ACCEPT})
    return response.get_json().get("detail") or {}


def assert_rejected(response: TestResponse) -> dict[str, Any]:
    """The request was processed and the authentication refused. Returns ``detail``, empty if the response has none."""
    assert (response.status_code, _result(response)) == (
        200, {"status": True, "value": False, "authentication": AUTH_RESPONSE.REJECT})
    return response.get_json().get("detail") or {}


def assert_challenge(response: TestResponse) -> dict[str, Any]:
    """The PIN matched and a challenge was created. Returns ``detail`` with the transaction id."""
    assert (response.status_code, _result(response)) == (
        200, {"status": True, "value": False, "authentication": AUTH_RESPONSE.CHALLENGE})
    return response.get_json()["detail"]


def assert_error(response: TestResponse, status_code: int, error_code: int) -> None:
    """The request failed with this HTTP status and privacyIDEA error code. The message text is not checked."""
    result = _result(response)
    assert (response.status_code, result["status"], result["error"]["code"]) == (status_code, False, error_code)
