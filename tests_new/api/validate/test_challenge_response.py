# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
/validate/check with challenge response: the PIN alone triggers a challenge, and the OTP value with the transaction id
answers it.

The fail counter during challenge response is tested in ``test_failcounter.py``, the ``state`` parameter in
``test_parameters.py``.
"""
import json
from datetime import timedelta
from urllib.parse import parse_qs

import pytest

from privacyidea.lib.challenge import get_challenges
from privacyidea.lib.conditional_access.authentication_event_types import AuthEventReason, AuthEventType
from privacyidea.lib.container import add_token_to_container, find_container_by_serial, init_container
from privacyidea.lib.config import set_privacyidea_config
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policy import SCOPE
from privacyidea.lib.token import revoke_token
from privacyidea.lib.user import User

from ...helpers.asserts import assert_accepted, assert_challenge, assert_rejected
from ...helpers.clock import NOW
from ...helpers.otp import EMAIL, OTPKEY2, PHONE, PIN, hotp
from ...helpers.records import (authentication_log_entries, authentication_log_reasons, last_audit_entry,
                                last_authentication_log_entry)

pytestmark = pytest.mark.usefixtures("controlled_clock")

# An SMS or email token moves its counter on before it sends a value, so the first value sent is the one of counter 1
FIRST_SENT_OTP = hotp(1)


def challenged_serials(transaction_id: str) -> list[str]:
    """The serials of the stored challenges of a transaction, sorted."""
    return sorted(challenge.serial for challenge in get_challenges(transaction_id=transaction_id))


def audit_serials() -> set[str]:
    """The serials in the newest audit entry. The column holds them comma separated."""
    return set(last_audit_entry().serial.split(","))


def audit_outcome() -> tuple:
    """Action, success, authentication result, serial, user and realm of the newest audit entry."""
    entry = last_audit_entry()
    return entry.action, entry.success, entry.authentication, entry.serial, entry.user, entry.realm


def trigger_challenge(api, data: dict) -> str:
    """Send the PIN and return the transaction id of the challenge."""
    return api.post("/validate/check", data=data).get_json()["detail"]["transaction_id"]


def answer(api, transaction_id: str, otp: str):
    return api.post("/validate/check", data={"user": "cornelius", "transaction_id": transaction_id, "pass": otp})


@pytest.fixture
def challenge_response(make_policy):
    """HOTP tokens answer the PIN with a challenge."""
    make_policy(SCOPE.AUTH, {PolicyAction.CHALLENGERESPONSE: "hotp"})


# --- one HOTP token ---------------------------------------------------------------------------------------------------

def test_pin_without_a_challenge_response_policy_triggers_no_challenge(api, hotp_token):
    response = api.post("/validate/check", data={"user": "cornelius", "pass": PIN})

    assert "transaction_id" not in assert_rejected(response)
    assert get_challenges(serial="HOTP1") == []


def test_pin_triggers_a_challenge(api, hotp_token, challenge_response):
    response = api.post("/validate/check", data={"user": "cornelius", "pass": PIN})

    detail = assert_challenge(response)
    transaction_id = detail["transaction_id"]
    assert detail["serial"] == "HOTP1"
    assert [(challenge["serial"], challenge["transaction_id"], challenge["client_mode"])
            for challenge in detail["multi_challenge"]] == [("HOTP1", transaction_id, "interactive")]
    assert challenged_serials(transaction_id) == ["HOTP1"]
    assert audit_outcome() == ("POST /validate/check", 0, "CHALLENGE", "HOTP1", "cornelius", "realm1")
    entry = last_authentication_log_entry()
    assert (entry.event_type, entry.serial, entry.transaction_id) == (
        AuthEventType.CHALLENGE_TRIGGERED, "HOTP1", transaction_id)


def test_challenge_text_policy_sets_the_message(api, hotp_token, challenge_response, make_policy):
    make_policy(SCOPE.AUTH, {PolicyAction.CHALLENGETEXT: "custom challenge text"})

    response = api.post("/validate/check", data={"user": "cornelius", "pass": PIN})

    assert assert_challenge(response)["message"] == "custom challenge text"


def test_right_answer_is_accepted_and_ends_the_transaction(api, hotp_token, challenge_response):
    transaction_id = trigger_challenge(api, {"user": "cornelius", "pass": PIN})

    response = answer(api, transaction_id, hotp(0))

    assert assert_accepted(response)["serial"] == "HOTP1"
    assert challenged_serials(transaction_id) == []
    assert audit_outcome() == ("POST /validate/check", 1, "ACCEPT", "HOTP1", "cornelius", "realm1")


def test_wrong_answer_is_rejected_and_the_challenge_stays_open(api, hotp_token, challenge_response):
    transaction_id = trigger_challenge(api, {"user": "cornelius", "pass": PIN})

    response = answer(api, transaction_id, "000000")

    assert_rejected(response)
    assert challenged_serials(transaction_id) == ["HOTP1"]
    assert audit_outcome() == ("POST /validate/check", 0, "REJECT", "HOTP1", "cornelius", "realm1")
    entry = last_authentication_log_entry()
    assert (entry.event_type, authentication_log_reasons(entry)) == (
        AuthEventType.CHALLENGE_ANSWERED_FAIL, {AuthEventReason.CHALLENGE_WRONG_RESPONSE})


def test_answer_after_the_challenge_expired_is_rejected(api, hotp_token, challenge_response, time_machine):
    transaction_id = trigger_challenge(api, {"user": "cornelius", "pass": PIN})
    # A challenge is valid for 120 seconds by default
    time_machine.move_to(NOW + timedelta(seconds=125), tick=False)

    response = answer(api, transaction_id, hotp(0))

    assert_rejected(response)
    assert audit_outcome() == ("POST /validate/check", 0, "REJECT", "HOTP1", "cornelius", "realm1")
    entry = last_authentication_log_entry()
    assert (entry.event_type, authentication_log_reasons(entry)) == (
        AuthEventType.CHALLENGE_ANSWERED_FAIL, {AuthEventReason.CHALLENGE_EXPIRED})


def test_answer_with_a_clock_before_the_challenge_was_created_is_rejected(api, hotp_token, challenge_response,
                                                                         time_machine):
    # A server whose clock is behind the server that created the challenge, for example through a wrong time zone
    transaction_id = trigger_challenge(api, {"user": "cornelius", "pass": PIN})
    time_machine.move_to(NOW - timedelta(hours=1), tick=False)

    response = answer(api, transaction_id, hotp(0))

    assert_rejected(response)
    assert last_authentication_log_entry().event_type == AuthEventType.CHALLENGE_ANSWERED_FAIL
    # The challenge is not removed, so it can still be answered once the clocks agree
    assert challenged_serials(transaction_id) == ["HOTP1"]


def assert_rejected_without_a_challenged_token(response) -> None:
    """Rejected as an unknown transaction. The audit names none of the challenged tokens, their challenge stays."""
    assert_rejected(response)
    # Oracle stores the empty serial as NULL
    assert last_audit_entry().serial in ("", None)
    assert authentication_log_reasons(last_authentication_log_entry()) == {
        AuthEventReason.CHALLENGE_UNKNOWN_TRANSACTION}
    assert [challenge.serial for challenge in get_challenges()] == ["HOTP1"]


def test_answer_with_the_transaction_of_another_user_is_rejected(api, hotp_token, make_token, realm1,
                                                                 challenge_response):
    # selfservice has a token with the same key, so the value is right, but the challenge is one of cornelius
    make_token(serial="OTHER", pin=PIN, user=User("selfservice", realm1))
    transaction_id = trigger_challenge(api, {"user": "cornelius", "pass": PIN})

    response = api.post("/validate/check", data={"user": "selfservice", "transaction_id": transaction_id,
                                                 "pass": hotp(0)})

    assert_rejected_without_a_challenged_token(response)


def test_answer_with_an_unknown_transaction_is_rejected(api, hotp_token, challenge_response):
    trigger_challenge(api, {"user": "cornelius", "pass": PIN})

    response = api.post("/validate/check", data={"user": "cornelius", "transaction_id": "123456789012345678",
                                                 "pass": hotp(0)})

    assert_rejected_without_a_challenged_token(response)


# --- other token types ------------------------------------------------------------------------------------------------

def test_registration_code_answers_the_challenge(api, make_token, make_policy, cornelius):
    make_policy(SCOPE.AUTH, {PolicyAction.CHALLENGERESPONSE: "registration"})
    token = make_token("registration", serial="REG1", otpkey=None, pin=PIN, user=cornelius)
    transaction_id = trigger_challenge(api, {"user": "cornelius", "pass": PIN})

    response = answer(api, transaction_id, token.get_init_detail()["registrationcode"])

    assert assert_accepted(response)["serial"] == "REG1"


@pytest.fixture
def question_token(make_token, cornelius):
    """Question token QUST1 of cornelius with one question, and PIN."""
    set_privacyidea_config("question.num_answers", 1)
    make_token("question", serial="QUST1", otpkey=None, pin=PIN, user=cornelius,
               questions=json.dumps({"Name of your first pet?": "Rex"}))


def test_question_token_asks_a_question(api, question_token):
    response = api.post("/validate/check", data={"serial": "QUST1", "pass": PIN})

    assert assert_challenge(response)["message"] == "Name of your first pet?"


def test_answer_to_the_question_is_accepted(api, question_token):
    transaction_id = trigger_challenge(api, {"serial": "QUST1", "pass": PIN})

    response = api.post("/validate/check", data={"serial": "QUST1", "transaction_id": transaction_id, "pass": "Rex"})

    assert assert_accepted(response)["serial"] == "QUST1"


@pytest.fixture
def sms_challenge_token(make_token, make_policy, cornelius):
    """SMS token SMS1 of cornelius with PIN, which answers the PIN with a challenge."""
    make_policy(SCOPE.AUTH, {PolicyAction.CHALLENGERESPONSE: "sms"}, name="sms_challenge")
    make_token("sms", serial="SMS1", pin=PIN, user=cornelius, phone=PHONE)


def test_sms_that_cannot_be_sent_gives_no_challenge(api, sms_challenge_token):
    # No SMS gateway is configured
    response = api.post("/validate/check", data={"user": "cornelius", "pass": PIN})

    assert "transaction_id" not in assert_rejected(response)
    assert get_challenges(serial="SMS1") == []
    entry = last_authentication_log_entry()
    assert (entry.event_type, authentication_log_reasons(entry)) == (
        AuthEventType.CHALLENGE_TRIGGER_FAIL, {AuthEventReason.CHALLENGE_NOT_DELIVERED})


def test_sms_challenge_sends_the_otp_to_the_phone(api, sms_challenge_token, sms_gateway):
    response = api.post("/validate/check", data={"user": "cornelius", "pass": PIN})

    assert assert_challenge(response)["serial"] == "SMS1"
    # The gateway options come from the database without order, so the order of the form fields is not fixed
    requests = [(call.request.params, parse_qs(call.request.body, keep_blank_values=True))
                for call in sms_gateway.calls]
    assert requests == [({}, {"phone": [PHONE], "text": [FIRST_SENT_OTP]})]


@pytest.fixture
def email_challenge_token(make_token, make_policy, cornelius):
    """Email token EMAIL1 of cornelius with PIN, which answers the PIN with a challenge."""
    make_policy(SCOPE.AUTH, {PolicyAction.CHALLENGERESPONSE: "email"}, name="email_challenge")
    make_token("email", serial="EMAIL1", pin=PIN, user=cornelius, email=EMAIL)


def test_email_challenge_sends_the_otp_to_the_address(api, email_challenge_token, mail_server):
    response = api.post("/validate/check", data={"user": "cornelius", "pass": PIN})

    assert assert_challenge(response)["serial"] == "EMAIL1"
    assert [(mail.recipients, mail.body) for mail in mail_server.mails] == [([EMAIL], FIRST_SENT_OTP)]


def test_otp_from_the_email_answers_the_challenge(api, email_challenge_token, mail_server):
    transaction_id = trigger_challenge(api, {"user": "cornelius", "pass": PIN})

    response = answer(api, transaction_id, FIRST_SENT_OTP)

    assert assert_accepted(response)["serial"] == "EMAIL1"


# --- several tokens ---------------------------------------------------------------------------------------------------

@pytest.fixture
def two_tokens_with_the_same_pin(make_token, cornelius, challenge_response):
    """HOTP tokens CR1 and CR2 of cornelius with the same PIN. Only CR2 has the key of ``hotp()``."""
    make_token(serial="CR1", otpkey=OTPKEY2, pin=PIN, user=cornelius)
    make_token(serial="CR2", pin=PIN, user=cornelius)


def test_shared_pin_triggers_a_challenge_for_each_token_in_one_transaction(api, two_tokens_with_the_same_pin):
    response = api.post("/validate/check", data={"user": "cornelius", "pass": PIN})

    detail = assert_challenge(response)
    transaction_id = detail["transaction_id"]
    assert sorted((challenge["serial"], challenge["transaction_id"], challenge["client_mode"])
                  for challenge in detail["multi_challenge"]) == [("CR1", transaction_id, "interactive"),
                                                                 ("CR2", transaction_id, "interactive")]
    assert challenged_serials(transaction_id) == ["CR1", "CR2"]
    assert audit_serials() == {"CR1", "CR2"}
    assert [entry.event_type for entry in authentication_log_entries(transaction_id=transaction_id)] == [
        AuthEventType.CHALLENGE_TRIGGERED]


def test_answer_of_one_token_is_accepted_for_that_token_and_ends_the_transaction(api, two_tokens_with_the_same_pin):
    transaction_id = trigger_challenge(api, {"user": "cornelius", "pass": PIN})

    response = answer(api, transaction_id, hotp(0))

    assert assert_accepted(response)["serial"] == "CR2"
    assert audit_serials() == {"CR2"}
    assert challenged_serials(transaction_id) == []


def test_wrong_answer_to_several_challenges_is_rejected_for_all_of_them(api, two_tokens_with_the_same_pin):
    transaction_id = trigger_challenge(api, {"user": "cornelius", "pass": PIN})

    response = answer(api, transaction_id, "000000")

    assert_rejected(response)
    assert last_audit_entry().authentication == "REJECT"
    assert audit_serials() == {"CR1", "CR2"}


def test_audit_keeps_all_challenged_serials_even_beyond_40_characters(api, make_token, cornelius, challenge_response):
    serials = {"CR3A0000000000001", "CR3B0000000000002", "CR3C0000000000003"}
    for serial in serials:
        make_token(serial=serial, pin=PIN, user=cornelius)

    response = api.post("/validate/check", data={"user": "cornelius", "pass": PIN})

    assert_challenge(response)
    assert audit_serials() == serials


def test_only_the_token_with_the_matching_pin_is_challenged(api, make_token, cornelius, challenge_response):
    make_token(serial="CR1", pin="pin1", user=cornelius)
    make_token(serial="CR2", pin="pin2", user=cornelius)

    response = api.post("/validate/check", data={"user": "cornelius", "pass": "pin2"})

    detail = assert_challenge(response)
    assert [challenge["serial"] for challenge in detail["multi_challenge"]] == ["CR2"]
    assert challenged_serials(detail["transaction_id"]) == ["CR2"]


def test_revoked_token_is_not_challenged(api, two_tokens_with_the_same_pin):
    revoke_token("CR2")

    response = api.post("/validate/check", data={"user": "cornelius", "pass": PIN})

    detail = assert_challenge(response)
    assert [challenge["serial"] for challenge in detail["multi_challenge"]] == ["CR1"]
    assert challenged_serials(detail["transaction_id"]) == ["CR1"]


# --- challenge texts --------------------------------------------------------------------------------------------------

@pytest.fixture
def sms_and_email_token(sms_challenge_token, email_challenge_token, sms_gateway, mail_server):
    """SMS1 and EMAIL1 of cornelius with the same PIN. Their messages go out through the gateways."""


@pytest.fixture
def challenge_text_per_type(make_policy):
    make_policy(SCOPE.AUTH, {f"sms_{PolicyAction.CHALLENGETEXT}": "Check your phone",
                             f"email_{PolicyAction.CHALLENGETEXT}": "Check your mail"})


@pytest.mark.parametrize(("serial", "message"), [("SMS1", "Check your phone"), ("EMAIL1", "Check your mail")],
                         ids=["sms", "email"])
def test_challenge_text_of_the_token_type_sets_the_message(api, sms_and_email_token, challenge_text_per_type, serial,
                                                           message):
    response = api.post("/validate/check", data={"serial": serial, "pass": PIN})

    assert assert_challenge(response)["message"] == message


def test_challenges_of_several_token_types_show_each_message(api, sms_and_email_token, challenge_text_per_type):
    response = api.post("/validate/check", data={"user": "cornelius", "pass": PIN})

    detail = assert_challenge(response)
    assert sorted(detail["messages"]) == ["Check your mail", "Check your phone"]
    # The message joins the messages in no fixed order
    assert sorted(detail["message"].split(", ")) == ["Check your mail", "Check your phone"]


@pytest.mark.parametrize(("serial", "action", "message"), [
    ("SMS1", r"sms_challenge_text=Hello {user}\, the code went to {phone}",
     f"Hello Cornelius, the code went to {PHONE}"),
    ("EMAIL1", r"email_challenge_text=Hello {user}\, the code went to {email}",
     f"Hello Cornelius, the code went to {EMAIL}"),
], ids=["sms", "email"])
def test_tags_in_the_challenge_text_are_replaced(api, sms_and_email_token, make_policy, serial, action, message):
    # {user} is the given name. An escaped comma keeps the policy action in one piece.
    make_policy(SCOPE.AUTH, action)

    response = api.post("/validate/check", data={"serial": serial, "pass": PIN})

    assert assert_challenge(response)["message"] == message


def test_unknown_tag_in_the_challenge_text_is_left_out(api, sms_challenge_token, sms_gateway, make_policy):
    make_policy(SCOPE.AUTH, {f"sms_{PolicyAction.CHALLENGETEXT}": "Enter the {tag} code"})

    response = api.post("/validate/check", data={"serial": "SMS1", "pass": PIN})

    assert assert_challenge(response)["message"] == "Enter the  code"


# --- policies of the owner realm --------------------------------------------------------------------------------------

def test_challenge_text_of_the_realm_of_the_owner_is_used_for_a_serial(api, hotp_token, challenge_response,
                                                                     make_policy, realm2):
    make_policy(SCOPE.AUTH, {PolicyAction.CHALLENGETEXT: "Text of realm1"}, realm="realm1")
    make_policy(SCOPE.AUTH, {PolicyAction.CHALLENGETEXT: "Text of realm2"}, realm="realm2")

    response = api.post("/validate/check", data={"serial": "HOTP1", "pass": PIN})

    assert assert_challenge(response)["message"] == "Text of realm1"


def test_token_of_a_type_disabled_in_the_realm_of_the_owner_triggers_no_challenge(api, hotp_token,
                                                                                challenge_response, make_policy):
    make_policy(SCOPE.AUTH, {PolicyAction.DISABLED_TOKEN_TYPES: "hotp"}, realm="realm1")

    response = api.post("/validate/check", data={"serial": "HOTP1", "pass": PIN})

    assert_rejected(response)
    assert get_challenges(serial="HOTP1") == []


# --- containers -------------------------------------------------------------------------------------------------------

@pytest.fixture
def container_serial(hotp_token, challenge_response) -> str:
    """A smartphone container with HOTP1."""
    serial = init_container({"type": "smartphone"})["container_serial"]
    add_token_to_container(serial, "HOTP1")
    return serial


def test_triggering_a_challenge_does_not_set_the_last_authentication_of_the_container(api, container_serial):
    response = api.post("/validate/check", data={"user": "cornelius", "pass": PIN})

    assert_challenge(response)
    assert find_container_by_serial(container_serial).last_authentication is None


def test_right_answer_sets_the_last_authentication_of_the_container(api, container_serial, time_machine):
    transaction_id = trigger_challenge(api, {"user": "cornelius", "pass": PIN})
    time_machine.move_to(NOW + timedelta(minutes=1), tick=False)

    response = answer(api, transaction_id, hotp(0))

    assert_accepted(response)
    assert find_container_by_serial(container_serial).last_authentication == NOW + timedelta(minutes=1)
