# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
/validate/check: a token that is disabled, revoked, outside its validity period or past its maximum number of
authentications may not authenticate. Each way of checking a token applies this.

A revoked token is not rejected but an error, if no other token is left.

A token past its maximum of failed attempts is tested in ``test_failcounter.py``.
"""
from datetime import timedelta

import pytest

from privacyidea.lib.conditional_access.authentication_event_types import AuthEventReason, AuthEventType
from privacyidea.lib.config import set_privacyidea_config
from privacyidea.lib.error import Error
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policy import SCOPE
from privacyidea.lib.token import enable_token, get_one_token, revoke_token
from privacyidea.lib.tokenclass import TokenClass

from ...helpers.asserts import assert_accepted, assert_error, assert_rejected
from ...helpers.clock import NOW
from ...helpers.otp import PIN, hotp
from ...helpers.records import authentication_log_reasons, last_authentication_log_entry

pytestmark = pytest.mark.usefixtures("controlled_clock")


def disable(token: TokenClass) -> None:
    enable_token(token.get_serial(), enable=False)


def revoke(token: TokenClass) -> None:
    revoke_token(token.get_serial())


def end_validity_yesterday(token: TokenClass) -> None:
    token.set_validity_period_end((NOW - timedelta(days=1)).isoformat())
    token.save()


def start_validity_tomorrow(token: TokenClass) -> None:
    token.set_validity_period_start((NOW + timedelta(days=1)).isoformat())
    token.save()


STATES = [(disable, AuthEventReason.TOKEN_DISABLED),
          (end_validity_yesterday, AuthEventReason.TOKEN_OUTSIDE_VALIDITY_PERIOD),
          (start_validity_tomorrow, AuthEventReason.TOKEN_OUTSIDE_VALIDITY_PERIOD)]
STATE_IDS = ["disabled", "validity-ended", "validity-not-started"]

# Each way of checking a token: the client it needs and the right password for it. Only otponly needs a session.
CHECKS = {
    "user": ("api", {"user": "cornelius", "pass": PIN + hotp(0)}),
    "serial": ("api", {"serial": "HOTP1", "pass": PIN + hotp(0)}),
    "otponly": ("admin_api", {"serial": "HOTP1", "otponly": "1", "pass": hotp(0)}),
}


@pytest.mark.parametrize("check", CHECKS)
@pytest.mark.parametrize(("set_state", "reason"), STATES, ids=STATE_IDS)
def test_token_in_this_state_is_rejected(request, hotp_token, set_state, reason, check):
    client_fixture, data = CHECKS[check]
    client = request.getfixturevalue(client_fixture)
    set_state(hotp_token)

    response = client.post("/validate/check", data=data)

    assert_rejected(response)
    entry = last_authentication_log_entry()
    assert (entry.event_type, authentication_log_reasons(entry)) == (AuthEventType.NO_USABLE_TOKEN, {reason})


@pytest.mark.parametrize("check", CHECKS)
def test_revoked_token_is_an_error(request, hotp_token, check):
    client_fixture, data = CHECKS[check]
    client = request.getfixturevalue(client_fixture)
    revoke(hotp_token)

    response = client.post("/validate/check", data=data)

    assert_error(response, 400, Error.TOKEN_LOCKED)
    entry = last_authentication_log_entry()
    assert (entry.event_type, authentication_log_reasons(entry)) == (
        AuthEventType.NO_USABLE_TOKEN, {AuthEventReason.TOKEN_REVOKED})


@pytest.mark.parametrize("set_state", [disable, revoke], ids=["disabled", "revoked"])
def test_other_token_of_the_user_still_authenticates(api, hotp_token, make_token, cornelius, set_state):
    # Same PIN and key, so both tokens match the password
    make_token(serial="HOTP2", pin=PIN, user=cornelius)
    set_state(hotp_token)

    response = api.post("/validate/check", data={"user": "cornelius", "pass": PIN + hotp(0)})

    assert assert_accepted(response)["serial"] == "HOTP2"


def test_disabled_token_triggers_no_challenge(api, hotp_token, make_policy):
    make_policy(SCOPE.AUTH, {PolicyAction.CHALLENGERESPONSE: "hotp"})
    disable(hotp_token)

    response = api.post("/validate/check", data={"user": "cornelius", "pass": PIN})

    assert "transaction_id" not in assert_rejected(response)


@pytest.fixture
def spass_token_with_max_auth(make_token) -> TokenClass:
    """Simple pass token SPASS1 with the password "secret" and at most 3 authentications."""
    token = make_token("spass", serial="SPASS1", otpkey=None, pin="secret")
    token.set_count_auth_max(3)
    token.save()
    return token


def test_token_below_its_maximum_number_of_authentications_is_accepted(api, spass_token_with_max_auth):
    spass_token_with_max_auth.set_count_auth(2)
    spass_token_with_max_auth.save()

    response = api.post("/validate/check", data={"serial": "SPASS1", "pass": "secret"})

    assert_accepted(response)


def test_token_at_its_maximum_number_of_authentications_is_rejected(api, spass_token_with_max_auth):
    spass_token_with_max_auth.set_count_auth(3)
    spass_token_with_max_auth.save()

    response = api.post("/validate/check", data={"serial": "SPASS1", "pass": "secret"})

    assert_rejected(response)
    entry = last_authentication_log_entry()
    assert (entry.event_type, authentication_log_reasons(entry)) == (
        AuthEventType.NO_USABLE_TOKEN, {AuthEventReason.TOKEN_AUTH_COUNTER_EXCEEDED})


@pytest.mark.parametrize(("no_auth_counter", "count_auth"), [("False", "1"), ("True", "0")],
                         ids=["counted", "no-auth-counter"])
def test_accepted_authentication_counts_unless_switched_off(api, hotp_token, no_auth_counter, count_auth):
    set_privacyidea_config("no_auth_counter", no_auth_counter)

    response = api.post("/validate/check", data={"serial": "HOTP1", "pass": PIN + hotp(0)})

    assert_accepted(response)
    assert get_one_token(serial="HOTP1").get_tokeninfo("count_auth", "0") == count_auth
