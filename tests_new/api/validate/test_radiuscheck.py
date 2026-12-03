# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
/validate/radiuscheck: the same check as /validate/check for a RADIUS adapter, which reads only the status code. A
successful authentication answers HTTP 204, every other outcome HTTP 400. The body is always empty.
"""
import pytest

from privacyidea.lib.conditional_access.authentication_event_types import AuthEventType
from privacyidea.lib.token import revoke_token

from ...helpers.records import last_audit_entry, last_authentication_log_entry

pytestmark = pytest.mark.usefixtures("controlled_clock")

SPASS_PIN = "spass"


def radiuscheck(api, **data):
    return api.post("/validate/radiuscheck", data=data)


def assert_radius_response(response, status_code: int) -> None:
    """The status code alone tells the result. The response is empty and is not cached."""
    assert (response.status_code, response.data, response.headers.get("Cache-Control")) == (
        status_code, b"", "no-store")


@pytest.fixture
def spass_token(make_token, cornelius):
    """cornelius has the simple pass token SPASS1: the PIN alone authenticates."""
    return make_token("spass", serial="SPASS1", otpkey=None, pin=SPASS_PIN, user=cornelius)


def test_right_password_is_http_204(api, spass_token):
    response = radiuscheck(api, user="cornelius", **{"pass": SPASS_PIN})

    assert_radius_response(response, 204)
    entry = last_audit_entry()
    assert (entry.action, entry.success, entry.serial) == ("POST /validate/radiuscheck", 1, "SPASS1")
    log_entry = last_authentication_log_entry("/validate/radiuscheck")
    assert (log_entry.event_type, log_entry.serial) == (AuthEventType.LOGIN_SUCCESS, "SPASS1")


def test_wrong_password_is_http_400(api, spass_token):
    response = radiuscheck(api, user="cornelius", **{"pass": "wrong"})

    assert_radius_response(response, 400)
    assert last_audit_entry().success == 0
    assert last_authentication_log_entry("/validate/radiuscheck").event_type == AuthEventType.PIN_FAIL


def test_unknown_user_is_http_400_and_audited_with_the_given_name(api, spass_token):
    response = radiuscheck(api, user="unknown", **{"pass": SPASS_PIN})

    assert_radius_response(response, 400)
    entry = last_audit_entry()
    assert (entry.action, entry.success, entry.user) == ("POST /validate/radiuscheck", 0, "unknown")


# Errors the view raises. /validate/check answers them with a JSON error.
ERROR_PATHS = {
    "unknown-serial": {"serial": "UNKNOWN"},
    "serial-of-another-user": {"serial": "SPASS1", "user": "selfservice"},
    "revoked-token": {"serial": "SPASS1"},
}


@pytest.fixture
def error_path(request, spass_token) -> dict:
    """The request of an ERROR_PATHS case, with the token revoked for that case."""
    if request.param == "revoked-token":
        revoke_token("SPASS1")
    return {**ERROR_PATHS[request.param], "pass": SPASS_PIN}


@pytest.mark.parametrize("error_path", ERROR_PATHS, indirect=True)
def test_error_of_the_view_is_an_empty_http_400(api, error_path):
    response = radiuscheck(api, **error_path)

    assert_radius_response(response, 400)


def test_malformed_json_is_an_empty_http_400(api, spass_token):
    # The parameters cannot be read, so Flask answers before the view, by default with an HTML page
    response = api.post("/validate/radiuscheck", data='{"serial": "SPASS1", ', content_type="application/json")

    assert (response.status_code, response.data) == (400, b"")


def test_options_request_is_not_turned_into_a_radius_response(api):
    # Flask answers OPTIONS itself. CORS preflight and method discovery need the normal answer.
    response = api.options("/validate/radiuscheck")

    assert (response.status_code, response.data, set(response.allow)) == (
        200, b"", {"GET", "HEAD", "OPTIONS", "POST"})
