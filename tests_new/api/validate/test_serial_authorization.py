# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
/validate/check with ``otponly``: the OTP value alone authenticates by serial. privacyIDEA allows it only with the
session of an administrator who may list the token, or of the owner of the token. Every other request is refused
before the token is checked.

What otponly checks is tested in ``test_check_serial.py``.
"""
from datetime import timedelta

import jwt
import pytest
from sqlalchemy import select

from privacyidea.lib.auth import ROLE
from privacyidea.lib.error import Error
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policy import SCOPE
from privacyidea.lib.token import get_one_token
from privacyidea.lib.user import User
from privacyidea.models import AuthenticationLog, db

from ...helpers.asserts import assert_accepted, assert_error
from ...helpers.clock import NOW
from ...helpers.otp import PIN, hotp
from ...helpers.records import last_audit_entry

pytestmark = pytest.mark.usefixtures("controlled_clock")


def check_otp_only(client, serial: str = "OWNED", **headers):
    return client.post("/validate/check", data={"serial": serial, "otponly": "1", "pass": hotp(0)}, headers=headers)


def session_of(client) -> str:
    """The JWT a client fixture logged in with."""
    return client.environ_base["HTTP_PI_AUTHORIZATION"]


def assert_refused(response, serial: str = "OWNED") -> None:
    """Refused before the check: the value is not used, and the fail counter does not change."""
    assert_error(response, 403, Error.POLICY)
    token = get_one_token(serial=serial).token
    assert (token.failcount, token.count) == (0, 0)
    # Like the other refusals before the authentication, it is audited but not in the authentication log
    assert last_audit_entry().success == 0
    assert db.session.execute(select(AuthenticationLog).filter_by(endpoint="/validate/check")).scalars().all() == []


@pytest.fixture
def owned_token(make_token, realm1, realm2):
    """HOTP token OWNED of selfservice in realm1, at counter 0."""
    make_token(serial="OWNED", pin=PIN, user=User("selfservice", realm1))


# --- without a session ------------------------------------------------------------------------------------------------

def test_otponly_without_session_is_refused(api, owned_token):
    response = check_otp_only(api)

    assert_refused(response)


def test_otponly_with_an_invalid_session_is_refused(api, owned_token):
    response = check_otp_only(api, Authorization="not a session token")

    assert_refused(response)


def test_otponly_with_an_expired_session_is_refused(app, api, owned_token):
    expired = jwt.encode({"username": "testadmin", "realm": "", "role": ROLE.ADMIN,
                          "exp": NOW - timedelta(minutes=1)}, app.secret_key, algorithm="HS256")

    response = check_otp_only(api, Authorization=expired)

    assert_refused(response)


def test_otponly_with_an_api_key_is_refused(app, api, owned_token):
    # It names the owner, so only the role tells it from the session of the owner
    api_key = jwt.encode({"username": "selfservice", "realm": "realm1", "role": ROLE.VALIDATE,
                          "exp": NOW + timedelta(hours=1)}, app.secret_key, algorithm="HS256")

    response = check_otp_only(api, Authorization=api_key)

    assert_refused(response)


# --- administrator ----------------------------------------------------------------------------------------------------

# The WebUI sends the session in PI-Authorization, other clients in Authorization
@pytest.mark.parametrize("header", ["PI-Authorization", "Authorization"])
def test_otponly_is_accepted_for_an_admin_without_admin_policies(api, admin_api, owned_token, header):
    response = check_otp_only(api, **{header: session_of(admin_api)})

    assert_accepted(response)
    assert get_one_token(serial="OWNED").token.count == 1


def test_otponly_is_refused_for_an_admin_who_may_list_only_tokens_of_another_realm(admin_api, owned_token,
                                                                                   make_policy, realm2):
    make_policy(SCOPE.ADMIN, {PolicyAction.TOKENLIST: True}, realm=realm2)

    response = check_otp_only(admin_api)

    assert_refused(response)


def test_otponly_is_accepted_for_an_admin_who_may_list_tokens_of_the_token_realm(admin_api, owned_token,
                                                                                 make_policy, realm1, realm2):
    make_policy(SCOPE.ADMIN, {PolicyAction.TOKENLIST: True}, realm=realm2)
    make_policy(SCOPE.ADMIN, {PolicyAction.TOKENLIST: True}, realm=realm1)

    response = check_otp_only(admin_api)

    assert_accepted(response)
    assert get_one_token(serial="OWNED").token.count == 1


# --- user -------------------------------------------------------------------------------------------------------------

def test_otponly_is_accepted_for_the_owner(user_api, owned_token):
    response = check_otp_only(user_api)

    assert_accepted(response)
    assert get_one_token(serial="OWNED").token.count == 1


def test_otponly_is_refused_for_a_user_who_does_not_own_the_token(user_api, owned_token, make_token, cornelius):
    make_token(serial="OTHER", pin=PIN, user=cornelius)

    response = check_otp_only(user_api, serial="OTHER")

    assert_refused(response, serial="OTHER")


def test_otponly_is_refused_for_a_user_on_a_token_without_owner(user_api, owned_token, make_token):
    make_token(serial="UNASSIGNED", pin=PIN)

    response = check_otp_only(user_api, serial="UNASSIGNED")

    assert_refused(response, serial="UNASSIGNED")
