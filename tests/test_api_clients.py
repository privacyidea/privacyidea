from unittest import mock

from .base import MyApiTestCase, PWFILE

from privacyidea.lib.clients import hash_api_key, create_client
from privacyidea.lib.config import get_from_config, set_privacyidea_config, SYSCONF
from privacyidea.lib.conditional_access.authentication_event_types import AuthEventType
from privacyidea.lib.conditional_access.authentication_log import get_authentication_logs
from privacyidea.lib.remembered_device import create_remembered_device, user_identity
from privacyidea.lib.policy import set_policy, delete_policy, SCOPE
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.params import MAX_PAGE_SIZE
from privacyidea.lib.realm import set_realm, delete_realm
from privacyidea.lib.resolver import save_resolver, delete_resolver
from privacyidea.lib.user import User
from privacyidea.models import Client, RememberedDevice


class APIClientsTestCase(MyApiTestCase):
    """
    These tests do not rely on execution order or absolute row counts: each
    test creates the clients it needs and asserts on their specific ids.
    """

    def _create_client(self, display_name="My CP", client_type="privacyidea-cp"):
        with self.app.test_request_context('/clients/',
                                           data={"display_name": display_name,
                                                 "client_type": client_type},
                                           method='POST',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            return res.json['result']['value']

    def test_01_create_client_returns_key_once(self):
        value = self._create_client()
        # The plaintext key is returned exactly once, on creation.
        self.assertIn("api_key", value)
        self.assertEqual("My CP", value["display_name"])
        self.assertEqual("privacyidea-cp", value["client_type"])
        self.assertEqual("active", value["status"])
        self.assertNotIn("key_hash", value)
        client_id = value["id"]
        api_key = value["api_key"]

        # The key has the form pi_<key_id>_<secret>; the key_id is exposed, the
        # secret is not.
        self.assertEqual(f"pi_{value['key_id']}_{api_key.split('_', 2)[2]}", api_key)
        self.assertTrue(api_key.startswith(f"pi_{value['key_id']}_"), api_key)

        # Creation is audited (never with the plaintext key in it).
        create_audit = self.find_most_recent_audit_entry(info="*privacyidea-cp: My CP*")
        self.assertEqual(1, create_audit["success"])
        self.assertNotIn(api_key, str(create_audit))

        # The plaintext key is not retrievable via the API afterwards.
        with self.app.test_request_context(f'/clients/{client_id}',
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            client = res.json['result']['value'][0]
            self.assertNotIn("api_key", client)
            self.assertNotIn("key_hash", client)
            self.assertEqual(client["key_id"], value["key_id"])

        # Only the key id and the hash of the secret are persisted, never the
        # plaintext key or its secret half.
        stored = Client.query.filter_by(id=client_id).first()
        self.assertEqual(stored.key_id, value["key_id"])
        self.assertEqual(stored.key_hash, hash_api_key(api_key))
        self.assertNotIn(api_key.split("_", 2)[2], stored.key_hash)
        # An omitted config is persisted as an empty dict, never None/JSON null.
        self.assertEqual({}, stored.config)

    def test_02_list_contains_created_clients(self):
        a = self._create_client("List A", "privacyidea-keycloak")
        b = self._create_client("List B", "entraid-via-keycloak")
        with self.app.test_request_context('/clients/',
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            ids = [c["id"] for c in res.json['result']['value']]
            self.assertIn(a["id"], ids)
            self.assertIn(b["id"], ids)

    def test_03_update_client_status_and_name(self):
        client_id = self._create_client()["id"]
        with self.app.test_request_context(f'/clients/{client_id}',
                                           data={"display_name": "Renamed CP",
                                                 "status": "suspended"},
                                           method='PATCH',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            value = res.json['result']['value']
            self.assertEqual("Renamed CP", value["display_name"])
            self.assertEqual("suspended", value["status"])
        entry = self.find_most_recent_audit_entry(info=f"*Client ID: {client_id}*")
        self.assertEqual(1, entry["success"])

    def test_01b_create_client_rejects_unknown_client_type(self):
        with self.app.test_request_context('/clients/',
                                           data={"display_name": "Bad Type",
                                                 "client_type": "bogus"},
                                           method='POST',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            # An unknown client_type is a bad parameter (400), not accepted as free text.
            self.assertEqual(400, res.status_code, res)

    def test_03b_update_invalid_status_is_400(self):
        client_id = self._create_client()["id"]
        with self.app.test_request_context(f'/clients/{client_id}',
                                           data={"status": "bogus"},
                                           method='PATCH',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            # An invalid status is a bad parameter (400), not a missing resource (404).
            self.assertEqual(400, res.status_code, res)

    def test_03c_update_empty_display_name_is_noop(self):
        value = self._create_client()
        client_id = value["id"]
        with self.app.test_request_context(f'/clients/{client_id}',
                                           data={"display_name": "", "status": "suspended"},
                                           method='PATCH',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            updated = res.json['result']['value']
            # An empty display_name is ignored (not blanked); status still changes.
            self.assertEqual("My CP", updated["display_name"])
            self.assertEqual("suspended", updated["status"])

    def test_03d_config_is_never_none(self):
        # The model normalises config to a dict for any caller: nullable=False on
        # a JSON column does not stop a Python None (it stores JSON null).
        client = Client(display_name="x", client_type="privacyidea-cp",
                        key_id="k1", key_hash="h", config=None)
        self.assertEqual({}, client.config)
        client.config = None
        self.assertEqual({}, client.config)

    def test_04_rotate_key_invalidates_old(self):
        created = self._create_client()
        client_id = created["id"]
        old = Client.query.filter_by(id=client_id).first()
        old_hash, old_key_id = old.key_hash, old.key_id
        with self.app.test_request_context(f'/clients/{client_id}/rotate',
                                           method='POST',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            new_key = res.json['result']['value']["api_key"]
            self.assertNotEqual(new_key, created["api_key"])
        rotate_audit = self.find_most_recent_audit_entry(info=f"*Client ID: {client_id}*")
        self.assertEqual(1, rotate_audit["success"])
        self.assertNotIn(new_key, str(rotate_audit))

        # Rotation replaces both the public key id and the stored secret hash.
        stored = Client.query.filter_by(id=client_id).first()
        self.assertNotEqual(stored.key_id, old_key_id)
        self.assertNotEqual(stored.key_hash, old_hash)
        self.assertEqual(stored.key_hash, hash_api_key(new_key))

    def test_05_delete_client(self):
        client_id = self._create_client()["id"]
        with self.app.test_request_context(f'/clients/{client_id}',
                                           method='DELETE',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertEqual(res.json['result']['value'], client_id)
        entry = self.find_most_recent_audit_entry(info=f"*Client ID: {client_id}*")
        self.assertEqual(1, entry["success"])

        self.assertIsNone(Client.query.filter_by(id=client_id).first())

    def test_06_get_missing_client_404(self):
        with self.app.test_request_context('/clients/does-not-exist',
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(404, res.status_code, res)

    def test_07_create_requires_auth(self):
        # Without an admin auth token the endpoint must not be reachable.
        with self.app.test_request_context('/clients/',
                                           data={"display_name": "x",
                                                 "client_type": "privacyidea-keycloak"},
                                           method='POST'):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res)

    def test_08_key_prefix_with_underscore_rejected(self):
        # The key format splits on the first two underscores, so a prefix
        # containing '_' would desync key_id/secret; it must be rejected.
        from privacyidea.lib.clients import generate_api_key
        from privacyidea.lib.error import ParameterError
        self.assertRaises(ParameterError, generate_api_key, prefix="win_cp")


class APIClientAPIKeyMiddlewareTestCase(MyApiTestCase):

    def _create_client(self):
        with self.app.test_request_context('/clients/',
                                           data={"display_name": "Mw",
                                                 "client_type": "entraid-via-keycloak"},
                                           method='POST',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            return res.json['result']['value']

    def test_01_missing_header_allows_legacy(self):
        # A request without X-API-Key is not rejected by the client middleware.
        with self.app.test_request_context('/', method='GET'):
            res = self.app.full_dispatch_request()
            self.assertNotEqual(res.status_code, 401, res)

    def test_02_valid_key_accepted(self):
        client = self._create_client()
        with self.app.test_request_context('/', method='GET',
                                           headers={'X-API-Key': client["api_key"]}):
            res = self.app.full_dispatch_request()
            self.assertNotEqual(res.status_code, 401, res)

        stored = Client.query.filter_by(id=client["id"]).first()
        self.assertIsNotNone(stored.last_used_at)

    def test_03_invalid_key_ignored_on_non_client_endpoint(self):
        # The X-API-Key is optional identification: an unknown key must NOT lock
        # out an endpoint that does not use API-key auth.
        with self.app.test_request_context('/', method='GET',
                                           headers={'X-API-Key': 'pi_totally_wrong'}):
            self.assertNotEqual(self.app.full_dispatch_request().status_code, 401)
        # But an endpoint that requires an identified client still rejects it.
        with self.app.test_request_context('/validate/capabilities', method='GET',
                                           headers={'X-API-Key': 'pi_totally_wrong'}):
            self.assertEqual(401, self.app.full_dispatch_request().status_code)

    def test_04_suspended_key_ignored_but_not_identified(self):
        client = self._create_client()
        with self.app.test_request_context(f'/clients/{client["id"]}',
                                           data={"status": "suspended"},
                                           method='PATCH',
                                           headers={'Authorization': self.at}):
            self.assertEqual(200, self.app.full_dispatch_request().status_code)

        # A suspended key does not lock out a non-client endpoint ...
        with self.app.test_request_context('/', method='GET',
                                           headers={'X-API-Key': client["api_key"]}):
            self.assertNotEqual(self.app.full_dispatch_request().status_code, 401)
        # ... and no longer identifies a client (capabilities requires one).
        with self.app.test_request_context('/validate/capabilities', method='GET',
                                           headers={'X-API-Key': client["api_key"]}):
            self.assertEqual(401, self.app.full_dispatch_request().status_code)

    def test_05_stale_key_does_not_break_authenticated_request(self):
        # A request authenticated by other means (admin JWT) succeeds even if it
        # also carries an unknown X-API-Key header.
        with self.app.test_request_context('/clients/', method='GET',
                                           headers={'Authorization': self.at,
                                                    'X-API-Key': 'pi_totally_wrong'}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)

    def test_05b_key_resolution_error_does_not_500(self):
        # Identification is optional: an error while resolving the X-API-Key
        # (e.g. a transient DB failure) must leave the request unidentified and
        # let it proceed, never turn it into a 500.
        client = self._create_client()
        with mock.patch("privacyidea.api.before_after.identify_client_by_key",
                        side_effect=Exception("DB is down")):
            with self.app.test_request_context('/', method='GET',
                                               headers={'X-API-Key': client["api_key"]}):
                res = self.app.full_dispatch_request()
                self.assertNotEqual(res.status_code, 500, res)

    def test_05c_touch_client_failure_does_not_unidentify(self):
        # Refreshing last_used_at is best-effort: a write failure there must not
        # degrade an otherwise-valid active client to unidentified.
        client = self._create_client()
        with mock.patch("privacyidea.api.before_after.touch_client",
                        side_effect=Exception("DB write failed")):
            with self.app.test_request_context('/validate/capabilities', method='GET',
                                               headers={'X-API-Key': client["api_key"]}):
                res = self.app.full_dispatch_request()
                # Still identified: capabilities is reachable (200), not a 401.
                self.assertEqual(200, res.status_code, res)

    def test_06_suspended_key_not_blocked_but_audited(self):
        # A known key whose client is suspended does not block /validate/check,
        # but its use is recorded in the audit log (a real, issued key still in
        # use after it was disabled) and in the authentication log, as a
        # SUSPENDED_API_KEY_USED event conditional access can lock or notify on.
        self.setUp_user_realms()
        client = self._create_client()
        with self.app.test_request_context(f'/clients/{client["id"]}',
                                           data={"status": "suspended"}, method='PATCH',
                                           headers={'Authorization': self.at}):
            self.assertEqual(200, self.app.full_dispatch_request().status_code)

        logs_before = len(get_authentication_logs())
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius", "realm": self.realm1, "pass": "x"},
                                           headers={'X-API-Key': client["api_key"]}):
            res = self.app.full_dispatch_request()
            # Not blocked by the disabled key (normal validate, auth just fails).
            self.assertEqual(200, res.status_code, res)

        entry = self.find_most_recent_audit_entry(action_detail="*suspended API key presented*")
        self.assertIn("suspended API key presented", entry.get("action_detail", ""))

        # The suspended-key use is its own row, written as the response goes out and so behind the request's own
        # classification of the auth attempt itself (cornelius has no token in this test fixture, so NO_TOKEN).
        entries = get_authentication_logs()[logs_before:]
        self.assertEqual([AuthEventType.NO_TOKEN, AuthEventType.SUSPENDED_API_KEY_USED],
                         [entry.event_type for entry in entries])
        self.assertEqual({"client_id": client["id"]}, entries[-1].other_info)

    def test_06b_suspended_key_row_names_the_client_and_never_a_user(self):
        # The row says which client presented the key and nothing about a user. The request was not identified by
        # the key, so any user it carries is an unauthenticated claim the caller chose - and this event type is
        # trackable, so attributing the row to that name would let whoever holds a disabled key write
        # authentication-log rows against any account, which a policy counting them per user turns into a lockout.
        self.setUp_user_realms()
        client = self._create_client()
        with self.app.test_request_context(f'/clients/{client["id"]}',
                                           data={"status": "suspended"}, method='PATCH',
                                           headers={'Authorization': self.at}):
            self.assertEqual(200, self.app.full_dispatch_request().status_code)

        logs_before = len(get_authentication_logs())
        # /validate/remember_device requires an identified client, so a suspended key is answered with a 401 by an
        # error handler - the recording still happens, which is the case a before_request could not cover.
        with self.app.test_request_context('/validate/remember_device', method='POST',
                                           data={"user": "cornelius", "realm": self.realm1},
                                           headers={'X-API-Key': client["api_key"]}):
            self.assertEqual(401, self.app.full_dispatch_request().status_code)

        entries = get_authentication_logs()[logs_before:]
        self.assertEqual([AuthEventType.SUSPENDED_API_KEY_USED], [entry.event_type for entry in entries])
        self.assertEqual({"client_id": client["id"]}, entries[0].other_info)
        self.assertIsNone(entries[0].username)
        self.assertIsNone(entries[0].resolver)
        self.assertIsNone(entries[0].uid)

    def test_06c_suspended_key_is_recorded_outside_the_validate_blueprint(self):
        # The signal follows the key, not the blueprint: it used to be recorded only by /validate's own
        # before_request, so a suspended key on an admin or token endpoint went unreported.
        client = self._create_client()
        with self.app.test_request_context(f'/clients/{client["id"]}',
                                           data={"status": "suspended"}, method='PATCH',
                                           headers={'Authorization': self.at}):
            self.assertEqual(200, self.app.full_dispatch_request().status_code)

        logs_before = len(get_authentication_logs())
        with self.app.test_request_context('/token/', method='GET',
                                           headers={'Authorization': self.at,
                                                    'X-API-Key': client["api_key"]}):
            self.assertEqual(200, self.app.full_dispatch_request().status_code)

        entries = get_authentication_logs()[logs_before:]
        self.assertEqual([AuthEventType.SUSPENDED_API_KEY_USED], [entry.event_type for entry in entries])
        self.assertEqual("/token", entries[0].endpoint)

    def test_07_unknown_key_is_not_audited(self):
        # An unknown/garbage key must NOT create an audit note (avoid flooding).
        self.setUp_user_realms()
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius", "realm": self.realm1, "pass": "x"},
                                           headers={'X-API-Key': 'pi_deadbeef00000000_nope'}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
        entry = self.find_most_recent_audit_entry()
        self.assertNotIn("API key presented", entry.get("action_detail", "") or "")


class APIClientRememberedDevicesTestCase(MyApiTestCase):
    """
    Listing and revoking a client's persistent remember-device devices.
    Order-independent: each test creates its own client(s) and devices.
    """

    def setUp(self):
        self.setUp_user_realms()
        # Devices bind to a resolver-stable identity, so use a real user.
        self.identity = user_identity(User(login="cornelius", realm=self.realm1))

    def _device(self, client_id, login="cornelius", realm=None):
        identity = user_identity(User(login=login, realm=realm or self.realm1))
        device, _cookie = create_remembered_device(identity, client_id)
        return device

    def _revoke_all(self, client_id, **params):
        with self.app.test_request_context(f'/clients/{client_id}/remembered_devices',
                                           query_string=params, method='DELETE',
                                           headers={'Authorization': self.at}):
            return self.app.full_dispatch_request()

    def _list_user_devices(self, **params):
        with self.app.test_request_context('/clients/remembered_devices', query_string=params, method='GET',
                                           headers={'Authorization': self.at}):
            return self.app.full_dispatch_request()

    def test_01_list_devices(self):
        client, _key = create_client("devices client", "privacyidea-cp")
        device, _cookie = create_remembered_device(self.identity, client.id, ip_address="10.0.0.9",
                                               user_agent="curl")

        with self.app.test_request_context(f'/clients/{client.id}/remembered_devices',
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            page = res.json['result']['value']
            self.assertEqual(1, page['count'])
            self.assertIsNone(page['prev'])
            self.assertIsNone(page['next'])
            devices = page['devices']
            self.assertEqual(1, len(devices))
            entry = devices[0]
            self.assertEqual(entry["device_id"], device.device_id)
            # The secret series_id (the cookie's credential half) is never listed.
            self.assertNotIn("series_id", entry)
            # The stored identity is the resolver-stable triple; the login is
            # resolved best-effort for display.
            self.assertEqual(self.identity.user_id, entry["user_id"])
            self.assertEqual(self.identity.resolver, entry["resolver"])
            self.assertEqual(self.realm1, entry["realm"])
            self.assertEqual("cornelius", entry["user"])
            self.assertEqual("10.0.0.9", entry["ip_address"])
            # Timestamps are serialised UTC-aware so the WebUI does not shift them.
            self.assertTrue(entry["expires_at"].endswith("+00:00"), entry["expires_at"])
            self.assertTrue(entry["created_at"].endswith("+00:00"), entry["created_at"])
            # The rotating token/counter must never be exposed.
            self.assertNotIn("counter", entry)

    def test_01c_list_devices_paginates(self):
        client, _key = create_client("paginated devices client", "privacyidea-cp")
        devices = [self._device(client.id) for _ in range(5)]

        with self.app.test_request_context(f'/clients/{client.id}/remembered_devices',
                                           method='GET', query_string={"page": 1, "pagesize": 2},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            page = res.json['result']['value']
            self.assertEqual(5, page['count'])
            self.assertEqual(2, len(page['devices']))
            self.assertIsNone(page['prev'])
            self.assertEqual(2, page['next'])
            # Newest first.
            self.assertEqual(devices[-1].device_id, page['devices'][0]['device_id'])

        with self.app.test_request_context(f'/clients/{client.id}/remembered_devices',
                                           method='GET', query_string={"page": 3, "pagesize": 2},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            page = res.json['result']['value']
            self.assertEqual(5, page['count'])
            self.assertEqual(1, len(page['devices']))
            self.assertEqual(2, page['prev'])
            self.assertIsNone(page['next'])

    def test_01c2_list_devices_rejects_invalid_pagination(self):
        client, _key = create_client("pagination guard client", "privacyidea-cp")
        for _ in range(3):
            self._device(client.id)

        # A non-numeric value is answered with a parameter error naming the
        # offending parameter.
        for query in ({"page": "abc"}, {"pagesize": "abc"}):
            with self.app.test_request_context(f'/clients/{client.id}/remembered_devices',
                                               method='GET', query_string=query,
                                               headers={'Authorization': self.at}):
                res = self.app.full_dispatch_request()
                self.assertEqual(400, res.status_code, res)
                self.assertEqual(905, res.json['result']['error']['code'])

        # Values below 1 are floored to the first page rather than producing a
        # negative OFFSET, which PostgreSQL rejects outright.
        for query in ({"page": "0", "pagesize": "2"}, {"page": "-4", "pagesize": "2"}):
            with self.app.test_request_context(f'/clients/{client.id}/remembered_devices',
                                               method='GET', query_string=query,
                                               headers={'Authorization': self.at}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res)
                page = res.json['result']['value']
                self.assertEqual(3, page['count'])
                self.assertEqual(2, len(page['devices']))
                self.assertIsNone(page['prev'])

        # An oversized page size is capped, so one request cannot ask for an
        # unbounded number of rows.
        with self.app.test_request_context(f'/clients/{client.id}/remembered_devices',
                                           method='GET', query_string={"pagesize": str(MAX_PAGE_SIZE + 500)},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertEqual(3, res.json['result']['value']['count'])

    def test_01d_list_devices_realm_filter(self):
        set_realm("xclistfilter", [{"name": self.resolvername1}])
        client, _key = create_client("realm filtered client", "privacyidea-cp")
        in_realm = self._device(client.id, "cornelius", realm="xclistfilter").device_id
        other_realm = self._device(client.id, "cornelius", realm=self.realm1).device_id

        with self.app.test_request_context(f'/clients/{client.id}/remembered_devices',
                                           method='GET', query_string={"realm": "xclistfilter"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            page = res.json['result']['value']
            self.assertEqual(1, page['count'])
            self.assertEqual(in_realm, page['devices'][0]['device_id'])
            self.assertNotIn(other_realm, {d['device_id'] for d in page['devices']})

        with self.app.test_request_context(f'/clients/{client.id}/remembered_devices',
                                           method='GET', query_string={"realm": "does-not-exist"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code, res)

    def _list_client_devices_response(self, client_id, **params):
        with self.app.test_request_context(f'/clients/{client_id}/remembered_devices', query_string=params,
                                           method='GET', headers={'Authorization': self.at}):
            return self.app.full_dispatch_request()

    def _list_client_devices(self, client_id, **params):
        res = self._list_client_devices_response(client_id, **params)
        self.assertEqual(200, res.status_code, res.json)
        return {entry["device_id"] for entry in res.json['result']['value']['devices']}

    def test_01e_list_devices_username_filter(self):
        set_realm("xcuserfilter", [{"name": self.resolvername1}])
        self.addCleanup(delete_realm, "xcuserfilter")
        client, _key = create_client("user filtered client", "privacyidea-cp")
        self._device(client.id, "cornelius")
        cornelius_other_realm = self._device(client.id, "cornelius", realm="xcuserfilter").device_id
        self._device(client.id, "selfservice", realm="xcuserfilter")

        self.assertSetEqual({cornelius_other_realm},
                            self._list_client_devices(client.id, username="cornelius", realm="xcuserfilter"))
        # A login that does not resolve, or a wildcard, matches no device instead of failing the request
        self.assertSetEqual(set(), self._list_client_devices(client.id, username="nobody-has-this-login",
                                                             realm="xcuserfilter"))
        self.assertSetEqual(set(), self._list_client_devices(client.id, username="corn*", realm="xcuserfilter"))
        # The login is only looked up in one realm
        res = self._list_client_devices_response(client.id, username="cornelius")
        self.assertEqual(400, res.status_code, res.json)
        self.assertIn("A 'realm' is required when filtering by 'username'", res.json["result"]["error"]["message"])

    def test_01f_list_devices_ip_address_and_user_agent_filter(self):
        client, _key = create_client("ip filtered client", "privacyidea-cp")
        office, _cookie = create_remembered_device(self.identity, client.id, ip_address="10.0.0.1",
                                                   user_agent="Mozilla/5.0")
        remote, _cookie = create_remembered_device(self.identity, client.id, ip_address="192.168.1.1",
                                                   user_agent="curl/8.5")

        self.assertSetEqual({office.device_id}, self._list_client_devices(client.id, ip_address="10.0.0.1"))
        self.assertSetEqual({remote.device_id}, self._list_client_devices(client.id, user_agent="CURL*"))
        self.assertSetEqual(set(), self._list_client_devices(client.id, ip_address="10.*", user_agent="curl*"))

    def test_01g_list_devices_sorted(self):
        client, _key = create_client("sorted client", "privacyidea-cp")
        office, _cookie = create_remembered_device(self.identity, client.id, ip_address="10.0.0.1")
        remote, _cookie = create_remembered_device(self.identity, client.id, ip_address="192.168.1.1")

        for sort_dir, expected in [("asc", [office.device_id, remote.device_id]),
                                   ("desc", [remote.device_id, office.device_id])]:
            with self.subTest(sort_dir=sort_dir):
                res = self._list_client_devices_response(client.id, sortby="ip_address", sortdir=sort_dir)
                self.assertEqual(200, res.status_code, res.json)
                self.assertListEqual(expected, [entry["device_id"]
                                                for entry in res.json['result']['value']['devices']])

    def test_01h_list_devices_refuses_an_unknown_sort_order(self):
        client, _key = create_client("unsortable client", "privacyidea-cp")
        # Also when the user does not resolve and no device is read
        for params, message in [
                ({"sortby": "user"}, "Remembered devices cannot be sorted by 'user'"),
                ({"sortdir": "up"}, "The sort direction must be 'asc' or 'desc', not 'up'"),
                ({"sortby": "user", "username": "nobody-has-this-login", "realm": self.realm1},
                 "Remembered devices cannot be sorted by 'user'")]:
            with self.subTest(params=params):
                res = self._list_client_devices_response(client.id, **params)
                self.assertEqual(400, res.status_code, res.json)
                self.assertIn(message, res.json["result"]["error"]["message"])

    def test_01i_list_devices_username_resolved_as_the_revoke_resolves_user(self):
        # hans is in the realm's first resolver, hans@corp in the second, so the login names a different user depending
        # on whether SplitAtSign splits off the realm
        save_resolver({"resolver": "suffixres", "type": "passwdresolver",
                       "fileName": "tests/testdata/passwd-login-with-realm-suffix"})
        self.addCleanup(delete_resolver, "suffixres")
        set_realm("corp", [{"name": self.resolvername1}, {"name": "suffixres"}])
        self.addCleanup(delete_realm, "corp")
        split_at_sign = get_from_config(SYSCONF.SPLITATSIGN, return_bool=True)
        self.addCleanup(set_privacyidea_config, SYSCONF.SPLITATSIGN, split_at_sign)

        def assert_list_and_revoke_act_on(owner: str, split: bool) -> None:
            set_privacyidea_config(SYSCONF.SPLITATSIGN, split)
            client, _key = create_client(f"split {split} client", "privacyidea-cp")
            devices = {}
            for login, resolver in [("hans", self.resolvername1), ("hans@corp", "suffixres")]:
                identity = user_identity(User(login=login, realm="corp", resolver=resolver))
                device, _cookie = create_remembered_device(identity, client.id)
                devices[login] = device.device_id

            self.assertSetEqual({devices[owner]},
                                self._list_client_devices(client.id, username="hans@corp", realm="corp"))
            res = self._revoke_all(client.id, user="hans@corp", realm="corp")
            self.assertEqual(200, res.status_code, res.json)
            remaining = {login for login, device_id in devices.items()
                         if RememberedDevice.query.filter_by(device_id=device_id).first()}
            self.assertSetEqual({"hans", "hans@corp"} - {owner}, remaining)

        assert_list_and_revoke_act_on("hans", split=True)
        assert_list_and_revoke_act_on("hans@corp", split=False)

    def test_02_revoke_device(self):
        client, _key = create_client("revoke client", "privacyidea-cp")
        device, _cookie = create_remembered_device(self.identity, client.id)

        with self.app.test_request_context(f'/clients/{client.id}/remembered_devices/{device.device_id}',
                                           method='DELETE',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertEqual(res.json['result']['value'], device.device_id)

        self.assertIsNone(RememberedDevice.query.filter_by(series_id=device.series_id).first())

    def test_03_revoke_is_scoped_to_client(self):
        client_a, _ = create_client("client A", "privacyidea-cp")
        client_b, _ = create_client("client B", "privacyidea-keycloak")
        device, _cookie = create_remembered_device(self.identity, client_a.id)

        # Try to revoke A's device via B's id -> 404, and A's device survives.
        with self.app.test_request_context(f'/clients/{client_b.id}/remembered_devices/{device.device_id}',
                                           method='DELETE',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(404, res.status_code, res)
        self.assertIsNotNone(RememberedDevice.query.filter_by(series_id=device.series_id).first())

    def test_04_devices_missing_client_404(self):
        with self.app.test_request_context('/clients/does-not-exist/remembered_devices',
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(404, res.status_code, res)

    def test_05_revoke_all_devices(self):
        client, _key = create_client("revoke-all client", "privacyidea-cp")
        self._device(client.id, "cornelius")
        self._device(client.id, "shadow")

        res = self._revoke_all(client.id)
        self.assertEqual(200, res.status_code, res)
        # All of the client's devices are revoked, and the count is reported.
        self.assertEqual(2, res.json['result']['value'])
        self.assertEqual([], RememberedDevice.query.filter_by(client_id=client.id).all())

        entry = self.find_most_recent_audit_entry(info=f"*Client ID: {client.id}*")
        self.assertEqual(1, entry["success"])

    def test_06_revoke_all_is_scoped_to_client(self):
        client_a, _ = create_client("all client A", "privacyidea-cp")
        client_b, _ = create_client("all client B", "privacyidea-keycloak")
        self._device(client_a.id)
        keep = self._device(client_b.id)

        res = self._revoke_all(client_a.id)
        self.assertEqual(200, res.status_code, res)
        self.assertEqual(1, res.json['result']['value'])
        # Client B's device is untouched.
        self.assertIsNotNone(RememberedDevice.query.filter_by(series_id=keep.series_id).first())

    def test_07_revoke_all_narrowed_to_user(self):
        client, _key = create_client("by-user client", "privacyidea-cp")
        # Capture series ids up front: the bulk delete+commit expires the ORM rows.
        target_series = self._device(client.id, "cornelius").series_id
        keep_series = self._device(client.id, "shadow").series_id

        res = self._revoke_all(client.id, user="cornelius", realm=self.realm1)
        self.assertEqual(200, res.status_code, res)
        # Only cornelius's device is revoked; shadow's survives.
        self.assertEqual(1, res.json['result']['value'])
        self.assertIsNone(RememberedDevice.query.filter_by(series_id=target_series).first())
        self.assertIsNotNone(RememberedDevice.query.filter_by(series_id=keep_series).first())

    def test_08_revoke_all_narrowed_to_realm(self):
        set_realm("realm_other", [{"name": self.resolvername1}])
        client, _key = create_client("by-realm client", "privacyidea-cp")
        # Capture series ids up front: the bulk delete+commit expires the ORM rows.
        target_series = self._device(client.id, "cornelius", realm=self.realm1).series_id
        keep_series = self._device(client.id, "cornelius", realm="realm_other").series_id

        res = self._revoke_all(client.id, realm=self.realm1)
        self.assertEqual(200, res.status_code, res)
        # Only the realm1 device is revoked; the one in the other realm survives.
        self.assertEqual(1, res.json['result']['value'])
        self.assertIsNone(RememberedDevice.query.filter_by(series_id=target_series).first())
        self.assertIsNotNone(RememberedDevice.query.filter_by(series_id=keep_series).first())

    def test_09_revoke_all_unknown_user_is_400(self):
        client, _key = create_client("bad-user client", "privacyidea-cp")
        res = self._revoke_all(client.id, user="ghost", realm=self.realm1)
        # A user that does not resolve cannot be targeted by login.
        self.assertEqual(400, res.status_code, res)

    def test_09b_revoke_all_user_without_realm_is_400(self):
        # Filtering by user without a realm is ambiguous and must be rejected.
        client, _key = create_client("user-no-realm client", "privacyidea-cp")
        res = self._revoke_all(client.id, user="cornelius")
        self.assertEqual(400, res.status_code, res)

    def test_10_revoke_all_missing_client_404(self):
        res = self._revoke_all("does-not-exist")
        self.assertEqual(404, res.status_code, res)

    def test_11_revoke_all_unknown_realm_is_400(self):
        client, _key = create_client("unknown-realm client", "privacyidea-cp")
        keep_series = self._device(client.id, "cornelius").series_id
        res = self._revoke_all(client.id, realm="nosuchrealm")
        # An unknown realm must be rejected, not silently widened to revoke-all.
        self.assertEqual(400, res.status_code, res)
        self.assertIsNotNone(RememberedDevice.query.filter_by(series_id=keep_series).first())

    def _revoke_devices(self, **params):
        with self.app.test_request_context('/clients/remembered_devices',
                                           query_string=params, method='DELETE',
                                           headers={'Authorization': self.at}):
            return self.app.full_dispatch_request()

    def test_12_revoke_by_realm_across_clients(self):
        # Dedicated realms so the cross-client sweep only hits this test's rows.
        set_realm("xcrealm", [{"name": self.resolvername1}])
        set_realm("xcother", [{"name": self.resolvername1}])
        client_a, _ = create_client("xc realm A", "privacyidea-cp")
        client_b, _ = create_client("xc realm B", "privacyidea-keycloak")
        a1 = self._device(client_a.id, "cornelius", realm="xcrealm").series_id
        b1 = self._device(client_b.id, "cornelius", realm="xcrealm").series_id
        other = self._device(client_a.id, "cornelius", realm="xcother").series_id

        res = self._revoke_devices(realm="xcrealm")
        self.assertEqual(200, res.status_code, res)
        # Both xcrealm devices are revoked across clients; the other realm survives.
        self.assertEqual(2, res.json['result']['value'])
        self.assertIsNone(RememberedDevice.query.filter_by(series_id=a1).first())
        self.assertIsNone(RememberedDevice.query.filter_by(series_id=b1).first())
        self.assertIsNotNone(RememberedDevice.query.filter_by(series_id=other).first())

    def test_13_revoke_by_user_across_clients(self):
        set_realm("xcuser", [{"name": self.resolvername1}])
        client_a, _ = create_client("xc user A", "privacyidea-cp")
        client_b, _ = create_client("xc user B", "privacyidea-keycloak")
        a = self._device(client_a.id, "cornelius", realm="xcuser").series_id
        b = self._device(client_b.id, "cornelius", realm="xcuser").series_id
        keep = self._device(client_a.id, "shadow", realm="xcuser").series_id

        res = self._revoke_devices(user="cornelius", realm="xcuser")
        self.assertEqual(200, res.status_code, res)
        # cornelius's devices on both clients are revoked; shadow's survives.
        self.assertEqual(2, res.json['result']['value'])
        self.assertIsNone(RememberedDevice.query.filter_by(series_id=a).first())
        self.assertIsNone(RememberedDevice.query.filter_by(series_id=b).first())
        self.assertIsNotNone(RememberedDevice.query.filter_by(series_id=keep).first())

    def test_14_revoke_requires_realm(self):
        # An unscoped call must be refused (never a system-wide wipe by omission).
        res = self._revoke_devices()
        self.assertEqual(400, res.status_code, res)

    def test_15_revoke_unknown_realm_is_400(self):
        res = self._revoke_devices(realm="nosuchrealm")
        self.assertEqual(400, res.status_code, res)

    def test_16_revoke_respects_admin_realm_scope(self):
        # A remembered_device_revoke admin policy scoped to a different realm must block a
        # revoke targeting realm1 (the acting admin's realm restriction applies).
        set_realm("xcscope", [{"name": self.resolvername1}])
        client, _ = create_client("scoped client", "privacyidea-cp")
        keep = self._device(client.id, "cornelius", realm=self.realm1).series_id
        set_policy("clients_scoped", scope=SCOPE.ADMIN,
                   action=PolicyAction.REMEMBERED_DEVICE_REVOKE, realm="xcscope")
        try:
            res = self._revoke_devices(realm=self.realm1)
            self.assertEqual(403, res.status_code, res)
            self.assertIsNotNone(RememberedDevice.query.filter_by(series_id=keep).first())
        finally:
            delete_policy("clients_scoped")

    def test_17_revoke_all_for_client_respects_admin_realm_scope(self):
        # Per-client "revoke all" carries no realm, so a realm-restricted admin
        # must not be able to use it to wipe devices belonging to other realms:
        # the revoke is limited to the admin's allowed realms (here none apply, so
        # the realm1 device survives and nothing is revoked).
        set_realm("xcscope", [{"name": self.resolvername1}])
        client, _ = create_client("scoped all client", "privacyidea-cp")
        keep = self._device(client.id, "cornelius", realm=self.realm1).series_id
        set_policy("clients_scoped", scope=SCOPE.ADMIN,
                   action=PolicyAction.REMEMBERED_DEVICE_REVOKE, realm="xcscope")
        try:
            res = self._revoke_all(client.id)
            self.assertEqual(200, res.status_code, res)
            self.assertEqual(0, res.json['result']['value'])
            self.assertIsNotNone(RememberedDevice.query.filter_by(series_id=keep).first())
        finally:
            delete_policy("clients_scoped")

    def test_17b_revoke_all_for_client_respects_a_user_scoped_policy(self):
        # An admin policy may be scoped by user or resolver instead of by realm. A realm list cannot
        # express such a boundary, and reading "no realm on the policy" as "every realm" hands an
        # admin granted one named user the power to revoke every user's devices: the request carries
        # no user, and a policy dimension whose search value is None is skipped when matching.
        client, _ = create_client("user scoped client", "privacyidea-cp")
        keep_one = self._device(client.id, "cornelius", realm=self.realm1).series_id
        keep_two = self._device(client.id, "hans", realm=self.realm1).series_id
        set_policy("clients_user_scoped", scope=SCOPE.ADMIN,
                   action=PolicyAction.REMEMBERED_DEVICE_REVOKE, user="alice")
        try:
            res = self._revoke_all(client.id)
            self.assertEqual(200, res.status_code, res)
            self.assertEqual(0, res.json['result']['value'], res.json)
            self.assertIsNotNone(RememberedDevice.query.filter_by(series_id=keep_one).first())
            self.assertIsNotNone(RememberedDevice.query.filter_by(series_id=keep_two).first())
        finally:
            delete_policy("clients_user_scoped")

    def test_17c_revoke_by_user_acts_on_the_named_resolver(self):
        # The policy is checked against request.User, which carries the request's `resolver`. If the
        # revoke rebuilds the user from login and realm alone, the realm's resolver priority picks a
        # resolver of its own, and the rows deleted are not the rows the check was made about.
        from privacyidea.lib.resolver import save_resolver, delete_resolver
        save_resolver({"resolver": "secondres", "type": "passwdresolver", "fileName": PWFILE})
        set_realm("tworesolvers", [{"name": self.resolvername1, "priority": 1},
                                   {"name": "secondres", "priority": 2}])
        client, _ = create_client("two resolver client", "privacyidea-cp")
        # bound to the LOWER priority resolver, which the priority pick would not choose
        low = user_identity(User(login="cornelius", realm="tworesolvers", resolver="secondres"))
        device, _cookie = create_remembered_device(low, client.id)
        series = device.series_id      # read before the delete detaches the instance
        try:
            with self.app.test_request_context(
                    f'/clients/{client.id}/remembered_devices',
                    query_string={"realm": "tworesolvers", "user": "cornelius",
                                  "resolver": "secondres"},
                    method='DELETE', headers={'Authorization': self.at}):
                res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertEqual(1, res.json['result']['value'], res.json)
            self.assertIsNone(RememberedDevice.query.filter_by(series_id=series).first())
        finally:
            delete_realm("tworesolvers")
            delete_resolver("secondres")

    def test_17d_wildcard_realm_grant_is_every_realm(self):
        # The realm field of a policy is matched by the policy engine, which reads "*" as every
        # realm. Carried out of the policy as a literal name it resolves to no realm at all, so the
        # boundary collapses and the revoke reports success having done nothing - the worst answer
        # for the incident-response action it is.
        client, _ = create_client("wildcard client", "privacyidea-cp")
        self._device(client.id, "cornelius", realm=self.realm1)
        set_policy("clients_wildcard", scope=SCOPE.ADMIN,
                   action=PolicyAction.REMEMBERED_DEVICE_REVOKE, realm="*")
        try:
            res = self._revoke_all(client.id)
            self.assertEqual(200, res.status_code, res)
            self.assertEqual(1, res.json['result']['value'], res.json)
        finally:
            delete_policy("clients_wildcard")

    def test_17e_a_policy_for_some_users_of_a_realm_does_not_open_the_realm(self):
        # The per-client and single-device paths act on every device of a realm without looking at its user, so a
        # policy for one user of realm1 must not let them reach the devices of realm1's other users. That user's
        # devices are still revoked by naming the user, which check_base_action holds to the policy.
        client, _ = create_client("user of a realm client", "privacyidea-cp")
        mine = self._device(client.id, "cornelius", realm=self.realm1)
        theirs = self._device(client.id, "hans", realm=self.realm1)
        mine_series, theirs_series, theirs_device = mine.series_id, theirs.series_id, theirs.device_id
        try:
            for realm in (self.realm1, "*"):
                set_policy("clients_user_of_realm", scope=SCOPE.ADMIN,
                           action=PolicyAction.REMEMBERED_DEVICE_REVOKE, realm=realm, user="cornelius")
                res = self._revoke_all(client.id)
                self.assertEqual(200, res.status_code, res)
                self.assertEqual(0, res.json['result']['value'], (realm, res.json))
                with self.app.test_request_context(f'/clients/{client.id}/remembered_devices/{theirs_device}',
                                                   method='DELETE', headers={'Authorization': self.at}):
                    res = self.app.full_dispatch_request()
                self.assertEqual(404, res.status_code, (realm, res.json))
            self.assertIsNotNone(RememberedDevice.query.filter_by(series_id=theirs_series).first())

            # By user the revoke reaches every client, so the count also holds devices of earlier tests.
            res = self._revoke_devices(user="cornelius", realm=self.realm1)
            self.assertEqual(200, res.status_code, res)
            self.assertIsNone(RememberedDevice.query.filter_by(series_id=mine_series).first())
            self.assertIsNotNone(RememberedDevice.query.filter_by(series_id=theirs_series).first())
        finally:
            delete_policy("clients_user_of_realm")

    def test_18_revoke_single_respects_admin_realm_scope(self):
        set_realm("xcscope", [{"name": self.resolvername1}])
        client, _ = create_client("scoped single client", "privacyidea-cp")
        device = self._device(client.id, "cornelius", realm=self.realm1)
        set_policy("clients_scoped", scope=SCOPE.ADMIN,
                   action=PolicyAction.REMEMBERED_DEVICE_REVOKE, realm="xcscope")
        try:
            with self.app.test_request_context(f'/clients/{client.id}/remembered_devices/{device.device_id}',
                                               method='DELETE', headers={'Authorization': self.at}):
                res = self.app.full_dispatch_request()
                self.assertEqual(404, res.status_code, res)
                out_of_scope = res.json["result"]["error"]
            self.assertIsNotNone(RememberedDevice.query.filter_by(series_id=device.series_id).first())

            # A device the admin may not revoke in answers exactly as an absent one: an admin who can
            # tell the two apart can probe the device ids of realms they are not allowed to see.
            with self.app.test_request_context(f'/clients/{client.id}/remembered_devices/nosuchdevice',
                                               method='DELETE', headers={'Authorization': self.at}):
                res = self.app.full_dispatch_request()
                self.assertEqual(404, res.status_code, res)
                self.assertEqual(out_of_scope["code"], res.json["result"]["error"]["code"])
        finally:
            delete_policy("clients_scoped")

    def test_19_revoke_by_user_respects_admin_realm_scope(self):
        set_realm("xcscope", [{"name": self.resolvername1}])
        client, _ = create_client("scoped user client", "privacyidea-cp")
        keep = self._device(client.id, "cornelius", realm=self.realm1).series_id
        set_policy("clients_scoped", scope=SCOPE.ADMIN,
                   action=PolicyAction.REMEMBERED_DEVICE_REVOKE, realm="xcscope")
        try:
            res = self._revoke_devices(user="cornelius", realm=self.realm1)
            self.assertEqual(403, res.status_code, res)
            self.assertIsNotNone(RememberedDevice.query.filter_by(series_id=keep).first())
        finally:
            delete_policy("clients_scoped")

    def test_20_list_respects_admin_realm_scope(self):
        # The listing carries no realm, so a remembered_device_list admin policy
        # scoped to one realm must not expose devices bound to other realms on the
        # same client (the read-side analogue of the revoke realm scoping).
        set_realm("xclist", [{"name": self.resolvername1}])
        client, _ = create_client("scoped list client", "privacyidea-cp")
        in_scope = self._device(client.id, "cornelius", realm="xclist").device_id
        out_scope = self._device(client.id, "cornelius", realm=self.realm1).device_id
        set_policy("clients_list_scoped", scope=SCOPE.ADMIN,
                   action=PolicyAction.REMEMBERED_DEVICE_LIST, realm="xclist")
        try:
            with self.app.test_request_context(f'/clients/{client.id}/remembered_devices',
                                               method='GET', headers={'Authorization': self.at}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res)
                listed = {entry["device_id"] for entry in res.json['result']['value']['devices']}
            self.assertIn(in_scope, listed)
            self.assertNotIn(out_scope, listed)
        finally:
            delete_policy("clients_list_scoped")

    def test_20a_username_filter_respects_admin_realm_scope(self):
        set_realm("xcuserscope", [{"name": self.resolvername1}])
        self.addCleanup(delete_realm, "xcuserscope")
        client, _ = create_client("scoped user filter client", "privacyidea-cp")
        in_scope = self._device(client.id, "cornelius", realm="xcuserscope").device_id
        self._device(client.id, "cornelius", realm=self.realm1)
        set_policy("clients_user_filter_scoped", scope=SCOPE.ADMIN,
                   action=PolicyAction.REMEMBERED_DEVICE_LIST, realm="xcuserscope")
        try:
            self.assertSetEqual({in_scope}, self._list_client_devices(client.id, username="cornelius",
                                                                      realm="xcuserscope"))
            res = self._list_client_devices_response(client.id, username="cornelius", realm=self.realm1)
            self.assertEqual(403, res.status_code, res.json)
        finally:
            delete_policy("clients_user_filter_scoped")


    def test_18_list_the_devices_of_a_user_across_clients(self):
        # Every device of the user on every client is listed with its client; devices of other users are not
        set_realm("xcuserlist", [{"name": self.resolvername1}])
        client_a, _ = create_client("user list A", "privacyidea-cp")
        client_b, _ = create_client("user list B", "privacyidea-keycloak")
        device_a = self._device(client_a.id, "cornelius", realm="xcuserlist")
        device_b = self._device(client_b.id, "cornelius", realm="xcuserlist")
        self._device(client_a.id, "shadow", realm="xcuserlist")
        expected = {device_a.device_id: client_a, device_b.device_id: client_b}

        res = self._list_user_devices(user="cornelius", realm="xcuserlist")
        self.assertEqual(200, res.status_code, res)
        page = res.json['result']['value']
        self.assertEqual(2, page['count'])
        self.assertEqual(set(expected), {entry["device_id"] for entry in page['devices']})
        for entry in page['devices']:
            client = expected[entry["device_id"]]
            self.assertEqual(client.id, entry["client_id"])
            self.assertEqual(client.display_name, entry["client_name"])
            self.assertEqual(client.client_type, entry["client_type"])
            self.assertEqual("cornelius", entry["user"])
            self.assertNotIn("series_id", entry)
            self.assertNotIn("counter", entry)
        # The audit entry names the user and the realm in their own columns
        audit_entry = self.find_most_recent_audit_entry(action="GET /clients/remembered_devices")
        self.assertEqual(("cornelius", "xcuserlist", 1),
                         (audit_entry["user"], audit_entry["realm"], audit_entry["success"]), audit_entry)
        self.assertFalse(audit_entry["info"], audit_entry)

        # One device per page
        res = self._list_user_devices(user="cornelius", realm="xcuserlist", pagesize=1)
        page = res.json['result']['value']
        self.assertEqual(1, len(page['devices']))
        self.assertEqual(2, page['next'])

    def test_19_listing_the_devices_of_a_user_needs_user_and_realm(self):
        self.assertEqual(400, self._list_user_devices(realm=self.realm1).status_code)
        self.assertEqual(400, self._list_user_devices(user="cornelius").status_code)
        self.assertEqual(400, self._list_user_devices(user="nosuchuser", realm=self.realm1).status_code)

    def test_20_listing_the_devices_of_a_user_respects_admin_realm_scope(self):
        # A remembered_device_list policy for another realm does not allow listing the devices of a realm1 user
        set_realm("xcscope", [{"name": self.resolvername1}])
        set_policy("clients_scoped", scope=SCOPE.ADMIN,
                   action=PolicyAction.REMEMBERED_DEVICE_LIST, realm="xcscope")
        try:
            self.assertEqual(403, self._list_user_devices(user="cornelius", realm=self.realm1).status_code)
            self.assertEqual(200, self._list_user_devices(user="cornelius", realm="xcscope").status_code)
        finally:
            delete_policy("clients_scoped")
