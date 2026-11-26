# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""/validate/check with a user name: which user is meant, and whether the PIN and OTP value of its token match."""
from datetime import UTC, datetime

import pytest

from privacyidea.lib.config import SYSCONF, set_privacyidea_config
from privacyidea.lib.error import Error
from privacyidea.lib.token import get_one_token
from privacyidea.lib.user import User

from ...helpers.asserts import assert_accepted, assert_error, assert_rejected
from ...helpers.otp import hotp, totp
from ...helpers.records import last_audit_entry

PIN = "pin"


@pytest.fixture
def hotp_token(make_token, cornelius):
    """HOTP token of cornelius at counter 0, PIN "pin"."""
    return make_token(serial="HOTP1", pin=PIN, user=cornelius)


def test_correct_pin_and_otp_value_are_accepted(api, hotp_token):
    response = api.post("/validate/check", data={"user": "cornelius", "pass": PIN + hotp(0)})

    detail = assert_accepted(response)
    assert (detail["serial"], detail["type"], detail["otplen"]) == ("HOTP1", "hotp", 6)


def test_accepted_otp_value_moves_the_counter_past_it(api, hotp_token):
    api.post("/validate/check", data={"user": "cornelius", "pass": PIN + hotp(3)})

    assert get_one_token(serial="HOTP1").token.count == 4


def test_accepted_authentication_is_audited(api, hotp_token):
    api.post("/validate/check", data={"user": "cornelius", "pass": PIN + hotp(0)})

    entry = last_audit_entry()
    assert (entry.action, entry.success, entry.authentication, entry.serial, entry.token_type,
            entry.user, entry.realm, entry.resolver) == (
        "POST /validate/check", 1, "ACCEPT", "HOTP1", "hotp", "cornelius", "realm1", "resolver1")


def test_get_request_is_accepted_like_post(api, hotp_token):
    response = api.get("/validate/check", query_string={"user": "cornelius", "pass": PIN + hotp(0)})

    assert_accepted(response)


@pytest.mark.parametrize("password", [PIN + "000000", "wrong" + hotp(0), hotp(0), PIN], ids=[
    "wrong-otp-value", "wrong-pin", "otp-value-without-pin", "pin-without-otp-value"])
def test_wrong_password_is_rejected(api, hotp_token, password):
    response = api.post("/validate/check", data={"user": "cornelius", "pass": password})

    assert_rejected(response)


def test_rejected_authentication_is_audited(api, hotp_token):
    api.post("/validate/check", data={"user": "cornelius", "pass": PIN + "000000"})

    entry = last_audit_entry()
    assert (entry.action, entry.success, entry.authentication, entry.serial, entry.user, entry.realm) == (
        "POST /validate/check", 0, "REJECT", "HOTP1", "cornelius", "realm1")


def test_otp_value_used_before_is_rejected(api, hotp_token):
    api.post("/validate/check", data={"user": "cornelius", "pass": PIN + hotp(0)})

    response = api.post("/validate/check", data={"user": "cornelius", "pass": PIN + hotp(0)})

    assert_rejected(response)


def test_totp_value_of_the_current_time_step_is_accepted_once(api, make_token, cornelius, time_machine):
    now = datetime(2026, 11, 26, 12, 0, 10, tzinfo=UTC)
    time_machine.move_to(now, tick=False)
    make_token("totp", serial="TOTP1", pin=PIN, user=cornelius)

    first = api.post("/validate/check", data={"user": "cornelius", "pass": PIN + totp(now)})
    second = api.post("/validate/check", data={"user": "cornelius", "pass": PIN + totp(now)})

    assert_accepted(first)
    assert_rejected(second)


def test_user_without_token_is_rejected(api, realm1):
    response = api.post("/validate/check", data={"user": "usernotoken", "pass": "anything"})

    assert_rejected(response)


@pytest.mark.parametrize("parameters", [
    {"user": "nobody"},
    {"user": "nobody", "realm": "realm1"},
    {"user": "cornelius", "realm": "unknownrealm"},
], ids=["unknown-user-in-the-default-realm", "unknown-user-in-a-realm", "unknown-realm"])
def test_user_that_cannot_be_resolved_is_an_error(api, hotp_token, parameters):
    response = api.post("/validate/check", data={**parameters, "pass": PIN + hotp(0)})

    assert_error(response, 400, Error.USER)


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


@pytest.mark.parametrize("split_at_sign", [None, "1"], ids=["default", "on"])
def test_realm_after_the_at_sign_selects_the_realm(api, make_token, realm1, realm2, split_at_sign):
    if split_at_sign is not None:
        set_privacyidea_config(SYSCONF.SPLITATSIGN, split_at_sign)
    make_token(serial="REALM2", pin=PIN, user=User("cornelius", realm2))

    response = api.post("/validate/check", data={"user": "cornelius@realm2", "pass": PIN + hotp(0)})

    assert assert_accepted(response)["serial"] == "REALM2"


def test_without_split_at_sign_the_whole_name_is_the_login(api, make_token, realm1, realm2):
    set_privacyidea_config(SYSCONF.SPLITATSIGN, "0")
    make_token(serial="REALM2", pin=PIN, user=User("cornelius", realm2))

    response = api.post("/validate/check", data={"user": "cornelius@realm2", "pass": PIN + hotp(0)})

    assert_error(response, 400, Error.USER)


def test_url_encoded_at_sign_is_split_like_an_at_sign(api, make_token, realm1, realm2):
    make_token(serial="REALM2", pin=PIN, user=User("cornelius", realm2))

    response = api.post("/validate/check", data={"user": "cornelius%40realm2", "pass": PIN + hotp(0)})

    assert assert_accepted(response)["serial"] == "REALM2"
