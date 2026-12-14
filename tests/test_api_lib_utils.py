"""
This tests the file api.lib.utils
"""
import contextlib

from .base import MyApiTestCase

from privacyidea.api.lib.utils import (check_policy_name,
                                       verify_auth_token, is_fqdn,
                                       attestation_certificate_allowed, get_priority_from_param,
                                       get_required_one_of, get_optional_one_of, get_required, get_optional,
                                       to_list_param, build_ca_context, send_error, request_endpoint,
                                       log_authentication, GENERIC_AUTH_FAILURE)
from flask import Response, request as flask_request
from sqlalchemy.exc import OperationalError
from privacyidea.lib.conditional_access.request_context import get_ca_context
from privacyidea.lib.conditional_access.authentication_event_types import (AuthEventType, AuthEventReason,
                                                                           AUTH_EVENT_TYPE_KEY,
                                                                           AUTH_EVENT_REASON_KEY,
                                                                           AUTH_EVENT_REASON_DETAIL_KEY,
                                                                           INTERNAL_CLASSIFICATION_KEYS,
                                                                           LOG_TRANSACTION_ID_KEY)
from privacyidea.lib.params import get_optional_timestamp, get_required_timestamp
from privacyidea.config import pubtest_key
from privacyidea.lib.utils import prepare_result
from privacyidea.lib.policy import Match, SCOPE, set_policy, delete_policy
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.user import User
from privacyidea.lib.error import Error, ParameterError, ResolverError
from privacyidea.lib.cache import flush_user_cache
from privacyidea.lib.resolvers.PasswdIdResolver import IdResolver as PasswdIdResolver
from privacyidea.lib.params import MAX_PAGE_SIZE, get_optional_int, get_pagination_params
import jwt
import mock
import datetime
import warnings
from urllib.parse import quote
from privacyidea.lib.error import AuthError
from privacyidea.lib.token import init_token, remove_token


class UtilsTestCase(MyApiTestCase):

    def test_00_to_list_param(self):
        # A not-supplied parameter stays None so callers can tell it apart from a supplied-but-blank one.
        self.assertIsNone(to_list_param(None))
        # Comma-separated string -> entries, stripped.
        self.assertListEqual(["a", "b"], to_list_param("a,b"))
        self.assertListEqual(["a", "b"], to_list_param(" a , b "))
        # A single value is a one-element list, not a wrapped string.
        self.assertListEqual(["a"], to_list_param("a"))
        # Native JSON lists/tuples pass through, stringified and stripped.
        self.assertListEqual(["a", "b"], to_list_param(["a", " b "]))
        self.assertListEqual(["a", "b"], to_list_param(("a", "b")))
        self.assertListEqual(["1", "2"], to_list_param([1, 2]))
        # Empty entries are dropped, so a blank value yields [] rather than [""] — filtering on an
        # empty string would otherwise match nothing (or everything, depending on the caller).
        self.assertListEqual(["a"], to_list_param("a,"))
        self.assertListEqual([], to_list_param(""))
        self.assertListEqual([], to_list_param(","))
        self.assertListEqual([], to_list_param("  "))
        self.assertListEqual([], to_list_param([]))
        self.assertListEqual(["a"], to_list_param(["a", "", "  "]))

    def test_01_getParam(self):
        # allow_empty=True: empty string is returned as-is for required params
        s = get_required({"serial": ""}, "serial", allow_empty=True)
        self.assertEqual(s, "")

        # allow_empty=False (default): empty string raises ParameterError
        self.assertRaises(ParameterError, get_required, {"serial": ""}, "serial")

        # check for allowed_values: value in list is returned
        v = get_optional({"sslverify": "0"}, "sslverify", allowed_values=["0", "1"], default="1")
        self.assertEqual("0", v)

        # check for allowed_values: rogue value falls back to default
        v = get_optional({"sslverify": "rogue value"}, "sslverify", allowed_values=["0", "1"], default="1")
        self.assertEqual("1", v)

        # check for allowed_values: missing key returns default
        v = get_optional({}, "sslverify", allowed_values=["0", "1"], default="1")
        self.assertEqual("1", v)

    def test_02_check_policy_name(self):
        check_policy_name("This is a new valid Name")
        check_policy_name("THis-is-a-valid-Name")
        # The name "check" is reserved
        self.assertRaises(ParameterError, check_policy_name, "check")
        # This is an invalid name
        self.assertRaises(ParameterError, check_policy_name, "~invalid name")

        # some disallowed patterns:
        self.assertRaises(ParameterError, check_policy_name, "Check")
        self.assertRaises(ParameterError, check_policy_name, "pi-update-policy-something")
        # Some patterns that work
        check_policy_name("check this out.")
        check_policy_name("my own pi-update-policy-something")
        check_policy_name("pi-update-policysomething")

    def test_03_verify_auth_token(self):
        # check broken JWT
        self.assertRaises(AuthError, verify_auth_token,
                          auth_token='not_valid_jwt',
                          required_role="user")

        # create a jwt with a trusted private key
        with open("tests/testdata/jwt_sign.key", "r") as f:
            key = f.read()

        # successful authentication with wildcard user, starting with an "h" and ending with "s"
        auth_token = jwt.encode(payload={"role": "user",
                                         "username": "hans",
                                         "realm": "realmX",
                                         "resolver": "resolverX"},
                                key=key,
                                algorithm="RS256")
        r = verify_auth_token(auth_token=auth_token,
                              required_role="user")
        self.assertEqual(r.get("realm"), "realmX")
        self.assertEqual(r.get("username"), "hans")
        self.assertEqual(r.get("resolver"), "resolverX", )
        self.assertEqual(r.get("role"), "user")

        # A user starting with hans and ending with "t" is not allowed
        auth_token = jwt.encode(payload={"role": "user",
                                         "username": "hanswurst",
                                         "realm": "realmX",
                                         "resolver": "resolverX"},
                                key=key,
                                algorithm="RS256")
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', category=DeprecationWarning)
            self.assertRaisesRegex(
                AuthError,
                "The username hanswurst is not allowed to impersonate via JWT.",
                verify_auth_token, auth_token=auth_token, required_role="user")

        # A user ending with hans is not allowed
        # A user starting with hans and ending with "t" is not allowed
        auth_token = jwt.encode(payload={"role": "user",
                                         "username": "kleinerhans",
                                         "realm": "realmX",
                                         "resolver": "resolverX"},
                                key=key,
                                algorithm="RS256")
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', category=DeprecationWarning)
            self.assertRaisesRegex(
                AuthError,
                "The username kleinerhans is not allowed to impersonate via JWT.",
                verify_auth_token, auth_token=auth_token, required_role="user")

        # Successful authentication with dedicated user
        with mock.patch("logging.Logger.warning") as mock_log:
            auth_token = jwt.encode(payload={"role": "user",
                                             "username": "userA",
                                             "realm": "realm1",
                                             "resolver": "resolverX"},
                                    key=key,
                                    algorithm="RS256")
            r = verify_auth_token(auth_token=auth_token,
                                  required_role="user")
            self.assertEqual(r.get("realm"), "realm1")
            self.assertEqual(r.get("username"), "userA")
            self.assertEqual(r.get("resolver"), "resolverX",)
            self.assertEqual(r.get("role"), "user")
            # ...but there is an unsupported configuration
            mock_log.assert_called_once_with("Unsupported JWT algorithm in PI_TRUSTED_JWT.")

        # The signature has expired
        expired_token = jwt.encode(payload={"role": "admin",
                                            "exp": datetime.datetime.utcnow()-datetime.timedelta(seconds=1000)},
                                   key=key,
                                   algorithm="RS256")
        self.assertRaises(AuthError, verify_auth_token, auth_token=expired_token, required_role="admin")

        # The signature does not match
        with mock.patch("logging.Logger.info") as mock_log:
            auth_token = jwt.encode(payload={"role": "user",
                                             "username": "userA",
                                             "realm": "realm1",
                                             "resolver": "resolverX"},
                                    key=key,
                                    algorithm="RS256")
            verify_auth_token(auth_token=auth_token,
                              required_role="user")
            mock_log.assert_any_call("A given JWT definition does not match.")

    def test_03b_verify_auth_token_requires_username(self):
        with open("tests/testdata/jwt_sign.key", "r") as f:
            key = f.read()
        secret = self.app.config["SECRET_KEY"]
        wildcard_entry = {"public_key": pubtest_key, "algorithm": "RS256", "role": "user", "realm": "realm1",
                          "username": ".*"}
        no_user = "The Authorization token does not name a user."

        with mock.patch.dict(self.app.config, {"PI_TRUSTED_JWT": [wildcard_entry]}):
            # The regex ".*" matches the empty string
            empty_username_token = jwt.encode(payload={"role": "user", "username": "", "realm": "realm1"}, key=key,
                                              algorithm="RS256")
            self.assertRaisesRegex(AuthError, no_user, verify_auth_token, auth_token=empty_username_token,
                                   required_role=["user"])

            # A missing username must not reach the regex
            auth_token = jwt.encode(payload={"role": "user", "realm": "realm1"}, key=key, algorithm="RS256")
            self.assertRaises(AuthError, verify_auth_token, auth_token=auth_token, required_role=["user"])

            auth_token = jwt.encode(payload={"role": "user", "username": ["userA"], "realm": "realm1"}, key=key,
                                    algorithm="RS256")
            self.assertRaises(AuthError, verify_auth_token, auth_token=auth_token, required_role=["user"])

            # Raise on trying to use a JWT without a username
            self.setUp_user_realms()
            with self.app.test_request_context('/token/', method='GET',
                                               headers={"Authorization": empty_username_token}):
                res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res.json)

        for payload in ({"role": "user", "username": "", "realm": "realm1"},
                        {"role": "user", "realm": "realm1"},
                        {"role": "user", "username": 123, "realm": "realm1"},
                        {"role": "admin", "realm": ""}):
            auth_token = jwt.encode(payload=payload, key=secret, algorithm="HS256")
            self.assertRaisesRegex(AuthError, no_user, verify_auth_token, auth_token=auth_token,
                                   required_role=["user", "admin"])

    def test_04_check_jwt_username_in_audit(self):
        # Here we check, if the username from the trusted JWT appears in the audit log.
        # This means that the username is read in the correct way from the JWT and
        # also used in the correct way for policy handling.
        with open("tests/testdata/jwt_sign.key", "r") as f:
            key = f.read()
        self.setUp_user_realms()

        auth_token = jwt.encode(payload={"role": "user", "username": "userA", "realm": "realm1",
                                         "resolver": "resolverX"},
                                key=key,
                                algorithm="RS256")

        # The authenticated but non-existing user tries to fetch his tokens
        with self.app.test_request_context('/token/',
                                           method='GET',
                                           headers={"Authorization": auth_token}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)

        # We see the user from the trusted JWT in the audit log.
        ae = self.find_most_recent_audit_entry(action="GET /token/")
        self.assertEqual(ae.get("user"), "userA")

    def test_05_is_fqdn(self):
        self.assertTrue(is_fqdn('example.com'))
        self.assertFalse(is_fqdn('https://example.com'))

    def test_06_attestation_certificate_allowed(self):
        # No policies, return True.
        self.assertTrue(attestation_certificate_allowed(None, None))
        self.assertTrue(attestation_certificate_allowed({}, {}))

        # Policy but no info, return False.
        self.assertFalse(attestation_certificate_allowed(None, {"subject/.*Yubico.*/": ['WebAuthn']}))
        self.assertFalse(attestation_certificate_allowed({}, {"subject/.*Yubico.*/": ['WebAuthn']}))

        # Certificate allowed, return True.
        self.assertTrue(attestation_certificate_allowed({"attestation_subject": "C=SE,O=Yubico AB"},
                                                        {"subject/.*Yubico.*/": ['WebAuthn']}))

        # Certificate not allowed, return False.
        self.assertFalse(attestation_certificate_allowed({"attestation_subject": "C=SE,O=Frobnicate"},
                                                         {"subject/.*Yubico.*/": ['WebAuthn']}))

        # Multiple Policies, match iff all match.
        self.assertTrue(
            attestation_certificate_allowed(
                {
                    "attestation_subject": "C=SE,O=Yubico AB",
                    "attestation_serial": "61730834"
                },
                {
                    "subject/.*Yubico.*/": ['WebAuthn1'],
                    "serial/61730834/": ['WebAuthn2']
                }
            )
        )
        self.assertFalse(
            attestation_certificate_allowed(
                {
                    "attestation_subject": "C=SE,O=Yubico AB",
                    "attestation_serial": "61730834"
                },
                {
                    "subject/.*Yubico.*/": ['WebAuthn1'],
                    "serial/12345678/": ['WebAuthn2']
                }
            )
        )

    def test_07_get_priority_from_param(self):
        # check if only keys with given integer values are returned
        param = {'priority.resolver1': 1, 'priority.resolver2': None,
                 'resolvers': 'resolver1,resolver2,resolver3'}
        priority = get_priority_from_param(param)
        self.assertEqual(priority, {'resolver1': 1})

    def test_08_get_all_params(self):
        serial = "TTEST"
        params = {"serial": serial, "type": "spass", "genkey": "1"}
        init_token(params)
        # Test viewargs
        with mock.patch("logging.Logger.debug") as mock_log:
            with self.app.test_request_context('/token/{0!s}'.format(serial),
                                               method='DELETE',
                                               headers={"Authorization": self.at}):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.status_code == 200, res)
            # We see the message in the log, that the viewargs was read
            mock_log.assert_any_call("Update params in request DELETE http://localhost/token/TTEST with view_args.")

        # test json data
        with mock.patch("logging.Logger.debug") as mock_log:
            with self.app.test_request_context('/token/init',
                                               method='POST', json=params,
                                               headers={"Authorization": self.at,
                                                        "Content-Type": "application/json"}):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.status_code == 200, res)
            # We see the message in the log, that the JSON data was read
            mock_log.assert_any_call("Update params in request POST http://localhost/token/init with JSON data.")

        remove_token(serial)
        # test raw body, which defaults to x-www-form-encoded
        with mock.patch("logging.Logger.debug") as mock_log:
            with self.app.test_request_context('/token/init',
                                               method='POST', data=params,
                                               headers={"Authorization": self.at}):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.status_code == 200, res)
            # We see the message in the log, that the JSON data was read
            mock_log.assert_any_call("Update params in request POST http://localhost/token/init with values.")
        remove_token(serial)

    def test_08b_build_ca_context_without_client_ip(self):
        # g.client_ip is not guaranteed by a request context alone: an early error, or reaching the engine from
        # post-response/error-handling paths, can leave it unset. Reading it must never crash the authentication -
        # an absent client IP yields source_ip=None (source_ip-target policies then simply do not apply), not an
        # AttributeError.
        with self.app.test_request_context('/auth', method='POST'):
            # The app context is pushed once per class, so without this an earlier test's /auth leaves
            # resolved_user.is_local_admin set and the role below comes back as admin-internal.
            self.reset_flask_g()
            # A bare g.client_ip read would raise AttributeError here; build_ca_context must not.
            context = build_ca_context(User())
            self.assertIsNone(context.source_ip)
            # An empty user object is collapsed to None, so a condition on the user reads "no value"
            # rather than an empty string (see _resolve_user_realm).
            self.assertIsNone(context.user)
            # Nothing marks this principal as a local admin, so it classifies as a regular user.
            self.assertEqual("user", context.user_role)

    def test_08e_request_endpoint_outside_a_request_context(self):
        # Read from the request, so lib code that records an event without one (tests, a CLI caller) gets None
        # instead of an exception - the column is then simply empty, and the event is not lost over it.
        self.assertIsNone(request_endpoint())
        with self.app.test_request_context('/validate/check/', method='POST'):
            # The trailing slash is normalized away, so one endpoint is one value however it was called.
            self.assertEqual("/validate/check", request_endpoint())

    def test_08f_user_identity_of_an_unresolved_owner(self):
        """
        An event carries the identity of the user it names. Only for the owner of a token whose user id the user
        store no longer resolves, the row and the principal for conditional access keep the resolver, but carry no
        user id, whatever the event type. If the user store does not answer, the user id is kept. A user that the
        request names by a login name keeps the user id, also if the user store has no login name for its user id.
        For a resolver with several login name attributes, an owner keeps the user id if the user store has user
        information, but no login name for it.
        """
        self.setUp_user_realms()
        existing_user = User("cornelius", self.realm1)
        existing_uid = existing_user.uid

        def no_login_name_for_the_uid() -> contextlib.AbstractContextManager:
            return mock.patch.object(PasswdIdResolver, "getUsername", return_value="")

        def user_store_does_not_answer() -> contextlib.AbstractContextManager:
            return mock.patch.object(PasswdIdResolver, "lookup_username",
                                     side_effect=ResolverError("The user store does not answer."))

        def several_login_name_attributes() -> contextlib.AbstractContextManager:
            return mock.patch.object(PasswdIdResolver, "has_multiple_loginnames", new_callable=mock.PropertyMock,
                                     return_value=True)

        def no_user_information_for_the_uid() -> contextlib.AbstractContextManager:
            return mock.patch.object(PasswdIdResolver, "get_user_info", return_value={})

        def login_name_on_the_second_request() -> contextlib.AbstractContextManager:
            return mock.patch.object(PasswdIdResolver, "lookup_username", return_value="cornelius")

        def resolver_deleted() -> contextlib.AbstractContextManager:
            return mock.patch("privacyidea.api.lib.utils.get_resolver_object", return_value=None)

        cases = [("existing user", lambda: existing_user, [], self.resolvername1, existing_uid),
                 ("unresolved owner", lambda: User(uid="9999", resolver=self.resolvername1, realm=self.realm1), [],
                  self.resolvername1, None),
                 ("owner and the user store does not answer",
                  lambda: User(uid=existing_uid, resolver=self.resolvername1, realm=self.realm1),
                  [no_login_name_for_the_uid, user_store_does_not_answer], self.resolvername1, existing_uid),
                 # As the HTTP resolver does for a failed first request
                 ("owner and the user store answers the second request",
                  lambda: User(uid=existing_uid, resolver=self.resolvername1, realm=self.realm1),
                  [no_login_name_for_the_uid, login_name_on_the_second_request], self.resolvername1, existing_uid),
                 ("owner whose resolver no longer exists",
                  lambda: User(uid=existing_uid, resolver=self.resolvername1, realm=self.realm1),
                  [no_login_name_for_the_uid, resolver_deleted], self.resolvername1, None),
                 # As an LDAP resolver with several login name attributes does for an entry without the username
                 # attribute. The request names the user, so the user information is not needed.
                 ("user named by a login name that the user store has no login name for",
                  lambda: User("cornelius", self.realm1),
                  [no_login_name_for_the_uid, several_login_name_attributes, no_user_information_for_the_uid],
                  self.resolvername1, existing_uid),
                 ("owner that the user store has no login name for, several login name attributes",
                  lambda: User(uid=existing_uid, resolver=self.resolvername1, realm=self.realm1),
                  [no_login_name_for_the_uid, several_login_name_attributes], self.resolvername1, existing_uid),
                 ("unresolved owner, several login name attributes",
                  lambda: User(uid="9999", resolver=self.resolvername1, realm=self.realm1),
                  [several_login_name_attributes], self.resolvername1, None),
                 # The user information decides only for a resolver with several login name attributes. As for an
                 # orphaned token, an empty login name means that the user does not exist.
                 ("owner that the user store has no login name for, one login name attribute",
                  lambda: User(uid=existing_uid, resolver=self.resolvername1, realm=self.realm1),
                  [no_login_name_for_the_uid], self.resolvername1, None),
                 ("unknown login name", lambda: User("unknownuser", self.realm1), [], None, None)]
        event_types = [AuthEventType.USER_UNKNOWN, AuthEventType.MFA_FAIL, AuthEventType.NOT_AUTHORIZED,
                       AuthEventType.LOGIN_SUCCESS]
        for case, create_user, user_store_patches, expected_resolver, expected_uid in cases:
            for event_type in event_types:
                with self.subTest(case=case, event_type=event_type), contextlib.ExitStack() as patches:
                    if user_store_patches:
                        # The user cache would answer the login name without asking the user store
                        flush_user_cache()
                    for user_store_patch in user_store_patches:
                        patches.enter_context(user_store_patch())
                    user = create_user()
                    if user_store_patches:
                        self.assertEqual("", user.login)
                    with self.app.test_request_context('/validate/check', method='POST'):
                        self.reset_flask_g()
                        flask_request.all_data = {}
                        event = log_authentication(event_type, flask_request, user=user)
                        self.assertEqual((expected_resolver, expected_uid, self.realm1),
                                         (event.resolver, event.uid, event.realm))
                        principal_user = get_ca_context().principal.user
                        self.assertEqual(expected_uid, principal_user.uid or None)
                        self.assertEqual(expected_resolver, principal_user.resolver or None)

    def _classified_details(self) -> dict:
        # What a lib call hands the api layer: the client-facing message plus the classification, which is only ever
        # meant for the authentication log.
        return {"message": "wrong otp pin",
                AUTH_EVENT_TYPE_KEY: AuthEventType.PIN_FAIL,
                AUTH_EVENT_REASON_KEY: [str(AuthEventReason.WRONG_OTP)],
                AUTH_EVENT_REASON_DETAIL_KEY: {"reasons": {"TOK1": str(AuthEventReason.WRONG_OTP)}},
                LOG_TRANSACTION_ID_KEY: "0123456789"}

    def test_08c_a_forgotten_pop_cannot_leak_the_classification(self):
        # The lib layer hands its classification to the api layer in the very dict the response body is built from,
        # and a view reads it by popping. This asserts the backstop rather than the habit: a view that popped nothing
        # still answers without the internal keys, so a new caller cannot leak them by forgetting.
        details = self._classified_details()

        result = prepare_result(False, rid=2, details=details)

        self.assertEqual("wrong otp pin", result["detail"]["message"], result)
        for key in INTERNAL_CLASSIFICATION_KEYS:
            self.assertNotIn(key, result["detail"], result)

    def test_08d_an_error_response_strips_the_classification_too(self):
        # An error carries the same dict: AuthError hands a lib call's reply straight to the error handler, so the
        # rejection path needs the same backstop as the successful one.
        with self.app.test_request_context('/auth', method='POST'):
            response = send_error("Authentication failure.", rid=2, error_code=403,
                                  details=self._classified_details())

        detail = response.json["detail"]
        self.assertEqual("wrong otp pin", detail["message"], detail)
        for key in INTERNAL_CLASSIFICATION_KEYS:
            self.assertNotIn(key, detail, detail)

    def test_09_check_unquote(self):
        self.setUp_user_realms()
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={'username': 'pwpercent',
                                                 'password': 'pw%45#test'},
                                           headers={'User-Agent': 'some-generic-agent/1.0'}):
            res = self.app.full_dispatch_request()
            # when using a generic user agent, we assume unquoting is required.
            # This will lead to a failed /auth request since the password is changed
            self.assertTrue(res.status_code == 401, res)

        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={'username': 'pwpercent',
                                                 'password': quote('pw%45#test')},
                                           headers={'User-Agent': 'some-generic-agent/1.0'}):
            res = self.app.full_dispatch_request()
            # When quoting the password before sending, this should be fine
            self.assertTrue(res.status_code == 200, res)

        # The LDAP-Proxy does not quote the parameters before sending
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={'username': 'pwpercent',
                                                 'password': 'pw%45#test'},
                                           headers={'User-Agent': 'privacyIDEA-LDAP-Proxy'}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)

        # We might be versioning the user-agent in the future
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={'username': 'pwpercent',
                                                 'password': 'pw%45#test'},
                                           headers={'User-Agent': 'privacyIDEA-LDAP-Proxy/1.0'}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)

        # Also check the simplesaml plugin
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={'username': 'pwpercent',
                                                 'password': 'pw%45#test'},
                                           headers={'User-Agent': 'simpleSAMLphp'}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)

        # And check the Credential Provider plugin
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={'username': 'pwpercent',
                                                 'password': 'pw%45#test'},
                                           headers={'User-Agent': 'privacyidea-cp/2.0'}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)

        # And check the PAM module, old and new user-agent
        for user_agent in ['PAM/1.1.0', 'privacyidea-pam/1.0.0']:
            with self.app.test_request_context('/auth',
                                               method='POST',
                                               data={'username': 'pwpercent',
                                                     'password': 'pw%45#test'},
                                               headers={'User-Agent': user_agent}):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.status_code == 200, (user_agent, res))

        # now check the /validate/check endpoint
        set_policy(name="otppin",
                   scope=SCOPE.AUTH,
                   action="{0!s}={1!s}".format(PolicyAction.OTPPIN, "userstore"))
        init_token({"type": "spass", "serial": "spass1d"},
                   user=User("pwpercent", self.realm1))
        # fist the request fails due to a wrong otp pin
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "pwpercent",
                                                 "realm": self.realm1,
                                                 "pass": "pw%45#test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json.get("result")
            self.assertFalse(result.get("value"), res.json)
            self.assertEqual('wrong otp pin', res.json['detail']['message'], res.json)

        # when quoting the password before sending, the request succeeds
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "pwpercent",
                                                 "realm": self.realm1,
                                                 "pass": quote("pw%45#test")}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value"), res.json)

        # when using the correct user-agent, quoting is not necessary
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "pwpercent",
                                                 "realm": self.realm1,
                                                 "pass": "pw%45#test"},
                                           headers={'User-Agent': 'simpleSAMLphp'}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value"), res.json)

        # when using the correct user-agent (CredentialProvider), quoting is not necessary
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "pwpercent",
                                                 "realm": self.realm1,
                                                 "pass": "pw%45#test"},
                                           headers={'User-Agent': 'privacyidea-cp/3.0'}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value"), res.json)

        # the PAM module does not need quoting either
        for user_agent in ['PAM/1.1.0', 'privacyidea-pam/1.0.0']:
            with self.app.test_request_context('/validate/check',
                                               method='POST',
                                               data={"user": "pwpercent",
                                                     "realm": self.realm1,
                                                     "pass": "pw%45#test"},
                                               headers={'User-Agent': user_agent}):
                res = self.app.full_dispatch_request()
                self.assertEqual(res.status_code, 200, res)
                result = res.json.get("result")
                self.assertTrue(result.get("value"), (user_agent, res.json))

        # cleanup
        remove_token(serial='spass1d')
        delete_policy('otppin')
        # TODO: check if unquoting of url-params (view-args) should be considered as well


    def test_10_get_required_one_of(self):
        params = {"a": "1", "b": "2", "e": ""}
        self.assertEqual(get_required_one_of(params, ["a", "b"]), "1")
        self.assertEqual(get_required_one_of(params, ["b", "a"]), "2")
        self.assertEqual(get_required_one_of(params, ["c", "b"]), "2")

        self.assertRaises(ParameterError, get_required_one_of, params, ["c", "d"])

        # e is empty, so it is skipped
        self.assertEqual(get_required_one_of(params, ["e", "b"]), "2")
        # e is empty, but allowed
        self.assertEqual(get_required_one_of(params, ["e", "b"], allow_empty=True), "")
        # e is empty, so it is skipped and no other key is found
        self.assertRaises(ParameterError, get_required_one_of, params, ["e"])

    def test_11_get_optional_one_of(self):
        params = {"a": "1", "b": "2"}
        self.assertEqual(get_optional_one_of(params, ["a", "b"]), "1")
        self.assertEqual(get_optional_one_of(params, ["b", "a"]), "2")
        self.assertEqual(get_optional_one_of(params, ["c", "b"]), "2")

        self.assertIsNone(get_optional_one_of(params, ["c", "d"]))
        self.assertEqual(get_optional_one_of(params, ["c", "d"], default="3"), "3")

    def test_12_get_required(self):
        params = {"a": "1", "b": ""}
        # Works
        self.assertEqual(get_required(params, "a"), "1")
        # c is not in params raises
        self.assertRaises(ParameterError, get_required, params, "c")
        # Empty value of b also raises
        self.assertRaises(ParameterError, get_required, params, "b")
        # Empty value of b is allowed
        self.assertEqual(get_required(params, "b", allow_empty=True), "")

    def test_13_get_optional(self):
        params = {"a": "1", "b": ""}
        self.assertEqual(get_optional(params, "a"), "1")
        self.assertEqual(get_optional(params, "b"), "")
        self.assertIsNone(get_optional(params, "c"))
        self.assertEqual(get_optional(params, "c", default="default_val"), "default_val")

    def test_14_get_required_timestamp(self):
        self.assertEqual(datetime.datetime(2026, 3, 1, 12, 30, tzinfo=datetime.timezone.utc),
                         get_required_timestamp({"start": "2026-03-01T12:30:00+00:00"}, "start"))
        # Naive values parse too, and keep no timezone of their own.
        self.assertEqual(datetime.datetime(2026, 3, 1, 12, 30),
                         get_required_timestamp({"start": "2026-03-01T12:30:00"}, "start"))
        self.assertEqual(datetime.datetime(2026, 3, 1), get_required_timestamp({"start": "2026-03-01"}, "start"))

        # Missing and empty are the ParameterError get_required already raises.
        self.assertRaises(ParameterError, get_required_timestamp, {}, "start")
        self.assertRaises(ParameterError, get_required_timestamp, {"start": ""}, "start")
        # A malformed value must not escape as the ValueError isoparse raises.
        for value in ("not-a-time", "31-12-2026", "2026-13-01", "2026-03-01T25:00:00"):
            self.assertRaises(ParameterError, get_required_timestamp, {"start": value}, "start")
        # The message names the parameter, so several timestamps in one request stay distinguishable.
        with self.assertRaises(ParameterError) as caught:
            get_required_timestamp({"end_time": "nope"}, "end_time")
        self.assertIn("end_time", str(caught.exception))

    def test_15_get_optional_timestamp(self):
        self.assertEqual(datetime.datetime(2026, 3, 1, 12, 30, tzinfo=datetime.timezone.utc),
                         get_optional_timestamp({"start": "2026-03-01T12:30:00+00:00"}, "start"))

        # Absent and empty both fall back, since neither expresses a filter.
        self.assertIsNone(get_optional_timestamp({}, "start"))
        self.assertIsNone(get_optional_timestamp({"start": ""}, "start"))
        fallback = datetime.datetime(2020, 1, 1)
        self.assertEqual(fallback, get_optional_timestamp({}, "start", default=fallback))
        self.assertEqual(fallback, get_optional_timestamp({"start": ""}, "start", default=fallback))

        # A present but malformed value is an error rather than a silent fallback: ignoring it would answer a
        # different question than the caller asked.
        for value in ("not-a-time", "31-12-2026", "2026-13-01"):
            self.assertRaises(ParameterError, get_optional_timestamp, {"start": value}, "start")

    def test_16_get_optional_int(self):
        params = {"a": "1", "b": "", "c": "abc", "d": "1.5", "e": -3, "f": "-3"}
        self.assertEqual(get_optional_int(params, "a"), 1)
        self.assertEqual(get_optional_int(params, "e"), -3)
        self.assertEqual(get_optional_int(params, "f"), -3)
        # A missing key yields the default
        self.assertIsNone(get_optional_int(params, "missing"))
        self.assertEqual(get_optional_int(params, "missing", default=7), 7)
        # An empty value counts as absent, so a caller that always appends the
        # parameter gets the default rather than an error
        self.assertIsNone(get_optional_int(params, "b"))
        self.assertEqual(get_optional_int(params, "b", default=7), 7)
        # A non-integer value is a parameter error, not an unhandled ValueError
        self.assertRaises(ParameterError, get_optional_int, params, "c")
        self.assertRaises(ParameterError, get_optional_int, params, "d")

    def test_17_get_pagination_params(self):
        self.assertEqual(get_pagination_params({"page": "3", "pagesize": "20"}), (3, 20))
        # Defaults apply when the parameters are absent
        self.assertEqual(get_pagination_params({}), (1, 15))
        self.assertEqual(get_pagination_params({}, default_page_size=50), (1, 50))
        # Values below 1 are floored: the paginating queries derive their offset
        # from (page - 1) * pagesize, and PostgreSQL rejects a negative OFFSET
        self.assertEqual(get_pagination_params({"page": "0"}), (1, 15))
        self.assertEqual(get_pagination_params({"page": "-7"}), (1, 15))
        self.assertEqual(get_pagination_params({"pagesize": "0"}), (1, 1))
        self.assertEqual(get_pagination_params({"pagesize": "-7"}), (1, 1))
        # The page size is capped so one request cannot ask for unbounded rows
        self.assertEqual(get_pagination_params({"pagesize": str(MAX_PAGE_SIZE + 1)}), (1, MAX_PAGE_SIZE))
        # A non-integer value is a parameter error
        self.assertRaises(ParameterError, get_pagination_params, {"page": "abc"})
        self.assertRaises(ParameterError, get_pagination_params, {"pagesize": "abc"})


class EarlyRequestFailureTestCase(MyApiTestCase):
    """
    A request whose before_request fails before it sets the client IP still passes all response hooks. The hooks
    sign the error response, and the policy hide_specific_error_message masks it.
    """

    # Each target raises before the client IP is set. continue_attempt raises before the policy object and the audit
    # object exist as well.
    FAILURES = {
        "/validate/check": ("privacyidea.api.lib.utils.EventConfiguration",
                            "privacyidea.api.validate.continue_attempt"),
        "/auth": ("privacyidea.api.auth.EventConfiguration",
                  "privacyidea.api.auth.continue_attempt"),
    }

    def _post_with_failure(self, path: str, target: str) -> tuple[Response, list[str]]:
        data = {"transaction_id": "12345678901234567890"}
        if path == "/validate/check":
            data.update({"user": "cornelius", "pass": "test"})
        else:
            data.update({"username": "cornelius", "password": "test"})
        failure = OperationalError("SELECT 1", {}, Exception("database unreachable"))
        # Flask hands an unhandled error to the error handlers only if it does not propagate it, as in production.
        with (mock.patch(target, side_effect=failure),
              mock.patch.dict(self.app.config, {"PROPAGATE_EXCEPTIONS": False}),
              self.assertLogs(level="WARNING") as logs):
            response = self.app.test_client().post(path, data=data)
        return response, [record.getMessage() for record in logs.records]

    def _assert_hooks_completed(self, response: Response, messages: list[str]) -> None:
        self.assertEqual(500, response.status_code)
        self.assertFalse(response.json["result"]["status"], response.json)
        self.assertIn("signature", response.json)
        # The last hook sets the header.
        self.assertIn(response.headers.get("Cache-Control"), ("no-cache", "no-store"))
        self.assertFalse([message for message in messages if "Request finalizing failed" in message], messages)

    def test_01_error_response_passes_all_hooks(self):
        for path, targets in self.FAILURES.items():
            for target in targets:
                with self.subTest(path=path, target=target):
                    response, messages = self._post_with_failure(path, target)
                    self._assert_hooks_completed(response, messages)
                    self.assertEqual(-500, response.json["result"]["error"]["code"], response.json)

    def test_02_hide_specific_error_message_masks_the_error_response(self):
        set_policy(name="hide", scope=SCOPE.AUTH, action=PolicyAction.HIDE_SPECIFIC_ERROR_MESSAGE)
        try:
            for path, targets in self.FAILURES.items():
                for target in targets:
                    with self.subTest(path=path, target=target):
                        response, messages = self._post_with_failure(path, target)
                        self._assert_hooks_completed(response, messages)
                        error = response.json["result"]["error"]
                        self.assertEqual(str(GENERIC_AUTH_FAILURE), error["message"], response.json)
                        self.assertEqual(Error.AUTHENTICATE, error["code"], response.json)
        finally:
            delete_policy("hide")

    def test_03_failed_policy_check_masks_the_error_response(self):
        # The check fails before it can tell whether a policy is set, so the response is masked without one as well.
        failure = OperationalError("SELECT 1", {}, Exception("database unreachable"))
        with mock.patch("privacyidea.lib.policy.PolicyClass.match_policies", side_effect=failure):
            response, messages = self._post_with_failure("/validate/check",
                                                         "privacyidea.api.lib.utils.EventConfiguration")
        self._assert_hooks_completed(response, messages)
        error = response.json["result"]["error"]
        self.assertEqual(str(GENERIC_AUTH_FAILURE), error["message"], response.json)
        self.assertEqual(Error.AUTHENTICATE, error["code"], response.json)
        self.assertTrue([message for message in messages
                         if "Could not check the policy action 'hide_specific_error_message'" in message],
                        messages)

    def test_04_failed_policy_check_masks_a_failed_authentication(self):
        # The request passes before_request, and only the check in the response hook fails.
        failure = OperationalError("SELECT 1", {}, Exception("database unreachable"))

        class FailingHideCheck(Match):
            @classmethod
            def user(cls, g, scope, action, user_object):
                if action == PolicyAction.HIDE_SPECIFIC_ERROR_MESSAGE:
                    raise failure
                return super().user(g, scope, action, user_object)

        with (mock.patch("privacyidea.api.lib.utils.Match", FailingHideCheck),
              mock.patch.dict(self.app.config, {"PROPAGATE_EXCEPTIONS": False}),
              self.assertLogs(level="WARNING") as logs):
            response = self.app.test_client().post("/validate/check", data={"user": "nobody", "pass": "test"})
        messages = [record.getMessage() for record in logs.records]
        self.assertIn("signature", response.json)
        error = response.json["result"]["error"]
        self.assertEqual(str(GENERIC_AUTH_FAILURE), error["message"], response.json)
        self.assertEqual(Error.AUTHENTICATE, error["code"], response.json)
        self.assertTrue([message for message in messages
                         if "Could not check the policy action 'hide_specific_error_message'" in message],
                        messages)
