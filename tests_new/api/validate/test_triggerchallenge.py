# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
/validate/triggerchallenge: an administrator, or a service account of a plugin, triggers the challenges of a token or
of all tokens of a user without the PIN. The user answers them with /validate/check.

Who may call /validate/triggerchallenge is tested in the work area of the policies.
"""
from urllib.parse import parse_qs

import pytest

from privacyidea.lib.challenge import get_challenges
from privacyidea.lib.conditional_access.authentication_event_types import AuthEventType
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policy import SCOPE
from privacyidea.lib.tokens.emailtoken import EMAILACTION
from privacyidea.lib.user import User

from ...helpers.asserts import assert_accepted
from ...helpers.otp import PIN, hotp
from ...helpers.records import last_audit_entry, last_authentication_log_entry

pytestmark = pytest.mark.usefixtures("controlled_clock")

PHONE = "+49 123 456"
EMAIL = "cornelius@example.com"
# An SMS or email token moves its counter on before it sends a value, so the first value sent is the one of counter 1
FIRST_SENT_OTP = hotp(1)


def trigger(admin_api, **data):
    return admin_api.post("/validate/triggerchallenge", data=data)


def assert_triggered(response) -> dict:
    """One or more challenges were triggered. Returns ``detail``."""
    assert response.status_code == 200, response.get_json()
    body = response.get_json()
    assert (body["result"]["status"], body["result"]["value"], body["result"]["authentication"]) == (
        True, len(body["detail"]["multi_challenge"]), "CHALLENGE")
    return body["detail"]


def triggered_serials(detail: dict) -> list[str]:
    return sorted(challenge["serial"] for challenge in detail["multi_challenge"])


def sent_texts(sms_gateway) -> list[str]:
    """The OTP values in the texts the SMS gateway received, in order."""
    return [parse_qs(call.request.body)["text"][0] for call in sms_gateway.calls]


def answer(api, transaction_id: str, otp: str):
    return api.post("/validate/check", data={"user": "cornelius", "transaction_id": transaction_id, "pass": otp})


@pytest.fixture
def sms_token(make_token, cornelius, sms_gateway):
    """SMS token SMS1 of cornelius at counter 0. Its texts go to ``sms_gateway``."""
    make_token("sms", serial="SMS1", pin=PIN, user=cornelius, phone=PHONE)
    return sms_gateway


# --- SMS token --------------------------------------------------------------------------------------------------------

def test_trigger_by_serial_sends_the_otp(admin_api, sms_token):
    response = trigger(admin_api, serial="SMS1")

    detail = assert_triggered(response)
    assert (triggered_serials(detail), detail["transaction_ids"]) == (["SMS1"], [detail["transaction_id"]])
    assert sent_texts(sms_token) == [FIRST_SENT_OTP]
    assert last_audit_entry().serial == "SMS1"
    entry = last_authentication_log_entry("/validate/triggerchallenge")
    assert (entry.event_type, entry.serial, entry.username, entry.transaction_id) == (
        AuthEventType.CHALLENGE_TRIGGERED, "SMS1", "cornelius", detail["transaction_id"])


def test_sent_otp_answers_the_challenge_triggered_by_serial(api, admin_api, sms_token):
    transaction_id = trigger(admin_api, serial="SMS1").get_json()["detail"]["transaction_id"]

    response = answer(api, transaction_id, sent_texts(sms_token)[0])

    assert assert_accepted(response)["serial"] == "SMS1"


def test_trigger_by_user_sends_the_otp(admin_api, sms_token):
    response = trigger(admin_api, user="cornelius", realm="realm1")

    assert triggered_serials(assert_triggered(response)) == ["SMS1"]
    assert sent_texts(sms_token) == [FIRST_SENT_OTP]


def test_sent_otp_answers_the_challenge_triggered_by_user(api, admin_api, sms_token):
    transaction_id = trigger(admin_api, user="cornelius").get_json()["detail"]["transaction_id"]

    response = answer(api, transaction_id, sent_texts(sms_token)[0])

    assert assert_accepted(response)["serial"] == "SMS1"


def test_challenge_after_an_answer_sends_a_later_otp(api, admin_api, sms_token):
    first = trigger(admin_api, serial="SMS1").get_json()["detail"]["transaction_id"]
    answer(api, first, FIRST_SENT_OTP)

    trigger(admin_api, user="cornelius")

    # The answer moved the counter to 2, and the token moves it on again before it sends
    assert sent_texts(sms_token) == [FIRST_SENT_OTP, hotp(3)]


# --- email token ------------------------------------------------------------------------------------------------------

def test_trigger_sends_the_email_with_the_text_and_subject_of_the_policies(admin_api, make_token, cornelius,
                                                                          mail_server, make_policy):
    make_token("email", serial="EMAIL1", pin=PIN, user=cornelius, email=EMAIL)
    make_policy(SCOPE.AUTH, {EMAILACTION.EMAILTEXT: "Your code <otp>"})
    make_policy(SCOPE.AUTH, {EMAILACTION.EMAILSUBJECT: "Your OTP"})

    response = trigger(admin_api, serial="EMAIL1")

    assert triggered_serials(assert_triggered(response)) == ["EMAIL1"]
    assert [(mail.recipients, mail.message["Subject"], mail.body) for mail in mail_server.mails] == [
        ([EMAIL], "Your OTP", f"Your code {FIRST_SENT_OTP}")]


# --- several tokens ---------------------------------------------------------------------------------------------------

@pytest.fixture
def hotp_and_totp_token(make_token, cornelius):
    """cornelius has the HOTP token HOTP1 and the TOTP token TOTP1, with different PINs."""
    make_token(serial="HOTP1", pin="pin1", user=cornelius)
    make_token("totp", serial="TOTP1", pin="pin2", user=cornelius)


def test_trigger_by_user_creates_one_transaction_for_all_tokens(admin_api, hotp_and_totp_token):
    response = trigger(admin_api, user="cornelius")

    detail = assert_triggered(response)
    assert triggered_serials(detail) == ["HOTP1", "TOTP1"]
    assert sorted(challenge.serial for challenge in get_challenges(transaction_id=detail["transaction_id"])) == [
        "HOTP1", "TOTP1"]
    assert set(last_audit_entry().serial.split(",")) == {"HOTP1", "TOTP1"}


def test_type_is_ignored_without_application_tokentype(admin_api, hotp_and_totp_token):
    response = trigger(admin_api, user="cornelius", type="hotp")

    assert triggered_serials(assert_triggered(response)) == ["HOTP1", "TOTP1"]


def test_type_selects_the_tokens_with_application_tokentype(admin_api, hotp_and_totp_token, make_policy):
    make_policy(SCOPE.AUTHZ, {PolicyAction.APPLICATION_TOKENTYPE: True})

    response = trigger(admin_api, user="cornelius", type="hotp")

    assert triggered_serials(assert_triggered(response)) == ["HOTP1"]
    assert last_audit_entry().serial == "HOTP1"


def test_trigger_by_serial_leaves_the_other_tokens_of_the_owner_alone(admin_api, hotp_and_totp_token):
    response = trigger(admin_api, serial="HOTP1")

    assert triggered_serials(assert_triggered(response)) == ["HOTP1"]


def test_trigger_by_user_leaves_the_tokens_of_other_users_alone(admin_api, hotp_and_totp_token, make_token, realm1):
    make_token(serial="OTHER", pin="pin3", user=User("selfservice", realm1))

    response = trigger(admin_api, user="cornelius")

    assert triggered_serials(assert_triggered(response)) == ["HOTP1", "TOTP1"]
