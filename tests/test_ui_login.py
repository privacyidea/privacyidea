"""
This file tests the web UI Login

implementation is contained webui/login.py
"""
import os
import pathlib
import re
import tempfile
import unittest.mock as mock
from collections.abc import Iterator
from contextlib import contextmanager

from flask import Response
from flask_babel import refresh

import privacyidea
from privacyidea.app import CSP, create_app
from privacyidea.config import TestingConfig
from privacyidea.lib.policies.actions import PolicyAction, PasskeyLoginButtonOptions
from privacyidea.lib.policies.conditions import ConditionHandleMissingData, ConditionSection
from privacyidea.lib.policy import set_policy, SCOPE, PolicyClass, delete_all_policies, delete_policy, REMOTE_USER
from privacyidea.lib.realm import delete_realm
from privacyidea.lib.resolver import delete_resolver
from privacyidea.lib.utils import to_unicode, get_version_number
from privacyidea.lib.utils.compare import PrimaryComparators
from privacyidea.models import db, save_config_timestamp
from privacyidea.webui.login import CSP_NONCE_PLACEHOLDER
from .base import MyTestCase, MyApiTestCase, OverrideConfigTestCase


def userinfo_condition(handle_missing_data: ConditionHandleMissingData) -> list[tuple]:
    """A userinfo condition. The start page has no user, so the data for this condition is missing."""
    return [(ConditionSection.USERINFO, "email", PrimaryComparators.EQUALS, "alice@example.com", True,
             handle_missing_data.value)]


class AlternativeWebUI(MyTestCase):

    @classmethod
    def setUpClass(cls):
        cls.app = create_app('altUI', pathlib.Path.cwd() / "tests/testdata/test_pi.cfg", "")
        cls.app_context = cls.app.app_context()
        cls.app_context.push()
        db.create_all()
        # save the current timestamp to the database to avoid hanging cached
        # data
        save_config_timestamp()
        db.session.commit()

    def test_01_normal_login(self):
        # We just test, if the alterrnative page is called
        with self.app.test_request_context('/',
                                           method='GET'):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            self.assertEqual(res.mimetype, 'text/html', res)
            self.assertIn(b"This is an alternative UI", res.data)


class LoginUITestCase(MyTestCase):
    """The legacy WebUI, which is served when pi.cfg points the static and template folder at it.

    Its index template pulls its assets from /static/, so it can only render while the legacy
    folder is mounted there.
    """
    app_config_name = "legacyUI"

    def test_01_normal_login(self):
        # We just test, if the login page can be called.
        with self.app.test_request_context('/',
                                           method='GET'):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            self.assertEqual(res.mimetype, 'text/html', res)
            self.assertTrue(b"/static/templates/baseline.html" in res.data)
            self.assertTrue(b"/static/templates/menu.html" in res.data)

    def test_02_deactivated(self):
        self.app.config['PI_UI_DEACTIVATED'] = True
        with self.app.test_request_context('/', method='GET'):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            self.assertEqual(res.mimetype, 'text/html', res)
            self.assertTrue(b"The privacyIDEA WebUI is deactivated." in res.data)
        self.app.config['PI_UI_DEACTIVATED'] = False

    def test_03_realm_dropdown(self):
        self.setUp_user_realms()
        self.setUp_user_realm2()
        set_policy("realmdrop", scope=SCOPE.WEBUI,
                   action=f"{PolicyAction.REALMDROPDOWN}={self.realm1} {self.realm2}")
        with self.app.test_request_context('/', method='GET'):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            self.assertIsNotNone(re.search(r'id="REALMS" value=".*realm1.*realm2.*"',
                                           to_unicode(res.data)), res)

    def test_04_custom_menu_baseline(self):
        # We provide a non-existing file, so we can not read "privacyIDEA" in the footer.
        set_policy("custom1", scope=SCOPE.WEBUI,
                   action="{0!s}=mytemplates/nonexist_base.html".format(PolicyAction.CUSTOM_BASELINE))
        set_policy("custom2", scope=SCOPE.WEBUI,
                   action="{0!s}=mytemplates/nonexist_menu.html".format(PolicyAction.CUSTOM_MENU))

        with self.app.test_request_context('/',
                                           method='GET'):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            self.assertTrue(b"/static/mytemplates/nonexist_base.html" in res.data)
            self.assertTrue(b"/static/mytemplates/nonexist_menu.html" in res.data)

    def test_05_custom_login_text(self):
        set_policy("logtext", scope=SCOPE.WEBUI,
                   action="{0!s}=Go for it!".format(PolicyAction.LOGIN_TEXT))
        with self.app.test_request_context('/',
                                           method='GET'):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            self.assertTrue(b"Go for it!" in res.data)

    def test_06_remote_user(self):
        delete_all_policies()
        # test login when no policies are set
        self.assertEqual(len(PolicyClass().policies), 0, PolicyClass().policies)
        with self.app.test_request_context('/',
                                           method='GET',
                                           environ_base={'REMOTE_USER': 'foo'}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            self.assertTrue(b"<input type=hidden id=REMOTE_USER value=\"\">" in res.data)

        # test login with remote_user policy set
        set_policy("remote_user", scope=SCOPE.WEBUI,
                   action="{0!s}=allowed".format(PolicyAction.REMOTE_USER))
        with self.app.test_request_context('/',
                                           method='GET',
                                           environ_base={'REMOTE_USER': 'foo'}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            self.assertTrue(b"<input type=hidden id=REMOTE_USER value=\"foo\">" in res.data)

    def test_07_privacy_statement_link(self):
        set_policy("gdpr_link", scope=SCOPE.WEBUI,
                   action="{0!s}=https://privacyidea.org/".format(PolicyAction.GDPR_LINK))
        with self.app.test_request_context('/',
                                           method='GET'):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            self.assertTrue(b"https://privacyidea.org/" in res.data)

    def test_08_script_root_slash(self):
        """Covers instance='' branch when SCRIPT_NAME is '/'."""
        with self.app.test_request_context('/', method='GET',
                                           environ_overrides={'SCRIPT_NAME': '/'}):
            res = self.app.full_dispatch_request()
        self.assertEqual(res.status_code, 200)

    def test_09_realm_dropdown_attribute_error(self):
        """A realm_dropdown policy without action values lists all realms on the start page."""
        def patched_action_only(*_args, **kwargs):
            match = mock.MagicMock()
            if kwargs.get("action") == PolicyAction.REALMDROPDOWN:
                match.any.return_value = True
                match.action_values.side_effect = AttributeError
            else:
                match.policies.return_value = []
                match.action_values.return_value = []
            return match

        all_realms = {"realm_a": {}, "realm_b": {}}
        with (mock.patch("privacyidea.webui.login.Match.action_only", side_effect=patched_action_only),
              mock.patch("privacyidea.webui.login.get_realms", return_value=all_realms)):
            with self.app.test_request_context('/', method='GET'):
                res = self.app.full_dispatch_request()
        self.assertEqual(200, res.status_code)
        self.assertIn('id="REALMS" value="realm_a,realm_b"', res.get_data(as_text=True))

    def test_10_hsm_exception(self):
        """Covers HSMException handler: renders with hsm_ready=False."""
        from privacyidea.lib.error import HSMException
        with mock.patch("privacyidea.webui.login.is_remote_user_allowed",
                        side_effect=HSMException("HSM not ready")):
            with self.app.test_request_context('/', method='GET'):
                res = self.app.full_dispatch_request()
        self.assertEqual(res.status_code, 200)

    def _set_login_text_policy(self, text: str, conditions: list | None = None) -> None:
        delete_all_policies()
        set_policy("logtext", scope=SCOPE.WEBUI, action=f"{PolicyAction.LOGIN_TEXT}={text}", conditions=conditions)
        self.addCleanup(delete_policy, "logtext")

    def test_condition_on_request_header(self):
        self._set_login_text_policy("Hello browser", [
            (ConditionSection.HTTP_REQUEST_HEADER, "User-Agent", PrimaryComparators.STRING_CONTAINS, "Mozilla", True,
             ConditionHandleMissingData.RAISE_ERROR.value)])
        with self.app.test_request_context('/', method='GET', headers={"User-Agent": "Mozilla/5.0"}):
            res = self.app.full_dispatch_request()
        self.assertEqual(200, res.status_code, res.data)
        self.assertIn(b"Hello browser", res.data)

        with self.app.test_request_context('/', method='GET', headers={"User-Agent": "curl/8.5.0"}):
            res = self.app.full_dispatch_request()
        self.assertEqual(200, res.status_code, res.data)
        self.assertNotIn(b"Hello browser", res.data)

    def test_condition_on_http_environment(self):
        self._set_login_text_policy("Hello start page", [
            (ConditionSection.HTTP_ENVIRONMENT, "PATH_INFO", PrimaryComparators.EQUALS, "/", True,
             ConditionHandleMissingData.RAISE_ERROR.value)])
        with self.app.test_request_context('/', method='GET'):
            res = self.app.full_dispatch_request()
        self.assertEqual(200, res.status_code, res.data)
        self.assertIn(b"Hello start page", res.data)

        with self.app.test_request_context('/config', method='GET'):
            res = self.app.full_dispatch_request()
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual("", res.json["result"]["value"]["login_text"])

    def test_condition_on_request_data(self):
        self._set_login_text_policy("Hello kiosk", [
            (ConditionSection.REQUEST_DATA, "kiosk", PrimaryComparators.EQUALS, "1", True,
             ConditionHandleMissingData.IS_FALSE.value)])
        with self.app.test_request_context('/', method='GET', query_string={"kiosk": "1"}):
            res = self.app.full_dispatch_request()
        self.assertEqual(200, res.status_code, res.data)
        self.assertIn(b"Hello kiosk", res.data)

        with self.app.test_request_context('/', method='GET'):
            res = self.app.full_dispatch_request()
        self.assertEqual(200, res.status_code, res.data)
        self.assertNotIn(b"Hello kiosk", res.data)

        # The new WebUI sends the query of the page with its request to /config
        with self.app.test_request_context('/config', method='GET', query_string={"kiosk": "1"}):
            res = self.app.full_dispatch_request()
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual("Hello kiosk", res.json["result"]["value"]["login_text"])

    def test_start_page_ignores_request_body(self):
        self._set_login_text_policy("Hello body")
        for body in (b"", b"{broken"):
            with self.subTest(body=body):
                with self.app.test_request_context('/', method='GET', data=body,
                                                   headers={"Content-Type": "application/json"}):
                    res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res.data)
                self.assertIn(b"Hello body", res.data)

    def test_password_parameter_with_plugin_user_agent(self):
        # The policy check removes the password from a copy of the request data. For the user agents of the plugins,
        # the request data are not unquoted, which must not leave the query of the request as the request data.
        self._set_login_text_policy("Hello plugin")
        for path, key in (("/", "password"), ("/config", "pass")):
            with self.subTest(path=path):
                with self.app.test_request_context(path, method='GET', query_string={key: "x"},
                                                   headers={"User-Agent": "privacyidea-cp/1.0"}):
                    res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res.data)
                self.assertIn(b"Hello plugin", res.data)

    def test_policy_error_uses_default_value(self):
        # The hide_version policy raises an error for its userinfo condition. The start page still renders and shows
        # the version, and the login text policy still applies.
        self._set_login_text_policy("Hello start page")
        set_policy("hide_version", scope=SCOPE.HARDENING, action=PolicyAction.HIDE_VERSION,
                   conditions=userinfo_condition(ConditionHandleMissingData.RAISE_ERROR))
        self.addCleanup(delete_policy, "hide_version")
        with self.assertLogs("privacyidea.webui.login", level="ERROR") as captured_logs:
            with self.app.test_request_context('/', method='GET'):
                res = self.app.full_dispatch_request()
        self.assertEqual(200, res.status_code, res.data)
        self.assertIn(b"Hello start page", res.data)
        self.assertIn(f'id="PRIVACYIDEA_VERSION_NUMBER" value="{get_version_number()}"', res.get_data(as_text=True))
        self.assertIn(f"'{PolicyAction.HIDE_VERSION}'", captured_logs.output[0])


class LanguageTestCase(MyApiTestCase):

    def test_01_check_for_english_translation(self):
        with self.app.test_request_context('/auth/rights',
                                           method='GET',
                                           headers={
                                               'Authorization': self.at,
                                               'Accept-Language': 'en'}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.json['result']['value']['totp'], 'TOTP: Time based One Time Passwords.')

    def test_02_check_for_german_translation(self):
        # It seems flask_babel caches the language between test requests, so we
        # have to refresh it
        refresh()

        with self.app.test_request_context('/auth/rights',
                                           method='GET',
                                           headers={
                                               'Authorization': self.at,
                                               'Accept-Language': 'de'}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.json['result']['value']['totp'], 'TOTP: Zeitbasiertes Einmalpasswort.')


class ConfigTestCase(MyApiTestCase):
    """
    Tests the endpoint to receive the UI configuration as JSON.
    """

    def test_01_get_ui_config_defaults(self):
        """Test fetching the UI configuration"""
        with self.app.test_request_context("/config",
                                           method="GET"):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            config = result.get("value")
            expected_entries = {"instance", "backendUrl", "browser_lang", "remote_user", "force_remote_user", "theme",
                                "translation_warning", "password_reset", "hsm_ready", "has_job_queue", "customization",
                                "custom_css", "customization_menu_file", "customization_baseline_file", "realms",
                                "show_node", "external_links", "login_text", "gdpr_link", "logo", "page_title",
                                "privacyideaVersionNumber", "passkey_login", "passkey_autofill"}
            self.assertSetEqual(expected_entries, set(config.keys()))

            self.assertEqual("static/customize", config["customization"])
            self.assertEqual("", config["custom_css"])
            self.assertEqual("", config["logo"])
            # Empty unless PI_PAGE_TITLE is set: the new UI then names a custom logo "privacyIDEA"
            self.assertEqual("", config["page_title"])
            self.assertEqual("", config["realms"])
            self.assertEqual("", config["show_node"])
            self.assertEqual("templates/menu.html", config["customization_menu_file"])
            self.assertEqual("templates/baseline.html", config["customization_baseline_file"])
            self.assertEqual("", config["login_text"])
            self.assertEqual(get_version_number(), config["privacyideaVersionNumber"])
            self.assertEqual(PasskeyLoginButtonOptions.SHOW, config["passkey_login"])
            self.assertIs(False, config["passkey_autofill"])

    def test_02_get_ui_config_custom_values(self):
        self.setUp_user_realms()
        self.setUp_user_realm2()
        self.app.config['PI_CUSTOMIZATION'] = '/my/custom/path'
        self.app.config["PI_LOGO"] = 'mylogo.png'
        self.app.config["PI_PAGE_TITLE"] = 'My Custom Title'

        set_policy("ui", scope=SCOPE.WEBUI,
                   action=f"{PolicyAction.REALMDROPDOWN}={self.realm1} {self.realm2},{PolicyAction.SHOW_NODE},"
                          f"{PolicyAction.CUSTOM_MENU}=myMenu.html,{PolicyAction.LOGIN_TEXT}=Please log in,"
                          f"{PolicyAction.PASSKEY_LOGIN}=hide,{PolicyAction.PASSKEY_AUTOFILL}")

        with self.app.test_request_context("/config",
                                           method="GET"):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            config = result.get("value")

            self.assertEqual("my/custom/path", config["customization"])
            self.assertEqual("", config["custom_css"])
            self.assertEqual("mylogo.png", config["logo"])
            self.assertEqual("My Custom Title", config["page_title"])
            self.assertEqual("realm1,realm2", config["realms"])
            self.assertEqual("Node1", config["show_node"])
            self.assertEqual("myMenu.html", config["customization_menu_file"])
            self.assertEqual("templates/baseline.html", config["customization_baseline_file"])
            self.assertEqual("Please log in", config["login_text"])
            self.assertEqual("hide", config["passkey_login"])
            self.assertIs(True, config["passkey_autofill"])

    def test_03_get_ui_config_deactivated(self):
        """When PI_UI_DEACTIVATED, get_render_context returns {} (only logo and page title are appended by endpoint)."""
        self.app.config['PI_UI_DEACTIVATED'] = True
        with self.app.test_request_context("/config", method="GET"):
            res = self.app.full_dispatch_request()
        self.app.config['PI_UI_DEACTIVATED'] = False
        self.assertEqual(res.status_code, 200)
        self.assertNotIn("instance", res.json["result"]["value"])

    def _get_ui_config(self, environ_base: dict | None = None, headers: dict | None = None) -> dict:
        with self.app.test_request_context("/config", method="GET", environ_base=environ_base, headers=headers):
            response = self.app.full_dispatch_request()
        self.assertEqual(200, response.status_code, response.json)
        return response.json["result"]["value"]

    def test_04_policy_error_uses_default_value(self):
        # Each policy of the start page has a userinfo condition, and the start page has no user. With "Condition is
        # true", the policy applies. With "Raise an error", the setting of the policy uses its default value, and the
        # log file names the action.
        delete_all_policies()
        self.setUp_user_realms()
        self.setUp_sqlite_resolver_realm("testuser.sqlite", "sqliterealm")
        self.addCleanup(delete_resolver, "sqlite_resolver")
        self.addCleanup(delete_realm, "sqliterealm")
        self.addCleanup(delete_all_policies)
        # REMOTE_USER names an account that does not exist, so the remote_user policy also has no user
        environ_base = {"REMOTE_USER": "unknown_user"}
        cases = [
            (SCOPE.WEBUI, PolicyAction.REALMDROPDOWN, self.realm1, lambda config: config["realms"], self.realm1, ""),
            (SCOPE.WEBUI, PolicyAction.SHOW_NODE, None, lambda config: config["show_node"], "Node1", ""),
            (SCOPE.WEBUI, PolicyAction.CUSTOM_MENU, "myMenu.html", lambda config: config["customization_menu_file"],
             "myMenu.html", "templates/menu.html"),
            (SCOPE.WEBUI, PolicyAction.CUSTOM_BASELINE, "myBaseline.html",
             lambda config: config["customization_baseline_file"], "myBaseline.html", "templates/baseline.html"),
            (SCOPE.WEBUI, PolicyAction.LOGIN_TEXT, "Please log in", lambda config: config["login_text"],
             "Please log in", ""),
            (SCOPE.WEBUI, PolicyAction.GDPR_LINK, "https://privacy.example.com", lambda config: config["gdpr_link"],
             "https://privacy.example.com", ""),
            (SCOPE.WEBUI, PolicyAction.PASSKEY_LOGIN, PasskeyLoginButtonOptions.HIDE,
             lambda config: config["passkey_login"], PasskeyLoginButtonOptions.HIDE, PasskeyLoginButtonOptions.SHOW),
            (SCOPE.WEBUI, PolicyAction.PASSKEY_AUTOFILL, None, lambda config: config["passkey_autofill"], True, False),
            (SCOPE.WEBUI, PolicyAction.REMOTE_USER, REMOTE_USER.FORCE,
             lambda config: (config["remote_user"], config["force_remote_user"]), ("unknown_user", True), ("", False)),
            (SCOPE.USER, PolicyAction.PASSWORDRESET, None, lambda config: config["password_reset"], True, False),
            # An active hide_version policy removes the version number from the answer
            (SCOPE.HARDENING, PolicyAction.HIDE_VERSION, None, lambda config: config.get("privacyideaVersionNumber"),
             None, get_version_number()),
        ]
        for scope, action, action_value, read_setting, policy_setting, default_setting in cases:
            with self.subTest(action=action):
                policy_action = f"{action}={action_value}" if action_value else action
                set_policy("start_page", scope=scope, action=policy_action,
                           conditions=userinfo_condition(ConditionHandleMissingData.IS_TRUE))
                self.assertEqual(policy_setting, read_setting(self._get_ui_config(environ_base=environ_base)))

                set_policy("start_page", scope=scope, action=policy_action,
                           conditions=userinfo_condition(ConditionHandleMissingData.RAISE_ERROR))
                with self.assertLogs("privacyidea.webui.login", level="ERROR") as captured_logs:
                    config = self._get_ui_config(environ_base=environ_base)
                self.assertEqual(default_setting, read_setting(config))
                self.assertEqual(1, len(captured_logs.output), captured_logs.output)
                self.assertIn(f"'{action}'", captured_logs.output[0])
                delete_policy("start_page")

    def test_05_policy_error_keeps_other_settings(self):
        # The login text policy compares the user agent with "contains", which needs a list. The remote_user policy
        # raises an error for its userinfo condition. These errors change only the login text and REMOTE_USER. The
        # other policies of the start page still apply, also password_reset, which is checked after remote_user.
        delete_all_policies()
        self.setUp_user_realms()
        self.setUp_sqlite_resolver_realm("testuser.sqlite", "sqliterealm")
        self.addCleanup(delete_resolver, "sqlite_resolver")
        self.addCleanup(delete_realm, "sqliterealm")
        self.addCleanup(delete_all_policies)
        set_policy("login_text", scope=SCOPE.WEBUI, action=f"{PolicyAction.LOGIN_TEXT}=Please log in",
                   conditions=[(ConditionSection.HTTP_REQUEST_HEADER, "User-Agent", PrimaryComparators.CONTAINS,
                                "Mozilla", True)])
        set_policy("remote_user", scope=SCOPE.WEBUI, action=f"{PolicyAction.REMOTE_USER}={REMOTE_USER.FORCE}",
                   conditions=userinfo_condition(ConditionHandleMissingData.RAISE_ERROR))
        set_policy("start_page", scope=SCOPE.WEBUI,
                   action=f"{PolicyAction.GDPR_LINK}=https://privacy.example.com,"
                          f"{PolicyAction.REALMDROPDOWN}={self.realm1}")
        set_policy("password_reset", scope=SCOPE.USER, action=PolicyAction.PASSWORDRESET)
        with self.assertLogs("privacyidea.webui.login", level="ERROR") as captured_logs:
            config = self._get_ui_config(environ_base={"REMOTE_USER": "unknown_user"},
                                         headers={"User-Agent": "Mozilla/5.0"})
        self.assertEqual("", config["login_text"])
        self.assertEqual("", config["remote_user"])
        self.assertFalse(config["force_remote_user"])
        self.assertEqual("https://privacy.example.com", config["gdpr_link"])
        self.assertEqual(self.realm1, config["realms"])
        self.assertTrue(config["password_reset"])
        self.assertEqual(2, len(captured_logs.output), captured_logs.output)
        self.assertIn(f"'{PolicyAction.REMOTE_USER}'", captured_logs.output[0])
        self.assertIn(f"'{PolicyAction.LOGIN_TEXT}'", captured_logs.output[1])

    def test_06_conflicting_policies_use_default_value(self):
        # Two login text policies with the same priority define different texts. The start page shows no login text.
        delete_all_policies()
        set_policy("login_text_1", scope=SCOPE.WEBUI, action=f"{PolicyAction.LOGIN_TEXT}=Hello", priority=1)
        set_policy("login_text_2", scope=SCOPE.WEBUI, action=f"{PolicyAction.LOGIN_TEXT}=Welcome", priority=1)
        self.addCleanup(delete_all_policies)
        with self.assertLogs("privacyidea.webui.login", level="ERROR") as captured_logs:
            config = self._get_ui_config()
        self.assertEqual("", config["login_text"])
        self.assertIn(f"'{PolicyAction.LOGIN_TEXT}'", captured_logs.output[0])

    def test_07_config_contains_no_policy_definitions(self):
        # The answer of /config contains the settings of the start page, but not the policies that define them
        delete_all_policies()
        self.setUp_user_realms()
        set_policy("random_pin_policy", scope=SCOPE.USER, action=f"{PolicyAction.OTPPINSETRANDOM}=12",
                   realm=self.realm1, user="alice,bob", client="10.1.0.0/16")
        self.addCleanup(delete_all_policies)
        with self.app.test_request_context("/config", method="GET"):
            response = self.app.full_dispatch_request()
        self.assertEqual(200, response.status_code, response.json)
        response_text = response.get_data(as_text=True)
        for policy_detail in ["random_pin_policy", "10.1.0.0/16", PolicyAction.OTPPINSETRANDOM]:
            self.assertNotIn(policy_detail, response_text)

    def test_08_passkey_autofill_needs_passkey_login_without_username(self):
        # /auth refuses a passkey login without a username if WEBUI_PASSKEY_LOGIN_ENABLED is off. Then the login page
        # does not offer the passkeys in the username field, also with the passkey_autofill policy.
        delete_all_policies()
        set_policy("autofill", scope=SCOPE.WEBUI, action=PolicyAction.PASSKEY_AUTOFILL)
        self.addCleanup(delete_all_policies)
        self.assertIs(True, self._get_ui_config()["passkey_autofill"])
        for passkey_login_enabled, expected_autofill in [(False, False), (True, True)]:
            with self.subTest(passkey_login_enabled=passkey_login_enabled):
                with mock.patch.dict(self.app.config, {"WEBUI_PASSKEY_LOGIN_ENABLED": passkey_login_enabled}):
                    self.assertIs(expected_autofill, self._get_ui_config()["passkey_autofill"])


class NewUIRoutingTestCase(MyTestCase):
    """Tests for the new Angular i18n routing logic."""

    _mock_response = Response(b"<html>index</html>", mimetype="text/html")

    def test_root_redirects_to_locale_when_build_exists(self):
        """GET / with German Accept-Language redirects to /app/v2/de/ when build exists."""
        with mock.patch("privacyidea.webui.login.os.path.isfile", return_value=True):
            with self.app.test_request_context("/", method="GET", headers={"Accept-Language": "de"}):
                res = self.app.full_dispatch_request()
        self.assertEqual(res.status_code, 302)
        self.assertIn("/app/v2/de/", res.location)

    def test_root_redirect_keeps_query_string(self):
        cases = (("de", "kiosk=1&next=%2Ftokens", "/app/v2/de/?kiosk=1&next=%2Ftokens"),
                 ("en", "kiosk=1", "/app/v2/?kiosk=1"),
                 ("en", "", "/app/v2/"))
        for language, query_string, location in cases:
            with self.subTest(language=language, query_string=query_string):
                with mock.patch("privacyidea.webui.login.os.path.isfile", return_value=True):
                    with self.app.test_request_context("/", method="GET", query_string=query_string,
                                                       headers={"Accept-Language": language}):
                        res = self.app.full_dispatch_request()
                self.assertEqual(302, res.status_code)
                self.assertEqual(location, res.location)

    def test_root_does_not_redirect_when_build_missing(self):
        """GET / with German Accept-Language falls back to old UI when no build."""
        with mock.patch("privacyidea.webui.login.os.path.isfile", return_value=False), \
             mock.patch("privacyidea.webui.login.render_template", return_value="<html></html>"):
            with self.app.test_request_context("/", method="GET", headers={"Accept-Language": "de"}):
                res = self.app.full_dispatch_request()
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.mimetype, "text/html")

    def test_root_redirects_to_app_v2_for_english(self):
        """GET / with English redirects to /app/v2/ when build exists."""
        with mock.patch("privacyidea.webui.login.os.path.isfile", return_value=True):
            with self.app.test_request_context("/", method="GET", headers={"Accept-Language": "en"}):
                res = self.app.full_dispatch_request()
        self.assertEqual(res.status_code, 302)
        self.assertIn("/app/v2/", res.location)

    def test_root_falls_back_to_old_ui_when_no_build(self):
        """GET / falls back to old Jinja2 UI when no Angular build exists."""
        with mock.patch("privacyidea.webui.login.os.path.isfile", return_value=False), \
             mock.patch("privacyidea.webui.login.render_template", return_value="<html></html>"):
            with self.app.test_request_context("/", method="GET"):
                res = self.app.full_dispatch_request()
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.mimetype, "text/html")

    def test_locale_route_serves_index(self):
        """GET /app/v2/de/ serves the German index.html."""
        with mock.patch("privacyidea.webui.login._serve_locale", return_value=self._mock_response):
            with self.app.test_request_context("/app/v2/de/", method="GET"):
                res = self.app.full_dispatch_request()
        self.assertEqual(res.status_code, 200)

    def test_locale_route_with_subpath_serves_index(self):
        """GET /app/v2/de/tokens serves the German index.html (SPA fallback)."""
        with mock.patch("privacyidea.webui.login._serve_locale", return_value=self._mock_response):
            with self.app.test_request_context("/app/v2/de/tokens", method="GET"):
                res = self.app.full_dispatch_request()
        self.assertEqual(res.status_code, 200)

    def test_english_spa_fallback_serves_index(self):
        """GET /app/v2/some-route/ serves English index.html via 404 fallback."""
        with mock.patch("privacyidea.webui.login._serve_locale", return_value=self._mock_response):
            with self.app.test_request_context("/app/v2/tokens/", method="GET",
                                               headers={"Accept": "text/html,*/*"}):
                res = self.app.full_dispatch_request()
        self.assertEqual(res.status_code, 200)

    def test_locale_route_without_trailing_slash_redirects(self):
        """GET /app/v2/de (no trailing slash) redirects to /app/v2/de/."""
        with self.app.test_request_context("/app/v2/de", method="GET"):
            res = self.app.full_dispatch_request()
        self.assertIn(res.status_code, [301, 302, 308])
        self.assertIn("/app/v2/de/", res.location)

    def test_canonicalization_redirect_preserves_query_string(self):
        """GET /app/v2/DE/?next=/tokens preserves query string in redirect to /app/v2/de/."""
        with self.app.test_request_context("/app/v2/DE/?next=/tokens", method="GET"):
            res = self.app.full_dispatch_request()
        self.assertIn(res.status_code, [301, 302, 308])
        self.assertIn("/app/v2/de/", res.location)
        self.assertIn("next=/tokens", res.location)

    def test_unknown_locale_falls_back_to_english(self):
        """GET /app/v2/invalid/ falls back to English when locale not in list."""
        def serve_side_effect(locale):
            return self._mock_response if locale == "en" else None

        with mock.patch("privacyidea.webui.login._serve_locale", side_effect=serve_side_effect):
            with self.app.test_request_context("/app/v2/invalid/", method="GET",
                                               headers={"Accept": "text/html,*/*"}):
                res = self.app.full_dispatch_request()
        self.assertIn(res.status_code, [200, 302])

    def test_non_locale_segment_uses_accept_language(self):
        """GET /app/v2/<app-route> resolves the SPA shell via the preferred locale
        (here Accept-Language: de) instead of always defaulting to English."""
        served = []

        def serve_side_effect(locale):
            served.append(locale)
            return self._mock_response

        with mock.patch("privacyidea.webui.login._serve_locale", side_effect=serve_side_effect):
            with self.app.test_request_context("/app/v2/login", method="GET",
                                               headers={"Accept": "text/html,*/*",
                                                        "Accept-Language": "de"}):
                res = self.app.full_dispatch_request()
        self.assertEqual(res.status_code, 200)
        self.assertEqual(served[0], "de")

    def test_non_locale_segment_cookie_wins_over_accept_language(self):
        """The pi_ui_locale cookie (set by the language switcher) takes precedence
        over Accept-Language when resolving a non-locale segment."""
        served = []

        def serve_side_effect(locale):
            served.append(locale)
            return self._mock_response

        with mock.patch("privacyidea.webui.login._serve_locale", side_effect=serve_side_effect):
            with self.app.test_request_context("/app/v2/login", method="GET",
                                               headers={"Accept": "text/html,*/*",
                                                        "Accept-Language": "fr",
                                                        "Cookie": "pi_ui_locale=de"}):
                res = self.app.full_dispatch_request()
        self.assertEqual(res.status_code, 200)
        self.assertEqual(served[0], "de")

    def test_zh_hant_underscore_mapper_uses_hyphen_directory(self):
        """_serve_locale maps zh_Hant (ICU) to zh-Hant (BCP 47) build directory."""
        with mock.patch("privacyidea.webui.login.os.path.isfile") as mock_isfile:
            mock_isfile.return_value = False
            with self.app.test_request_context("/"):
                from privacyidea.webui.login import _serve_locale
                _serve_locale("zh_Hant")
                checked_path = mock_isfile.call_args[0][0]
                self.assertIn("zh-Hant", checked_path)
                self.assertNotIn("zh_Hant", checked_path)

    def test_zh_hant_hyphen_accepted_by_serve_locale(self):
        """_serve_locale also accepts zh-Hant (BCP 47 URL form) and serves zh-Hant build."""
        with mock.patch("privacyidea.webui.login.os.path.isfile") as mock_isfile:
            mock_isfile.return_value = False
            with self.app.test_request_context("/"):
                from privacyidea.webui.login import _serve_locale
                _serve_locale("zh-Hant")
                # returns None (no build found) but did NOT reject due to whitelist
                checked_path = mock_isfile.call_args[0][0]
                self.assertIn("zh-Hant", checked_path)

    # --- app.py fallback handler coverage ---

    def test_fallback_app_v2_serves_spa_for_browser(self):
        """404 on /app/v2/unknown-route/ serves English SPA for browser requests."""
        with mock.patch("privacyidea.webui.login._serve_locale", return_value=self._mock_response):
            with self.app.test_request_context("/app/v2/unknown-route/", method="GET",
                                               headers={"Accept": "text/html,*/*"}):
                res = self.app.full_dispatch_request()
        self.assertEqual(res.status_code, 200)

    def test_fallback_app_v2_returns_404_for_api_client(self):
        """404 on /app/v2/unknown-route/ returns JSON 404 for API clients."""
        with mock.patch("privacyidea.webui.login._serve_locale", return_value=self._mock_response):
            with self.app.test_request_context("/app/v2/unknown-route/", method="GET",
                                               headers={"Accept": "application/json"}):
                res = self.app.full_dispatch_request()
        self.assertEqual(res.status_code, 404)

    def test_fallback_app_v2_redirects_to_root_when_no_build(self):
        """404 on /app/v2/ with no Angular build redirects to /."""
        with mock.patch("privacyidea.webui.login._serve_locale", return_value=None):
            with self.app.test_request_context("/app/v2/unknown-route/", method="GET",
                                               headers={"Accept": "text/html,*/*"}):
                res = self.app.full_dispatch_request()
        self.assertEqual(res.status_code, 302)
        self.assertIn("/", res.location)

    def test_fallback_general_serves_spa_for_browser(self):
        """404 on arbitrary path serves English SPA for browser requests."""
        with mock.patch("privacyidea.webui.login._serve_locale", return_value=self._mock_response):
            with self.app.test_request_context("/some-unknown-path", method="GET",
                                               headers={"Accept": "text/html,*/*"}):
                res = self.app.full_dispatch_request()
        self.assertIn(res.status_code, [200, 302])

    def test_fallback_general_returns_404_for_api_client(self):
        """404 on arbitrary path returns JSON 404 for API clients."""
        with mock.patch("privacyidea.webui.login._serve_locale", return_value=self._mock_response):
            with self.app.test_request_context("/some-unknown-path", method="GET",
                                               headers={"Accept": "application/json"}):
                res = self.app.full_dispatch_request()
        self.assertEqual(res.status_code, 404)

    def test_fallback_general_redirects_to_root_when_no_build(self):
        """404 on arbitrary path with no Angular build redirects to /."""
        with mock.patch("privacyidea.webui.login._serve_locale", return_value=None):
            with self.app.test_request_context("/some-unknown-path", method="GET",
                                               headers={"Accept": "text/html,*/*"}):
                res = self.app.full_dispatch_request()
        self.assertEqual(res.status_code, 302)
        self.assertIn("/", res.location)

    def test_fallback_general_extracts_locale_prefix(self):
        """404 on /<locale>/path (browser) extracts the locale prefix and serves that build.

        The other general-branch tests use a path with no locale prefix, so they only
        exercise the ``else "en"`` default. This drives the ``locale_prefix_match.group(1)``
        extraction with a real locale.
        """
        served_locales = []

        def record_locale(locale):
            served_locales.append(locale)
            return self._mock_response

        with mock.patch("privacyidea.webui.login._serve_locale", side_effect=record_locale):
            with self.app.test_request_context("/de/some-page", method="GET",
                                               headers={"Accept": "text/html,*/*"}):
                res = self.app.full_dispatch_request()
        self.assertEqual(res.status_code, 200)
        self.assertEqual(served_locales[0], "de")

    def test_fallback_general_extracts_locale_at_path_end(self):
        """404 on /<locale> (no subpath, browser) matches the ``$`` anchor and extracts the locale."""
        served_locales = []

        def record_locale(locale):
            served_locales.append(locale)
            return self._mock_response

        with mock.patch("privacyidea.webui.login._serve_locale", side_effect=record_locale):
            with self.app.test_request_context("/fr", method="GET",
                                               headers={"Accept": "text/html,*/*"}):
                res = self.app.full_dispatch_request()
        self.assertEqual(res.status_code, 200)
        self.assertEqual(served_locales[0], "fr")

    def test_locale_route_unknown_locale_api_client_aborts_404(self):
        """GET /app/v2/invalid with Accept: application/json aborts 404 without an English fallback."""
        with self.app.test_request_context("/app/v2/invalid", method="GET",
                                           headers={"Accept": "application/json"}):
            res = self.app.full_dispatch_request()
        self.assertEqual(res.status_code, 404)

    def test_locale_route_unknown_locale_browser_no_en_build_redirects_to_root(self):
        """GET /app/v2/invalid (browser) with no English build ends at a redirect to /.

        The blueprint aborts 404 (``_serve_locale("en") or abort(404)``), which the app's
        404 errorhandler re-handles: for a browser with no build it redirects to /.
        """
        with mock.patch("privacyidea.webui.login._serve_locale", return_value=None):
            with self.app.test_request_context("/app/v2/invalid", method="GET",
                                               headers={"Accept": "text/html,*/*"}):
                res = self.app.full_dispatch_request()
        self.assertEqual(res.status_code, 302)
        self.assertIn("/", res.location)

    def test_serve_locale_returns_none_for_unknown_locale(self):
        """_serve_locale returns None for a locale not in the allowed list."""
        with self.app.test_request_context("/"):
            from privacyidea.webui.login import _serve_locale
            result = _serve_locale("totally-unknown-xyz")
        self.assertIsNone(result)

    def test_serve_locale_serves_index_when_file_exists(self):
        """_serve_locale returns a response when index.html exists."""
        with (mock.patch("privacyidea.webui.login.os.path.isfile", return_value=True),
             mock.patch("builtins.open", mock.mock_open(read_data="<html><head></head></html>"))):
            with self.app.test_request_context("/"):
                from privacyidea.webui.login import _serve_locale
                result = _serve_locale("de")
        self.assertIsNotNone(result)

    def test_serve_locale_rewrites_base_href_and_injects_script_root(self):
        """_serve_locale prepends SCRIPT_NAME to <base href> and passes it on in the
        pi-script-root meta tag, so the compiled bundle's absolute asset/API paths
        resolve when mounted under a sub-path."""
        index_html = ('<html><head><base href="/static/dist/privacyidea-webui/browser/en/">'
                     '</head><body></body></html>')
        with (mock.patch("privacyidea.webui.login.os.path.isfile", return_value=True),
             mock.patch("builtins.open", mock.mock_open(read_data=index_html))):
            with self.app.test_request_context("/", environ_overrides={"SCRIPT_NAME": "/pi"}):
                from privacyidea.webui.login import _serve_locale
                result = _serve_locale("en")
        self.assertIsNotNone(result)
        body = to_unicode(result.get_data())
        self.assertIn('<base href="/pi/static/dist/privacyidea-webui/browser/en/">', body)
        self.assertIn('<meta name="pi-script-root" content="/pi">', body)

    def test_serve_locale_no_script_root_leaves_base_href_unprefixed(self):
        """Mounted at the web server root (no SCRIPT_NAME), the base href and the
        script root meta tag stay unprefixed/empty."""
        index_html = ('<html><head><base href="/static/dist/privacyidea-webui/browser/en/">'
                     '</head><body></body></html>')
        with (mock.patch("privacyidea.webui.login.os.path.isfile", return_value=True),
             mock.patch("builtins.open", mock.mock_open(read_data=index_html))):
            with self.app.test_request_context("/"):
                from privacyidea.webui.login import _serve_locale
                result = _serve_locale("en")
        body = to_unicode(result.get_data())
        self.assertIn('<base href="/static/dist/privacyidea-webui/browser/en/">', body)
        self.assertIn('<meta name="pi-script-root" content="">', body)

    def test_serve_locale_carries_no_inline_script(self):
        """The server adds no inline script of its own to the served shell: the script root
        goes into a meta tag, which the CSP does not have to allow."""
        index_html = ('<html><head><base href="/static/dist/privacyidea-webui/browser/en/">'
                     '</head><body></body></html>')
        with (mock.patch("privacyidea.webui.login.os.path.isfile", return_value=True),
             mock.patch("builtins.open", mock.mock_open(read_data=index_html))):
            with self.app.test_request_context("/", environ_overrides={"SCRIPT_NAME": "/pi"}):
                from privacyidea.webui.login import _serve_locale
                result = _serve_locale("en")
        body = to_unicode(result.get_data())
        self.assertNotIn("<script>", body)

    def test_serve_locale_empties_the_csp_nonce_placeholder_without_csp(self):
        """Without PI_ENABLE_CSP there is no nonce: the placeholder becomes empty, so Angular puts
        no nonce on the style elements of the components."""
        index_html = (f'<html><head></head><body><app-root ngCspNonce="{CSP_NONCE_PLACEHOLDER}"></app-root>'
                      f'<script src="main.js" type="module" nonce="{CSP_NONCE_PLACEHOLDER}"></script></body></html>')
        with (mock.patch("privacyidea.webui.login.os.path.isfile", return_value=True),
              mock.patch("builtins.open", mock.mock_open(read_data=index_html))):
            with self.app.test_request_context("/"):
                from privacyidea.webui.login import _serve_locale
                result = _serve_locale("en")
        body = to_unicode(result.get_data())
        self.assertNotIn(CSP_NONCE_PLACEHOLDER, body)
        self.assertIn('<app-root ngCspNonce="">', body)
        self.assertIn('<script src="main.js" type="module" nonce="">', body)

    def test_serve_locale_escapes_the_script_root(self):
        """A mount point containing markup characters cannot break out of the meta tag."""
        index_html = '<html><head></head><body></body></html>'
        with (mock.patch("privacyidea.webui.login.os.path.isfile", return_value=True),
             mock.patch("builtins.open", mock.mock_open(read_data=index_html))):
            with self.app.test_request_context("/", environ_overrides={"SCRIPT_NAME": '/pi"><script>x</script>'}):
                from privacyidea.webui.login import _serve_locale
                result = _serve_locale("en")
        body = to_unicode(result.get_data())
        self.assertNotIn("<script>", body)
        self.assertIn("&lt;script&gt;", body)
        self.assertIn("&#34;", body)

    @contextmanager
    def _mounted_static_folder(self, path: str) -> Iterator[None]:
        """Point the app at another static folder for the duration of the block. Assigning the
        attribute is how create_app() applies PI_STATIC_FOLDER, so this exercises the same seam."""
        original = self.app.static_folder
        self.app.static_folder = path
        try:
            yield
        finally:
            self.app.static_folder = original

    @staticmethod
    def _write_bundle(static_folder: str, locale: str) -> str:
        """Create a minimal locale bundle in the layout _serve_locale expects and return its
        index.html. The <base href> mirrors the production baseHref of the Angular build,
        which resolves through the same static folder the bundle is read from."""
        browser_dir = os.path.join(static_folder, "dist", "privacyidea-webui", "browser", locale)
        os.makedirs(browser_dir)
        index_file = os.path.join(browser_dir, "index.html")
        with open(index_file, "w", encoding="utf-8") as f:
            f.write(f'<html><head><base href="/static/dist/privacyidea-webui/browser/{locale}/">'
                    '</head><body></body></html>')
        return index_file

    def test_serve_locale_reads_the_bundle_from_the_static_folder(self):
        """_serve_locale locates the bundle under <static folder>/dist/privacyidea-webui/browser/
        without any filesystem mocking, so the on-disk layout, the configured static folder and
        the Angular build output path have to agree for this to pass."""
        with tempfile.TemporaryDirectory() as static_folder:
            self._write_bundle(static_folder, "en")
            with self._mounted_static_folder(static_folder):
                with self.app.test_request_context("/", environ_overrides={"SCRIPT_NAME": "/pi"}):
                    from privacyidea.webui.login import _serve_locale
                    result = _serve_locale("en")
            self.assertIsNotNone(result)
            body = to_unicode(result.get_data())
        self.assertIn('<base href="/pi/static/dist/privacyidea-webui/browser/en/">', body)
        self.assertIn('<meta name="pi-script-root" content="/pi">', body)

    def test_serve_locale_reads_a_non_english_bundle_from_the_static_folder(self):
        """Each locale is a sibling directory under browser/, so a locale the build produced is
        served from its own subdirectory rather than the source-locale one."""
        with tempfile.TemporaryDirectory() as static_folder:
            self._write_bundle(static_folder, "de")
            with self._mounted_static_folder(static_folder):
                with self.app.test_request_context("/"):
                    from privacyidea.webui.login import _serve_locale
                    result = _serve_locale("de")
            self.assertIsNotNone(result)
            body = to_unicode(result.get_data())
        self.assertIn('<base href="/static/dist/privacyidea-webui/browser/de/">', body)

    def test_serve_locale_returns_none_when_the_static_folder_holds_no_bundle(self):
        """An empty static folder yields None, which is what makes the assertions above
        meaningful: they fail rather than silently pass if the layout stops matching."""
        with tempfile.TemporaryDirectory() as static_folder:
            with self._mounted_static_folder(static_folder):
                with self.app.test_request_context("/"):
                    from privacyidea.webui.login import _serve_locale
                    self.assertIsNone(_serve_locale("en"))

    def test_serve_locale_ignores_a_bundle_for_another_locale(self):
        """A built locale does not stand in for a missing one; only the requested locale's
        directory is consulted."""
        with tempfile.TemporaryDirectory() as static_folder:
            self._write_bundle(static_folder, "en")
            with self._mounted_static_folder(static_folder):
                with self.app.test_request_context("/"):
                    from privacyidea.webui.login import _serve_locale
                    self.assertIsNone(_serve_locale("de"))

    def test_root_redirect_to_locale_carries_script_root(self):
        """GET / (German) redirects to <SCRIPT_NAME>/app/v2/de/, not an unprefixed absolute path."""
        with mock.patch("privacyidea.webui.login.os.path.isfile", return_value=True):
            with self.app.test_request_context("/", method="GET", headers={"Accept-Language": "de"},
                                               environ_overrides={"SCRIPT_NAME": "/pi"}):
                res = self.app.full_dispatch_request()
        self.assertEqual(res.status_code, 302)
        self.assertEqual(res.location, "/pi/app/v2/de/")

    def test_root_redirect_to_english_carries_script_root(self):
        """GET / (English) redirects to <SCRIPT_NAME>/app/v2/, not an unprefixed absolute path."""
        with mock.patch("privacyidea.webui.login.os.path.isfile", return_value=True):
            with self.app.test_request_context("/", method="GET", headers={"Accept-Language": "en"},
                                               environ_overrides={"SCRIPT_NAME": "/pi"}):
                res = self.app.full_dispatch_request()
        self.assertEqual(res.status_code, 302)
        self.assertEqual(res.location, "/pi/app/v2/")

    def test_locale_canonicalization_redirect_carries_script_root(self):
        """GET /app/v2/DE/?next=/tokens (behind a sub-path mount) redirects to
        <SCRIPT_NAME>/app/v2/de/?next=/tokens."""
        with self.app.test_request_context("/app/v2/DE/?next=/tokens", method="GET",
                                           environ_overrides={"SCRIPT_NAME": "/pi"}):
            res = self.app.full_dispatch_request()
        self.assertIn(res.status_code, [301, 302, 308])
        self.assertEqual(res.location, "/pi/app/v2/de/?next=/tokens")

    def test_fallback_app_v2_redirect_to_root_carries_script_root(self):
        """404 on /app/v2/ with no Angular build redirects to <SCRIPT_NAME>/, not a bare /."""
        with mock.patch("privacyidea.webui.login._serve_locale", return_value=None):
            with self.app.test_request_context("/app/v2/unknown-route/", method="GET",
                                               headers={"Accept": "text/html,*/*"},
                                               environ_overrides={"SCRIPT_NAME": "/pi"}):
                res = self.app.full_dispatch_request()
        self.assertEqual(res.status_code, 302)
        self.assertEqual(res.location, "/pi/")

    def test_fallback_general_redirect_to_root_carries_script_root(self):
        """404 on an arbitrary path with no Angular build redirects to <SCRIPT_NAME>/, not a bare /."""
        with mock.patch("privacyidea.webui.login._serve_locale", return_value=None):
            with self.app.test_request_context("/some-unknown-path", method="GET",
                                               headers={"Accept": "text/html,*/*"},
                                               environ_overrides={"SCRIPT_NAME": "/pi"}):
                res = self.app.full_dispatch_request()
        self.assertEqual(res.status_code, 302)
        self.assertEqual(res.location, "/pi/")

    # --- Path traversal / injection security tests ---

    def _assert_serves_no_file(self, path: str) -> None:
        """A path must never return content read through it: either it is rejected, or it gets
        the same WebUI shell that any unknown route gets.

        Asserting on the status code alone only holds while no WebUI is built. Once there is a
        build, the fallback answers an unknown path with the application shell, which is a 200
        and is correct - the shell is a fixed file, nothing is read through the path. Comparing
        against the shell makes the test say what it means in both cases."""
        client = self.app.test_client()
        shell = client.get("/app/v2/", headers={"Accept": "text/html"})
        response = client.get(path, headers={"Accept": "text/html,*/*"})
        if response.status_code == 200:
            self.assertEqual(shell.data, response.data,
                             f"{path!r} returned something other than the WebUI shell")
        else:
            self.assertIn(response.status_code, (301, 302, 404), path)

    def test_path_traversal_in_locale_route_no_file_served(self):
        """GET /app/v2/../../etc/ must never serve a file outside the static folder.
        Werkzeug normalizes the path to /etc/ before routing."""
        self._assert_serves_no_file("/app/v2/../../etc/")

    def test_path_traversal_url_encoded_no_file_served(self):
        """URL-encoded traversal %2e%2e%2f must not bypass the whitelist."""
        self._assert_serves_no_file("/app/v2/%2e%2e%2fetc/")
        self._assert_serves_no_file("/app/v2/%2e%2e%2f%2e%2e%2fetc%2fpasswd")

    def test_serve_locale_path_traversal_rejected(self):
        """_serve_locale rejects locales that contain path traversal sequences."""
        with self.app.test_request_context("/"):
            from privacyidea.webui.login import _serve_locale
            self.assertIsNone(_serve_locale("../../etc/passwd"))
            self.assertIsNone(_serve_locale("../de"))
            self.assertIsNone(_serve_locale("de/../../etc"))

    def test_serve_locale_home_directory_rejected(self):
        """_serve_locale rejects attempts to access the home directory via ~ notation."""
        with self.app.test_request_context("/"):
            from privacyidea.webui.login import _serve_locale
            self.assertIsNone(_serve_locale("~"))
            self.assertIsNone(_serve_locale("~/"))
            self.assertIsNone(_serve_locale("~root"))
            self.assertIsNone(_serve_locale("~/.ssh/id_rsa"))

    def test_home_directory_route_no_file_served(self):
        """GET /app/v2/~/ and variants must never serve home directory content."""
        for path in ["/app/v2/~/", "/app/v2/~root/", "/app/v2/~/.ssh/id_rsa"]:
            self._assert_serves_no_file(path)

    def test_serve_locale_only_allows_whitelisted_locales(self):
        """_serve_locale never constructs a path for any locale not in PI_PREFERRED_LANGUAGE."""
        with mock.patch("privacyidea.webui.login.os.path.isfile") as mock_isfile:
            mock_isfile.return_value = False
            with self.app.test_request_context("/"):
                from privacyidea.webui.login import _serve_locale
                for bad_locale in ["unknown", "de/../fr", "DE", "EN", "zh_hant"]:
                    result = _serve_locale(bad_locale)
                    self.assertIsNone(result, f"Expected None for locale {bad_locale!r}")


class NewUIContentSecurityPolicyTestCase(OverrideConfigTestCase):
    """The WebUI with PI_ENABLE_CSP: the style elements of its components carry the nonce of the CSP
    header of the same response, and the policy allows no inline script."""

    class Config(TestingConfig):
        PI_ENABLE_CSP = True
        PI_FORCE_HTTPS = False

    # The index.html as the Angular build writes it when src/index.html has the ngCspNonce attribute
    # and the build does not inline the critical CSS: no inline style or script.
    built_index_html = ('<html><head><base href="/static/dist/privacyidea-webui/browser/en/">'
                        '<link rel="stylesheet" href="styles.css"></head><body>'
                        f'<app-root ngcspnonce="{CSP_NONCE_PLACEHOLDER}"></app-root>'
                        f'<script src="main.js" type="module" nonce="{CSP_NONCE_PLACEHOLDER}"></script>'
                        '</body></html>')

    def _get_index(self, path: str) -> Response:
        """Request *path* from a browser while the static folder holds a built English WebUI."""
        with tempfile.TemporaryDirectory() as static_folder:
            browser_dir = os.path.join(static_folder, "dist", "privacyidea-webui", "browser", "en")
            os.makedirs(browser_dir)
            with open(os.path.join(browser_dir, "index.html"), "w", encoding="utf-8") as index_file:
                index_file.write(self.built_index_html)
            original_static_folder = self.app.static_folder
            self.app.static_folder = static_folder
            try:
                with self.app.test_request_context(path, method="GET", headers={"Accept": "text/html"}):
                    response = self.app.full_dispatch_request()
            finally:
                self.app.static_folder = original_static_folder
        self.assertEqual(200, response.status_code)
        return response

    @staticmethod
    def _nonces_of_directives(response: Response) -> dict[str, list[str]]:
        nonces = {}
        for directive in response.headers["Content-Security-Policy"].split(";"):
            name, *sources = directive.split()
            nonces[name] = [source[len("'nonce-"):-1] for source in sources if source.startswith("'nonce-")]
        return nonces

    def _assert_index_carries_the_nonce_of_the_header(self, response: Response) -> str:
        nonces = self._nonces_of_directives(response)
        self.assertEqual(1, len(nonces["style-src"]))
        nonce = nonces["style-src"][0]
        # With a nonce in script-src, anyone who reads the nonce from <app-root> can add an inline script.
        self.assertEqual([], nonces["script-src"])
        self.assertEqual([], nonces["default-src"])
        body = to_unicode(response.get_data())
        self.assertNotIn(CSP_NONCE_PLACEHOLDER, body)
        self.assertIn(f'<app-root ngcspnonce="{nonce}">', body)
        return nonce

    def test_locale_route_serves_the_nonce_of_the_csp_header(self):
        self._assert_index_carries_the_nonce_of_the_header(self._get_index("/app/v2/en/"))

    def test_unknown_locale_serves_the_nonce_of_the_csp_header(self):
        """A deep link like /app/v2/tokens matches the locale route with an unknown locale."""
        self._assert_index_carries_the_nonce_of_the_header(self._get_index("/app/v2/tokens"))

    def test_spa_fallback_serves_the_nonce_of_the_csp_header(self):
        """/app/v2/ and paths outside /app/v2/ match no route and reach the WebUI through the 404 handler,
        which also gets the nonce of the request."""
        for path in ["/app/v2/", "/tokens"]:
            with self.subTest(path=path):
                self._assert_index_carries_the_nonce_of_the_header(self._get_index(path))

    def test_each_response_gets_a_new_nonce(self):
        first_nonce = self._assert_index_carries_the_nonce_of_the_header(self._get_index("/app/v2/en/"))
        second_nonce = self._assert_index_carries_the_nonce_of_the_header(self._get_index("/app/v2/en/"))
        self.assertNotEqual(first_nonce, second_nonce)

    def test_csp_keeps_the_style_hashes_of_the_legacy_webui(self):
        response = self._get_index("/app/v2/en/")
        style_sources = [directive for directive in response.headers["Content-Security-Policy"].split(";")
                         if directive.split()[0] == "style-src"][0].split()
        for source in CSP["style-src"]:
            self.assertIn(source, style_sources)

    def test_webui_source_index_carries_the_nonce_placeholder(self):
        """Angular reads the nonce of <app-root> at runtime, and the server replaces the placeholder. This only
        works if src/index.html uses the placeholder that the server replaces."""
        source_index = pathlib.Path(privacyidea.__file__).parent / "static" / "src" / "index.html"
        self.assertIn(f'<app-root ngCspNonce="{CSP_NONCE_PLACEHOLDER}">', source_index.read_text(encoding="utf-8"))
