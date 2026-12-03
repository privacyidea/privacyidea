# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
/validate/check with event handlers: which tokens a handler acts on after a failed authentication, and how a request
mangler that sets a new login name moves the request to another realm.

The event handlers themselves are tested in the work area of the events.
"""
import logging

import pytest
from sqlalchemy import select

from privacyidea.lib.event import set_event
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policy import SCOPE
from privacyidea.lib.token import get_one_token
from privacyidea.lib.user import User
from privacyidea.models import Audit, db

from ...helpers.asserts import assert_accepted, assert_rejected
from ...helpers.otp import PIN

pytestmark = pytest.mark.usefixtures("controlled_clock")

# A second key, so the OTP values of two tokens differ
OTPKEY2 = "31323334353637383930313233343536373839AA"
EVENT_LOGGER = "pi-eventlogger-validate"


def check(api, **data):
    return api.post("/validate/check", data=data)


def is_active(serial: str) -> bool:
    return get_one_token(serial=serial).is_active()


@pytest.fixture
def two_challenged_tokens(make_token, cornelius, make_policy):
    """cornelius has the HOTP tokens CR1 and CR2 with the same PIN. The PIN triggers a challenge for both."""
    make_token(serial="CR1", pin=PIN, user=cornelius)
    make_token(serial="CR2", otpkey=OTPKEY2, pin=PIN, user=cornelius)
    make_policy(SCOPE.AUTH, {PolicyAction.CHALLENGERESPONSE: "hotp"})


def wrong_answer_to_both_challenges(api):
    transaction_id = check(api, user="cornelius", **{"pass": PIN}).get_json()["detail"]["transaction_id"]
    return check(api, user="cornelius", transaction_id=transaction_id, **{"pass": "000000"})


# --- the tokens a handler acts on -------------------------------------------------------------------------------------

@pytest.fixture
def disable_on_reject(clean_db):
    set_event("disable_on_reject", event=["validate_check"], handlermodule="Token", action="disable",
              conditions={"result_authentication": "REJECT"})


def test_token_handler_acts_on_no_token_for_a_wrong_answer_to_several_challenges(api, two_challenged_tokens,
                                                                                 disable_on_reject):
    # The answer belongs to none of the tokens, though the audit entry names both
    response = wrong_answer_to_both_challenges(api)

    assert_rejected(response)
    assert (is_active("CR1"), is_active("CR2")) == (True, True)


def test_token_handler_acts_on_the_token_of_a_wrong_value_by_serial(api, two_challenged_tokens, disable_on_reject):
    response = check(api, serial="CR1", **{"pass": PIN + "000000"})

    assert_rejected(response)
    assert (is_active("CR1"), is_active("CR2")) == (False, True)


def test_logging_handler_names_all_tokens_of_the_user_for_a_wrong_answer_to_several_challenges(
        api, two_challenged_tokens, make_token, cornelius, caplog):
    # The answer belongs to none of the tokens, so the handler names the tokens of the user, also one that was not
    # challenged, like the UserNotification handler
    make_token(serial="NOT_CHALLENGED", pin="other", user=cornelius)
    set_event("log_reject", event=["validate_check"], handlermodule="Logging", action="logging",
              conditions={"result_authentication": "REJECT"},
              options={"name": EVENT_LOGGER, "message": "serial={serial}"})

    with caplog.at_level(logging.INFO, logger=EVENT_LOGGER):
        response = wrong_answer_to_both_challenges(api)

    assert_rejected(response)
    messages = [record.getMessage() for record in caplog.records if record.name == EVENT_LOGGER]
    assert [set(message.removeprefix("serial=").split(",")) for message in messages] == [
        {"CR1", "CR2", "NOT_CHALLENGED"}]


def test_notification_handler_checks_its_condition_for_an_unknown_user_accepted_by_pass_on_no_user(
        api, realm1, make_policy):
    make_policy(SCOPE.AUTH, {PolicyAction.PASSONNOUSER: True})
    set_event("notify", event=["validate_check"], handlermodule="UserNotification", action="sendmail",
              conditions={"token_locked": True})

    response = check(api, user="doesNotExist", **{"pass": "any"})

    assert_accepted(response)
    # A handler that fails only writes an audit entry of its own. The condition is not met, so there is none.
    assert [entry.action for entry in db.session.execute(select(Audit)).scalars()] == ["POST /validate/check"]


# --- request mangler with reset_user ----------------------------------------------------------------------------------

@pytest.fixture
def token_in_each_realm(make_token, realm1, realm2):
    """cornelius has R1 (PIN "pin1") in realm1 and R2 (PIN "pin2") in realm2. realm1 is the default realm."""
    make_token("spass", serial="R1", otpkey=None, pin="pin1", user=User("cornelius", realm1))
    make_token("spass", serial="R2", otpkey=None, pin="pin2", user=User("cornelius", realm2))


@pytest.fixture
def mangle_user(clean_db):
    """A request mangler with reset_user that sets the parameter user of /validate/check."""
    def mangle(value: str) -> None:
        set_event("mangle_user", event=["validate_check"], handlermodule="RequestMangler", action="set",
                  position="pre", conditions={},
                  options={"parameter": "user", "value": value, "reset_user": "1"})
    return mangle


def test_mangled_login_name_with_realm_authenticates_in_that_realm(api, token_in_each_realm, mangle_user):
    mangle_user("cornelius@realm2")

    response = check(api, user="hans", **{"pass": "pin2"})

    assert assert_accepted(response)["serial"] == "R2"


def test_mangled_login_name_with_realm_no_longer_authenticates_in_the_default_realm(api, token_in_each_realm,
                                                                                    mangle_user):
    mangle_user("cornelius@realm2")

    response = check(api, user="hans", **{"pass": "pin1"})

    assert_rejected(response)


def test_realm_parameter_wins_over_the_realm_of_the_mangled_login_name(api, token_in_each_realm, mangle_user):
    mangle_user("cornelius@realm2")

    response = check(api, user="hans", realm="realm1", **{"pass": "pin1"})

    assert assert_accepted(response)["serial"] == "R1"


@pytest.mark.parametrize(("realm", "password", "serial"), [({"realm": "realm2"}, "pin2", "R2"), ({}, "pin1", "R1")],
                         ids=["realm-parameter", "default-realm"])
def test_mangled_login_name_without_realm_stays_in_the_realm_of_the_request(api, token_in_each_realm, mangle_user,
                                                                           realm, password, serial):
    mangle_user("cornelius")

    response = check(api, user="hans", **realm, **{"pass": password})

    assert assert_accepted(response)["serial"] == serial
