# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
/validate/check: the response to a failed authentication, and the policies that hide why it failed.

``hide_specific_error_message`` (auth scope) replaces the reason with the generic message "Authentication failed.",
so here the message text is what the tests check. ``hide_auth_error_status`` (hardening scope) answers every failure
with HTTP 401.

The empty response of /validate/radiuscheck is tested in ``test_radiuscheck.py``.
"""
from datetime import timedelta

import pytest

from privacyidea.lib.error import Error
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policies.conditions import ConditionHandleMissingData
from privacyidea.lib.policy import AUTHORIZED, SCOPE, PolicyClass
from privacyidea.lib.token import revoke_token

from ...helpers.asserts import assert_accepted, assert_error, assert_rejected
from ...helpers.clock import NOW

pytestmark = pytest.mark.usefixtures("controlled_clock")

GENERIC_MESSAGE = "Authentication failed."
SPASS_PIN = "spass"


def check(api, **data):
    return api.post("/validate/check", data=data)


def assert_hidden_reject(response) -> None:
    """A rejected authentication whose detail tells nothing but the generic message."""
    detail = assert_rejected(response)
    assert (detail["message"], sorted(detail)) == (GENERIC_MESSAGE, ["message", "threadid"])


def assert_hidden_error(response, status_code: int) -> None:
    """An error response whose error and detail tell nothing but the generic message."""
    assert_error(response, status_code, Error.AUTHENTICATE)
    body = response.get_json()
    assert (body["result"]["error"], body["detail"]["message"], sorted(body["detail"])) == (
        {"code": Error.AUTHENTICATE, "message": GENERIC_MESSAGE}, GENERIC_MESSAGE, ["message", "threadid"])


def error_message(response) -> str:
    return response.get_json()["result"]["error"]["message"]


@pytest.fixture
def spass_token(make_token, cornelius):
    """cornelius has the simple pass token SPASS1: the PIN alone authenticates."""
    return make_token("spass", serial="SPASS1", otpkey=None, pin=SPASS_PIN, user=cornelius)


@pytest.fixture
def hide_message(make_policy):
    make_policy(SCOPE.AUTH, {PolicyAction.HIDE_SPECIFIC_ERROR_MESSAGE: True})


@pytest.fixture
def hide_status(make_policy):
    make_policy(SCOPE.HARDENING, {PolicyAction.HIDE_AUTH_ERROR_STATUS: True})


# --- without a policy -------------------------------------------------------------------------------------------------

def test_unknown_user_is_an_error_without_detail(api, realm1):
    response = check(api, user="doesNotExist", **{"pass": "any"})

    assert_error(response, 400, Error.USER)
    assert response.get_json()["detail"] is None


# --- hide_specific_error_message --------------------------------------------------------------------------------------

def test_hidden_message_for_an_unknown_user_is_an_authentication_error(api, realm1, hide_message):
    response = check(api, user="doesNotExist", **{"pass": "any"})

    assert_hidden_error(response, 401)


def test_hidden_message_for_a_user_without_token(api, cornelius, hide_message):
    response = check(api, user="cornelius", **{"pass": "any"})

    assert_hidden_reject(response)


def test_hidden_message_for_a_wrong_pin(api, spass_token, hide_message):
    response = check(api, user="cornelius", **{"pass": "wrong"})

    assert_hidden_reject(response)


def test_hidden_message_for_a_token_past_its_fail_counter(api, spass_token, hide_message):
    spass_token.set_failcount(10)
    spass_token.save()

    response = check(api, user="cornelius", **{"pass": SPASS_PIN})

    assert_hidden_reject(response)


def test_hidden_message_for_a_last_auth_refusal(api, spass_token, hide_message, make_policy, time_machine):
    make_policy(SCOPE.AUTHZ, {PolicyAction.LASTAUTH: "7d"})
    check(api, user="cornelius", **{"pass": SPASS_PIN})
    time_machine.move_to(NOW + timedelta(days=30))

    response = check(api, user="cornelius", **{"pass": SPASS_PIN})

    assert_hidden_reject(response)


def test_right_pin_is_accepted_with_hide_specific_error_message(api, spass_token, hide_message):
    response = check(api, user="cornelius", **{"pass": SPASS_PIN})

    assert assert_accepted(response)["serial"] == "SPASS1"


def test_hide_specific_error_message_of_another_realm_keeps_the_reason(api, spass_token, make_policy, realm2):
    make_policy(SCOPE.AUTH, {PolicyAction.HIDE_SPECIFIC_ERROR_MESSAGE: True}, realm=realm2)

    response = check(api, user="cornelius", **{"pass": "wrong"})

    assert assert_rejected(response)["message"] != GENERIC_MESSAGE


def test_hide_specific_error_message_of_the_user_realm_hides_the_reason(api, spass_token, make_policy, realm1):
    make_policy(SCOPE.AUTH, {PolicyAction.HIDE_SPECIFIC_ERROR_MESSAGE: True}, realm=realm1)

    response = check(api, user="cornelius", **{"pass": "wrong"})

    assert_hidden_reject(response)


# The user is known, so the result must not depend on the handling of missing data
@pytest.mark.parametrize("handle_missing_data", [mode.value for mode in ConditionHandleMissingData])
@pytest.mark.parametrize(("email", "hidden"), [("user@localhost.localdomain", True),
                                               ("someone.else@localhost.localdomain", False)],
                         ids=["matching-userinfo", "other-userinfo"])
def test_hide_specific_error_message_evaluates_a_userinfo_condition(api, spass_token, make_policy,
                                                                    handle_missing_data, email, hidden):
    make_policy(SCOPE.AUTH, {PolicyAction.HIDE_SPECIFIC_ERROR_MESSAGE: True},
                conditions=[("userinfo", "email", "equals", email, True, handle_missing_data)])

    response = check(api, user="cornelius", **{"pass": "wrong"})

    assert (assert_rejected(response)["message"] == GENERIC_MESSAGE) is hidden


# Errors the view raises skip the postpolicies. Each case: the request and the error code without the policy.
ERROR_PATHS = {
    "unknown-serial": ({"serial": "UNKNOWN"}, 404, Error.RESOURCE_NOT_FOUND),
    "serial-of-another-user": ({"serial": "SPASS1", "user": "selfservice"}, 400, Error.PARAMETER),
    "revoked-token": ({"serial": "SPASS1"}, 400, Error.TOKEN_LOCKED),
}


@pytest.fixture
def error_path(request, spass_token):
    """The request of an ERROR_PATHS case, with the token revoked for that case."""
    data, status_code, error_code = ERROR_PATHS[request.param]
    if request.param == "revoked-token":
        revoke_token("SPASS1")
    return {**data, "pass": SPASS_PIN}, status_code, error_code


@pytest.mark.parametrize("error_path", ERROR_PATHS, indirect=True)
def test_error_of_the_view_names_its_reason(api, error_path):
    data, status_code, error_code = error_path

    response = check(api, **data)

    assert_error(response, status_code, error_code)
    assert error_message(response) != GENERIC_MESSAGE


@pytest.mark.parametrize("error_path", ERROR_PATHS, indirect=True)
def test_hide_specific_error_message_hides_the_error_of_the_view(api, error_path, hide_message):
    data, status_code, _error_code = error_path

    response = check(api, **data)

    assert_hidden_error(response, status_code)


def test_hide_specific_error_message_does_not_change_the_errors_of_offlinerefill(api, realm1, hide_message):
    # /validate/offlinerefill hides its errors with its own token scope policy
    response = api.post("/validate/offlinerefill", data={"serial": "UNKNOWN", "refilltoken": "x", "pass": ""})

    assert_error(response, 400, Error.PARAMETER)
    assert error_message(response) != GENERIC_MESSAGE


# --- hide_auth_error_status -------------------------------------------------------------------------------------------

@pytest.fixture
def deny_access(make_policy):
    """An authorization policy that refuses every otherwise successful authentication."""
    make_policy(SCOPE.AUTHZ, {PolicyAction.AUTHORIZED: AUTHORIZED.DENY})


@pytest.mark.parametrize("user", ["cornelius", "doesNotExist"], ids=["denied-access", "unknown-user"])
def test_failure_is_http_400_without_hide_auth_error_status(api, spass_token, deny_access, user):
    response = check(api, user=user, **{"pass": SPASS_PIN})

    assert response.status_code == 400


@pytest.mark.parametrize("user", ["cornelius", "doesNotExist"], ids=["denied-access", "unknown-user"])
def test_failure_is_http_401_with_hide_auth_error_status(api, spass_token, deny_access, hide_status, user):
    response = check(api, user=user, **{"pass": SPASS_PIN})

    assert response.status_code == 401


def test_hide_auth_error_status_does_not_change_other_endpoints(admin_api, hide_status):
    response = admin_api.delete("/policy/unknown_policy")

    assert_error(response, 404, Error.RESOURCE_NOT_FOUND)


def test_failing_hide_auth_error_status_keeps_the_normal_status(api, realm1, hide_status, monkeypatch):
    # The policy backend fails only for the hardening scope, as the error response reads it
    list_policies = PolicyClass.list_policies

    def fail_for_hardening(self, *args, **kwargs):
        if kwargs.get("scope") == SCOPE.HARDENING:
            raise RuntimeError("policy backend unavailable")
        return list_policies(self, *args, **kwargs)

    monkeypatch.setattr(PolicyClass, "list_policies", fail_for_hardening)

    response = check(api, user="doesNotExist", **{"pass": "any"})

    assert_error(response, 400, Error.USER)
