# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
/validate/check: a token that is disabled, revoked, outside its validity period or past its maximum number of
authentications may not authenticate. Each way of checking a token applies this.

A revoked token is not rejected but an error, if no other token is left.

A token past its maximum of failed attempts is tested in ``test_failcounter.py``.
"""
from datetime import UTC, datetime, timedelta

import pytest

from privacyidea.lib.config import set_privacyidea_config
from privacyidea.lib.error import Error
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policy import SCOPE
from privacyidea.lib.token import enable_token, get_one_token, revoke_token
from privacyidea.lib.tokenclass import TokenClass

from ...helpers.asserts import assert_accepted, assert_error, assert_rejected
from ...helpers.otp import PIN, hotp


def disable(token: TokenClass) -> None:
    enable_token(token.get_serial(), enable=False)


def revoke(token: TokenClass) -> None:
    revoke_token(token.get_serial())


def end_validity_yesterday(token: TokenClass) -> None:
    token.set_validity_period_end((datetime.now(UTC) - timedelta(days=1)).isoformat())
    token.save()


def start_validity_tomorrow(token: TokenClass) -> None:
    token.set_validity_period_start((datetime.now(UTC) + timedelta(days=1)).isoformat())
    token.save()


STATES = [disable, end_validity_yesterday, start_validity_tomorrow]
STATE_IDS = ["disabled", "validity-ended", "validity-not-started"]

# The same right password, sent by each way of checking a token
CHECKS = {
    "user": {"user": "cornelius", "pass": PIN + hotp(0)},
    "serial": {"serial": "HOTP1", "pass": PIN + hotp(0)},
    "otponly": {"serial": "HOTP1", "otponly": "1", "pass": hotp(0)},
}


@pytest.mark.parametrize("check", CHECKS)
@pytest.mark.parametrize("set_state", STATES, ids=STATE_IDS)
def test_token_in_this_state_is_rejected(admin_api, hotp_token, set_state, check):
    set_state(hotp_token)

    response = admin_api.post("/validate/check", data=CHECKS[check])

    assert_rejected(response)


@pytest.mark.parametrize("check", CHECKS)
def test_revoked_token_is_an_error(admin_api, hotp_token, check):
    revoke(hotp_token)

    response = admin_api.post("/validate/check", data=CHECKS[check])

    assert_error(response, 400, Error.TOKEN_LOCKED)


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


def test_token_accepts_up_to_its_maximum_number_of_authentications(api, make_token):
    token = make_token("spass", serial="SPASS1", otpkey=None, pin="secret")
    token.set_count_auth_max(3)
    token.save()

    results = [api.post("/validate/check", data={"serial": "SPASS1", "pass": "secret"}).get_json()["result"]["value"]
               for _attempt in range(4)]

    assert results == [True, True, True, False]


@pytest.mark.parametrize(("no_auth_counter", "count_auth"), [(None, "1"), ("True", "0")],
                         ids=["counted", "no-auth-counter"])
def test_accepted_authentication_counts_unless_switched_off(api, hotp_token, no_auth_counter, count_auth):
    if no_auth_counter:
        set_privacyidea_config("no_auth_counter", no_auth_counter)

    assert_accepted(api.post("/validate/check", data={"serial": "HOTP1", "pass": PIN + hotp(0)}))

    assert get_one_token(serial="HOTP1").get_tokeninfo("count_auth", "0") == count_auth
