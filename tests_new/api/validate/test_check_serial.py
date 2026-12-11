# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
/validate/check with a serial: the token is named directly instead of through its owner.

Who may send ``otponly`` is tested in ``test_serial_authorization.py``.
"""
import pytest

from privacyidea.lib.conditional_access.authentication_event_types import AuthEventType
from privacyidea.lib.error import Error
from privacyidea.lib.token import get_one_token
from privacyidea.lib.user import User

from ...helpers.asserts import assert_accepted, assert_error, assert_rejected
from ...helpers.otp import PIN, hotp
from ...helpers.records import authentication_log_reasons, last_audit_entry, last_authentication_log_entry


def test_serial_with_pin_and_otp_value_is_accepted(api, hotp_token):
    response = api.post("/validate/check", data={"serial": "HOTP1", "pass": PIN + hotp(0)})

    detail = assert_accepted(response)
    assert (detail["serial"], detail["type"]) == ("HOTP1", "hotp")


def test_token_without_owner_is_accepted_by_serial(api, make_token):
    make_token(serial="NOOWNER", pin=PIN)

    response = api.post("/validate/check", data={"serial": "NOOWNER", "pass": PIN + hotp(0)})

    assert_accepted(response)


def test_authentication_by_serial_is_audited_with_the_owner(api, hotp_token):
    response = api.post("/validate/check", data={"serial": "HOTP1", "pass": PIN + hotp(0)})

    assert_accepted(response)
    entry = last_audit_entry()
    assert (entry.success, entry.authentication, entry.serial, entry.user, entry.realm) == (
        1, "ACCEPT", "HOTP1", "cornelius", "realm1")


def test_authentication_by_serial_is_in_the_authentication_log_with_the_owner(api, hotp_token):
    response = api.post("/validate/check", data={"serial": "HOTP1", "pass": PIN + hotp(0)})

    assert_accepted(response)
    entry = last_authentication_log_entry()
    assert (entry.event_type, entry.serial, entry.username, entry.realm, authentication_log_reasons(entry)) == (
        AuthEventType.LOGIN_SUCCESS, "HOTP1", "cornelius", "realm1", set())


@pytest.mark.parametrize("password", [PIN + "000000", "wrong" + hotp(0)], ids=["wrong-otp-value", "wrong-pin"])
def test_wrong_password_for_a_serial_is_rejected(api, make_token, password):
    make_token(serial="HOTP1", pin=PIN)

    response = api.post("/validate/check", data={"serial": "HOTP1", "pass": password})

    assert_rejected(response)


def test_otp_value_used_before_is_rejected_by_serial(api, make_token):
    make_token(serial="HOTP1", pin=PIN)
    api.post("/validate/check", data={"serial": "HOTP1", "pass": PIN + hotp(0)})

    response = api.post("/validate/check", data={"serial": "HOTP1", "pass": PIN + hotp(0)})

    assert_rejected(response)


def test_unknown_serial_is_an_error(api, make_token):
    make_token(serial="HOTP1", pin=PIN)

    response = api.post("/validate/check", data={"serial": "UNKNOWN", "pass": PIN + hotp(0)})

    assert_error(response, 404, Error.RESOURCE_NOT_FOUND)


def test_user_and_serial_of_the_users_token_are_accepted(api, hotp_token):
    response = api.post("/validate/check", data={"user": "cornelius", "serial": "HOTP1", "pass": PIN + hotp(0)})

    assert_accepted(response)


def test_user_and_serial_of_a_token_without_owner_is_an_error(api, make_token, realm1):
    make_token(serial="HOTP1", pin=PIN)

    response = api.post("/validate/check", data={"user": "cornelius", "serial": "HOTP1", "pass": PIN + hotp(0)})

    assert_error(response, 400, Error.PARAMETER)
    assert get_one_token(serial="HOTP1").token.count == 0


@pytest.mark.parametrize(("login", "realm"), [("cornelius", "realm2"), ("selfservice", "realm1")],
                         ids=["same-login-in-another-realm", "another-user"])
def test_user_and_serial_of_a_token_of_another_user_is_an_error(api, make_token, realm1, realm2, login, realm):
    make_token(serial="HOTP1", pin=PIN, user=User(login, realm))

    response = api.post("/validate/check", data={"user": "cornelius", "serial": "HOTP1", "pass": PIN + hotp(0)})

    assert_error(response, 400, Error.PARAMETER)
    assert get_one_token(serial="HOTP1").token.count == 0


def test_otponly_accepts_the_otp_value_without_pin(admin_api, make_token):
    make_token(serial="HOTP1", pin=PIN)

    response = admin_api.post("/validate/check", data={"serial": "HOTP1", "otponly": "1", "pass": hotp(0)})

    assert_accepted(response)


def test_otponly_rejects_pin_and_otp_value(admin_api, make_token):
    make_token(serial="HOTP1", pin=PIN)

    response = admin_api.post("/validate/check", data={"serial": "HOTP1", "otponly": "1", "pass": PIN + hotp(0)})

    assert_rejected(response)


def test_otponly_accepts_a_registration_code_once(admin_api, make_token):
    # Digits only, so the percent-decoding of request values cannot change the code
    token = make_token("registration", serial="REG1", otpkey=None, **{"registration.contents": "-cs"})
    code = token.get_init_detail()["registrationcode"]

    response = admin_api.post("/validate/check", data={"serial": "REG1", "otponly": "1", "pass": code})

    assert_accepted(response)
    # A registration token deletes itself after its one successful use
    assert get_one_token(serial="REG1", silent_fail=True) is None
