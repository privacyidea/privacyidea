# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""/validate/check with a user name: which user is meant, and whether the PIN and OTP value of its token match."""
from datetime import timedelta

import pytest

from privacyidea.lib.conditional_access.authentication_event_types import AuthEventReason, AuthEventType
from privacyidea.lib.config import SYSCONF, set_privacyidea_config
from privacyidea.lib.error import Error
from privacyidea.lib.resolver import save_resolver
from privacyidea.lib.token import get_one_token
from privacyidea.lib.user import User

from ...helpers.asserts import assert_accepted, assert_error, assert_rejected
from ...helpers.clock import NOW
from ...helpers.otp import PIN, hotp, totp
from ...helpers.records import authentication_log_reasons, last_audit_entry, last_authentication_log_entry

pytestmark = pytest.mark.usefixtures("controlled_clock")


def test_correct_pin_and_otp_value_are_accepted(api, hotp_token):
    response = api.post("/validate/check", data={"user": "cornelius", "pass": PIN + hotp(0)})

    detail = assert_accepted(response)
    assert (detail["serial"], detail["type"], detail["otplen"]) == ("HOTP1", "hotp", 6)


def test_accepted_otp_value_moves_the_counter_past_it(api, hotp_token):
    response = api.post("/validate/check", data={"user": "cornelius", "pass": PIN + hotp(3)})

    assert_accepted(response)
    assert get_one_token(serial="HOTP1").token.count == 4


def test_accepted_authentication_is_audited(api, hotp_token):
    response = api.post("/validate/check", data={"user": "cornelius", "pass": PIN + hotp(0)})

    assert_accepted(response)
    entry = last_audit_entry()
    assert (entry.action, entry.success, entry.authentication, entry.serial, entry.token_type,
            entry.user, entry.realm, entry.resolver) == (
        "POST /validate/check", 1, "ACCEPT", "HOTP1", "hotp", "cornelius", "realm1", "resolver1")


def test_accepted_authentication_is_in_the_authentication_log(api, hotp_token):
    response = api.post("/validate/check", data={"user": "cornelius", "pass": PIN + hotp(0)})

    assert_accepted(response)
    entry = last_authentication_log_entry()
    assert (entry.event_type, entry.serial, entry.username, entry.realm, authentication_log_reasons(entry)) == (
        AuthEventType.LOGIN_SUCCESS, "HOTP1", "cornelius", "realm1", set())


@pytest.mark.parametrize("password", [PIN + "000000", "wrong" + hotp(0), hotp(0), PIN], ids=[
    "wrong-otp-value", "wrong-pin", "otp-value-without-pin", "pin-without-otp-value"])
def test_wrong_password_is_rejected(api, hotp_token, password):
    response = api.post("/validate/check", data={"user": "cornelius", "pass": password})

    assert_rejected(response)


def test_rejected_authentication_is_audited(api, hotp_token):
    response = api.post("/validate/check", data={"user": "cornelius", "pass": PIN + "000000"})

    assert_rejected(response)
    entry = last_audit_entry()
    assert (entry.action, entry.success, entry.authentication, entry.serial, entry.user, entry.realm) == (
        "POST /validate/check", 0, "REJECT", "HOTP1", "cornelius", "realm1")


@pytest.mark.parametrize(("password", "event_type", "reasons"), [
    (PIN + "000000", AuthEventType.MFA_FAIL, {AuthEventReason.WRONG_OTP}),
    ("wrong" + hotp(0), AuthEventType.PIN_FAIL, set()),
], ids=["wrong-otp-value", "wrong-pin"])
def test_rejected_authentication_is_in_the_authentication_log(api, hotp_token, password, event_type, reasons):
    response = api.post("/validate/check", data={"user": "cornelius", "pass": password})

    assert_rejected(response)
    entry = last_authentication_log_entry()
    assert (entry.event_type, entry.serial, entry.username, entry.realm, authentication_log_reasons(entry)) == (
        event_type, "HOTP1", "cornelius", "realm1", reasons)


def test_wrong_pin_for_several_tokens_names_no_token_in_the_audit_but_all_in_the_authentication_log(
        api, make_token, cornelius):
    make_token(serial="A", pin="pinA", user=cornelius)
    make_token(serial="B", pin="pinB", user=cornelius)

    response = api.post("/validate/check", data={"user": "cornelius", "pass": "wrong" + hotp(0)})

    assert_rejected(response)
    # Oracle stores the empty serial as NULL
    assert last_audit_entry().serial in ("", None)
    entry = last_authentication_log_entry()
    assert (entry.event_type, set(entry.serial.split(","))) == (AuthEventType.PIN_FAIL, {"A", "B"})


def test_password_of_two_tokens_is_accepted_without_a_serial(api, hotp_token, make_token, cornelius):
    # The current behaviour. Whether a password that matches two tokens should be accepted is still open.
    make_token("spass", serial="SPASS1", otpkey=None, pin=PIN + hotp(0), user=cornelius)

    response = api.post("/validate/check", data={"user": "cornelius", "pass": PIN + hotp(0)})

    detail = assert_accepted(response)
    assert (detail.get("serial"), detail["type"]) == (None, "undetermined")


def test_otp_value_used_before_is_rejected(api, hotp_token):
    api.post("/validate/check", data={"user": "cornelius", "pass": PIN + hotp(0)})

    response = api.post("/validate/check", data={"user": "cornelius", "pass": PIN + hotp(0)})

    assert_rejected(response)


def test_totp_value_of_the_current_time_step_is_accepted_once(api, make_token, cornelius, time_machine):
    # Stopped inside one time step, so both requests fall into it
    moment = NOW + timedelta(seconds=10)
    time_machine.move_to(moment, tick=False)
    make_token("totp", serial="TOTP1", pin=PIN, user=cornelius)

    first = api.post("/validate/check", data={"user": "cornelius", "pass": PIN + totp(moment)})
    second = api.post("/validate/check", data={"user": "cornelius", "pass": PIN + totp(moment)})

    assert_accepted(first)
    assert_rejected(second)


def test_user_without_token_is_rejected(api, realm1):
    response = api.post("/validate/check", data={"user": "usernotoken", "pass": "anything"})

    assert_rejected(response)


@pytest.mark.parametrize("parameters", [
    {"user": "nobody"},
    {"user": "nobody", "realm": "realm1"},
    {"user": "cornelius", "realm": "unknownrealm"},
    {"user": "nobody", "serial": "HOTP1"},
], ids=["unknown-user-in-the-default-realm", "unknown-user-in-a-realm", "unknown-realm", "unknown-user-with-serial"])
def test_user_that_cannot_be_resolved_is_an_error(api, hotp_token, parameters):
    response = api.post("/validate/check", data={**parameters, "pass": PIN + hotp(0)})

    assert_error(response, 400, Error.USER)


def test_resolver_outside_the_realm_does_not_authenticate_the_user_of_the_realm(api, hotp_token, testdata):
    # The same users as resolver1, but not part of realm1
    save_resolver({"resolver": "outside", "type": "passwdresolver", "fileName": str(testdata / "passwords")})

    response = api.post("/validate/check", data={"user": "cornelius", "realm": "realm1", "resolver": "outside",
                                                 "pass": PIN + hotp(0)})

    assert_rejected(response)


@pytest.mark.allow_error_log
def test_unknown_resolver_is_an_error_and_logged(api, hotp_token, caplog):
    response = api.post("/validate/check", data={"user": "cornelius", "realm": "realm1",
                                                 "resolver": "unknownresolver", "pass": PIN + hotp(0)})

    assert_error(response, 400, Error.USER)
    assert [(record.name, record.levelname) for record in caplog.records if record.levelname == "ERROR"] == [
        ("privacyidea.lib.resolver", "ERROR")]


def test_user_without_realm_is_looked_up_in_the_default_realm(api, make_token, realm1, realm2):
    make_token(serial="REALM2", pin=PIN, user=User("cornelius", realm2))

    response = api.post("/validate/check", data={"user": "cornelius", "pass": PIN + hotp(0)})

    assert_rejected(response)


def test_realm_parameter_selects_the_realm(api, make_token, realm1, realm2):
    make_token(serial="REALM2", pin=PIN, user=User("cornelius", realm2))

    response = api.post("/validate/check", data={"user": "cornelius", "realm": realm2, "pass": PIN + hotp(0)})

    assert assert_accepted(response)["serial"] == "REALM2"


def test_realm_after_the_at_sign_selects_the_realm_by_default(api, make_token, realm1, realm2):
    make_token(serial="REALM2", pin=PIN, user=User("cornelius", realm2))

    response = api.post("/validate/check", data={"user": "cornelius@realm2", "pass": PIN + hotp(0)})

    assert assert_accepted(response)["serial"] == "REALM2"


def test_realm_after_the_at_sign_selects_the_realm_with_split_at_sign_on(api, make_token, realm1, realm2):
    set_privacyidea_config(SYSCONF.SPLITATSIGN, "1")
    make_token(serial="REALM2", pin=PIN, user=User("cornelius", realm2))

    response = api.post("/validate/check", data={"user": "cornelius@realm2", "pass": PIN + hotp(0)})

    assert assert_accepted(response)["serial"] == "REALM2"


def test_without_split_at_sign_the_whole_name_is_the_login(api, make_token, realm1, realm2):
    set_privacyidea_config(SYSCONF.SPLITATSIGN, "0")
    make_token(serial="REALM2", pin=PIN, user=User("cornelius", realm2))

    response = api.post("/validate/check", data={"user": "cornelius@realm2", "pass": PIN + hotp(0)})

    assert_error(response, 400, Error.USER)
