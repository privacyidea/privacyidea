# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
/validate/check with the authz policies ``auth_max_success`` and ``auth_max_fail``: how many successful or failed
authentications of a user privacyIDEA allows in a time window. The policies count the audit entries of the user.
"""
from datetime import timedelta

import pytest

from privacyidea.lib.conditional_access.authentication_event_types import AuthEventReason, AuthEventType
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policy import SCOPE
from privacyidea.lib.realm import set_realm
from privacyidea.lib.resolver import save_resolver
from privacyidea.lib.user import User

from ...helpers.asserts import assert_accepted, assert_rejected
from ...helpers.clock import NOW
from ...helpers.otp import PIN, hotp
from ...helpers.records import authentication_log_entries, authentication_log_reasons, last_authentication_log_entry

pytestmark = pytest.mark.usefixtures("controlled_clock")

LIMIT = 2
WINDOW = timedelta(minutes=1)
# The clock runs from NOW, so the attempts before a move happen a little after NOW. Far enough past the window that
# even a slow run has them all before it.
AFTER_THE_WINDOW = NOW + WINDOW + timedelta(minutes=5)
SPASS_PIN = "spass"
# Logins that look like the operators of a policy user condition: a negation, a prefix match and a wildcard
OPERATOR_LOGINS = ["!cornelius", "corn*", "*"]


def check(api, user: str, password: str, realm: str | None = None):
    data = {"user": user, "pass": password}
    if realm:
        data["realm"] = realm
    return api.post("/validate/check", data=data)


def assert_refused_by(reason: str) -> None:
    entry = last_authentication_log_entry()
    assert (entry.event_type, authentication_log_reasons(entry)) == (AuthEventType.NOT_AUTHORIZED, {reason})


@pytest.fixture
def spass_token(make_token, cornelius):
    """cornelius has a simple pass token: the PIN alone authenticates."""
    return make_token("spass", serial="SPASS1", otpkey=None, pin=SPASS_PIN, user=cornelius)


@pytest.fixture
def max_success(make_policy):
    make_policy(SCOPE.AUTHZ, {PolicyAction.AUTHMAXSUCCESS: f"{LIMIT}/1m"})


@pytest.fixture
def max_fail(make_policy):
    make_policy(SCOPE.AUTHZ, {PolicyAction.AUTHMAXFAIL: f"{LIMIT}/1m"})


# --- auth_max_success -------------------------------------------------------------------------------------------------

def test_successes_below_the_limit_are_accepted(api, spass_token, max_success):
    for _attempt in range(LIMIT - 1):
        check(api, "cornelius", SPASS_PIN)

    response = check(api, "cornelius", SPASS_PIN)

    assert assert_accepted(response)["serial"] == "SPASS1"


def test_success_beyond_the_limit_is_rejected(api, spass_token, max_success):
    for _attempt in range(LIMIT):
        check(api, "cornelius", SPASS_PIN)

    response = check(api, "cornelius", SPASS_PIN)

    assert_rejected(response)
    assert_refused_by(AuthEventReason.AUTH_MAX_SUCCESS)


def test_successes_before_the_window_do_not_count(api, spass_token, max_success, time_machine):
    for _attempt in range(LIMIT):
        check(api, "cornelius", SPASS_PIN)
    time_machine.move_to(AFTER_THE_WINDOW)

    response = check(api, "cornelius", SPASS_PIN)

    assert_accepted(response)


# --- auth_max_fail ----------------------------------------------------------------------------------------------------

def test_right_password_after_failures_below_the_limit_is_accepted(api, spass_token, max_fail):
    for _attempt in range(LIMIT - 1):
        check(api, "cornelius", "wrong")

    response = check(api, "cornelius", SPASS_PIN)

    assert_accepted(response)


def test_right_password_after_failures_up_to_the_limit_is_rejected(api, spass_token, max_fail):
    for _attempt in range(LIMIT):
        check(api, "cornelius", "wrong")

    response = check(api, "cornelius", SPASS_PIN)

    assert_rejected(response)
    assert_refused_by(AuthEventReason.AUTH_MAX_FAIL)


def test_failures_before_the_window_do_not_count(api, spass_token, max_fail, time_machine):
    for _attempt in range(LIMIT):
        check(api, "cornelius", "wrong")
    time_machine.move_to(AFTER_THE_WINDOW)

    response = check(api, "cornelius", SPASS_PIN)

    assert_accepted(response)


# --- by serial: the attempts count for the owner of the token ---------------------------------------------------------

@pytest.fixture
def max_one_fail(make_policy):
    make_policy(SCOPE.AUTHZ, {PolicyAction.AUTHMAXFAIL: "1/1m"})


def test_failed_answer_by_serial_counts_for_the_owner(api, hotp_token, max_one_fail, make_policy):
    make_policy(SCOPE.AUTH, {PolicyAction.CHALLENGERESPONSE: "hotp"})
    transaction_id = api.post("/validate/check",
                              data={"user": "cornelius", "pass": PIN}).get_json()["detail"]["transaction_id"]
    api.post("/validate/check", data={"serial": "HOTP1", "transaction_id": transaction_id, "pass": "000000"})

    response = api.post("/validate/check", data={"serial": "HOTP1", "transaction_id": transaction_id,
                                                 "pass": hotp(0)})

    assert_rejected(response)
    # The refusal is a step of the attempt of the challenge
    entries = authentication_log_entries(transaction_id=transaction_id)
    assert [entry.event_type for entry in entries] == [
        AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.CHALLENGE_ANSWERED_FAIL, AuthEventType.NOT_AUTHORIZED]
    refusal = entries[-1]
    assert (refusal.username, refusal.realm, refusal.serial, refusal.endpoint,
            authentication_log_reasons(refusal)) == (
        "cornelius", "realm1", "HOTP1", "/validate/check", {AuthEventReason.AUTH_MAX_FAIL})


def test_successful_authentication_by_serial_counts_for_the_owner(api, hotp_token, make_policy):
    make_policy(SCOPE.AUTHZ, {PolicyAction.AUTHMAXSUCCESS: "1/1m"})
    api.post("/validate/check", data={"user": "cornelius", "pass": PIN + hotp(0)})

    response = api.post("/validate/check", data={"serial": "HOTP1", "pass": PIN + hotp(1)})

    assert_rejected(response)
    assert_refused_by(AuthEventReason.AUTH_MAX_SUCCESS)


def test_failed_otponly_check_counts_for_the_owner(admin_api, hotp_token, max_one_fail):
    admin_api.post("/validate/check", data={"serial": "HOTP1", "otponly": "1", "pass": "000000"})

    response = admin_api.post("/validate/check", data={"serial": "HOTP1", "otponly": "1", "pass": hotp(0)})

    assert_rejected(response)
    assert_refused_by(AuthEventReason.AUTH_MAX_FAIL)


# --- the user is counted by the exact login ---------------------------------------------------------------------------

@pytest.fixture
def operator_realm(clean_db, testdata, make_token) -> str:
    """
    A realm with the users cornelius, cornerstone and the OPERATOR_LOGINS. Each has a simple pass token.
    """
    save_resolver({"resolver": "operators", "type": "passwdresolver",
                   "fileName": str(testdata / "passwd-search-operator-logins")})
    set_realm("operators", [{"name": "operators"}])
    for login in ["cornelius", "cornerstone", *OPERATOR_LOGINS]:
        make_token("spass", otpkey=None, pin=SPASS_PIN, user=User(login, "operators"))
    return "operators"


@pytest.mark.parametrize("login", ["cornelius", *OPERATOR_LOGINS])
def test_failures_of_another_user_do_not_count(api, operator_realm, max_fail, login):
    for _attempt in range(LIMIT):
        check(api, "cornerstone", "wrong", realm=operator_realm)

    response = check(api, login, SPASS_PIN, realm=operator_realm)

    assert_accepted(response)


@pytest.mark.parametrize("login", OPERATOR_LOGINS)
def test_own_failures_of_an_operator_like_login_count(api, operator_realm, max_fail, login):
    for _attempt in range(LIMIT):
        check(api, login, "wrong", realm=operator_realm)

    response = check(api, login, SPASS_PIN, realm=operator_realm)

    assert_rejected(response)
    assert_refused_by(AuthEventReason.AUTH_MAX_FAIL)


@pytest.mark.parametrize("login", ["cornelius", *OPERATOR_LOGINS])
def test_successes_of_another_user_do_not_count(api, operator_realm, max_success, login):
    for _attempt in range(LIMIT):
        check(api, "cornerstone", SPASS_PIN, realm=operator_realm)

    response = check(api, login, SPASS_PIN, realm=operator_realm)

    assert_accepted(response)


@pytest.mark.parametrize("login", OPERATOR_LOGINS)
def test_own_successes_of_an_operator_like_login_count(api, operator_realm, max_success, login):
    for _attempt in range(LIMIT):
        check(api, login, SPASS_PIN, realm=operator_realm)

    response = check(api, login, SPASS_PIN, realm=operator_realm)

    assert_rejected(response)
    assert_refused_by(AuthEventReason.AUTH_MAX_SUCCESS)
