# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""/validate/check: which failed attempts count, when a token is blocked and when its fail counter starts again."""
from datetime import timedelta

import pytest

from privacyidea.lib.conditional_access.authentication_event_types import AuthEventReason, AuthEventType
from privacyidea.lib.config import SYSCONF, set_privacyidea_config
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policy import SCOPE
from privacyidea.lib.token import get_one_token
from privacyidea.lib.tokenclass import FAILCOUNTER_CLEAR_TIMEOUT

from ...helpers.asserts import assert_accepted, assert_challenge, assert_rejected
from ...helpers.clock import NOW
from ...helpers.otp import PIN, hotp
from ...helpers.records import authentication_log_reasons, last_authentication_log_entry

pytestmark = pytest.mark.usefixtures("controlled_clock")

MAXFAIL = 3


def failcounts(*serials: str) -> list[int]:
    return [get_one_token(serial=serial).token.failcount for serial in serials]


def set_failcount(serial: str, failcount: int) -> None:
    token = get_one_token(serial=serial)
    token.set_failcount(failcount)
    token.save()


@pytest.fixture
def three_tokens(make_token, cornelius, hotp_token):
    """cornelius has HOTP1 with PIN "pin", and S2 and S3 with PIN "test"."""
    make_token(serial="S2", pin="test", user=cornelius)
    make_token(serial="S3", pin="test", user=cornelius)


@pytest.fixture
def blocked_token(api, hotp_token):
    """HOTP1 reached its maximum of MAXFAIL failed attempts shortly after NOW, through wrong OTP values."""
    hotp_token.set_maxfail(MAXFAIL)
    hotp_token.save()
    for _attempt in range(MAXFAIL):
        api.post("/validate/check", data={"user": "cornelius", "pass": PIN + "000000"})


@pytest.mark.parametrize(("inc_fail_count_on_false_pin", "expected"), [(True, [1, 1, 1]), (False, [0, 0, 0])],
                         ids=["counted", "not-counted"])
def test_pin_of_no_token_counts_for_all_tokens_of_the_user_if_configured(api, three_tokens,
                                                                         inc_fail_count_on_false_pin, expected):
    set_privacyidea_config(SYSCONF.INCFAILCOUNTER, inc_fail_count_on_false_pin)

    response = api.post("/validate/check", data={"user": "cornelius", "pass": "XXXX" + hotp(0)})

    assert_rejected(response)
    assert failcounts("HOTP1", "S2", "S3") == expected


@pytest.mark.parametrize("inc_fail_count_on_false_pin", [True, False], ids=["counted", "not-counted"])
def test_wrong_otp_value_counts_only_for_the_token_with_the_pin(api, three_tokens, inc_fail_count_on_false_pin):
    set_privacyidea_config(SYSCONF.INCFAILCOUNTER, inc_fail_count_on_false_pin)

    response = api.post("/validate/check", data={"user": "cornelius", "pass": PIN + "000000"})

    assert assert_rejected(response)["serial"] == "HOTP1"
    assert failcounts("HOTP1", "S2", "S3") == [1, 0, 0]


def test_accepted_authentication_resets_the_failcounter(api, hotp_token):
    set_failcount("HOTP1", 2)

    response = api.post("/validate/check", data={"user": "cornelius", "pass": PIN + hotp(0)})

    assert_accepted(response)
    assert failcounts("HOTP1") == [0]


@pytest.mark.parametrize("password", [PIN + hotp(0), PIN + "000000"], ids=["right", "wrong"])
def test_blocked_token_rejects_every_password_and_counts_no_further(api, blocked_token, time_machine, password):
    # Without a clear timeout, the token stays blocked
    time_machine.move_to(NOW + timedelta(days=1), tick=False)

    response = api.post("/validate/check", data={"user": "cornelius", "pass": password})

    assert_rejected(response)
    assert failcounts("HOTP1") == [MAXFAIL]
    entry = last_authentication_log_entry()
    assert (entry.event_type, authentication_log_reasons(entry)) == (
        AuthEventType.NO_USABLE_TOKEN, {AuthEventReason.TOKEN_FAILCOUNT_EXCEEDED})


def test_blocked_token_stays_blocked_until_the_clear_timeout(api, blocked_token, time_machine):
    set_privacyidea_config(FAILCOUNTER_CLEAR_TIMEOUT, 30)
    time_machine.move_to(NOW + timedelta(minutes=29), tick=False)

    response = api.post("/validate/check", data={"user": "cornelius", "pass": PIN + hotp(0)})

    assert_rejected(response)
    assert failcounts("HOTP1") == [MAXFAIL]


def test_after_the_clear_timeout_the_right_password_is_accepted(api, blocked_token, time_machine):
    set_privacyidea_config(FAILCOUNTER_CLEAR_TIMEOUT, 30)
    time_machine.move_to(NOW + timedelta(minutes=31), tick=False)

    response = api.post("/validate/check", data={"user": "cornelius", "pass": PIN + hotp(0)})

    assert_accepted(response)
    assert failcounts("HOTP1") == [0]


def test_after_the_clear_timeout_a_wrong_password_counts_from_zero(api, blocked_token, time_machine):
    set_privacyidea_config(FAILCOUNTER_CLEAR_TIMEOUT, 30)
    time_machine.move_to(NOW + timedelta(minutes=31), tick=False)

    response = api.post("/validate/check", data={"user": "cornelius", "pass": PIN + "000000"})

    assert_rejected(response)
    assert failcounts("HOTP1") == [1]


def test_wrong_otponly_value_counts_as_a_failed_attempt(admin_api, hotp_token):
    response = admin_api.post("/validate/check", data={"serial": "HOTP1", "otponly": "1", "pass": "000000"})

    assert_rejected(response)
    assert failcounts("HOTP1") == [1]


def test_otponly_is_rejected_for_a_blocked_token(admin_api, blocked_token):
    response = admin_api.post("/validate/check", data={"serial": "HOTP1", "otponly": "1", "pass": hotp(0)})

    assert_rejected(response)
    assert failcounts("HOTP1") == [MAXFAIL]


@pytest.fixture
def challenge_tokens(make_token, make_policy, cornelius):
    """cornelius has the challenge response tokens CR1 with PIN "pin1" and CR2 with PIN "pin2", each at failcount 5."""
    make_policy(SCOPE.AUTH, {PolicyAction.CHALLENGERESPONSE: "hotp"})
    for serial, pin in [("CR1", "pin1"), ("CR2", "pin2")]:
        make_token(serial=serial, pin=pin, user=cornelius)
        set_failcount(serial, 5)


def trigger_challenge(api, pin: str) -> str:
    """Send the PIN of cornelius and return the transaction id of the challenge."""
    return api.post("/validate/check", data={"user": "cornelius", "pass": pin}).get_json()["detail"]["transaction_id"]


def test_triggering_a_challenge_does_not_count(api, challenge_tokens):
    response = api.post("/validate/check", data={"user": "cornelius", "pass": "pin1"})

    assert assert_challenge(response)["serial"] == "CR1"
    assert failcounts("CR1", "CR2") == [5, 5]


def test_wrong_answer_counts_only_for_the_challenged_token(api, challenge_tokens):
    transaction_id = trigger_challenge(api, "pin1")

    response = api.post("/validate/check", data={"user": "cornelius", "transaction_id": transaction_id,
                                                 "pass": "000000"})

    assert_rejected(response)
    assert failcounts("CR1", "CR2") == [6, 5]


def test_right_answer_resets_only_the_failcounter_of_the_challenged_token(api, challenge_tokens):
    transaction_id = trigger_challenge(api, "pin1")

    response = api.post("/validate/check", data={"user": "cornelius", "transaction_id": transaction_id,
                                                 "pass": hotp(0)})

    assert_accepted(response)
    assert failcounts("CR1", "CR2") == [0, 5]


def test_wrong_answer_counts_for_every_challenged_token(api, make_token, make_policy, cornelius):
    make_policy(SCOPE.AUTH, {PolicyAction.CHALLENGERESPONSE: "hotp"})
    # The same PIN, so one request challenges both tokens
    make_token(serial="CR1", pin=PIN, user=cornelius)
    make_token(serial="CR2", pin=PIN, user=cornelius)
    transaction_id = trigger_challenge(api, PIN)

    response = api.post("/validate/check", data={"user": "cornelius", "transaction_id": transaction_id,
                                                 "pass": "000000"})

    assert_rejected(response)
    assert failcounts("CR1", "CR2") == [1, 1]


@pytest.mark.parametrize(("policy_realm", "failcount"), [("realm1", 1), ("realm2", 0)],
                         ids=["owner-realm", "other-realm"])
def test_increase_failcounter_on_challenge_follows_the_realm_of_the_owner(api, hotp_token, make_policy, realm2,
                                                                          policy_realm, failcount):
    make_policy(SCOPE.AUTH, {PolicyAction.CHALLENGERESPONSE: "hotp"})
    make_policy(SCOPE.AUTH, PolicyAction.INCREASE_FAILCOUNTER_ON_CHALLENGE, realm=policy_realm)

    response = api.post("/validate/check", data={"serial": "HOTP1", "pass": PIN})

    assert assert_challenge(response)["serial"] == "HOTP1"
    assert failcounts("HOTP1") == [failcount]
