# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
/validate/check with the auth and authz policies that decide whether a user may log in and in which realm: pass on
no user or no token, auth cache, disabled token types, allowed token types, authorized, last auth, API key and
set_realm.

The limits ``auth_max_success`` and ``auth_max_fail`` are tested in ``test_auth_limits.py``, the challenge text and
the challenge response policies in ``test_challenge_response.py``.
"""
import logging
from datetime import timedelta

import jwt
import pytest
from sqlalchemy import select

from privacyidea.lib.auth import ROLE
from privacyidea.lib.challenge import get_challenges
from privacyidea.lib.conditional_access.authentication_event_types import AuthEventReason, AuthEventType
from privacyidea.lib.crypto import verify_auth_cache_entry
from privacyidea.lib.error import Error
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policy import SCOPE
from privacyidea.lib.realm import set_realm
from privacyidea.lib.resolver import save_resolver
from privacyidea.lib.token import init_token
from privacyidea.lib.user import User
from privacyidea.models import AuthCache, AuthenticationLog, NodeName, db

from ...helpers.asserts import assert_accepted, assert_error, assert_rejected
from ...helpers.clock import NOW
from ...helpers.otp import PIN, SPASS_PIN, USERSTORE_PASSWORD, hotp
from ...helpers.records import authentication_log_reasons, last_audit_entry, last_authentication_log_entry

pytestmark = pytest.mark.usefixtures("controlled_clock")


def check(api, data: dict, **kwargs):
    return api.post("/validate/check", data=data, **kwargs)


def cached_otp_values(otp_values: list[str]) -> list[str]:
    """The values of ``otp_values`` that the auth cache holds for cornelius. The cache stores peppered hashes."""
    entries = db.session.execute(select(AuthCache).filter_by(username="cornelius", realm="realm1")).scalars().all()
    return [otp for otp in otp_values
            if any(verify_auth_cache_entry(entry.authentication, entry.username, entry.realm, entry.resolver, otp)
                   for entry in entries)]


# --- passOnNoUser and passOnNoToken -----------------------------------------------------------------------------------

@pytest.fixture
def pass_on_no_user_and_no_token(make_policy):
    make_policy(SCOPE.AUTH, {PolicyAction.PASSONNOTOKEN: True, PolicyAction.PASSONNOUSER: True}, name="pass_no")


def test_unknown_user_is_accepted_with_pass_on_no_user(api, realm1, pass_on_no_user_and_no_token):
    response = check(api, {"user": "doesNotExist", "pass": "any"})

    assert_accepted(response)
    entry = last_audit_entry()
    assert (entry.success, entry.user, entry.policies) == (1, "doesNotExist", "pass_no")


def test_user_without_token_is_accepted_with_pass_on_no_token(api, realm1, pass_on_no_user_and_no_token):
    response = check(api, {"user": "usernotoken", "pass": "any"})

    assert_accepted(response)
    entry = last_audit_entry()
    assert (entry.success, entry.user, entry.policies) == (1, "usernotoken", "pass_no")


def test_user_with_a_token_still_needs_it_with_pass_on_no_user_and_no_token(api, spass_token,
                                                                          pass_on_no_user_and_no_token):
    response = check(api, {"user": "cornelius", "pass": SPASS_PIN})

    assert assert_accepted(response)["serial"] == "SPASS1"


def test_user_with_a_token_and_a_wrong_pin_is_rejected_with_pass_on_no_user_and_no_token(
        api, spass_token, pass_on_no_user_and_no_token):
    response = check(api, {"user": "cornelius", "pass": "wrong"})

    assert_rejected(response)
    assert last_authentication_log_entry().event_type == AuthEventType.PIN_FAIL


def test_pass_on_no_user_of_a_realm_accepts_an_unknown_user_of_that_realm(api, realm1, make_policy):
    make_policy(SCOPE.AUTH, {PolicyAction.RESETALLTOKENS: True, PolicyAction.PASSONNOUSER: True,
                             PolicyAction.PASSONNOTOKEN: True, PolicyAction.OTPPIN: "none"},
                name="realm_pass", realm=realm1)

    response = check(api, {"user": "MisterX", "realm": realm1, "pass": "secret"})

    assert_accepted(response)
    assert last_audit_entry().policies == "realm_pass"


# --- auth cache -------------------------------------------------------------------------------------------------------

@pytest.fixture
def auth_cache(make_policy):
    make_policy(SCOPE.AUTH, {PolicyAction.AUTH_CACHE: "4m"})


def test_auth_cache_keeps_a_successful_otp_value(api, hotp_token, auth_cache):
    response = check(api, {"user": "cornelius", "pass": PIN + hotp(0)})

    assert_accepted(response)
    assert cached_otp_values([PIN + hotp(0)]) == [PIN + hotp(0)]


def test_auth_cache_accepts_the_same_otp_value_again(api, hotp_token, auth_cache):
    check(api, {"user": "cornelius", "pass": PIN + hotp(0)})

    response = check(api, {"user": "cornelius", "pass": PIN + hotp(0)})

    assert_accepted(response)
    assert last_authentication_log_entry().event_type == AuthEventType.LOGIN_SUCCESS


def test_without_auth_cache_the_same_otp_value_is_rejected(api, hotp_token):
    check(api, {"user": "cornelius", "pass": PIN + hotp(0)})

    response = check(api, {"user": "cornelius", "pass": PIN + hotp(0)})

    assert_rejected(response)
    entry = last_authentication_log_entry()
    assert (entry.event_type, authentication_log_reasons(entry)) == (
        AuthEventType.MFA_FAIL, {AuthEventReason.WRONG_OTP})


def test_without_auth_cache_nothing_is_cached(api, hotp_token):
    response = check(api, {"user": "cornelius", "pass": PIN + hotp(0)})

    assert_accepted(response)
    assert db.session.execute(select(AuthCache)).scalars().all() == []


# --- otppin -----------------------------------------------------------------------------------------------------------

@pytest.fixture
def passthru_token(make_token, realm1):
    """HOTP token P1 with PIN of the user passthru, whose user store password is USERSTORE_PASSWORD."""
    make_token(serial="P1", pin=PIN, user=User("passthru", realm1))


@pytest.mark.parametrize(("otppin", "password"), [("userstore", USERSTORE_PASSWORD), ("none", ""), ("tokenpin", PIN)])
def test_otppin_decides_what_comes_before_the_otp_value(api, passthru_token, make_policy, otppin, password):
    make_policy(SCOPE.AUTH, {PolicyAction.OTPPIN: otppin})

    response = check(api, {"user": "passthru", "pass": password + hotp(0)})

    assert_accepted(response)


@pytest.mark.parametrize(("otppin", "event_type"), [("userstore", AuthEventType.PASSWORD_FAIL),
                                                    ("none", AuthEventType.PIN_FAIL)])
def test_token_pin_is_rejected_when_otppin_asks_for_something_else(api, passthru_token, make_policy, otppin,
                                                                    event_type):
    make_policy(SCOPE.AUTH, {PolicyAction.OTPPIN: otppin})

    response = check(api, {"user": "passthru", "pass": PIN + hotp(0)})

    assert_rejected(response)
    assert last_authentication_log_entry().event_type == event_type


# --- disabled_token_types ---------------------------------------------------------------------------------------------

def test_token_of_a_disabled_type_is_rejected(api, spass_token, make_policy):
    make_policy(SCOPE.AUTH, {PolicyAction.DISABLED_TOKEN_TYPES: "spass hotp"})

    response = check(api, {"user": "cornelius", "pass": SPASS_PIN})

    assert_rejected(response)


def test_token_of_a_disabled_type_triggers_no_challenge(api, hotp_token, make_policy):
    make_policy(SCOPE.AUTH, {PolicyAction.CHALLENGERESPONSE: "hotp"})
    make_policy(SCOPE.AUTH, {PolicyAction.DISABLED_TOKEN_TYPES: "spass hotp"})

    response = check(api, {"user": "cornelius", "pass": PIN})

    assert "transaction_id" not in assert_rejected(response)
    assert get_challenges(serial="HOTP1") == []


# --- tokentype --------------------------------------------------------------------------------------------------------

@pytest.fixture
def only_hotp(make_policy):
    make_policy(SCOPE.AUTHZ, {PolicyAction.TOKENTYPE: "hotp"})


def test_token_of_a_type_the_tokentype_policy_does_not_allow_is_refused(api, spass_token, only_hotp):
    response = check(api, {"user": "cornelius", "pass": SPASS_PIN})

    assert_error(response, 403, Error.POLICY)
    assert response.get_json()["detail"] is None
    entry = last_authentication_log_entry()
    assert (entry.event_type, entry.serial, authentication_log_reasons(entry)) == (
        AuthEventType.NOT_AUTHORIZED, "SPASS1", {AuthEventReason.TOKENTYPE_NOT_ALLOWED})


@pytest.mark.xfail(strict=True, reason="Bug: an accepted challenge answer has no detail.type, so check_tokentype "
                                       "does not check it (dev/test-suite-findings.md)")
def test_answer_to_a_triggered_challenge_of_a_type_the_tokentype_policy_does_not_allow_is_refused(
        api, admin_api, hotp_token, make_policy):
    make_policy(SCOPE.AUTHZ, {PolicyAction.TOKENTYPE: "totp"})
    transaction_id = admin_api.post("/validate/triggerchallenge",
                                    data={"user": "cornelius"}).get_json()["detail"]["transaction_id"]

    response = check(api, {"user": "cornelius", "transaction_id": transaction_id, "pass": hotp(0)})

    assert_error(response, 403, Error.POLICY)


@pytest.mark.xfail(strict=True, reason="Bug: a password of two tokens gives no detail.serial, so check_serial does "
                                       "not check it (dev/test-suite-findings.md)")
def test_password_of_two_tokens_is_refused_when_the_serial_policy_allows_neither(api, hotp_token, make_token,
                                                                                 make_policy, cornelius):
    make_token("spass", serial="SPASS1", otpkey=None, pin=PIN + hotp(0), user=cornelius)
    make_policy(SCOPE.AUTHZ, {PolicyAction.SERIAL: "OTHER.*"})

    response = check(api, {"user": "cornelius", "pass": PIN + hotp(0)})

    assert_error(response, 403, Error.POLICY)


# --- authorized with a tokeninfo condition ----------------------------------------------------------------------------

@pytest.fixture
def software_and_hardware_token(clean_db, cornelius):
    """cornelius has the simple pass tokens SOFT (PIN "software") and HARD (PIN "hardware"), marked by tokenkind."""
    for serial, kind in [("SOFT", "software"), ("HARD", "hardware")]:
        init_token({"type": "spass", "serial": serial, "pin": kind}, user=cornelius, tokenkind=kind)


@pytest.fixture
def grant_only_hardware(make_policy):
    """Access is denied, unless a policy of higher priority grants it for hardware tokens."""
    def make(condition_active: bool) -> None:
        make_policy(SCOPE.AUTHZ, {PolicyAction.AUTHORIZED: "deny_access"}, priority=100)
        make_policy(SCOPE.AUTHZ, {PolicyAction.AUTHORIZED: "grant_access"}, priority=1,
                    conditions=[("tokeninfo", "tokenkind", "equals", "hardware", condition_active)])
    return make


def test_grant_access_with_an_inactive_condition_applies_to_every_token(api, software_and_hardware_token,
                                                                        grant_only_hardware):
    grant_only_hardware(condition_active=False)

    response = check(api, {"user": "cornelius", "pass": "software"})

    assert assert_accepted(response)["serial"] == "SOFT"


def test_grant_access_with_a_tokeninfo_condition_denies_other_tokens(api, software_and_hardware_token,
                                                                     grant_only_hardware):
    grant_only_hardware(condition_active=True)

    response = check(api, {"user": "cornelius", "pass": "software"})

    assert_error(response, 400, Error.VALIDATE)


def test_grant_access_with_a_tokeninfo_condition_accepts_a_matching_token(api, software_and_hardware_token,
                                                                          grant_only_hardware):
    grant_only_hardware(condition_active=True)

    response = check(api, {"user": "cornelius", "pass": "hardware"})

    assert assert_accepted(response)["serial"] == "HARD"


@pytest.mark.allow_error_log
def test_tokeninfo_condition_without_a_token_raises_an_error_by_default(api, software_and_hardware_token,
                                                                        grant_only_hardware, caplog):
    # A wrong password names no token, so the condition has no data. Its default for missing data is raise_error.
    grant_only_hardware(condition_active=True)

    response = check(api, {"user": "cornelius", "pass": "wrong"})

    assert_error(response, 403, Error.POLICY)
    assert "privacyidea.lib.policies.conditions" in {
        record.name for record in caplog.get_records("call") if record.levelno == logging.ERROR}


# --- policies of the token owner for a request by serial --------------------------------------------------------------

@pytest.fixture
def owner_and_other_realm_policy(make_policy, realm1, realm2):
    """A policy for realm1, the realm of the owner of HOTP1, and a different one for realm2."""
    def make(scope: str, owner_action: dict, other_action: dict | None = None) -> None:
        make_policy(scope, owner_action, realm=realm1)
        if other_action:
            make_policy(scope, other_action, realm=realm2)
    return make


def test_last_auth_of_the_owner_realm_refuses_a_serial_check(api, hotp_token, owner_and_other_realm_policy,
                                                             time_machine):
    owner_and_other_realm_policy(SCOPE.AUTHZ, {PolicyAction.LASTAUTH: "2d"}, {PolicyAction.LASTAUTH: "10d"})
    check(api, {"user": "cornelius", "pass": PIN + hotp(0)})
    time_machine.move_to(NOW + timedelta(days=3))

    response = check(api, {"serial": "HOTP1", "pass": PIN + hotp(1)})

    assert_rejected(response)
    entry = last_authentication_log_entry()
    assert (entry.event_type, authentication_log_reasons(entry)) == (
        AuthEventType.NOT_AUTHORIZED, {AuthEventReason.LAST_AUTH_TOO_OLD})


def test_last_auth_of_the_owner_realm_accepts_a_recent_one(api, hotp_token, owner_and_other_realm_policy,
                                                           time_machine):
    owner_and_other_realm_policy(SCOPE.AUTHZ, {PolicyAction.LASTAUTH: "2d"}, {PolicyAction.LASTAUTH: "10d"})
    check(api, {"user": "cornelius", "pass": PIN + hotp(0)})
    time_machine.move_to(NOW + timedelta(days=1))

    response = check(api, {"serial": "HOTP1", "pass": PIN + hotp(1)})

    assert_accepted(response)


def test_disabled_token_types_of_another_realm_do_not_block_a_serial_check(api, hotp_token, make_policy, realm2):
    make_policy(SCOPE.AUTH, {PolicyAction.DISABLED_TOKEN_TYPES: "hotp"}, realm=realm2)

    response = check(api, {"serial": "HOTP1", "pass": PIN + hotp(0)})

    assert_accepted(response)


def test_disabled_token_types_of_the_owner_realm_block_a_serial_check(api, hotp_token, make_policy, realm1):
    make_policy(SCOPE.AUTH, {PolicyAction.DISABLED_TOKEN_TYPES: "hotp"}, realm=realm1)

    response = check(api, {"serial": "HOTP1", "pass": PIN + hotp(0)})

    assert_rejected(response)


def test_api_key_of_another_realm_does_not_refuse_a_serial_check(api, hotp_token, make_policy, realm2):
    make_policy(SCOPE.AUTHZ, {PolicyAction.APIKEY: True}, realm=realm2)

    response = check(api, {"serial": "HOTP1", "pass": PIN + hotp(0)})

    assert_accepted(response)


def test_api_key_of_the_owner_realm_refuses_a_serial_check_without_key(api, hotp_token, make_policy, realm1):
    make_policy(SCOPE.AUTHZ, {PolicyAction.APIKEY: True}, realm=realm1)

    response = check(api, {"serial": "HOTP1", "pass": PIN + hotp(0)})

    assert_error(response, 403, Error.POLICY)
    # Refused before the authentication, like a request with a user
    assert db.session.execute(select(AuthenticationLog)).scalars().all() == []


def test_api_key_of_the_owner_realm_accepts_a_serial_check_with_key(app, api, hotp_token, make_policy, realm1):
    make_policy(SCOPE.AUTHZ, {PolicyAction.APIKEY: True}, realm=realm1)
    api_key = jwt.encode({"role": ROLE.VALIDATE, "exp": NOW + timedelta(hours=1)}, app.secret_key)

    response = check(api, {"serial": "HOTP1", "pass": PIN + hotp(0)}, headers={"Authorization": api_key})

    assert_accepted(response)


# --- set_realm --------------------------------------------------------------------------------------------------------

@pytest.fixture
def realm3(realm1, testdata) -> str:
    """A realm with its own resolver on ``testdata/passwd``. Its user corny is not in realm1."""
    save_resolver({"resolver": "resolver3", "type": "passwdresolver", "fileName": str(testdata / "passwd")})
    set_realm("realm3", [{"name": "resolver3"}])
    return "realm3"


@pytest.fixture
def corny_and_hans(make_token, realm1, realm3):
    """corny of realm3 has CORNY (PIN "test"), hans of realm1 has HANS (PIN "test1234")."""
    make_token("spass", serial="CORNY", otpkey=None, pin="test", user=User("corny", realm3))
    make_token("spass", serial="HANS", otpkey=None, pin="test1234", user=User("hans", realm1))


@pytest.mark.parametrize("realm", [None, "realm1", "random"], ids=["no-realm", "other-realm", "unknown-realm"])
def test_set_realm_replaces_the_realm_of_the_request(api, corny_and_hans, make_policy, realm):
    make_policy(SCOPE.AUTH, {PolicyAction.SET_REALM: "realm3"})
    data = {"user": "corny", "pass": "test"}
    if realm:
        data["realm"] = realm

    response = check(api, data)

    assert assert_accepted(response)["serial"] == "CORNY"
    assert last_audit_entry().realm == "realm3"


def test_set_realm_takes_precedence_over_mangle_and_setrealm(api, corny_and_hans, make_policy):
    make_policy(SCOPE.AUTH, {PolicyAction.SET_REALM: "realm3"})
    make_policy(SCOPE.AUTH, {PolicyAction.MANGLE: "realm/.*/mangledRealm/"})
    make_policy(SCOPE.AUTHZ, {PolicyAction.SETREALM: "setrealm"})

    response = check(api, {"user": "corny", "realm": "realm1", "pass": "test"})

    assert assert_accepted(response)["serial"] == "CORNY"


@pytest.fixture
def nodes(clean_db):
    db.session.add_all([NodeName(id="8e4272a9-9037-40df-8aa3-976e4a04b5a9", name="Node1"),
                        NodeName(id="d1d7fde6-330f-4c12-88f3-58a1752594bf", name="Node2")])
    db.session.commit()


# Each case: the condition of the set_realm policy, the request that meets it and the request that does not
SET_REALM_CONDITIONS = {
    "client-ip": ({"client": "6.7.8.9"}, {"environ_base": {"REMOTE_ADDR": "6.7.8.9"}},
                  {"environ_base": {"REMOTE_ADDR": "1.2.3.4"}}),
    "user-agent": ({"user_agents": "privacyIDEA-Keycloak"}, {"headers": {"User-Agent": "privacyIDEA-Keycloak"}},
                   {"headers": {"User-Agent": "PAM"}}),
    "user": ({"user": "corny"}, {}, {}),
}


@pytest.mark.parametrize("condition", SET_REALM_CONDITIONS)
def test_set_realm_with_a_condition_applies_to_a_matching_request(api, corny_and_hans, make_policy, condition):
    policy_condition, matching_request, _other_request = SET_REALM_CONDITIONS[condition]
    make_policy(SCOPE.AUTH, {PolicyAction.SET_REALM: "realm3"}, **policy_condition)

    response = check(api, {"user": "corny", "pass": "test"}, **matching_request)

    assert assert_accepted(response)["serial"] == "CORNY"


@pytest.mark.parametrize("condition", SET_REALM_CONDITIONS)
def test_set_realm_with_a_condition_leaves_other_requests_alone(api, corny_and_hans, make_policy, condition):
    policy_condition, _matching_request, other_request = SET_REALM_CONDITIONS[condition]
    make_policy(SCOPE.AUTH, {PolicyAction.SET_REALM: "realm3"}, **policy_condition)

    response = check(api, {"user": "hans", "realm": "realm1", "pass": "test1234"}, **other_request)

    assert assert_accepted(response)["serial"] == "HANS"


@pytest.mark.parametrize(("node", "user", "password", "serial"), [
    ("Node1", "corny", "test", "CORNY"), ("Node2", "hans", "test1234", "HANS")], ids=["matching-node", "other-node"])
def test_set_realm_with_a_node_condition_applies_only_on_that_node(app, api, corny_and_hans, nodes, make_policy,
                                                                   monkeypatch, node, user, password, serial):
    make_policy(SCOPE.AUTH, {PolicyAction.SET_REALM: "realm3"}, pinode="Node1")
    monkeypatch.setitem(app.config, "PI_NODE", node)

    response = check(api, {"user": user, "realm": "realm1", "pass": password})

    assert assert_accepted(response)["serial"] == serial


# --- an auth policy without actions -----------------------------------------------------------------------------------

def test_auth_policy_without_actions_does_not_change_the_result(api, cornelius, make_policy):
    make_policy(SCOPE.AUTH, "")

    response = check(api, {"user": "cornelius", "pass": "wrong"})

    assert_rejected(response)
    assert last_authentication_log_entry().event_type == AuthEventType.NO_TOKEN
