# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
/validate/check with AutoResync: an OTP value outside the count window but inside the sync window starts an
autoresync, and the next value completes it. With the policy ``resync_via_multichallenge`` a challenge asks for the
next value.

The response does not tell a client that its value hit the sync window. Only the audit entry records the autoresync.
"""
from datetime import timedelta

import pytest

from privacyidea.lib.challenge import get_challenges
from privacyidea.lib.conditional_access.authentication_event_types import AuthEventReason, AuthEventType
from privacyidea.lib.config import set_privacyidea_config
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policy import SCOPE
from privacyidea.lib.token import get_one_token
from privacyidea.lib.tokenclass import TokenClass

from ...helpers.asserts import assert_accepted, assert_challenge, assert_rejected
from ...helpers.clock import NOW
from ...helpers.otp import PIN, hotp, totp
from ...helpers.records import authentication_log_entries, authentication_log_reasons, last_audit_entry

pytestmark = pytest.mark.usefixtures("controlled_clock")

# The message is the only sign in the response that a challenge asks for the next OTP value of an autoresync
RESYNC_MESSAGE = "To resync your token, please enter the next OTP value"
# With a count window of 5 and a sync window of 10, the value of counter 8 starts an autoresync and 9 completes it
OUT_OF_SYNC = 8
# The default AutoResyncTimeout is 5 minutes
AFTER_THE_TIMEOUT = timedelta(minutes=6)
EMAIL = "cornelius@example.com"


def check(api, password: str, **data):
    return api.post("/validate/check", data={"user": "cornelius", "pass": password, **data})


def autoresync_in_audit() -> list[str]:
    """The autoresync parts of the info of the newest audit entry, such as ``["autoresync started"]``."""
    return [part for part in last_audit_entry().info.split(",") if part.startswith("autoresync")]


def pending_autoresync(serial: str) -> str | None:
    """The counter of the first value of an autoresync that waits for the next one, or None."""
    return get_one_token(serial=serial).get_tokeninfo().get("otp1c")


def challenge_messages(detail: dict) -> dict[str, str]:
    return {challenge["serial"]: challenge["message"] for challenge in detail["multi_challenge"]}


def with_sync_window(token: TokenClass) -> TokenClass:
    token.set_sync_window(10)
    token.set_count_window(5)
    token.save()
    return token


@pytest.fixture
def autoresync(clean_db):
    set_privacyidea_config("AutoResync", True)


@pytest.fixture
def resync_token(hotp_token, autoresync) -> TokenClass:
    """HOTP1 of cornelius at counter 0, with a count window of 5 and a sync window of 10. AutoResync is on."""
    return with_sync_window(hotp_token)


@pytest.fixture
def resync_via_challenge(make_policy):
    """A value that starts an autoresync gets a challenge for the next value. HOTP and TOTP tokens use challenges."""
    make_policy(SCOPE.AUTH, {PolicyAction.RESYNC_VIA_MULTICHALLENGE: True})
    make_policy(SCOPE.AUTH, {PolicyAction.CHALLENGERESPONSE: "hotp totp"})


# --- HOTP -------------------------------------------------------------------------------------------------------------

def test_value_in_the_sync_window_is_rejected_and_starts_an_autoresync(api, resync_token):
    response = check(api, PIN + hotp(OUT_OF_SYNC))

    assert "autoresync" not in assert_rejected(response)
    assert autoresync_in_audit() == ["autoresync started"]
    assert pending_autoresync("HOTP1") == str(OUT_OF_SYNC)


def test_value_in_the_sync_window_starts_no_autoresync_without_auto_resync(api, hotp_token):
    with_sync_window(hotp_token)

    response = check(api, PIN + hotp(OUT_OF_SYNC))

    assert_rejected(response)
    assert autoresync_in_audit() == []
    assert pending_autoresync("HOTP1") is None


def test_next_value_completes_the_autoresync(api, resync_token):
    check(api, PIN + hotp(OUT_OF_SYNC))

    response = check(api, PIN + hotp(OUT_OF_SYNC + 1))

    detail = assert_accepted(response)
    assert (detail["serial"], "autoresync" in detail) == ("HOTP1", False)
    assert autoresync_in_audit() == ["autoresync successful"]
    assert get_one_token(serial="HOTP1").token.count == OUT_OF_SYNC + 2
    assert pending_autoresync("HOTP1") is None


def test_same_value_again_fails_the_autoresync(api, resync_token):
    check(api, PIN + hotp(OUT_OF_SYNC))

    response = check(api, PIN + hotp(OUT_OF_SYNC))

    assert_rejected(response)
    assert autoresync_in_audit() == ["autoresync failed"]


def test_value_after_a_failed_autoresync_starts_a_new_one(api, resync_token):
    check(api, PIN + hotp(OUT_OF_SYNC))
    check(api, PIN + hotp(OUT_OF_SYNC))

    response = check(api, PIN + hotp(OUT_OF_SYNC))

    assert_rejected(response)
    assert autoresync_in_audit() == ["autoresync started"]


def test_value_in_the_window_drops_the_pending_autoresync(api, resync_token):
    check(api, PIN + hotp(OUT_OF_SYNC))

    response = check(api, PIN + hotp(0))

    assert_accepted(response)
    assert get_one_token(serial="HOTP1").get_tokeninfo().keys().isdisjoint({"otp1c", "dueDate"})


def test_next_value_after_the_timeout_starts_a_new_autoresync(api, resync_token, time_machine):
    check(api, PIN + hotp(OUT_OF_SYNC))
    time_machine.move_to(NOW + AFTER_THE_TIMEOUT)

    response = check(api, PIN + hotp(OUT_OF_SYNC + 1))

    assert_rejected(response)
    assert autoresync_in_audit() == ["autoresync started"]
    assert pending_autoresync("HOTP1") == str(OUT_OF_SYNC + 1)


def test_otponly_audit_names_the_token_and_the_autoresync_once(admin_api, resync_token):
    response = admin_api.post("/validate/check", data={"serial": "HOTP1", "otponly": "1",
                                                       "pass": hotp(OUT_OF_SYNC)})

    assert "autoresync" not in assert_rejected(response)
    entry = last_audit_entry()
    assert (entry.serial, autoresync_in_audit()) == ("HOTP1", ["autoresync started"])


def test_otponly_audit_of_a_completed_autoresync_is_only_the_autoresync(admin_api, resync_token):
    admin_api.post("/validate/check", data={"serial": "HOTP1", "otponly": "1", "pass": hotp(OUT_OF_SYNC)})

    response = admin_api.post("/validate/check", data={"serial": "HOTP1", "otponly": "1",
                                                       "pass": hotp(OUT_OF_SYNC + 1)})

    assert_accepted(response)
    entry = last_audit_entry()
    assert (entry.serial, entry.info) == ("HOTP1", "autoresync successful")


def test_audit_names_the_token_of_the_autoresync_when_several_tokens_match_the_pin(api, resync_token, make_token,
                                                                                   cornelius):
    make_token(serial="OTHER", otpkey="abcdef" * 6, pin=PIN, user=cornelius)

    response = check(api, PIN + hotp(OUT_OF_SYNC))

    assert "serial" not in assert_rejected(response)
    assert autoresync_in_audit() == ["autoresync started for HOTP1"]


# --- HOTP with resync_via_multichallenge ------------------------------------------------------------------------------

def test_value_in_the_sync_window_gets_a_challenge_for_the_next_value(api, resync_token, resync_via_challenge):
    response = check(api, PIN + hotp(OUT_OF_SYNC))

    detail = assert_challenge(response)
    assert "autoresync" not in detail
    assert challenge_messages(detail) == {"HOTP1": RESYNC_MESSAGE}
    assert [challenge.serial for challenge in get_challenges(transaction_id=detail["transaction_id"])] == ["HOTP1"]
    assert autoresync_in_audit() == ["autoresync started"]


def test_next_value_alone_answers_the_resync_challenge(api, resync_token, resync_via_challenge):
    transaction_id = check(api, PIN + hotp(OUT_OF_SYNC)).get_json()["detail"]["transaction_id"]

    response = check(api, hotp(OUT_OF_SYNC + 1), transaction_id=transaction_id)

    assert "autoresync" not in assert_accepted(response)
    assert autoresync_in_audit() == ["autoresync successful"]
    assert pending_autoresync("HOTP1") is None


def test_wrong_answer_to_the_resync_challenge_keeps_it_and_asks_again(api, resync_token, resync_via_challenge):
    transaction_id = check(api, PIN + hotp(OUT_OF_SYNC)).get_json()["detail"]["transaction_id"]

    response = check(api, "000000", transaction_id=transaction_id)

    # The token still waits for the next value, so the failed answer gets a new resync challenge
    detail = assert_challenge(response)
    assert (detail["transaction_id"] != transaction_id, challenge_messages(detail)) == (
        True, {"HOTP1": RESYNC_MESSAGE})
    assert [challenge.serial for challenge in get_challenges(transaction_id=transaction_id)] == ["HOTP1"]
    assert pending_autoresync("HOTP1") == str(OUT_OF_SYNC)


RESYNC_LOG_BUG = ("Bug: the resync challenge replaces the reply of the failed check, so the request is logged as "
                  "UNKNOWN_FAIL_REASON (dev/test-suite-findings.md)")


def authentication_log_of(transaction_id: str) -> list[tuple[str, set[str]]]:
    return [(entry.event_type, authentication_log_reasons(entry))
            for entry in authentication_log_entries(transaction_id=transaction_id)]


@pytest.mark.xfail(strict=True, reason=RESYNC_LOG_BUG)
def test_resync_challenge_is_logged_as_a_triggered_challenge(api, resync_token, resync_via_challenge):
    # A resync challenge triggered by the PIN is logged as CHALLENGE_TRIGGERED
    response = check(api, PIN + hotp(OUT_OF_SYNC))

    assert authentication_log_of(response.get_json()["detail"]["transaction_id"]) == [
        (AuthEventType.CHALLENGE_TRIGGERED, set())]


@pytest.mark.xfail(strict=True, reason=RESYNC_LOG_BUG)
def test_wrong_answer_to_the_resync_challenge_is_logged_as_a_wrong_response(api, resync_token, resync_via_challenge):
    transaction_id = check(api, PIN + hotp(OUT_OF_SYNC)).get_json()["detail"]["transaction_id"]

    check(api, "000000", transaction_id=transaction_id)

    assert authentication_log_of(transaction_id)[-1] == (
        AuthEventType.CHALLENGE_ANSWERED_FAIL, {AuthEventReason.CHALLENGE_WRONG_RESPONSE})


def test_pin_challenge_of_a_token_with_a_pending_autoresync_asks_for_the_next_value(api, resync_token,
                                                                                    resync_via_challenge):
    check(api, PIN + hotp(OUT_OF_SYNC))

    response = check(api, PIN)

    detail = assert_challenge(response)
    assert challenge_messages(detail) == {"HOTP1": RESYNC_MESSAGE}
    assert [entry.event_type for entry in authentication_log_entries(transaction_id=detail["transaction_id"])] == [
        AuthEventType.CHALLENGE_TRIGGERED]


def test_next_value_answers_the_pin_challenge_and_completes_the_autoresync(api, resync_token, resync_via_challenge):
    check(api, PIN + hotp(OUT_OF_SYNC))
    transaction_id = check(api, PIN).get_json()["detail"]["transaction_id"]

    response = check(api, hotp(OUT_OF_SYNC + 1), transaction_id=transaction_id)

    assert_accepted(response)
    assert autoresync_in_audit() == ["autoresync successful"]


def test_pin_challenge_after_a_value_in_the_window_does_not_ask_for_the_next_value(api, resync_token,
                                                                                   resync_via_challenge):
    check(api, PIN + hotp(OUT_OF_SYNC))
    check(api, PIN + hotp(0))

    response = check(api, PIN)

    assert challenge_messages(assert_challenge(response))["HOTP1"] != RESYNC_MESSAGE


def test_pin_challenge_after_the_timeout_does_not_ask_for_the_next_value(api, resync_token, resync_via_challenge,
                                                                         time_machine):
    check(api, PIN + hotp(OUT_OF_SYNC))
    time_machine.move_to(NOW + AFTER_THE_TIMEOUT)

    response = check(api, PIN)

    assert challenge_messages(assert_challenge(response))["HOTP1"] != RESYNC_MESSAGE


# --- several tokens with the same PIN ---------------------------------------------------------------------------------

@pytest.fixture
def email_token_with_the_same_pin(make_token, cornelius, mail_server):
    make_token("email", serial="EMAIL1", otpkey="31323334353637383930313233343536373839AA", pin=PIN,
               user=cornelius, email=EMAIL)
    return mail_server


def test_value_in_the_sync_window_gets_no_resync_challenge_when_several_tokens_match_the_pin(
        api, resync_token, resync_via_challenge, email_token_with_the_same_pin):
    response = check(api, PIN + hotp(OUT_OF_SYNC))

    assert "multi_challenge" not in assert_rejected(response)
    assert autoresync_in_audit() == ["autoresync started for HOTP1"]


def test_pin_keeps_the_challenges_of_all_tokens_and_asks_the_resyncing_one_for_the_next_value(
        api, resync_token, resync_via_challenge, email_token_with_the_same_pin):
    check(api, PIN + hotp(OUT_OF_SYNC))

    response = check(api, PIN)

    messages = challenge_messages(assert_challenge(response))
    assert (sorted(messages), messages["HOTP1"], messages["EMAIL1"] != RESYNC_MESSAGE) == (
        ["EMAIL1", "HOTP1"], RESYNC_MESSAGE, True)
    assert len(email_token_with_the_same_pin.mails) == 1


def test_next_value_answers_the_shared_transaction_and_completes_the_autoresync(
        api, resync_token, resync_via_challenge, email_token_with_the_same_pin):
    check(api, PIN + hotp(OUT_OF_SYNC))
    transaction_id = check(api, PIN).get_json()["detail"]["transaction_id"]

    response = check(api, hotp(OUT_OF_SYNC + 1), transaction_id=transaction_id)

    assert assert_accepted(response)["serial"] == "HOTP1"
    assert autoresync_in_audit() == ["autoresync successful"]


# --- TOTP -------------------------------------------------------------------------------------------------------------

@pytest.fixture
def totp_token(make_token, cornelius, autoresync, resync_via_challenge) -> TokenClass:
    """TOTP1 of cornelius with PIN "clock", 30 second steps, and the default windows. AutoResync is on."""
    return make_token("totp", serial="TOTP1", pin="clock", user=cornelius, timeStep=30)


def test_totp_value_ten_minutes_behind_starts_an_autoresync(api, totp_token):
    response = check(api, "clock" + totp(NOW - timedelta(minutes=10)))

    assert challenge_messages(assert_challenge(response)) == {"TOTP1": RESYNC_MESSAGE}
    assert autoresync_in_audit() == ["autoresync started"]


def test_current_totp_value_drops_the_pending_autoresync(api, totp_token):
    check(api, "clock" + totp(NOW - timedelta(minutes=10)))
    check(api, "clock" + totp(NOW))

    response = check(api, "clock")

    assert challenge_messages(assert_challenge(response))["TOTP1"] != RESYNC_MESSAGE


def test_totp_pin_challenge_asks_for_the_next_value_until_the_timeout(api, totp_token):
    check(api, "clock" + totp(NOW - timedelta(minutes=10)))

    response = check(api, "clock")

    assert challenge_messages(assert_challenge(response))["TOTP1"] == RESYNC_MESSAGE


def test_totp_pin_challenge_after_the_timeout_does_not_ask_for_the_next_value(api, totp_token, time_machine):
    check(api, "clock" + totp(NOW - timedelta(minutes=10)))
    time_machine.move_to(NOW + AFTER_THE_TIMEOUT)

    response = check(api, "clock")

    assert challenge_messages(assert_challenge(response))["TOTP1"] != RESYNC_MESSAGE


# --- email token: it runs the autoresync of a HOTP token --------------------------------------------------------------

@pytest.fixture
def resync_email_token(make_token, cornelius, autoresync, resync_via_challenge, mail_server):
    """EMAIL1 of cornelius at counter 0, with PIN "mail" and the windows of ``resync_token``."""
    with_sync_window(make_token("email", serial="EMAIL1", pin="mail", user=cornelius, email=EMAIL))
    return mail_server


def test_email_value_in_the_sync_window_gets_a_challenge_for_the_next_value(api, resync_email_token):
    response = check(api, "mail" + hotp(OUT_OF_SYNC))

    assert challenge_messages(assert_challenge(response)) == {"EMAIL1": RESYNC_MESSAGE}
    assert autoresync_in_audit() == ["autoresync started"]


def test_email_pin_challenge_asks_for_the_next_value_and_still_sends_a_mail(api, resync_email_token):
    check(api, "mail" + hotp(OUT_OF_SYNC))

    response = check(api, "mail")

    assert challenge_messages(assert_challenge(response)) == {"EMAIL1": RESYNC_MESSAGE}
    assert [mail.recipients for mail in resync_email_token.mails] == [[EMAIL]]


def test_next_value_answers_the_email_challenge_and_completes_the_autoresync(api, resync_email_token):
    check(api, "mail" + hotp(OUT_OF_SYNC))
    transaction_id = check(api, "mail").get_json()["detail"]["transaction_id"]

    response = check(api, hotp(OUT_OF_SYNC + 1), transaction_id=transaction_id)

    assert assert_accepted(response)["serial"] == "EMAIL1"
    assert autoresync_in_audit() == ["autoresync successful"]
