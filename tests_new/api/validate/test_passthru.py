# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
/validate/check with the auth policy ``passthru``: a user without tokens authenticates with the password of the user
store.

Passthru to a RADIUS server is tested in the work area of the RADIUS integration.
"""
import pytest

from privacyidea.lib.conditional_access.authentication_event_types import AuthEventType
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policy import SCOPE
from privacyidea.lib.user import User

from ...helpers.asserts import assert_accepted, assert_rejected
from ...helpers.records import last_audit_entry, last_authentication_log_entry

pytestmark = pytest.mark.usefixtures("controlled_clock")

# The user passthru of testdata/passwords has no token
USERSTORE_PASSWORD = "pthru"


def check(api, password: str, **data):
    return api.post("/validate/check", data={"user": "passthru", "pass": password, **data})


@pytest.fixture
def passthru(make_policy, realm1):
    return make_policy(SCOPE.AUTH, {PolicyAction.PASSTHRU: "userstore"}, name="passthru")


def test_user_without_token_authenticates_with_the_userstore_password(api, passthru):
    response = check(api, USERSTORE_PASSWORD)

    assert_accepted(response)
    entry = last_audit_entry()
    assert (entry.success, entry.user, entry.policies) == (1, "passthru", "passthru")
    assert last_authentication_log_entry().event_type == AuthEventType.LOGIN_SUCCESS


def test_get_request_authenticates_with_the_userstore_password(api, passthru):
    response = api.get("/validate/check", query_string={"user": "passthru", "pass": USERSTORE_PASSWORD})

    assert_accepted(response)


def test_wrong_userstore_password_is_rejected(api, passthru):
    response = check(api, "wrong")

    assert_rejected(response)
    assert last_audit_entry().success == 0


def test_userstore_password_is_rejected_without_passthru(api, realm1):
    response = check(api, USERSTORE_PASSWORD)

    assert_rejected(response)


def test_user_with_a_token_does_not_authenticate_with_the_userstore_password(api, passthru, make_token, realm1):
    make_token("spass", serial="SPASS1", otpkey=None, pin="spass", user=User("passthru", realm1))

    response = check(api, USERSTORE_PASSWORD)

    assert_rejected(response)


def test_passthru_works_with_reset_all_tokens(api, passthru, make_policy):
    # The user has no token to reset, so both policies apply side by side
    make_policy(SCOPE.AUTH, {PolicyAction.RESETALLTOKENS: True})

    response = check(api, USERSTORE_PASSWORD)

    assert_accepted(response)


def test_passthru_is_accepted_with_a_tokentype_policy(api, passthru, make_policy):
    # Passthru uses no token, so there is no token type to refuse
    make_policy(SCOPE.AUTHZ, {PolicyAction.TOKENTYPE: "hotp"})

    response = check(api, USERSTORE_PASSWORD)

    assert_accepted(response)
