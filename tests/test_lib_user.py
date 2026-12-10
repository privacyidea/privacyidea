"""
This test file tests the lib.user

The lib.user.py only depends on the database model
"""
import logging
from typing import Any

import mock
import responses
from testfixtures import log_capture, LogCapture

from privacyidea.config import TestingConfig
from privacyidea.lib.config import set_privacyidea_config
from privacyidea.lib.framework import get_app_config
from privacyidea.lib.realm import (set_realm, delete_realm, get_realm_id, get_realms, get_ordered_resolvers)
from privacyidea.lib.resolver import (save_resolver, delete_resolver, get_resolver_list)
from privacyidea.lib.error import ParameterError, ResolverError
from privacyidea.lib.token import init_token, remove_token
from privacyidea.lib.resolvers.EntraIDResolver import (CLIENT_ID, CLIENT_CREDENTIAL_TYPE, ClientCredentialType,
                                                       CLIENT_SECRET, TENANT)
from privacyidea.lib.user import (User, create_user,
                                  get_username,
                                  get_user_list,
                                  count_users,
                                  split_user,
                                  get_user_from_param,
                                  UserError, get_attributes)
from privacyidea.lib.user import log as user_log
from sqlalchemy import delete, select

from privacyidea.models import InternalUserAttribute, NodeName, TokenOwner, db
from . import ldap3mock
from .base import MyTestCase, OverrideConfigTestCase, PristineSqliteFixtures, stored_empty_string
from .test_lib_resolver import LDAPDirectory_small
from .test_lib_resolver_httpresolver import ConfidentialClientApplicationMock

PWFILE = "tests/testdata/passwd"
PWFILE2 = "tests/testdata/passwords"
PWFILE3 = "tests/testdata/passwd-mask-user"


def patch_resolver_to_raise(resolver_name, exception):
    """
    Context-manager helper: patch ``privacyidea.lib.user.get_resolver_object`` so
    that requesting ``resolver_name`` returns an object whose ``getUserList``
    raises ``exception``. Other resolvers behave normally. Used by the
    get_user_list-failure tests (also imported by tests/test_api_users.py).
    """
    import privacyidea.lib.user as user_module
    real_get_resolver_object = user_module.get_resolver_object

    def fake_get_resolver_object(name):
        resolver = real_get_resolver_object(name)
        if name == resolver_name:
            class Broken:
                editable = resolver.editable

                def getUserList(self, search_dict, attributes):
                    raise exception
            return Broken()
        return resolver

    return mock.patch.object(user_module, "get_resolver_object", side_effect=fake_get_resolver_object)


class UserTestCase(PristineSqliteFixtures, MyTestCase):
    """
    Test the user on the database level
    """
    pristine_fixtures = ["tests/testdata/testuser.sqlite"]
    resolvername1 = "resolver1"
    resolvername2 = "Resolver2"
    resolvername3 = "reso3"
    realm1 = "realm1"
    realm2 = "realm2"

    parameters = {'Driver': 'sqlite',
                  'Server': '/tests/testdata/',
                  'Database': "testuser.sqlite",
                  'Table': 'users',
                  'Encoding': 'utf8',
                  'Map': '{ "username": "username", \
                    "userid" : "id", \
                    "email" : "email", \
                    "surname" : "name", \
                    "givenname" : "givenname", \
                    "password" : "password", \
                    "phone": "phone", \
                    "mobile": "mobile"}'}

    def setUp(self):
        super().setUp()
        # Remember the node config so tests that override it can be rolled back in tearDown
        self._orig_node_uuid = get_app_config().get("PI_NODE_UUID")
        # Create the primary resolver and realm used by most tests
        rid = save_resolver({"resolver": self.resolvername1,
                             "type": "passwdresolver",
                             "fileName": PWFILE})
        self.assertTrue(rid > 0, rid)
        (added, failed) = set_realm(self.realm1, [{'name': self.resolvername1}])
        self.assertEqual(len(failed), 0, failed)
        self.assertEqual(len(added), 1, added)

    def tearDown(self):
        # Remove all realms first, so that no resolver is still assigned to a realm, then remove
        # all resolvers. This keeps cleanup independent of the specific names a test created.
        for realm in list(get_realms()):
            delete_realm(realm, delete_custom_attributes=True)
        for resolver in list(get_resolver_list()):
            delete_resolver(resolver)
        # Restore the node config that individual tests may have overridden
        if self._orig_node_uuid is None:
            get_app_config().pop("PI_NODE_UUID", None)
        else:
            get_app_config()["PI_NODE_UUID"] = self._orig_node_uuid
        super().tearDown()

    def test_create_user(self):
        user = User(login="root",
                    realm=self.realm1,
                    resolver=self.resolvername1)

        user_str = "{0!s}".format(user)
        self.assertTrue(user_str == "<root.resolver1@realm1>", user_str)
        self.assertIsInstance(str(user), str)

        self.assertFalse(user.is_empty())
        self.assertTrue(User().is_empty())

        user_repr = "{0!r}".format(user)
        expected = "User(login='root', realm='realm1', resolver='resolver1')"
        self.assertTrue(user_repr == expected, user_repr)

    def test_resolvers_of_user(self):
        user = User(login="root",
                    realm=self.realm1)

        resolvers = user._get_resolvers()
        self.assertTrue(self.resolvername1 in resolvers, resolvers)
        self.assertFalse(self.resolvername2 in resolvers, resolvers)

        user2 = User(login="root",
                     realm=self.realm1,
                     resolver=self.resolvername1)
        resolvers = user2._get_resolvers()
        self.assertTrue(self.resolvername1 in resolvers, resolvers)
        self.assertFalse(self.resolvername2 in resolvers, resolvers)

    def test_get_user_identifiers(self):
        user = User(login="root",
                    realm=self.realm1)
        (uid, rtype, resolvername) = user.get_user_identifiers()
        self.assertEqual("0", uid)
        self.assertEqual("passwdresolver", rtype)
        self.assertEqual(self.resolvername1, resolvername)
        self.assertEqual(get_realm_id(self.realm1), user.realm_id)

        # create user by uid. fail, since the resolver is missing
        self.assertRaises(UserError, User, realm=self.realm1, uid="0")
        # create user by uid.
        user2 = User(realm=self.realm1, resolver=self.resolvername1, uid="0")
        (uid, rtype, resolvername) = user2.get_user_identifiers()
        self.assertEqual("root", user2.login)
        self.assertEqual("passwdresolver", rtype)
        self.assertEqual(self.resolvername1, resolvername)
        self.assertEqual(user.realm_id, user2.realm_id)

    def test_get_username(self):
        username = get_username("0", self.resolvername1)
        self.assertTrue(username == "root", username)

    def test_get_user_list(self):
        # all users
        userlist = get_user_list()
        self.assertTrue(len(userlist) > 10, userlist)

        # realm + resolver where the resolver IS part of the realm:
        # query is narrowed to that resolver and finds "root".
        userlist = get_user_list({"realm": self.realm1,
                                  "username": "root",
                                  "resolver": self.resolvername1})
        self.assertTrue(len(userlist) == 1, userlist)

        # realm + resolver where the resolver is NOT part of the realm:
        # result is empty (the resolver is no longer silently dropped).
        userlist = get_user_list({"realm": self.realm1,
                                  "username": "root",
                                  "resolver": self.resolvername2})
        self.assertEqual(userlist, [])

        # get the list with user
        userlist = get_user_list(user=User(login="root",
                                           resolver=self.resolvername1,
                                           realm=self.realm1))
        self.assertTrue(len(userlist) > 10, userlist)

        # email filter is actually applied: the resolver IS part of the realm, so
        # the query runs against it and no user matches this email (an empty result
        # here proves the email search field is honoured, not that the realm/resolver
        # combination was skipped).
        userlist = get_user_list({"realm": self.realm1,
                                  "email": "root@testdomain.test",
                                  "resolver": self.resolvername1})
        self.assertTrue(len(userlist) == 0, userlist)

    def test_get_user_list_has_tokens_filter(self):
        all_users = get_user_list({"realm": self.realm1})
        self.assertTrue(len(all_users) > 2, all_users)

        serial = None
        try:
            token = init_token({"type": "spass"}, user=User("cornelius", self.realm1, self.resolvername1))
            serial = token.get_serial()

            # Reaching the resolvers at all proves has_tokens is not forwarded as a search key:
            # the passwd resolver raises on one it does not know.
            with_tokens = get_user_list({"realm": self.realm1, "has_tokens": "True"})
            self.assertEqual(["cornelius"], [user["username"] for user in with_tokens], with_tokens)

            without_tokens = get_user_list({"realm": self.realm1, "has_tokens": "False"})
            usernames = [user["username"] for user in without_tokens]
            self.assertNotIn("cornelius", usernames, usernames)
            self.assertEqual(len(all_users) - 1, len(without_tokens), without_tokens)

            # The filter needs the user id, which the resolver returns whether or not it was
            # requested, so a narrowed attribute list does not change the outcome.
            narrowed = get_user_list({"realm": self.realm1, "has_tokens": "True"},
                                     requested_attributes=["username"])
            self.assertEqual(["cornelius"], [user["username"] for user in narrowed], narrowed)

            # An empty value does not filter, as with realm and resolver.
            self.assertEqual(len(all_users), len(get_user_list({"realm": self.realm1, "has_tokens": ""})))
        finally:
            if serial:
                remove_token(serial)

        # With the token gone, everyone is without tokens again
        self.assertEqual([], get_user_list({"realm": self.realm1, "has_tokens": "True"}))
        self.assertEqual(len(all_users), len(get_user_list({"realm": self.realm1, "has_tokens": "False"})))

    def test_get_user_list_has_tokens_filter_is_scoped_to_the_realm(self):
        (added, failed) = set_realm(self.realm2, [{'name': self.resolvername1}])
        self.assertEqual(0, len(failed), failed)

        serial = None
        try:
            token = init_token({"type": "spass"}, user=User("cornelius", self.realm1, self.resolvername1))
            serial = token.get_serial()

            # The same person, reached through a resolver both realms share, owns the token only
            # in the realm it was assigned in - as the owner count of that realm says.
            self.assertEqual(["cornelius"], [user["username"] for user in
                                             get_user_list({"realm": self.realm1, "has_tokens": "True"})])
            self.assertEqual([], get_user_list({"realm": self.realm2, "has_tokens": "True"}))
            self.assertIn("cornelius", [user["username"] for user in
                                        get_user_list({"realm": self.realm2, "has_tokens": "False"})])
        finally:
            if serial:
                remove_token(serial)
            delete_realm(self.realm2)

    def test_get_user_list_has_tokens_without_a_user_id_from_the_resolver(self):
        # A resolver whose listing carries no user id - an HTTP resolver without an attribute
        # mapping - leaves has_tokens nothing to match the token owners against, so its users
        # all look like they own none. Documented behaviour, pinned here so it is not changed
        # into a silently wrong count.
        from privacyidea.lib.resolvers.PasswdIdResolver import IdResolver as PasswdResolver

        original_list = PasswdResolver.getUserList

        def list_without_user_id(resolver_self, search_dict=None, attributes=None):
            users = original_list(resolver_self, search_dict, attributes)
            for user in users:
                user.pop("userid", None)
            return users

        serial = None
        try:
            token = init_token({"type": "spass"}, user=User("cornelius", self.realm1, self.resolvername1))
            serial = token.get_serial()

            self.assertEqual(["cornelius"], [user["username"] for user in
                                             get_user_list({"realm": self.realm1, "has_tokens": "True"})])

            with mock.patch.object(PasswdResolver, "getUserList", list_without_user_id):
                self.assertEqual([], get_user_list({"realm": self.realm1, "has_tokens": "True"}))
                self.assertIn("cornelius", [user["username"] for user in
                                            get_user_list({"realm": self.realm1, "has_tokens": "False"})])
        finally:
            if serial:
                remove_token(serial)

    def test_get_user_list_has_tokens_matches_a_user_id_of_0(self):
        # A resolver with an integer id column may hand out the id 0 - root of the passwd file has
        # it. It has to match the owner row "0", while a user without an id must not match an owner
        # row without one.
        from privacyidea.lib.resolvers.PasswdIdResolver import IdResolver as PasswdResolver

        original_list = PasswdResolver.getUserList

        def list_with_user_id(user_id):
            def list_users(resolver_self, search_dict=None, attributes=None):
                users = original_list(resolver_self, search_dict, attributes)
                for user in users:
                    if user.get("username") == "root":
                        user["userid"] = user_id
                return users
            return list_users

        serial = None
        try:
            token = init_token({"type": "spass"}, user=User("root", self.realm1, self.resolvername1))
            serial = token.get_serial()
            owner_row = db.session.execute(
                select(TokenOwner).where(TokenOwner.token_id == token.token.id)).unique().scalar_one()

            with mock.patch.object(PasswdResolver, "getUserList", list_with_user_id(0)):
                self.assertEqual(["root"], [user["username"] for user in
                                            get_user_list({"realm": self.realm1, "has_tokens": "True"})])

            owner_row.user_id = ""
            db.session.commit()
            with mock.patch.object(PasswdResolver, "getUserList", list_with_user_id(None)):
                self.assertEqual([], get_user_list({"realm": self.realm1, "has_tokens": "True"}))
        finally:
            if serial:
                owner_row.user_id = "0"
                db.session.commit()
                remove_token(serial)

    def test_count_users(self):
        everyone = get_user_list({"realm": self.realm1})
        self.assertEqual({"count": len(everyone), "with_tokens": 0}, count_users({"realm": self.realm1}))

        serial = None
        try:
            token = init_token({"type": "spass"}, user=User("cornelius", self.realm1, self.resolvername1))
            serial = token.get_serial()
            # a second token of the same user does not make a second owner
            init_token({"type": "spass", "serial": f"{serial}-2"},
                       user=User("cornelius", self.realm1, self.resolvername1))

            counts = count_users({"realm": self.realm1})
            self.assertEqual({"count": len(everyone), "with_tokens": 1}, counts)
            # each number is the length of the matching user list
            self.assertEqual(len(get_user_list({"realm": self.realm1, "has_tokens": "True"})), counts["with_tokens"])
            self.assertEqual(len(get_user_list({"realm": self.realm1, "has_tokens": "False"})),
                             counts["count"] - counts["with_tokens"])
            # has_tokens does not narrow what is counted
            self.assertEqual(counts, count_users({"realm": self.realm1, "has_tokens": "False"}))
            # nor does a search that finds nobody break it
            self.assertEqual({"count": 0, "with_tokens": 0},
                             count_users({"realm": self.realm1, "username": "does-not-exist"}))
        finally:
            if serial:
                remove_token(serial)
                remove_token(f"{serial}-2")

    def test_count_users_leaves_out_an_owner_shadowed_by_a_resolver_of_higher_priority(self):
        # Two resolvers serving the same users: a login name of the realm is the user of the resolver
        # with the higher priority, so the same name in the other resolver is not listed - and its
        # token must not be counted either, or the users without a token would come out too few.
        shadowed_resolver = "reso-shadowed"
        save_resolver({"resolver": shadowed_resolver, "type": "passwdresolver", "fileName": PWFILE})
        set_realm(self.realm2, [{"name": self.resolvername1, "priority": 1},
                                {"name": shadowed_resolver, "priority": 2}])
        everyone = get_user_list({"realm": self.realm2})

        serial = None
        try:
            token = init_token({"type": "spass"}, user=User("cornelius", self.realm2, shadowed_resolver))
            serial = token.get_serial()
            self.assertEqual({"count": len(everyone), "with_tokens": 0}, count_users({"realm": self.realm2}))
            self.assertEqual([], get_user_list({"realm": self.realm2, "has_tokens": "True"}))
            remove_token(serial)

            token = init_token({"type": "spass"}, user=User("cornelius", self.realm2, self.resolvername1))
            serial = token.get_serial()
            self.assertEqual({"count": len(everyone), "with_tokens": 1}, count_users({"realm": self.realm2}))
        finally:
            if serial:
                remove_token(serial)

    def test_count_users_reports_a_resolver_it_could_not_read(self):
        failures = []
        with patch_resolver_to_raise(self.resolvername1, ResolverError("down")):
            self.assertEqual({"count": 0, "with_tokens": 0}, count_users({"realm": self.realm1}, failures=failures))
        self.assertEqual([self.resolvername1], failures)

    def test_get_user_list_allowed_resolvers_and_user_filter(self):
        self.setUp_user_realm4_with_2_resolvers()

        def listed(**kwargs: Any) -> set[tuple[str, str]]:
            return {(user["username"], user["resolver"]) for user in get_user_list({"realm": self.realm4}, **kwargs)}

        # cornelius is served by both resolvers of the realm, the one of higher priority wins.
        everyone = listed()
        self.assertIn(("cornelius", self.resolvername1), everyone)
        self.assertNotIn(("cornelius", self.resolvername3), everyone)

        # A resolver that may not be listed is not queried at all, so its cornelius hides nobody.
        only_reso3 = listed(allowed_resolvers={self.realm4: [self.resolvername3]})
        self.assertEqual({self.resolvername3}, {resolver for _, resolver in only_reso3})
        self.assertIn(("cornelius", self.resolvername3), only_reso3)
        self.assertEqual(set(), listed(allowed_resolvers={}))
        self.assertEqual(len(only_reso3), count_users({"realm": self.realm4},
                                                      allowed_resolvers={self.realm4: [self.resolvername3]})["count"])

        # Nor is it reported as a resolver that could not be queried.
        failures = []
        with patch_resolver_to_raise(self.resolvername1, ResolverError("down")):
            listed(allowed_resolvers={self.realm4: [self.resolvername3]}, failures=failures)
        self.assertEqual([], failures)

        # The filter runs before the users are deduplicated, so a user it leaves out hides nobody either.
        def only_cornelius_of_reso3(realm: str, resolver: str, username: str | None) -> bool:
            return realm == self.realm4 and resolver == self.resolvername3 and username == "cornelius"

        self.assertEqual({("cornelius", self.resolvername3)}, listed(user_filter=only_cornelius_of_reso3))
        self.assertEqual({"count": 1, "with_tokens": 0},
                         count_users({"realm": self.realm4}, user_filter=only_cornelius_of_reso3))

    def test_get_user_list_has_tokens_values(self):
        token = init_token({"type": "spass"}, user=User("cornelius", self.realm1, self.resolvername1))
        try:
            with_tokens = get_user_list({"realm": self.realm1, "has_tokens": "True"})
            self.assertEqual(["cornelius"], [user["username"] for user in with_tokens])
            for value in ("1", "true", "TRUE"):
                self.assertEqual(with_tokens, get_user_list({"realm": self.realm1, "has_tokens": value}), value)
            without_tokens = get_user_list({"realm": self.realm1, "has_tokens": "False"})
            usernames_without_tokens = {user["username"] for user in without_tokens}
            self.assertNotIn("cornelius", usernames_without_tokens)
            self.assertIn("root", usernames_without_tokens)
            for value in ("0", "false", "FALSE"):
                self.assertEqual(without_tokens, get_user_list({"realm": self.realm1, "has_tokens": value}), value)
            # A value that reads as neither must not be taken for False, which would invert the filter.
            for value in ("yes", "Tru", "on"):
                self.assertRaises(ParameterError, get_user_list, {"realm": self.realm1, "has_tokens": value})
        finally:
            remove_token(token.get_serial())

    def test_get_user_list_dedup_without_username_attribute(self):
        """
        get_user_list returns all users of a realm even when the requested attributes
        do not include 'username'. The username is always fetched internally so users can
        be deduplicated across resolvers, and is stripped from the output when not requested.
        """
        # Request only 'givenname' — username is not in the requested attributes
        userlist = get_user_list({"realm": self.realm1},
                                 requested_attributes=["givenname"])
        # The passwd file has 48 users; we must get all of them, not just 1
        self.assertTrue(len(userlist) > 1,
                        f"Expected many users but got {len(userlist)}")
        # All results should have the full count from the resolver
        full_list = get_user_list({"realm": self.realm1})
        self.assertEqual(len(userlist), len(full_list))
        # username should NOT appear in the returned dicts since it wasn't requested
        for u in userlist:
            self.assertNotIn("username", u,
                             "username should be stripped from output when not requested")
        # givenname should be present
        self.assertTrue(any("givenname" in u for u in userlist))

    def test_get_user_list_dedup_with_username_attribute(self):
        """
        When requested_attributes includes 'username', it should be present in output.
        """
        userlist = get_user_list({"realm": self.realm1},
                                 requested_attributes=["username", "givenname"])
        full_list = get_user_list({"realm": self.realm1})
        self.assertEqual(len(userlist), len(full_list))
        # username should be present in results
        for u in userlist:
            self.assertIn("username", u)

    def test_get_user_list_comma_separated_realms(self):
        # Set up first realm
        rid = save_resolver({"resolver": self.resolvername1,
                             "type": "passwdresolver",
                             "fileName": PWFILE})
        self.assertTrue(rid > 0, rid)
        (added, failed) = set_realm(self.realm1,
                                    [{'name': self.resolvername1}])
        self.assertTrue(len(failed) == 0)
        self.assertTrue(len(added) == 1)

        # Set up a second realm with a different resolver
        rid = save_resolver({"resolver": self.resolvername3,
                             "type": "passwdresolver",
                             "fileName": PWFILE2})
        self.assertTrue(rid > 0, rid)
        (added, failed) = set_realm(self.realm2,
                                    [{'name': self.resolvername3}])
        self.assertTrue(len(failed) == 0)
        self.assertTrue(len(added) == 1)

        # Comma-separated realms should return users from both realms
        userlist = get_user_list({"realm": f"{self.realm1},{self.realm2}"})
        realms_in_result = set(u.get("realm") for u in userlist)
        self.assertIn(self.realm1, realms_in_result)
        self.assertIn(self.realm2, realms_in_result)

        # Verify it returns more users than a single realm
        userlist_realm1 = get_user_list({"realm": self.realm1})
        userlist_realm2 = get_user_list({"realm": self.realm2})
        self.assertEqual(len(userlist), len(userlist_realm1) + len(userlist_realm2))

        # Comma-separated with spaces should also work
        userlist_spaces = get_user_list({"realm": f" {self.realm1} , {self.realm2} "})
        self.assertEqual(len(userlist_spaces), len(userlist))

        # List form should also work
        userlist_list = get_user_list({"realm": [self.realm1, self.realm2]})
        self.assertEqual(len(userlist_list), len(userlist))

        # A single realm with surrounding whitespace must be stripped, too
        userlist_padded = get_user_list({"realm": f" {self.realm1} "})
        self.assertEqual(len(userlist_padded), len(userlist_realm1))
        self.assertTrue(len(userlist_padded) > 0)

        delete_realm(self.realm2)

    def test_get_user_list_empty_realm_filter_does_not_list_all_realms(self):
        # A realm filter that is present but normalises to no valid realm names
        # (e.g. only commas or whitespace) must not fall through to searching
        # every realm, which would let a realm-scoped caller enumerate all users.
        rid = save_resolver({"resolver": self.resolvername1,
                             "type": "passwdresolver",
                             "fileName": PWFILE})
        self.assertTrue(rid > 0, rid)
        (added, failed) = set_realm(self.realm1, [{'name': self.resolvername1}])
        self.assertTrue(len(failed) == 0)
        self.assertTrue(len(added) == 1)

        rid = save_resolver({"resolver": self.resolvername3,
                             "type": "passwdresolver",
                             "fileName": PWFILE2})
        self.assertTrue(rid > 0, rid)
        (added, failed) = set_realm(self.realm2, [{'name': self.resolvername3}])
        self.assertTrue(len(failed) == 0)
        self.assertTrue(len(added) == 1)

        # Sanity check: without any realm filter, all realms are searched.
        all_users = get_user_list({})
        self.assertTrue(len(all_users) > 0)

        # A comma-only / whitespace-only realm filter yields no valid realm and
        # must return an empty list, not the users of every realm.
        for empty_filter in (",", " , ", "   ", [",", ""], ["", " "]):
            userlist = get_user_list({"realm": empty_filter})
            self.assertEqual(userlist, [], empty_filter)

        delete_realm(self.realm2)

    def test_get_user_phone(self):
        phone = User(login="cornelius", realm=self.realm1).get_user_phone()
        self.assertTrue(phone == "+49 561 3166797", phone)

        phone = User(login="cornelius",
                     realm=self.realm1).get_user_phone("landline")
        self.assertTrue(phone == "", phone)

    def test_get_user_realms(self):
        user = User(login="cornelius", realm=self.realm1)
        realms = user.get_user_realms()
        self.assertTrue(len(realms) == 1, realms)
        self.assertTrue(self.realm1 in realms, realms)

        # test for default realm
        user = User(login="root")
        realms = user.get_user_realms()
        self.assertTrue(len(realms) == 1, realms)

        # test for user with only a resolver
        user = User(login="root", resolver=self.resolvername1)
        realms = user.get_user_realms()
        self.assertTrue(len(realms) == 1, realms)
        self.assertTrue(self.realm1 in realms, realms)

    def test_split_user(self):
        user = split_user("user@realm1")
        self.assertTrue(user == ("user", "realm1"), user)

        user = split_user("user")
        self.assertTrue(user == ("user", ""), user)

        user = split_user("user@email@realm1")
        self.assertTrue(user == ("user@email", "realm1"), user)

        user = split_user("realm1\\user")
        self.assertTrue(user == ("user", "realm1"), user)

        # The user is not split, since there is no real "non_existing_realm.com"
        user = split_user("user@non_existing_realm.com")
        self.assertEqual(user, ("user@non_existing_realm.com", ""))

    @log_capture(level=logging.DEBUG)
    def test_get_user_from_param(self, capture):
        # enable splitAtSign
        set_privacyidea_config("splitAtSign", True)
        user = get_user_from_param({"user": "cornelius"})
        self.assertTrue(user.realm == self.realm1, user)
        self.assertTrue(user.resolver == self.resolvername1, user)

        user = get_user_from_param({"realm": self.realm1})
        self.assertTrue(user.realm == self.realm1, user)
        self.assertTrue(user.login == "", user)
        self.assertTrue(user.resolver == "", user.resolver)

        user = get_user_from_param({"user": "cornelius",
                                    "resolver": self.resolvername1})
        self.assertTrue(user.realm == self.realm1, user)

        # create a realm, where cornelius is in two resolvers!
        rid = save_resolver({"resolver": self.resolvername3,
                             "type": "passwdresolver",
                             "fileName": PWFILE2})
        self.assertTrue(rid > 0, rid)

        (added, failed) = set_realm(self.realm2,
                                    [
                                        {'name': self.resolvername1, 'priority': 1},
                                        {'name': self.resolvername3, 'priority': 2}])
        self.assertTrue(len(failed) == 0)
        self.assertTrue(len(added) == 2)

        # get user cornelius, who is in two resolvers!
        param = {"user": "cornelius",
                 "realm": self.realm2}
        user = get_user_from_param(param)
        self.assertEqual("{0!s}".format(user), "<cornelius.resolver1@realm2>")

        # test with splitAtSign set to False
        set_privacyidea_config("splitAtSign", False)

        # don't split at @, realm will be default realm
        param = {"user": "cornelius@realm2"}
        user = get_user_from_param(param)
        self.assertEqual(user.login, "cornelius@realm2", user)
        self.assertEqual(user.realm, "realm1", user)

        param = {"user": "cornelius",
                 "realm": self.realm2}
        user = get_user_from_param(param)
        self.assertEqual(user.login, "cornelius", user)
        self.assertEqual(user.realm, "realm2", user)

        param = {"user": "cornelius@unknown@realm1",
                 "realm": self.realm2}
        user = get_user_from_param(param)
        self.assertEqual(user.login, "cornelius@unknown@realm1", user)
        self.assertEqual(user.realm, "realm2", user)

        param = {"user": "cornelius//realm1",
                 "realm": self.realm2}
        user = get_user_from_param(param)
        self.assertEqual(user.login, "cornelius//realm1", user)
        self.assertEqual(user.realm, "realm2", user)

        user_log.setLevel(logging.DEBUG)
        # check hiding passwords in debug log
        get_user_from_param({
            'user': 'cornelius',
            'realm': self.realm1,
            'pass': 'testing123',
            'password': 'barracuda'})
        # merge the log messages
        log_msg = str(capture)
        self.assertIn("'pass': 'HIDDEN'", log_msg, log_msg)
        self.assertIn("'password': 'HIDDEN'", log_msg, log_msg)
        self.assertNotIn('barracuda', log_msg, log_msg)
        self.assertNotIn('testing123', log_msg, log_msg)
        user_log.setLevel(logging.INFO)

        # reset splitAtSign setting
        set_privacyidea_config("splitAtSign", True)

    def test_check_user_password(self):
        save_resolver({"resolver": self.resolvername3,
                       "type": "passwdresolver",
                       "fileName": PWFILE2})
        (added, failed) = set_realm("passwordrealm",
                                    [{'name': self.resolvername3}])
        self.assertEqual(0, len(failed))
        self.assertEqual(1, len(added))

        user = User(login="cornelius", realm="passwordrealm")
        logging.getLogger('privacyidea.lib.user').setLevel(logging.DEBUG)
        with LogCapture(level=logging.DEBUG) as lc:
            self.assertTrue(user.check_password("test"))
            lc.check_present(
                (
                    'privacyidea.lib.user', 'INFO',
                    "User cornelius from realm passwordrealm tries to authenticate"),
                (
                    'privacyidea.lib.user', 'DEBUG',
                    "Successfully authenticated user <cornelius.reso3@passwordrealm>."))
        # Try another password check with the same user and password to see
        # if it was properly cached
        with LogCapture(level=logging.DEBUG) as lc:
            self.assertTrue(user.check_password("test"))
            lc.check_present(
                (
                    'privacyidea.lib.user', 'INFO',
                    "User cornelius from realm passwordrealm tries to authenticate"),
                (
                    'privacyidea.lib.user', 'DEBUG',
                    "Successfully authenticated user <cornelius.reso3@passwordrealm> from request cache."))
        # Now try the same user with a wrong password
        with LogCapture() as lc:
            self.assertFalse(user.check_password("wrong"))
            lc.check_present(
                (
                    'privacyidea.lib.user', 'INFO',
                    "User cornelius from realm passwordrealm tries to authenticate"),
                (
                    'privacyidea.lib.user', "INFO",
                    "User <cornelius.reso3@passwordrealm> failed to authenticate."))
        # And try again to check if the wrong password was cached as well
        with LogCapture() as lc:
            self.assertFalse(user.check_password("wrong"))
            lc.check_present(
                (
                    'privacyidea.lib.user', 'INFO',
                    "User cornelius from realm passwordrealm tries to authenticate"),
                (
                    'privacyidea.lib.user', "INFO",
                    "User <cornelius.reso3@passwordrealm> failed to authenticate from request cache."))

        self.assertFalse(User(login="cornelius",
                              realm="passwordrealm").check_password("wrong"))
        self.assertFalse(User(login="unknownuser",
                              realm="passwordrealm").check_password("wrong"))

        # test cornelius@realm2, since he is located in more than one
        # resolver.
        save_resolver({"resolver": self.resolvername3,
                       "type": "passwdresolver",
                       "fileName": PWFILE2})
        (added, failed) = set_realm(self.realm2,
                                    [
                                        {'name': self.resolvername1, 'priority': 1},
                                        {'name': self.resolvername3, 'priority': 2}])
        self.assertEqual(User(login="cornelius",
                              realm="realm2").check_password("test"), None)

        # check that for HTTPResolvers also the login name is passed to the function
        save_resolver({"resolver": "entraid", "type": "entraidresolver",
                       CLIENT_ID: "1234", CLIENT_CREDENTIAL_TYPE: ClientCredentialType.SECRET.value,
                       CLIENT_SECRET: "secret", TENANT: "organization"})
        with mock.patch('privacyidea.lib.resolvers.HTTPResolver.HTTPResolver.checkPass') as mock_check_password:
            with mock.patch("privacyidea.lib.resolvers.EntraIDResolver.msal.ConfidentialClientApplication",
                            new=ConfidentialClientApplicationMock):
                mock_check_password.return_value = True
                user = User(login="cornelius", realm="EntraID", resolver="entraid", uid="1234")
                user.check_password("test")
                mock_check_password.assert_called_with("1234", "test", "cornelius")

                # A password that UTF-8 cannot encode is wrong, and no resolver gets it, whatever its type
                mock_check_password.reset_mock()
                for user in (User(login="cornelius", realm="passwordrealm"),
                             User(login="cornelius", realm="EntraID", resolver="entraid", uid="1234")):
                    with self.subTest(resolver=user.resolver):
                        with mock.patch("privacyidea.lib.user.get_resolver_object") as get_resolver:
                            self.assertIsNone(user.check_password("\ud800"))
                            get_resolver.assert_not_called()
                mock_check_password.assert_not_called()

    def test_get_search_fields(self):
        user = User(login="cornelius", realm=self.realm1)
        s_f = user.get_search_fields()
        self.assertTrue(self.resolvername1 in s_f, s_f)
        resolver_s_f = s_f.get(self.resolvername1)
        self.assertTrue("username" in resolver_s_f, resolver_s_f)
        self.assertTrue("userid" in resolver_s_f, resolver_s_f)

    def test_resolver_priority(self):
        # Test the priority of resolvers.
        # we create resolvers with the same user in it. Depending on the
        # priority we either get the one or the other user.
        save_resolver({"resolver": "double1",
                       "type": "passwdresolver",
                       "fileName": PWFILE})
        save_resolver({"resolver": "double2",
                       "type": "passwdresolver",
                       "fileName": PWFILE})
        save_resolver({"resolver": "double3",
                       "type": "passwdresolver",
                       "fileName": PWFILE})

        (added, failed) = set_realm("double",
                                    [
                                        {'name': "double1", 'priority': 2},
                                        {'name': "double2", 'priority': 1},
                                        {'name': "double3", 'priority': 3}])
        self.assertEqual(len(failed), 0)
        self.assertEqual(len(added), 3)

        user = get_user_from_param({"user": "cornelius", "realm": "double"})
        self.assertEqual(user.resolver, "double2")

        (added, failed) = set_realm("double",
                                    [
                                        {'name': "double1", 'priority': 3},
                                        {'name': "double2", 'priority': 2},
                                        {'name': "double3", 'priority': 1}])
        self.assertEqual(len(failed), 0)
        self.assertEqual(len(added), 3)

        user = get_user_from_param({"user": "cornelius", "realm": "double"})
        self.assertEqual(user.resolver, "double3")

    def _setup_double_realm(self):
        # Three passwdresolver-backed resolvers over the same file, combined into
        # realm "double". Idempotent, so tests can call it without depending on
        # another test having created it first.
        for resolvername in ("double1", "double2", "double3"):
            save_resolver({"resolver": resolvername,
                           "type": "passwdresolver",
                           "fileName": PWFILE})
        set_realm("double",
                 [{'name': "double1", 'priority': 3},
                  {'name': "double2", 'priority': 2},
                  {'name': "double3", 'priority': 1}])

    def test_get_user_list_failures(self):
        # A resolver that raises ResolverError/ParameterError must be skipped
        # and its name recorded once in the caller-supplied ``failures`` list.
        # Other resolvers in the same realm must still contribute their users.
        from privacyidea.lib.error import ResolverError

        self._setup_double_realm()
        failures = []
        with patch_resolver_to_raise("double2", ResolverError("simulated outage")):
            users = get_user_list({"realm": "double"}, failures=failures)

        # double1 and double3 still work, so we get users back.
        self.assertTrue(len(users) > 0, users)
        # The broken resolver appears once.
        self.assertEqual(failures, ["double2"], failures)

    def test_get_user_list_failures_deduped_across_realms(self):
        # A resolver-only query iterates every realm that contains the resolver
        # (see realm scoping in get_user_list). When the resolver is broken it
        # raises in each iteration, but the lib records the resolver name only
        # once, deduplicated across realms.
        from privacyidea.lib.error import ResolverError

        self._setup_double_realm()
        (added, failed) = set_realm("double_extra", [{"name": "double2"}])
        self.assertEqual(len(failed), 0)
        self.assertEqual(len(added), 1)

        failures = []
        try:
            with patch_resolver_to_raise("double2", ResolverError("simulated outage")):
                users = get_user_list({"resolver": "double2"}, failures=failures)
            # Both realms iterated, both raised — recorded once, deduped by name.
            self.assertEqual(users, [])
            self.assertEqual(failures, ["double2"], failures)
        finally:
            delete_realm("double_extra")

    def test_get_user_list_node_pinned_resolver_recorded(self):
        # A resolver assigned to a realm but pinned to a DIFFERENT node cannot be
        # queried on the local node: get_ordered_resolvers() filters it out, so the
        # realm yields no users. The resolver name must still be recorded in
        # ``failures`` so callers can tell "pinned to another node" apart from a
        # healthy empty result.
        # setUp/tearDown already restore PI_NODE_UUID and remove every realm
        # created by the test; only the manually-added NodeName row needs cleanup here.
        other_node = "11111111-2222-3333-4444-555555555555"
        node = NodeName(id=other_node, name="OtherNode")
        db.session.add(node)
        self.addCleanup(db.session.delete, node)

        (added, failed) = set_realm("pinned_realm",
                                    [{"name": self.resolvername1, "node": other_node}])
        self.assertEqual(len(failed), 0)
        self.assertEqual(len(added), 1)

        # Run on a node that is NOT the one the resolver is pinned to.
        get_app_config()["PI_NODE_UUID"] = "00000000-0000-0000-0000-000000000000"
        self.assertEqual([], get_ordered_resolvers("pinned_realm"))

        failures = []
        users = get_user_list({"realm": "pinned_realm", "resolver": self.resolvername1},
                              failures=failures)
        self.assertEqual(users, [])
        self.assertEqual(failures, [self.resolvername1], failures)

    def test_get_user_list_node_pinned_resolver_recorded_without_resolver_filter(self):
        # The same pinned-resolver detection must also apply to a realm-only (or
        # all-realms) query, not only when the caller names the resolver explicitly.
        other_node = "11111111-2222-3333-4444-555555555555"
        node = NodeName(id=other_node, name="OtherNode")
        db.session.add(node)
        self.addCleanup(db.session.delete, node)

        (added, failed) = set_realm("pinned_realm",
                                    [{"name": self.resolvername1, "node": other_node}])
        self.assertEqual(len(failed), 0)
        self.assertEqual(len(added), 1)

        get_app_config()["PI_NODE_UUID"] = "00000000-0000-0000-0000-000000000000"
        self.assertEqual([], get_ordered_resolvers("pinned_realm"))

        failures = []
        users = get_user_list({"realm": "pinned_realm"}, failures=failures)
        self.assertEqual(users, [])
        self.assertEqual(failures, [self.resolvername1], failures)

    def test_get_user_list_user_object_does_not_narrow_other_realm(self):
        # When both a `user` object (carrying its own resolver) and a separate
        # `realm` param are supplied, the user's resolver must narrow only the
        # user's own realm, not the separately requested realm. The user lives in
        # realm1/resolvername1; querying realm "double" must still return
        # "double"'s users instead of dropping them because resolvername1 is not
        # part of "double".
        self._setup_double_realm()
        user = User(login="root", realm=self.realm1, resolver=self.resolvername1)
        users = get_user_list({"realm": "double"}, user=user)
        self.assertTrue(any(u.get("realm") == "double" for u in users), users)

    def test_get_user_list_resolver_only_not_narrowed_by_user_object(self):
        # A resolver-only query passed alongside a `user` object must still be
        # honoured: the user's own realm/resolver extends the scope, it must not
        # silently replace the explicitly requested resolver's own realms.
        self._setup_double_realm()
        user = User(login="root", realm=self.realm1, resolver=self.resolvername1)
        users = get_user_list({"resolver": "double1"}, user=user)
        realms_seen = {u.get("realm") for u in users}
        self.assertIn("double", realms_seen, users)
        for entry in users:
            if entry.get("realm") == "double":
                self.assertEqual("double1", entry["resolver"], entry)

    def test_get_user_list_resolver_recovers_not_marked_skipped(self):
        # A resolver-only query iterates every realm containing the resolver. If
        # the resolver raises in one realm but returns users in another, it did
        # contribute data and must NOT be reported as skipped.
        from privacyidea.lib.error import ResolverError

        self._setup_double_realm()
        (added, failed) = set_realm("double_extra", [{"name": "double2"}])
        self.assertEqual(len(failed), 0)
        self.assertEqual(len(added), 1)

        import privacyidea.lib.user as user_module
        real_get_resolver_object = user_module.get_resolver_object
        state = {"first": True}

        def flaky_get_resolver_object(name):
            resolver = real_get_resolver_object(name)
            if name == "double2":
                class Flaky:
                    editable = resolver.editable

                    def getUserList(self, search_dict, attributes):
                        if state["first"]:
                            state["first"] = False
                            raise ResolverError("transient outage")
                        return resolver.getUserList(search_dict, attributes)
                return Flaky()
            return resolver

        failures = []
        try:
            with mock.patch.object(user_module, "get_resolver_object",
                                   side_effect=flaky_get_resolver_object):
                users = get_user_list({"resolver": "double2"}, failures=failures)
            # Failed in the first realm, succeeded in the second: users are
            # returned and the resolver is not listed as skipped.
            self.assertTrue(len(users) > 0, users)
            self.assertEqual(failures, [], failures)
        finally:
            delete_realm("double_extra")

    def test_get_user_list_resolver_only(self):
        # Realm "double" contains double1 (prio 3), double2 (prio 2),
        # double3 (prio 1) — all backed by the same PWFILE. Querying with only
        # ``resolver=double1`` must return users from double1 exclusively. Before
        # the fix the resolver parameter was expanded to every sibling resolver
        # in the realm and the highest-priority resolver (double3) won the
        # (username, realm) dedup, so callers saw ``resolver=double3`` instead.
        self._setup_double_realm()
        userlist = get_user_list({"resolver": "double1"})
        self.assertTrue(len(userlist) > 0, userlist)
        for entry in userlist:
            self.assertEqual(entry["resolver"], "double1", entry)

    def test_update_user(self):
        realm = "sqlrealm"
        resolver = "SQL1"
        parameters = self.parameters
        parameters["resolver"] = resolver
        parameters["type"] = "sqlresolver"

        rid = save_resolver(parameters)
        self.assertTrue(rid > 0, rid)

        (added, failed) = set_realm(realm, [{'name': resolver}])
        self.assertEqual(len(failed), 0)
        self.assertEqual(len(added), 1)

        user = User(login="wordpressuser", realm=realm)
        uinfo = user.info
        self.assertEqual(uinfo.get("givenname", ""), "")

        user.update_user_info({"givenname": "wordy",
                               "username": "WordpressUser"})
        uinfo = user.info
        self.assertEqual(uinfo.get("givenname"), "wordy")

        self.assertEqual(user.login, "WordpressUser")

        user.update_user_info({"givenname": "",
                               "username": "wordpressuser"})

    def test_create_delete_user(self):
        realm = "sqlrealm"
        resolver = "SQL1"
        parameters = self.parameters
        parameters["resolver"] = resolver
        parameters["type"] = "sqlresolver"

        rid = save_resolver(parameters)
        self.assertTrue(rid > 0, rid)

        (added, failed) = set_realm(realm, [{'name': resolver}])
        self.assertEqual(len(failed), 0)
        self.assertEqual(len(added), 1)

        # Create the user
        uid = create_user(resolver, {"username": "achmed3",
                                     "givenname": "achmed"},
                          password="secret")
        self.assertTrue(uid > 6)

        user = User("achmed3", realm=realm)
        r = user.check_password("secret")
        self.assertEqual(f"achmed3@{realm}", r)

        # delete user
        r = user.delete()
        self.assertTrue(r)

    def test_user_exist(self):
        root = User("root", resolver=self.resolvername1, realm=self.realm1)
        self.assertTrue(root.exist())

    def test_ordered_resolver(self):
        save_resolver({"resolver": "resolver2",
                       "type": "passwdresolver",
                       "fileName": PWFILE})
        save_resolver({"resolver": "reso3",
                       "type": "passwdresolver",
                       "fileName": PWFILE2})
        save_resolver({"resolver": "reso4",
                       "type": "passwdresolver",
                       "fileName": PWFILE})

        (added, failed) = set_realm("sort_realm",
                                    [
                                        {'name': "resolver1", 'priority': 30},
                                        {'name': "resolver2", 'priority': 10},
                                        {'name': "reso3", 'priority': 27},
                                        {'name': "reso4", 'priority': 5}])

        self.assertEqual(0, len(failed), failed)
        self.assertEqual(4, len(added), added)

        r = get_ordered_resolvers("sort_realm")
        self.assertEqual(r[0], "reso4")
        self.assertEqual(r[1], "resolver2")
        self.assertEqual(r[2], "reso3")
        self.assertEqual(r[3], "resolver1")

        delete_realm("sort_realm")

        # Resolvers with the same priority are ordered alphabetically by name
        (added, failed) = set_realm("sort_alpha_realm",
                                    [
                                        {'name': "resolver1", 'priority': 10},
                                        {'name': "resolver2", 'priority': 10},
                                        {'name': "reso3", 'priority': 10},
                                        {'name': "reso4", 'priority': 10}])
        self.assertEqual(0, len(failed), failed)
        self.assertEqual(4, len(added), added)

        r = get_ordered_resolvers("sort_alpha_realm")
        self.assertEqual(r[0], "reso3")
        self.assertEqual(r[1], "reso4")
        self.assertEqual(r[2], "resolver1")
        self.assertEqual(r[3], "resolver2")

        delete_realm("sort_alpha_realm")

        # Now check with nodes given
        nd1_uuid = "8e4272a9-9037-40df-8aa3-976e4a04b5a9"
        nd2_uuid = "d1d7fde6-330f-4c12-88f3-58a1752594bf"
        # Use merge to handle the case where nodes may already exist from a failed prior run
        node1 = db.session.merge(NodeName(id=nd1_uuid, name="Node1"))
        node2 = db.session.merge(NodeName(id=nd2_uuid, name="Node2"))
        db.session.flush()

        (added, failed) = set_realm("sort_node_realm",
                                    [
                                        {
                                            'name': "resolver1",
                                            'priority': 30,
                                            'node': nd2_uuid,
                                        },
                                        {
                                            'name': "resolver2",
                                            'priority': 10,
                                            'node': nd1_uuid,
                                        },
                                        {
                                            "name": "reso3",
                                            "priority": 35,
                                            "node": nd2_uuid
                                        },
                                        {'name': "reso3", 'priority': 27},
                                        {'name': "reso4", 'priority': 5}
                                    ])
        self.assertEqual(len(failed), 0)
        self.assertEqual(len(added), 5)

        # Test on node 1
        get_app_config()["PI_NODE_UUID"] = nd1_uuid
        r = get_ordered_resolvers("sort_node_realm")
        self.assertEqual(3, len(r), r)
        self.assertEqual(r[0], "reso4")
        self.assertEqual(r[1], "resolver2")
        self.assertEqual(r[2], "reso3")

        # Test on node 2
        get_app_config()["PI_NODE_UUID"] = nd2_uuid
        r = get_ordered_resolvers("sort_node_realm")
        self.assertEqual(3, len(r), r)
        self.assertEqual(r[0], "reso4")
        self.assertEqual(r[1], "reso3")
        self.assertEqual(r[2], "resolver1")

        # Check the list of users in each realm
        delete_realm("sort_node_realm")
        (added, failed) = set_realm("sort_node_realm",
                                    [
                                        {
                                            'name': "resolver1",
                                            'priority': 30,
                                            'node': nd1_uuid,
                                        },
                                        {
                                            "name": "reso3",
                                            "priority": 35,
                                            "node": nd2_uuid
                                        }
                                    ])
        self.assertEqual(len(failed), 0)
        self.assertEqual(len(added), 2)

        # Test on node 1
        get_app_config()["PI_NODE_UUID"] = nd1_uuid
        ul = get_user_list(param={"realm": "sort_node_realm"})
        self.assertEqual(48, len(ul), ul)
        # Test on node 2
        get_app_config()["PI_NODE_UUID"] = nd2_uuid
        ul = get_user_list(param={"realm": "sort_node_realm"})
        self.assertEqual(15, len(ul), ul)

        delete_realm("sort_node_realm")
        db.session.delete(node1)
        db.session.delete(node2)

    def test_check_nonascii_user(self):
        realm = "sqlrealm"
        resolver = "SQL1"
        parameters = self.parameters
        parameters["resolver"] = resolver
        parameters["type"] = "sqlresolver"

        rid = save_resolver(parameters)
        self.assertTrue(rid > 0, rid)

        (added, failed) = set_realm(realm, [{'name': resolver}])
        self.assertEqual(0, len(failed))
        self.assertEqual(1, len(added))

        # check non-ascii password of non-ascii user
        self.assertFalse(User(login="nönäscii",
                              realm=realm).check_password("wrong"))
        self.assertTrue(User(login="nönäscii",
                             realm=realm).check_password("sömepassword"))

        # check proper unicode() and str() handling
        user_object = User(login="nönäscii", realm=realm)
        self.assertEqual(str(user_object), '<nönäscii.SQL1@sqlrealm>')
        self.assertEqual(str(user_object).encode('utf8'),
                         b'<n\xc3\xb6n\xc3\xa4scii.SQL1@sqlrealm>')
        # also check the User object representation
        user_repr = repr(user_object)
        self.assertEqual("User(login='nönäscii', "
                         "realm='sqlrealm', resolver='SQL1')",
                         user_repr, user_repr)

        # Test with not existing search filter
        with LogCapture(level=logging.WARNING) as lc:
            userlist = get_user_list({"realm": "sqlrealm",
                                      "unknown": "parameter",
                                      "resolver": "SQL1"})
            self.assertEqual(0, len(userlist), userlist)
            lc.check_present(("privacyidea.lib.resolvers.SQLIdResolver", "ERROR",
                              "Could not find search key (['unknown']) in the "
                              "column mapping keys (['username', 'userid', "
                              "'email', 'surname', 'givenname', 'password', "
                              "'phone', 'mobile'])."))
            lc.check_present(("privacyidea.lib.user", "WARNING",
                              "Unable to get user list for resolver 'SQL1': "
                              "ParameterError(description=\"Search parameter "
                              "(['unknown']) not available in column mapping.\", id=905)"))

    @ldap3mock.activate
    def test_user_with_several_phones(self):
        ldap3mock.setLDAPDirectory(LDAPDirectory_small)
        params = ({'LDAPURI': 'ldap://localhost',
                   'LDAPBASE': 'o=test',
                   'BINDDN': 'cn=manager,ou=example,o=test',
                   'BINDPW': 'ldaptest',
                   'LOGINNAMEATTRIBUTE': 'cn',
                   'LDAPSEARCHFILTER': '(|(cn=*))',  # we use this weird search filter to get a unique resolver ID
                   'USERINFO': '{ "username": "cn",'
                               '"phone" : "telephoneNumber", '
                               '"mobile" : "mobile"'
                               ', "email" : "mail", '
                               '"surname" : "sn", '
                               '"givenname" : "givenName" }',
                   'UIDTYPE': 'objectGUID',
                   'NOREFERRALS': True,
                   'CACHE_TIMEOUT': 0
                   })
        params["resolver"] = "ldapresolver"
        params["type"] = "ldapresolver"
        rid = save_resolver(params)
        self.assertTrue(rid > 0)
        (added, failed) = set_realm("ldap", [{'name': "ldapresolver"}])
        self.assertEqual(len(added), 1)
        self.assertEqual(len(failed), 0)

        u = User("salesman", "ldap")
        # get the complete list
        r = u.get_user_phone("mobile")
        self.assertEqual(r, ["1234", "3456"])
        # get the first entry
        r = u.get_user_phone("mobile", index=0)
        self.assertEqual(r, "1234")
        # Index out of range
        r = u.get_user_phone("mobile", index=2)
        self.assertEqual(r, "")

    @ldap3mock.activate
    def test_compare_user_object(self):
        set_realm(self.realm1, [{'name': self.resolvername1}])
        ldap3mock.setLDAPDirectory(LDAPDirectory_small)
        params = ({'LDAPURI': 'ldap://localhost',
                   'LDAPBASE': 'o=test',
                   'BINDDN': 'cn=manager,ou=example,o=test',
                   'BINDPW': 'ldaptest',
                   'LOGINNAMEATTRIBUTE': 'cn',
                   'LDAPSEARCHFILTER': '(|(cn=*))',  # we use this weird search filter to get a unique resolver ID
                   'USERINFO': '{ "username": "cn",'
                               '"phone" : "telephoneNumber", '
                               '"mobile" : "mobile"'
                               ', "email" : "mail", '
                               '"surname" : "sn", '
                               '"givenname" : "givenName" }',
                   'UIDTYPE': 'objectGUID',
                   'NOREFERRALS': True,
                   'CACHE_TIMEOUT': 0
                   })
        params["resolver"] = "ldapresolver"
        params["type"] = "ldapresolver"
        rid = save_resolver(params)
        self.assertTrue(rid > 0)
        (added, failed) = set_realm("ldap", [{'name': "ldapresolver"}])
        self.assertEqual(len(added), 1)
        self.assertEqual(len(failed), 0)

        # Comparing different objects fails
        self.assertIsNotNone(User("salesman", "ldap"))
        # comparing different realm or resolver fails
        self.assertFalse(User("cornelius", self.realm1) == User("salesman", "ldap"))
        # comparing different users fails
        self.assertFalse(User("manager", "ldap") == User("salesman", "ldap"))
        # comparing case insensitive successful
        self.assertTrue(User("salesman", "ldap") == User("salesman", "ldap"))
        self.assertTrue(User(resolver='ldapresolver', realm="ldap",
                             uid="039b36ef-e7c0-42f3-9bf9-ca6a6c0d4d54") == User("salesman", "ldap"))

    def test_available_info_keys(self):
        user = User("root", self.realm1)

        info_keys = user.available_info_keys
        self.assertSetEqual(
            {"username", "userid", "givenname", "surname", "phone", "mobile", "email", "description", "cryptpass"},
            set(info_keys))

    def test_get_specific_info(self):
        user = User("root", self.realm1)

        # get specific info keys
        info = user.get_specific_info(["username", "givenname"])
        self.assertEqual(info.get("username"), "root")
        self.assertEqual(info.get("givenname"), "root")

        # get non existing info key
        info = user.get_specific_info(["nonexisting"])
        self.assertListEqual([], list(info.keys()))

        # not passing a list of keys returns all info
        info = user.get_specific_info()
        self.assertSetEqual(
            {"username", "userid", "givenname", "surname", "phone", "mobile", "email", "description", "cryptpass"},
            set(info.keys()))
        self.assertEqual("root", info.get("username"))
        self.assertEqual("0", info.get("userid"))
        self.assertEqual("root", info.get("givenname"))
        self.assertEqual("", info.get("surname"))
        self.assertEqual("", info.get("phone"))
        self.assertEqual("", info.get("mobile"))
        self.assertEqual("", info.get("email"))
        self.assertEqual("root", info.get("description"))
        self.assertEqual("x", info.get("cryptpass"))

        # empty user returns empty dict
        empty_user = User()
        info = empty_user.get_specific_info()
        self.assertEqual({}, info)

        # non-existing user returns empty dict
        non_existing_user = User("nonexisting", self.realm1)
        info = non_existing_user.get_specific_info()
        self.assertEqual({}, info)

    def test_get_attributes(self):
        user = User(login="cornelius", realm=self.realm1)
        realm_id = get_realm_id(self.realm1)

        # user has no attributes yet
        attributes = get_attributes(user.uid, user.resolver, realm_id)
        self.assertDictEqual({}, attributes)

        # add some attributes
        user.set_attribute("color", "green")
        user.set_attribute("department", "dev")
        user.set_attribute("working_hours", "40")

        # Get all attributes
        attributes = get_attributes(user.uid, user.resolver, realm_id)
        self.assertDictEqual({"color": "green", "department": "dev", "working_hours": "40"}, attributes)

        # Get only specific attributes
        attributes = get_attributes(user.uid, user.resolver, realm_id,
                                    requested_attributes=["department", "working_hours"])
        self.assertDictEqual({"department": "dev", "working_hours": "40"}, attributes)

        # pass empty list for attributes to get all attributes
        attributes = get_attributes(user.uid, user.resolver, realm_id, requested_attributes=[])
        self.assertDictEqual({"color": "green", "department": "dev", "working_hours": "40"}, attributes)

        # Clean up
        user.delete_attribute()

    def test_masking_users_in_ordered_resolvers(self):
        # Two resolvers point at different passwd files that both contain a
        # user "cornelius" with the same uid. "mask_resolver" (PWFILE3) has the
        # higher priority (1) and must mask resolvername2 (PWFILE, priority 2).
        realmname = "masked_realm"
        save_resolver({"resolver": "mask_resolver",
                       "type": "passwdresolver",
                       "fileName": PWFILE3})
        save_resolver({"resolver": self.resolvername2,
                       "type": "passwdresolver",
                       "fileName": PWFILE})

        (added, failed) = set_realm(realmname,
                                    [
                                        {'name': "mask_resolver", 'priority': 1},
                                        {'name': self.resolvername2, 'priority': 2}])
        self.assertEqual(len(failed), 0)
        self.assertEqual(len(added), 2)

        r = get_user_list({"realm": realmname, "username": "cornelius"})
        # User cornelius must be returned exactly once — the lower-priority
        # entry from PWFILE must be masked.
        self.assertEqual(1, len(r), r)
        user = r[0]
        # The returned entry must be the one from the higher-priority
        # resolver (mask_resolver → PWFILE3). The passwdresolver splits the
        # GECOS field "Cornelius K" into givenname="Cornelius", surname="K",
        # with email info@netknights.it — distinct from PWFILE's
        # surname="Kölbel" / cornelius.koelbel@netknights.it.
        self.assertEqual("mask_resolver", user.get("resolver"), user)
        self.assertEqual("info@netknights.it", user.get("email"), user)
        self.assertEqual("K", user.get("surname"), user)
        self.assertEqual("cornelius", user.get("username"), user)
        self.assertEqual("1009", user.get("userid"), user)
        self.assertEqual(realmname, user.get("realm"), user)

        delete_realm(realmname)
        delete_resolver("mask_resolver")
        delete_resolver(self.resolvername2)

    def test_user_attributes(self):
        user = User(login="root",
                    realm=self.realm1)
        r = user.set_attribute("hans", "wurst")
        self.assertTrue(r > 0)
        r = user.set_attribute("hugen", "dubel")
        self.assertTrue(r > 1)
        attrs = user.attributes
        self.assertEqual(attrs.get("hans"), "wurst")
        self.assertEqual(attrs.get("hugen"), "dubel")
        # Now we can overwrite attributes
        user.set_attribute("hans", "meiser")
        attrs = user.attributes
        self.assertEqual(attrs.get("hans"), "meiser")
        self.assertEqual(attrs.get("hugen"), "dubel")
        # now delete some attributes of the user
        r = user.delete_attribute("hans")
        self.assertEqual(r, 1)
        attrs = user.attributes
        self.assertEqual(attrs.get("hans"), None)
        self.assertEqual(attrs.get("hugen"), "dubel")
        # delete all attributes
        user.set_attribute("key", "value")
        r = user.delete_attribute()
        self.assertEqual(r, 2)
        attrs = user.attributes
        self.assertEqual(attrs.get("hans"), None)
        self.assertEqual(attrs.get("hugen"), None)
        self.assertEqual(attrs.get("key"), None)

    def test_internal_user_attributes(self):
        user = User(login="root", realm=self.realm1)

        # Set + read JSON-typed values (dict and scalar string)
        user.set_internal_attribute("last_used_token", {"app-a": "hotp"})
        user.set_internal_attribute("fido2_user_id", "abc123")
        attrs = user.internal_attributes
        self.assertEqual({"app-a": "hotp"}, attrs.get("last_used_token"))
        self.assertEqual("abc123", attrs.get("fido2_user_id"))

        # Overwrite an existing key
        user.set_internal_attribute("last_used_token", {"app-a": "totp", "app-b": "push"})
        self.assertEqual({"app-a": "totp", "app-b": "push"},
                         user.internal_attributes.get("last_used_token"))

        # Delete a single key
        r = user.delete_internal_attribute("fido2_user_id")
        self.assertEqual(1, r)
        attrs = user.internal_attributes
        self.assertIsNone(attrs.get("fido2_user_id"))
        self.assertIn("last_used_token", attrs)

        # JSON contract: list, nested dict, numeric, boolean, None all round-trip
        user.set_internal_attribute("a_list", ["push", "hotp", "totp"])
        user.set_internal_attribute("a_nested", {"outer": {"inner": [1, 2, 3]}})
        user.set_internal_attribute("a_number", 42)
        user.set_internal_attribute("a_bool", True)
        user.set_internal_attribute("a_null", None)
        attrs = user.internal_attributes
        self.assertEqual(["push", "hotp", "totp"], attrs.get("a_list"))
        self.assertEqual({"outer": {"inner": [1, 2, 3]}}, attrs.get("a_nested"))
        self.assertEqual(42, attrs.get("a_number"))
        self.assertEqual(True, attrs.get("a_bool"))
        self.assertIsNone(attrs.get("a_null"))

        # Delete-all clears the rest
        r = user.delete_internal_attribute()
        self.assertEqual(6, r)
        self.assertEqual({}, user.internal_attributes)

    def test_internal_attributes_unresolved_user(self):
        """Unresolved User (empty uid) reads return {} (callers like
        preferred_client_mode run on every auth response); writes/deletes
        refuse to create empty-uid rows that would be shared across users."""
        from privacyidea.lib.error import UserError
        unresolved = User()
        self.assertFalse(unresolved.uid)
        self.assertEqual({}, unresolved.internal_attributes)
        self.assertRaises(UserError, unresolved.set_internal_attribute, "k", "v")
        self.assertRaises(UserError, unresolved.delete_internal_attribute)

    def test_internal_user_attribute_node_column(self):
        """The ``node`` column is reserved for future per-node state and is
        not writable through the set_internal_attribute API yet, so every
        row written via the API has node = NULL."""
        user = User(login="root", realm=self.realm1)

        def _row(key):
            return db.session.execute(
                select(InternalUserAttribute).filter_by(
                    user_id=user.uid, resolver=user.resolver,
                    realm_id=user.realm_id, Key=key)
            ).scalar_one()

        # Rows written through the API default node to NULL (global value)
        user.set_internal_attribute("global_key", "v1")
        self.assertIsNone(_row("global_key").node)
        user.set_internal_attribute("global_key", "v2")
        self.assertIsNone(_row("global_key").node)

        # The write API does not accept a node argument
        self.assertRaises(TypeError, user.set_internal_attribute, "k", "v", "node-A")

        user.delete_internal_attribute()

    def test_find_and_delete_orphaned_internal_attributes(self):
        """find_orphaned_internal_attributes() flags rows whose user has
        vanished from the resolver; delete_orphaned_internal_attributes()
        prunes them and leaves resolvable users untouched."""
        from privacyidea.lib.user import (
            delete_orphaned_internal_attributes,
            find_orphaned_internal_attributes,
        )
        live_user = User(login="root", realm=self.realm1)
        live_user.set_internal_attribute("k", "v-live")

        # Inject a row keyed on a uid that the resolver does not know.
        ghost = InternalUserAttribute(user_id="ghost-uid-9999",
                                      resolver=self.resolvername1,
                                      realm_id=live_user.realm_id,
                                      Key="k", Value="v-ghost")
        db.session.add(ghost)
        db.session.commit()

        orphans = find_orphaned_internal_attributes()
        self.assertEqual([("ghost-uid-9999", self.resolvername1, live_user.realm_id)], orphans)

        deleted = delete_orphaned_internal_attributes(orphans)
        self.assertEqual(1, deleted)

        # Live user's row survives, ghost row is gone, second pass is empty.
        self.assertEqual({"k": "v-live"}, live_user.internal_attributes)
        self.assertEqual([], find_orphaned_internal_attributes())

        live_user.delete_internal_attribute()

    def test_find_orphaned_edge_cases(self):
        """Cover the remaining orphan-detection branches:
        empty identifiers, deleted resolver, and resolver raising on lookup."""
        from privacyidea.lib.user import find_orphaned_internal_attributes
        live_user = User(login="root", realm=self.realm1)

        # Branch 1: row with an empty user_id or empty resolver. Bypass the
        # write-side guard via the raw model.
        db.session.add(InternalUserAttribute(user_id="", resolver=self.resolvername1,
                                             realm_id=None, Key="k", Value="v"))
        db.session.add(InternalUserAttribute(user_id="uid-X", resolver="",
                                             realm_id=None, Key="k", Value="v"))
        # Branch 2: row pointing at a resolver name that does not exist.
        db.session.add(InternalUserAttribute(user_id="uid-Y", resolver="never-existed",
                                             realm_id=None, Key="k", Value="v"))
        # Branch 3 setup: a row on the live resolver whose lookup we will force
        # to raise via a mocked getUsername.
        db.session.add(InternalUserAttribute(user_id="uid-Z", resolver=self.resolvername1,
                                             realm_id=live_user.realm_id, Key="k", Value="v"))
        db.session.commit()

        from privacyidea.lib.resolver import get_resolver_object
        real_resolver = get_resolver_object(self.resolvername1)
        with mock.patch.object(real_resolver, "getUsername",
                               side_effect=RuntimeError("resolver unreachable")):
            # Default orphaned_on_error=False: errored row is skipped (not reported).
            orphans = set(find_orphaned_internal_attributes())
            self.assertIn((stored_empty_string(), self.resolvername1, None), orphans)    # branch 1a
            self.assertIn(("uid-X", stored_empty_string(), None), orphans)               # branch 1b
            self.assertIn(("uid-Y", "never-existed", None), orphans)      # branch 2
            self.assertNotIn(("uid-Z", self.resolvername1, live_user.realm_id), orphans)

            # orphaned_on_error=True: errored row is reported.
            orphans_strict = set(find_orphaned_internal_attributes(orphaned_on_error=True))
            self.assertIn(("uid-Z", self.resolvername1, live_user.realm_id), orphans_strict)

        # Cleanup
        db.session.execute(delete(InternalUserAttribute))
        db.session.commit()

    def test_find_orphaned_unreachable_http_user_store(self) -> None:
        """A user store that fails to answer is not the same as a deleted user:
        the row is only reported with orphaned_on_error, while a 404 means the
        user is really gone and is reported either way."""
        from privacyidea.lib.user import find_orphaned_internal_attributes
        endpoint = "https://users.example.org/get-user"
        resolver_name = "orphanattrhttp"
        realm_name = "orphanattrhttprealm"
        save_resolver({"resolver": resolver_name,
                       "type": "httpresolver",
                       "endpoint": endpoint,
                       "method": "GET",
                       "requestMapping": """{"id": "{userid}"}""",
                       "responseMapping": """{"username": "{data.the_username}"}""",
                       "hasSpecialErrorHandler": False})
        set_realm(realm_name, [{"name": resolver_name}])
        realm_id = get_realm_id(realm_name)
        row = ("http-uid-1", resolver_name, realm_id)
        db.session.add(InternalUserAttribute(user_id=row[0], resolver=resolver_name,
                                             realm_id=realm_id, Key="k", Value="v"))
        db.session.commit()
        try:
            with responses.RequestsMock() as mocked_responses:
                mocked_responses.add(responses.GET, endpoint, status=503, body="{}")
                self.assertNotIn(row, find_orphaned_internal_attributes(orphaned_on_error=False))
                self.assertIn(row, find_orphaned_internal_attributes(orphaned_on_error=True))

            with responses.RequestsMock() as mocked_responses:
                mocked_responses.add(responses.GET, endpoint, status=404, body="{}")
                self.assertIn(row, find_orphaned_internal_attributes(orphaned_on_error=False))
                self.assertIn(row, find_orphaned_internal_attributes(orphaned_on_error=True))
        finally:
            db.session.execute(delete(InternalUserAttribute))
            db.session.commit()
            delete_realm(realm_name)
            delete_resolver(resolver_name)


class HidePasswordInDebugLogTestCase(OverrideConfigTestCase):
    class Config(TestingConfig):
        # Set custom parameter for hash algorithms in pi.cfg.
        PI_LOGLEVEL = logging.DEBUG

    def test_01_check_for_hidden_passwords(self):
        self.setUp_user_realms()
        # Check hiding passwords in debug log
        with LogCapture(level=logging.DEBUG) as lc:
            get_user_from_param({
                'user': 'cornelius',
                'realm': self.realm1,
                'pass': 'testing123',
                'password': 'barracuda'
            })
            self.assertIn("Entering get_user_from_param with arguments [{'user': "
                          "'cornelius', 'realm': 'realm1', 'pass': 'HIDDEN', "
                          "'password': 'HIDDEN'}] and keywords {} (called from test_lib_user.py:",
                          str(lc), lc)


class UserIdentityTestCase(MyTestCase):
    """
    Who a user is: the same login (and user id) can exist in several resolvers and realms. cornelius has the user id
    1000 in tests/testdata/passwords and 1009 in tests/testdata/passwd.
    """

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        save_resolver({"resolver": cls.resolvername1, "type": "passwdresolver", "fileName": "tests/testdata/passwords"})
        save_resolver({"resolver": cls.resolvername3, "type": "passwdresolver", "fileName": "tests/testdata/passwd"})
        set_realm(cls.realm1, [{"name": cls.resolvername1, "priority": 1}, {"name": cls.resolvername3, "priority": 2}])
        set_realm(cls.realm2, [{"name": cls.resolvername1}])
        set_realm(cls.realm3, [{"name": cls.resolvername3}])

    def test_01_the_same_user_needs_the_same_resolver_and_realm(self):
        cornelius = User("cornelius", self.realm1, self.resolvername1)
        self.assertEqual(cornelius, User("cornelius", self.realm1, self.resolvername1))
        self.assertNotEqual(cornelius, User("cornelius", self.realm1, self.resolvername3))
        self.assertNotEqual(cornelius, User("cornelius", self.realm2, self.resolvername1))
        # franzi has the user id of cornelius, in the other resolver of the realm
        self.assertNotEqual(cornelius, User("franzi", self.realm1, self.resolvername3))
        # With a user id on both sides, the user id decides, not the login name
        renamed = User("cornelius", self.realm1, self.resolvername1)
        renamed.login = "cornelius.renamed"
        self.assertEqual(cornelius, renamed)

    def test_02_the_resolver_parameter_selects_the_user(self):
        user = get_user_from_param({"user": "cornelius", "realm": self.realm1})
        self.assertTupleEqual((self.resolvername1, "1000"), (user.resolver, user.uid))
        user = get_user_from_param({"user": "cornelius", "realm": self.realm1, "resolver": self.resolvername3})
        self.assertTupleEqual((self.resolvername3, "1009"), (user.resolver, user.uid))
        # "**" names no resolver
        self.assertEqual(self.resolvername1, User("cornelius", self.realm1, "**").resolver)

    def test_03_a_user_with_only_a_resolver_belongs_to_the_realms_of_the_resolver(self):
        self.assertCountEqual([self.realm1, self.realm3], User(resolver=self.resolvername3).get_user_realms())
