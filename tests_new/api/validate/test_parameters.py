# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""/validate/check: how the request parameters are read and which combinations are refused."""
import pytest

from privacyidea.lib.error import Error
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policy import SCOPE
from privacyidea.lib.user import User

from ...helpers.asserts import assert_accepted, assert_error, assert_rejected
from ...helpers.otp import PIN, hotp


def test_get_request_is_accepted_like_post(api, hotp_token):
    response = api.get("/validate/check", query_string={"user": "cornelius", "pass": PIN + hotp(0)})

    assert_accepted(response)


def test_json_body_is_accepted_like_a_form(api, hotp_token):
    response = api.post("/validate/check", json={"user": "cornelius", "pass": PIN + hotp(0)})

    assert_accepted(response)


@pytest.mark.parametrize("parameters", [{}, {"user": ""}, {"serial": ""}], ids=["none", "empty-user", "empty-serial"])
def test_request_without_user_or_serial_is_an_error(api, hotp_token, parameters):
    response = api.post("/validate/check", data={**parameters, "pass": PIN + hotp(0)})

    assert_error(response, 400, Error.PARAMETER)


@pytest.mark.parametrize("parameters", [{"user": "h%h"}, {"serial": "*"}], ids=["user", "serial"])
def test_invalid_characters_are_an_error(api, hotp_token, parameters):
    response = api.post("/validate/check", data={**parameters, "pass": PIN + hotp(0)})

    assert_error(response, 400, Error.PARAMETER)


@pytest.mark.parametrize("parameters", [{"user": "cornelius"}, {"serial": "NOPIN"}], ids=["user", "serial"])
def test_empty_password_is_rejected_for_a_token_without_pin(api, make_token, cornelius, parameters):
    make_token(serial="NOPIN", user=cornelius)

    response = api.post("/validate/check", data={**parameters, "pass": ""})

    assert_rejected(response)


@pytest.mark.xfail(strict=True, raises=TypeError,
                   reason="Bug: without 'pass', split_pin_pass gets None and the request ends in a server error")
@pytest.mark.parametrize("parameters", [{"user": "cornelius"}, {"serial": "HOTP1"}], ids=["user", "serial"])
def test_missing_password_is_rejected(api, hotp_token, parameters):
    response = api.post("/validate/check", data=parameters)

    assert_rejected(response)


def test_url_encoded_at_sign_is_split_like_an_at_sign(api, make_token, realm1, realm2):
    make_token(serial="REALM2", pin=PIN, user=User("cornelius", realm2))

    response = api.post("/validate/check", data={"user": "cornelius%40realm2", "pass": PIN + hotp(0)})

    assert assert_accepted(response)["serial"] == "REALM2"


@pytest.mark.parametrize("name", ["transaction_id", "state"])
def test_challenge_is_answered_with_transaction_id_or_its_alias_state(api, hotp_token, make_policy, name):
    make_policy(SCOPE.AUTH, {PolicyAction.CHALLENGERESPONSE: "hotp"})
    challenge = api.post("/validate/check", data={"user": "cornelius", "pass": PIN}).get_json()["detail"]

    response = api.post("/validate/check", data={"user": "cornelius", name: challenge["transaction_id"],
                                                 "pass": hotp(0)})

    assert_accepted(response)
