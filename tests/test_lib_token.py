# SPDX-FileCopyrightText: 2024 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
This test file tests the lib.token methods.

The lib.token depends on the DB model and lib.user and
all lib.tokenclasses

This tests the token functions on an interface level

We start with simple database functions:

getTokens4UserOrSerial
gettokensoftype
getToken....
"""
import binascii
import datetime
import hashlib
import json
import logging
from typing import Any

import mock
from dateutil import parser
from dateutil.tz import tzlocal
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from testfixtures import log_capture

from privacyidea.lib.challenge import get_challenges
from privacyidea.lib.config import (set_privacyidea_config, get_token_types)
from privacyidea.lib.container import (init_container, add_token_to_container,
                                       find_container_by_serial)
from privacyidea.lib.error import (TokenAdminError, ParameterError, PolicyError,
                                   PrivacyIDEAError, ResourceNotFoundError)
from privacyidea.lib.error import UserError
from privacyidea.lib.framework import get_app_config
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policy import (set_policy, SCOPE, delete_policy)
from privacyidea.lib.token import (create_tokenclass_object,
                                   get_tokens, get_token_type, check_serial,
                                   get_num_tokens_in_realm,
                                   get_token_owner_keys,
                                   get_realms_of_token,
                                   token_exist, get_token_owner, get_token_owner_without_lookup, is_token_owner,
                                   get_tokenclass_info,
                                   get_tokens_in_resolver, get_otp,
                                   get_token_by_otp, get_serial_by_otp,
                                   gen_serial, init_token,
                                   set_realms, set_defaults, assign_token,
                                   unassign_token, resync_token,
                                   reset_token, set_pin, set_pin_user,
                                   set_pin_so, enable_token, revoke_token,
                                   is_token_active, set_hashlib, set_otplen,
                                   set_count_auth, add_tokeninfo,
                                   set_sync_window, set_count_window,
                                   set_description, get_multi_otp,
                                   set_max_failcount, copy_token_pin,
                                   copy_token_user, lost_token,
                                   check_token_list, check_serial_pass,
                                   check_realm_pass,
                                   check_user_pass,
                                   get_dynamic_policy_definitions,
                                   get_tokens_paginate,
                                   set_validity_period_end,
                                   set_validity_period_start, remove_token, delete_tokeninfo,
                                   import_token, get_one_token, get_tokens_from_serial_or_user,
                                   get_tokens_paginated_generator)
from privacyidea.lib.token.const import LOST_TOKEN_FOR
from privacyidea.lib.token import log as token_log
from privacyidea.lib.token import query as token_query
from privacyidea.lib.token import weigh_token_type, import_tokens, export_tokens
from privacyidea.lib.tokenclass import (TokenClass, Tokenkind)
from privacyidea.lib.tokenrolloutstate import RolloutState
from privacyidea.lib.tokens.totptoken import TotpTokenClass
from privacyidea.lib.user import (User)
from privacyidea.lib.utils import b32encode_and_unicode, hexlify_and_unicode
from privacyidea.lib.realm import set_realm, delete_realm
from privacyidea.models import (db, Token, Challenge, TokenRealm, TokenOwner)
from .base import MyTestCase

PWFILE = "tests/testdata/passwords"
OTPKEY = "3132333435363738393031323334353637383930"
OTPKE2 = "31323334353637383930313233343536373839AA"
CHANGED_KEY = '31323334353637383930313233343536373839AA'


class TokenTestCase(MyTestCase):
    """
    Test the lib.token on an interface level
    """
    yubikey_token_key = '31323334353637383930313233343536'
    owner_count_realm = "ownercountrealm"

    def test_00_create_realms(self):
        self.setUp_user_realms()

    def test_01_create_token(self):
        for serial in self.serials:
            db_token = Token(serial, tokentype="totp")
            db_token.update_otpkey(self.otpkey)
            db_token.save()
            token = TotpTokenClass(db_token)
            self.assertTrue(token.token.serial == serial, token)
            self.assertTrue(token.token.tokentype == "totp",
                            token.token.tokentype)
            self.assertTrue(token.type == "totp", token)
            class_prefix = token.get_class_prefix()
            self.assertTrue(class_prefix == "TOTP", class_prefix)
            self.assertTrue(token.get_class_type() == "totp", token)

            # Now we create a tokenclass, without knowing, that it is TOTP
            token_object = create_tokenclass_object(db_token)
            # Do some tests, that we have a TotpTokenClass
            self.assertTrue(token_object.type == "totp", token_object.type)
            self.assertTrue(token_object.mode[0] == "authenticate",
                            token_object.mode)
            self.assertTrue(token_object.mode[1] == "challenge",
                            token_object.mode)

        # Test wrong type or old entry in database
        # a wrong token type will create None
        db_token = Token("asdf", tokentype="remnant")
        db_token.update_otpkey(self.otpkey)
        db_token.save()
        token_object = create_tokenclass_object(db_token)
        self.assertTrue(token_object is None, token_object)
        # delete the token, so that we do not get confused, later
        db_token.delete()

    def test_02_get_tokens(self):
        # get All tokens
        tokenobject_list = get_tokens()
        # Check if these are valid tokentypes
        self.assertGreater(len(tokenobject_list), 0, tokenobject_list)
        for token_object in tokenobject_list:
            self.assertIn(token_object.type, get_token_types(),
                          token_object.type)

        # get assigned tokens
        tokenobject_list = get_tokens(assigned=True)
        self.assertEqual(0, len(tokenobject_list), tokenobject_list)
        # get unassigned tokens
        tokenobject_list = get_tokens(assigned=False)
        self.assertGreater(len(tokenobject_list), 0, tokenobject_list)
        # This will interpret the value as true as the functions expects a bool
        tokenobject_list = get_tokens(assigned="True")
        self.assertEqual(0, len(tokenobject_list), tokenobject_list)

        # get tokens of type HOTP
        tokenobject_list = get_tokens(tokentype="hotp")
        self.assertEqual(0, len(tokenobject_list), tokenobject_list)
        # get tokens of type TOTP
        tokenobject_list = get_tokens(tokentype="totp")
        self.assertGreater(len(tokenobject_list), 0, tokenobject_list)
        # get tokens of type TOTP and HOTP
        spass_token = init_token(param={'serial': 'SPAS01', 'type': 'spass'})
        self.assertIn("creation_date", spass_token.get_tokeninfo(), spass_token)
        create_now = datetime.datetime.now(tz=datetime.timezone.utc)
        with mock.patch("privacyidea.lib.resolvers.LDAPIdResolver.datetime.datetime",
                        wraps=datetime.datetime) as mock_datetime:
            mock_datetime.now.return_value = create_now
            hotp_token = init_token(param={'serial': 'HOTP01', 'type': 'hotp', 'otpkey': '123'})
        self.assertEqual(create_now.isoformat(timespec="seconds"), hotp_token.get_tokeninfo("creation_date"),
                         hotp_token)
        tokenobject_list = get_tokens(token_type_list=["hotp", "totp"])
        self.assertGreater(len(tokenobject_list), 0, tokenobject_list)
        for token in tokenobject_list:
            self.assertIn(token.type, ["hotp", "totp"], token)
        spass_token.delete_token()
        hotp_token.delete_token()

        # Search for tokens in realm
        init_token({"type": "hotp", "serial": "hotptoken", "otpkey": self.otpkey},
                   user=User(uid=1000, realm=self.realm1, resolver=self.resolvername1))
        tokenobject_list = get_tokens(realm=self.realm1)
        self.assertEqual(1, len(tokenobject_list), tokenobject_list)
        self.assertEqual("hotp", tokenobject_list[0].type,
                         tokenobject_list[0].type)

        # get tokens for a given serial number
        tokenobject_list = get_tokens(serial="hotptoken")
        self.assertEqual(1, len(tokenobject_list), tokenobject_list)

        # ...but not in an unassigned state!
        tokenobject_list = get_tokens(serial="hotptoken", assigned=False)
        self.assertEqual(0, len(tokenobject_list), tokenobject_list)
        # get the tokens for the given user
        tokenobject_list = get_tokens(user=User(login="cornelius",
                                                realm=self.realm1))
        self.assertEqual(1, len(tokenobject_list), tokenobject_list)

        # get tokens for a given tokeninfo of the token!!!
        token = init_token({"type": "yubikey",
                            "serial": "yk1",
                            "yubikey.prefix": "vv123456",
                            "otpkey": self.yubikey_token_key})
        self.assertEqual("yk1", token.token.serial)
        tokenobject_list = get_tokens(tokeninfo={"yubikey.prefix": "vv123456"})
        self.assertEqual(1, len(tokenobject_list))
        self.assertEqual("vv123456", tokenobject_list[0].get_tokeninfo("yubikey.prefix"))
        remove_token("yk1")

        # Tokeninfo with more than one entry is not supported
        self.assertRaises(PrivacyIDEAError, get_tokens,
                          tokeninfo={"key1": "value1",
                                     "key2": "value2"})

        # get tokens for a user with an invalid realm
        user = User("test", realm="deleted")
        self.assertRaises(UserError, get_tokens, user=user)

        # wildcard matches do not work for the ``serial`` parameter
        tokenobject_list = get_tokens(serial="hotptoke*")
        self.assertEqual(0, len(tokenobject_list))
        # get tokens with a wildcard serial
        tokenobject_list = get_tokens(serial_wildcard="SE*")
        self.assertEqual(3, len(tokenobject_list))
        # get all tokens
        tokenobject_list = get_tokens(serial_wildcard="*")
        self.assertEqual(4, len(tokenobject_list))

    def test_02c_get_tokens_resolver_and_userid_filter(self):
        # The resolver and the userid are filters of their own, independent of a user object
        init_token({"type": "spass", "serial": "RESO01"},
                   user=User(login="cornelius", realm=self.realm1, resolver=self.resolvername1))
        init_token({"type": "spass", "serial": "RESO02"})

        serials = [token.token.serial for token in get_tokens(resolver=self.resolvername1)]
        self.assertIn("RESO01", serials)
        self.assertNotIn("RESO02", serials)

        # The resolver name is matched case-insensitively and honors '*' as wildcard
        serials = [token.token.serial for token in get_tokens(resolver=self.resolvername1.upper())]
        self.assertIn("RESO01", serials)
        serials = [token.token.serial for token in get_tokens(resolver="resol*")]
        self.assertIn("RESO01", serials)
        self.assertNotIn("RESO02", serials)

        # A resolver that does not exist matches nothing
        self.assertListEqual([], get_tokens(resolver="no_such_resolver"))

        # The same for the user id of the token owner, in both entry points
        serials = [token.token.serial for token in get_tokens(userid="1000")]
        self.assertIn("RESO01", serials)
        self.assertNotIn("RESO02", serials)
        self.assertListEqual([], get_tokens(userid="999999"))

        serials = [token["serial"] for token in get_tokens_paginate(userid="1000")["tokens"]]
        self.assertIn("RESO01", serials)
        self.assertNotIn("RESO02", serials)
        self.assertListEqual([], get_tokens_paginate(userid="999999")["tokens"])

        # The user id honors '*' as wildcard
        serials = [token.token.serial for token in get_tokens(userid="100*")]
        self.assertIn("RESO01", serials)
        self.assertNotIn("RESO02", serials)

        # A user object carrying only a realm returns the tokens of all users of that realm
        serials = [token.token.serial for token in get_tokens(user=User(realm=self.realm1))]
        self.assertIn("RESO01", serials)
        self.assertNotIn("RESO02", serials)

        # A realm that does not exist matches nothing, while an unresolvable login is an error
        self.assertListEqual([], get_tokens(user=User(realm="no_such_realm")))
        self.assertRaises(UserError, get_tokens,
                          user=User(login="no_such_user", realm=self.realm1))

        remove_token("RESO01")
        remove_token("RESO02")

    def test_02a_get_tokens_like_wildcard_escaping(self):
        # SQL LIKE metacharacters (_ and %) in filter values must be matched
        # literally; only the '*' wildcard should expand.
        init_token({"type": "spass", "serial": "ESC_01"})
        init_token({"type": "spass", "serial": "ESCX01"})
        init_token({"type": "spass", "serial": "ESCY01", "description": "cost is 50% off"})
        init_token({"type": "spass", "serial": "ESCZ01", "description": "cost is 50XXoff"})

        # '_' in a serial_wildcard is literal, so only "ESC_01" matches, not "ESCX01"
        matches = get_tokens(serial_wildcard="ESC_01")
        self.assertListEqual(["ESC_01"], [token_obj.token.serial for token_obj in matches], matches)

        # '*' still works as a wildcard and matches both "ESC_01" and "ESCX01"
        matches = get_tokens(serial_wildcard="ESC*01")
        self.assertSetEqual({"ESC_01", "ESCX01", "ESCY01", "ESCZ01"},
                            {token_obj.token.serial for token_obj in matches}, matches)

        # '%' is literal even on the LIKE path: "50%*" must not let the literal
        # '%' act as a wildcard, so "cost is 50XXoff" is not matched.
        result = get_tokens_paginate(description="cost is 50%*")
        self.assertListEqual(["ESCY01"], [token_dict["serial"] for token_dict in result["tokens"]], result)

        for serial in ["ESC_01", "ESCX01", "ESCY01", "ESCZ01"]:
            remove_token(serial)

    def test_02b_get_tokens_rollout_state_like_escaping(self):
        # rollout_state filter: '*' is a wildcard, literal '_' is matched literally.
        literal = init_token({"type": "spass", "serial": "ROLLA"})
        literal.token.rollout_state = "phase_1"
        literal.token.save()
        other = init_token({"type": "spass", "serial": "ROLLB"})
        other.token.rollout_state = "phaseX1"
        other.token.save()

        # '*' expands and matches both rollout states
        matches = get_tokens(rollout_state="phase*")
        self.assertSetEqual({"ROLLA", "ROLLB"}, {token_obj.token.serial for token_obj in matches}, matches)

        # '_' is literal, so "phase_1*" matches only the "phase_1" token
        matches = get_tokens(rollout_state="phase_1*")
        self.assertListEqual(["ROLLA"], [token_obj.token.serial for token_obj in matches], matches)

        remove_token("ROLLA")
        remove_token("ROLLB")

    def test_03_get_token_type(self):
        ttype = get_token_type("hotptoken")
        self.assertTrue(ttype == "hotp", ttype)

        # test correct behavior with wildcards
        self.assertEqual(get_token_type("SE1"), "totp")
        self.assertEqual(get_token_type("SE*"), "")
        self.assertEqual(get_token_type("*1"), "")
        self.assertEqual(get_token_type("hotptoke*"), "")

    def test_04_check_serial(self):
        r, nserial = check_serial("hotptoken")
        self.assertFalse(r, (r, nserial))

        r, nserial = check_serial("Canbeusedfor a new token")
        self.assertTrue(r, (r, nserial))

    def test_05_get_num_tokens_in_realm(self):
        # one active token
        self.assertEqual(1, get_num_tokens_in_realm(self.realm1),
                         "{0!r}".format(get_num_tokens_in_realm(self.realm1)))
        # No active tokens
        self.assertEqual(0, get_num_tokens_in_realm(self.realm1, active=False))

    def test_05b_get_token_owner_keys(self):
        self.setUp_user_realms()
        set_realm(self.owner_count_realm, [{"name": self.resolvername1}])
        cornelius_uid = User("cornelius", self.realm1, self.resolvername1).uid
        cornelius_key = (self.owner_count_realm.lower(), self.resolvername1, cornelius_uid)

        keys_before = get_token_owner_keys()
        serial = None
        try:
            tok = init_token({"otpkey": self.otpkey}, user=User("cornelius", self.owner_count_realm))
            serial = tok.get_serial()

            keys_after = get_token_owner_keys()
            self.assertIn(cornelius_key, keys_after)
            self.assertTrue(keys_before <= keys_after, (keys_before, keys_after))
            # the token is assigned in one realm only, although the resolver serves realm1 as well
            self.assertNotIn((self.realm1.lower(), self.resolvername1, cornelius_uid), keys_after - keys_before)
            # scoped to the resolver that owns it, the triple is still there
            self.assertIn(cornelius_key, get_token_owner_keys(resolvers=[self.resolvername1]))
            # a resolver that owns nothing, and no resolver at all, yield nothing
            self.assertEqual(set(), get_token_owner_keys(resolvers=["does-not-exist"]))
            self.assertEqual(set(), get_token_owner_keys(resolvers=[]))
        finally:
            if serial:
                remove_token(serial)
            delete_realm(self.owner_count_realm)

        self.assertEqual(keys_before, get_token_owner_keys())

    def test_05c_an_owner_without_a_realm_belongs_to_none(self):
        # A token can be assigned to a user that has no realm, which leaves TokenOwner.realm_id
        # empty. Such an owner matches the user of no realm.
        self.setUp_user_realms()
        set_realm(self.owner_count_realm, [{"name": self.resolvername1}])
        cornelius_uid = User("cornelius", self.realm1, self.resolvername1).uid

        serial = None
        try:
            tok = init_token({"otpkey": self.otpkey}, user=User("cornelius", self.owner_count_realm))
            serial = tok.get_serial()
            owner_row = db.session.execute(
                select(TokenOwner).where(TokenOwner.token_id == tok.token.id)).unique().scalar_one()
            owner_row.realm_id = None
            db.session.commit()

            keys = get_token_owner_keys()
            self.assertIn(("", self.resolvername1, cornelius_uid), keys)
            self.assertNotIn((self.owner_count_realm, self.resolvername1, cornelius_uid), keys)
        finally:
            if serial:
                remove_token(serial)
            delete_realm(self.owner_count_realm)

    def test_05f_get_token_owner_keys_of_some_user_ids(self):
        self.setUp_user_realms()
        set_realm(self.owner_count_realm, [{"name": self.resolvername1}])
        cornelius_uid = User("cornelius", self.realm1, self.resolvername1).uid
        shadow_uid = User("shadow", self.realm1, self.resolvername1).uid
        realm = self.owner_count_realm.lower()

        serials = []
        try:
            for username in ("cornelius", "shadow"):
                tok = init_token({"otpkey": self.otpkey}, user=User(username, self.owner_count_realm))
                serials.append(tok.get_serial())

            self.assertEqual({(realm, self.resolvername1, cornelius_uid)},
                             {key for key in get_token_owner_keys(user_ids=[cornelius_uid]) if key[0] == realm})
            self.assertEqual(set(), get_token_owner_keys(user_ids=[]))
            self.assertEqual(set(), get_token_owner_keys(user_ids=["does-not-exist"]))

            # Looked up one id per query, the result is the same as in one query.
            user_ids = [cornelius_uid, "does-not-exist", shadow_uid]
            in_one_query = get_token_owner_keys(user_ids=user_ids)
            chunked = token_query._chunked
            with (mock.patch.object(token_query, "_chunked", lambda items: chunked(items, size=1)),
                  mock.patch.object(db.session, "execute", wraps=db.session.execute) as execute):
                self.assertEqual(in_one_query, get_token_owner_keys(user_ids=user_ids))
            self.assertEqual(3, execute.call_count)
            self.assertTrue({(realm, self.resolvername1, cornelius_uid),
                             (realm, self.resolvername1, shadow_uid)} <= in_one_query, in_one_query)
        finally:
            for serial in serials:
                remove_token(serial)
            delete_realm(self.owner_count_realm)

    def test_05g_a_revoked_token_does_not_count_as_owned(self):
        # A revoked token can never be used again, a disabled one can be enabled again.
        self.setUp_user_realms()
        set_realm(self.owner_count_realm, [{"name": self.resolvername1}])
        cornelius_uid = User("cornelius", self.realm1, self.resolvername1).uid
        cornelius_key = (self.owner_count_realm.lower(), self.resolvername1, cornelius_uid)
        serial = None
        try:
            token = init_token({"otpkey": self.otpkey}, user=User("cornelius", self.owner_count_realm))
            serial = token.get_serial()
            self.assertIn(cornelius_key, get_token_owner_keys(user_ids=[cornelius_uid]))

            # A token that was never revoked may hold NULL instead of False.
            token.token.revoked = None
            db.session.commit()
            self.assertIn(cornelius_key, get_token_owner_keys(user_ids=[cornelius_uid]))

            enable_token(serial, enable=False)
            self.assertIn(cornelius_key, get_token_owner_keys(user_ids=[cornelius_uid]))

            revoke_token(serial)
            self.assertNotIn(cornelius_key, get_token_owner_keys(user_ids=[cornelius_uid]))
            self.assertNotIn(cornelius_key, get_token_owner_keys())
        finally:
            if serial:
                remove_token(serial)
            delete_realm(self.owner_count_realm)

    def test_05_get_token_in_resolver(self):
        # Only the tokens whose owner is in the given resolver are returned
        init_token({"type": "spass", "serial": "INRES01"},
                   user=User(login="cornelius", realm=self.realm1, resolver=self.resolvername1))
        init_token({"type": "spass", "serial": "INRES02"})

        serials = [token_obj.token.serial for token_obj in get_tokens_in_resolver(self.resolvername1)]
        self.assertIn("INRES01", serials)
        self.assertNotIn("INRES02", serials)

        # A resolver that owns no token matches nothing
        self.assertListEqual([], get_tokens_in_resolver("no_such_resolver"))

        remove_token("INRES01")
        remove_token("INRES02")

    def test_06_get_realms_of_token(self):
        # Return a list of realmnames for a token
        self.assertSetEqual({self.realm1}, set(get_realms_of_token("hotptoken")),
                            "{0!s}".format(get_realms_of_token("hotptoken")))

    def test_07_token_exist(self):
        self.assertTrue(token_exist("hotptoken"))
        self.assertFalse(token_exist("does not exist"))
        self.assertFalse(token_exist(""))

    def test_08_token_owner(self):
        # get_token_owner
        user = get_token_owner("hotptoken")
        self.assertTrue(user.login == "cornelius", user)
        user = get_token_owner(self.serials[0])
        self.assertFalse(user)
        # for non existing token
        with self.assertRaises(ResourceNotFoundError):
            get_token_owner("does not exist")

        # check if the token owner is cornelius
        user = User("cornelius", realm=self.realm1, resolver=self.resolvername1)
        self.assertTrue(is_token_owner("hotptoken", user),
                        get_token_owner("hotptoken"))
        self.assertFalse(is_token_owner("hotptoken", User()),
                         get_token_owner("hotptoken"))
        self.assertFalse(is_token_owner(self.serials[1], user),
                         get_token_owner(self.serials[1]))

    def test_08b_token_owner_without_lookup(self):
        # The owner as the database knows it: realm and resolver of the owner row, no login from the user store.
        # A token without an owner gives an empty user.
        owner = get_token_owner_without_lookup("hotptoken")
        self.assertEqual(self.realm1, owner.realm)
        self.assertEqual(self.resolvername1, owner.resolver)
        self.assertEqual("", owner.login)
        self.assertIsNone(owner.uid)
        self.assertTrue(get_token_owner_without_lookup(self.serials[0]).is_empty())
        with self.assertRaises(ResourceNotFoundError):
            get_token_owner_without_lookup("does not exist")

    def test_08a_get_owners_by_token_id_retries_once_after_a_transient_failure(self):
        # A page-wide owner query that fails once (e.g. a lock-wait timeout) is retried
        # after a rollback, and the retry recovers the owner in one go.
        token_id = get_tokens(serial="hotptoken")[0].token.id
        expected_owner = token_query._get_owners_by_token_id([token_id])[token_id][0]
        real_select_owners = token_query._select_owners
        calls = []

        def flaky_select_owners(token_ids: list[int]) -> list[TokenOwner]:
            calls.append(list(token_ids))
            if len(calls) == 1:
                raise Exception("simulated transient DB error")
            return real_select_owners(token_ids)

        with mock.patch("privacyidea.lib.token.query._select_owners", side_effect=flaky_select_owners):
            owners_by_token_id = token_query._get_owners_by_token_id([token_id])

        self.assertEqual(2, len(calls))
        self.assertEqual(1, len(owners_by_token_id[token_id]), owners_by_token_id)
        self.assertEqual(expected_owner.resolver, owners_by_token_id[token_id][0].resolver)
        self.assertEqual(expected_owner.user_id, owners_by_token_id[token_id][0].user_id)

    def test_08b_get_owners_by_token_id_falls_back_per_token_after_two_failures(self):
        # A page-wide owner query that keeps failing even after the retry falls back to
        # resolving each token's owner individually, so only the tokens that keep
        # failing (whether they have no owner or the per-token query itself keeps
        # failing) are left without an owner. The tokens whose query keeps failing are reported.
        token_id = get_tokens(serial="hotptoken")[0].token.id
        expected_owner = token_query._get_owners_by_token_id([token_id])[token_id][0]
        real_select_owners = token_query._select_owners
        poison_id = -1

        def flaky_select_owners(token_ids: list[int]) -> list[TokenOwner]:
            if len(token_ids) > 1 or token_ids == [poison_id]:
                raise Exception("simulated persistent DB error")
            return real_select_owners(token_ids)

        unread_token_ids = set()
        with mock.patch("privacyidea.lib.token.query._select_owners", side_effect=flaky_select_owners):
            owners_by_token_id = token_query._get_owners_by_token_id([token_id, 999999999, poison_id],
                                                                     unread_token_ids)

        self.assertEqual(expected_owner.resolver, owners_by_token_id[token_id][0].resolver)
        self.assertEqual(expected_owner.user_id, owners_by_token_id[token_id][0].user_id)
        self.assertNotIn(999999999, owners_by_token_id)
        self.assertNotIn(poison_id, owners_by_token_id)
        self.assertSetEqual({poison_id}, unread_token_ids)

    def test_09_get_tokenclass_info(self):
        info = get_tokenclass_info("hotp")
        self.assertTrue("user" in info, info)
        self.assertTrue(info.get("type") == "hotp", info)

    def test_11_get_otp(self):
        otp = get_otp("hotptoken")
        self.assertTrue(otp[2] == "755224", otp)
        otp = get_otp(self.serials[0],
                      current_time=datetime.datetime(2014, 12, 4, 12, 0))
        self.assertTrue(otp[2] == "938938", otp)
        # the serial does not exist
        with self.assertRaises(ResourceNotFoundError):
            get_otp("does not exist")

    def test_12_get_token_by_otp(self):
        tokenobject = get_token_by_otp(get_tokens(), otp="755224")
        self.assertTrue(tokenobject.token.serial == "hotptoken", tokenobject)

        serial = get_serial_by_otp(get_tokens(), otp="287082")
        self.assertTrue(serial == "hotptoken", serial)

        # create a second HOTP token, so that we have two tokens,
        # that generate the same OTP value
        db_token = Token("token2",
                         tokentype="hotp")
        db_token.update_otpkey(self.otpkey)
        db_token.save()
        self.assertRaises(TokenAdminError, get_serial_by_otp,
                          get_tokens(), "287922")
        db_token.delete()

    def test_14_gen_serial(self):
        hotp_token_count = get_tokens(tokentype="hotp", count=True)
        serial = gen_serial(tokentype="hotp")
        # check the beginning of the serial
        self.assertTrue(serial.startswith(f"OATH000{hotp_token_count}"), serial)
        self.assertEqual(12, len(serial), serial)

        serial = gen_serial(tokentype="hotp", prefix="blah")
        # check the beginning of the serial
        self.assertTrue(serial.startswith(f"blah000{hotp_token_count}"), serial)

        # Try a non-existing token type
        serial = gen_serial(tokentype="non-existing")
        self.assertTrue(serial.startswith("NON-EXISTING0000"), serial)

        set_privacyidea_config("SerialLength", 12)
        serial = gen_serial(tokentype="hotp")
        self.assertTrue(serial.startswith(f"OATH000{hotp_token_count}"), serial)
        self.assertEqual(len(serial), len("OATH") + 12)
        set_privacyidea_config("SerialLength", 8)

        # Test the random serial configuration
        get_app_config()["PI_TOKEN_SERIAL_RANDOM"] = True
        serial = gen_serial(tokentype="hotp")
        # check the beginning of the serial
        self.assertTrue(serial.startswith("OATH"), serial)
        self.assertEqual(12, len(serial), serial)

        serial = gen_serial(tokentype="hotp", prefix="blah")
        # check the beginning of the serial
        self.assertTrue(serial.startswith("blah"), serial)

        set_privacyidea_config("SerialLength", 12)
        serial = gen_serial(tokentype="yubikey")
        self.assertTrue(serial.startswith("UBAM"), serial)
        self.assertEqual(16, len(serial), serial)
        set_privacyidea_config("SerialLength", 8)
        del get_app_config()["PI_TOKEN_SERIAL_RANDOM"]

    def test_15_init_token(self):
        count = get_tokens(count=True)
        self.assertTrue(count == 4, count)
        tokenobject = init_token({"serial": "NEW001", "type": "hotp",
                                  "otpkey": "1234567890123456"},
                                 user=User(login="cornelius",
                                           realm=self.realm1))
        self.assertTrue(tokenobject.token.tokentype == "hotp",
                        tokenobject.token)
        # Now there is one more token in the database
        count = get_tokens(count=True)
        self.assertTrue(count == 5, count)

        # try to create unknown tokentype
        self.assertRaises(TokenAdminError, init_token, {"otpkey": "1234",
                                                        "type": "never_know"})

        # try to create the same token with another type
        self.assertRaises(TokenAdminError, init_token, {"otpkey": "1234",
                                                        "serial": "NEW001",
                                                        "type": "totp"})

        # try to update the same token with another user assignment
        self.assertRaises(TokenAdminError, init_token, {"otpkey": "1234",
                                                        "serial": "NEW001"},
                          user=User(login="hans", realm=self.realm1))
        # test that token was not assigned to the other user
        self.assertTrue(tokenobject.user == User(login="cornelius", realm=self.realm1))

        # update the existing token
        self.assertTrue(tokenobject.token.otplen == 6, tokenobject.token.otplen)
        tokenobject = init_token({"serial": "NEW001", "type": "hotp",
                                  "otpkey": "1234567890123456",
                                  "otplen": 8},
                                 user=User(login="cornelius",
                                           realm=self.realm1))
        self.assertTrue(tokenobject.token.otplen == 8, tokenobject.token.otplen)

        # add additional realms
        tokenobject = init_token({"serial": "NEW002", "type": "hotp",
                                  "otpkey": "1234567890123456",
                                  "realm": self.realm1})
        self.assertTrue(self.realm1 in tokenobject.token.get_realms(),
                        tokenobject.token.get_realms())

        tokenobject = init_token({"serial": "NEW003", "type": "hotp",
                                  "otpkey": "1234567890123456"},
                                 tokenrealms=[self.realm1])
        self.assertTrue(self.realm1 in tokenobject.token.get_realms(),
                        tokenobject.token.get_realms())

    def test_16_remove_token(self):
        self.assertRaises(ParameterError, remove_token)

        count1 = get_tokens(count=True)
        tokenobject = init_token({"type": "hotp",
                                  "otpkey": "1234567890123456",
                                  "realm": self.realm1})
        count2 = get_tokens(count=True)
        self.assertTrue(count2 == count1 + 1, count2)
        # check for the token association
        token_id = tokenobject.token.id
        realm_assoc = TokenRealm.query.filter(TokenRealm.token_id == token_id).count()
        self.assertTrue(realm_assoc == 1, realm_assoc)
        # Add a challenge for this token
        challenge = Challenge(tokenobject.get_serial(), transaction_id="918273")
        challenge.save()
        chall_count = Challenge.query.filter(Challenge.serial ==
                                             tokenobject.get_serial()).count()
        self.assertTrue(chall_count == 1, chall_count)

        # remove the token
        count_remove = remove_token(serial=tokenobject.get_serial())
        self.assertTrue(count_remove == 1, count_remove)
        self.assertTrue(get_tokens(count=True) == count1)
        # check for the realm association
        realm_assoc = TokenRealm.query.filter(TokenRealm.token_id == token_id).count()
        self.assertTrue(realm_assoc == 0, realm_assoc)
        # check if the challenge is removed
        chall_count = Challenge.query.filter(Challenge.serial ==
                                             tokenobject.get_serial()).count()
        self.assertTrue(chall_count == 0, chall_count)

    def test_16_set_realms(self):
        serial = "NEWREALM01"
        init_token({"serial": serial, "otpkey": "1234567890123456"})
        realms = get_realms_of_token(serial)
        self.assertEqual(realms, [], "{0!s}".format(realms))
        set_realms(serial, [self.realm1])
        realms = get_realms_of_token(serial)
        self.assertEqual(realms, [self.realm1], "{0!s}".format(realms))
        remove_token(serial=serial)
        realms = get_realms_of_token(serial)
        self.assertTrue(realms == [], "{0!s}".format(realms))

        # Testing that set_realm always sets the realm of the token owner
        with mock.patch("logging.Logger.info") as mock_log:
            db_token = Token(serial, tokentype="totp")
            db_token.update_otpkey(self.otpkey)
            db_token.save()
            token = TotpTokenClass(db_token)
            token.set_realms(['realm1'])
            self.assertEqual(token.get_realms(), ['realm1'], token.get_realms())
            token.set_realms([''])
            self.assertEqual(token.get_realms(), [], token.get_realms())

            token.add_user(User(login="cornelius",
                                realm=self.realm1))
            token.set_realms(realms=[''])
            self.assertEqual(token.get_realms(), ['realm1'], token.get_realms())
            mock_log.assert_called_with(f'The realms ({self.realm1}) of assigned users cannot be removed from the '
                                        f'token {serial}.')

        # Deleting the token also deletes the token realm relationship
        token_id = token.token.id
        token.delete_token()
        stmt = select(TokenRealm).filter_by(token_id=token_id)
        token_realm_db = db.session.execute(stmt).one_or_none()
        self.assertIsNone(token_realm_db)

    def test_16a_set_realms_with_no_allowed_realm(self):
        # An empty list of allowed realms is an admin allowed no realm at all, which is not the
        # same as None ("every realm"): no realm is set and the existing ones are kept.
        self.setUp_user_realm2()
        serial = "NOALLOWEDREALM01"
        init_token({"serial": serial, "otpkey": self.otpkey})
        set_realms(serial, [self.realm1])
        self.assertEqual([self.realm1], get_realms_of_token(serial))

        set_realms(serial, [self.realm2], allowed_realms=[])

        self.assertEqual([self.realm1], get_realms_of_token(serial))
        remove_token(serial=serial)

    def test_17_set_defaults(self):
        serial = "SETTOKEN"
        tokenobject = init_token({"serial": serial,
                                  "otpkey": "1234567890123456",
                                  "otplen": 8})
        self.assertTrue(tokenobject.token.otplen == 8)
        set_defaults(serial)
        self.assertTrue(tokenobject.token.otplen == 6)
        remove_token(serial)

    def test_18_assign_token(self):
        self.setUp_user_realm2()
        serial = "ASSTOKEN"
        user = User("cornelius", resolver=self.resolvername1, realm=self.realm1)
        token = init_token({"serial": serial, "otpkey": "1234567890123456"}, tokenrealms=[self.realm2])
        self.assertSetEqual({self.realm2}, set(token.get_realms()))

        r = assign_token(serial, user, pin="1234")
        self.assertTrue(r)
        self.assertEqual(token.token.first_owner.user_id, "1000")
        self.assertSetEqual({self.realm2, self.realm1}, set(token.get_realms()))

        # token already assigned...
        self.assertRaises(TokenAdminError, assign_token, serial,
                          User("shadow", realm=self.realm1))

        # unassign token
        r = unassign_token(serial)
        self.assertTrue(r)
        self.assertEqual(token.token.first_owner, None)

        # assign invalid user
        self.assertRaises(UserError, assign_token, serial, User("invalid", realm=self.realm2))
        self.assertRaises(ResourceNotFoundError, assign_token, serial,
                          User("hans", realm="invalid", resolver=self.resolvername1))

        remove_token(serial)
        # assign or unassign a token, that does not exist
        self.assertRaises(ResourceNotFoundError, assign_token, serial, user)
        self.assertRaises(ResourceNotFoundError, unassign_token, serial)

    def test_19_reset_resync(self):
        serial = "reset"
        tokenobject = init_token({"serial": serial,
                                  "otpkey": "1234567890123456"})
        otps = tokenobject.get_multi_otp(count=100)
        self.assertTrue(tokenobject.token.count == 0)
        # 20: '122407', 21: '505117', 22: '870960', 23: '139843', 24: '631376'
        self.assertTrue(otps[2].get("otp").get(20) == "122407", otps[2])
        self.assertTrue(tokenobject.token.count == 0)
        r = resync_token(serial, "122407", "505117")
        self.assertTrue(r)
        self.assertTrue(tokenobject.token.count == 22, tokenobject.token.count)
        tokenobject.token.failcount = 20
        r = reset_token(serial)
        self.assertTrue(r)
        self.assertTrue(tokenobject.token.failcount == 0)
        remove_token(serial)

        self.assertRaises(ParameterError, reset_token)

    def test_20_pin_token_so_user(self):
        serial = "pins"
        tokenobject = init_token({"serial": serial,
                                  "otpkey": "1234567890123456"})
        # user parameter is wrong
        self.assertRaises(ParameterError, set_pin, serial, None, "1234")
        # user and serial is missing
        self.assertRaises(ParameterError, set_pin)
        # now set the pin
        self.assertTrue(set_pin(serial, "1234") == 1)
        self.assertTrue(tokenobject.token.check_pin("1234"))
        self.assert_empty_string(tokenobject.token.user_pin)
        self.assertTrue(set_pin_user(serial, "1234") == 1)
        self.assertTrue(tokenobject.token.user_pin != "")
        self.assert_empty_string(tokenobject.token.so_pin)
        self.assertTrue(set_pin_so(serial, "1234") == 1)
        self.assertTrue(tokenobject.token.so_pin != "")
        remove_token(serial)

    def test_21_enable_disable(self):
        serial = "enable"
        tokenobject = init_token({"serial": serial,
                                  "otpkey": "1234567890123456"})
        # an active token does not need to be enabled
        r = enable_token(serial)
        self.assertTrue(r == 0, r)
        r = enable_token(serial, enable=False)
        self.assertTrue(r == 1, r)
        self.assertFalse(tokenobject.token.active, tokenobject)
        self.assertFalse(is_token_active(serial))

        r = enable_token(serial)
        self.assertTrue(r == 1, r)
        self.assertTrue(is_token_active(serial))

        remove_token(serial)
        with self.assertRaises(ResourceNotFoundError):
            is_token_active(serial)

        self.assertRaises(ParameterError, enable_token)

    def test_22_set_hashlib(self):
        serial = "hashlib"
        tokenobject = init_token({"serial": serial,
                                  "otpkey": "1234567890123456"})

        r = set_hashlib(serial=serial, hashlib="sha256")
        self.assertTrue(r == 1)
        token_info = tokenobject.token.get_info()
        self.assertTrue(token_info.get("hashlib") == "sha256", token_info)
        remove_token(serial)

    def test_23_set_otplen(self):
        serial = "otplen"
        tokenobject = init_token({"serial": serial,
                                  "otpkey": "1234567890123456"})

        r = set_otplen(serial=serial, otplen=8)
        self.assertTrue(r == 1)
        self.assertTrue(tokenobject.token.otplen == 8)
        remove_token(serial)

    def test_24_set_count_auth(self):
        serial = "count_auth"
        tokenobject = init_token({"serial": serial,
                                  "otpkey": "1234567890123456"})
        r = set_count_auth(serial=serial, count=100)
        self.assertTrue(r == 1)
        r = set_count_auth(serial=serial, count=101, max=True)
        self.assertTrue(r == 1)
        r = set_count_auth(serial=serial, count=102, success=True)
        self.assertTrue(r == 1)
        r = set_count_auth(serial=serial, count=103, max=True, success=True)
        self.assertTrue(r == 1)
        tinfo = tokenobject.token.get_info()
        self.assertTrue(tinfo.get("count_auth") == "100", tinfo)
        self.assertTrue(tinfo.get("count_auth_max") == "101", tinfo)
        self.assertTrue(tinfo.get("count_auth_success") == "102", tinfo)
        self.assertTrue(tinfo.get("count_auth_success_max") == "103", tinfo)

    def test_25_add_delete_tokeninfo(self):
        serial = "t1"
        tokenobject = init_token({"serial": serial, "genkey": 1})
        r = add_tokeninfo(serial, "something", "new")
        self.assertTrue(r == 1, r)
        tinfo1 = tokenobject.token.get_info()
        self.assertTrue(tinfo1.get("something") == "new", tinfo1)
        # delete existing tokeninfo entry
        r = delete_tokeninfo(serial, "something")
        self.assertEqual(r, 1)
        tinfo2 = tokenobject.token.get_info()
        self.assertNotIn("something", tinfo2)
        # delete non-existing tokeninfo entry
        r = delete_tokeninfo(serial, "somethingelse")
        self.assertEqual(r, 1)  # this still returns 1, because 1 token was matched!
        # tokeninfo has not changed
        self.assertEqual(tokenobject.token.get_info(), tinfo2)
        # try to delete non-existing tokeninfo
        with self.assertRaises(ResourceNotFoundError):
            delete_tokeninfo('UNKNOWN-SERIAL', 'something')
        remove_token(serial)

    def test_26_set_sync_window(self):
        serial = "t1"
        tokenobject = init_token({"serial": serial, "genkey": 1})
        r = set_sync_window(serial, 23)
        self.assertTrue(r == 1, r)
        self.assertTrue(tokenobject.token.sync_window == 23,
                        tokenobject.token.sync_window)
        remove_token(serial)

    def test_27_set_count_window(self):
        serial = "t1"
        tokenobject = init_token({"serial": serial, "genkey": 1})
        r = set_count_window(serial, 45)
        self.assertTrue(r == 1, r)
        self.assertTrue(tokenobject.token.count_window == 45,
                        tokenobject.token.count_window)
        remove_token(serial)

    def test_28_set_description(self):
        serial = "t1"
        tokenobject = init_token({"serial": serial, "genkey": 1})
        r = set_description(serial, "new description")
        self.assertTrue(r == 1, r)
        self.assertTrue(tokenobject.token.description == "new description",
                        tokenobject.token.description)
        remove_token(serial)

        # Check that description will be cut
        serial = "t1"
        tokenobject = init_token({"serial": serial, "genkey": 1})
        r = set_description(serial, "The new and very long token description is more"
                                    " than eighty characters long and is therefore cut")
        self.assertTrue(r == 1, r)
        self.assertTrue(tokenobject.token.description == "The new and very long token description is more"
                                                         " than eighty characters long and ",
                        tokenobject.token.description)
        remove_token(serial)

    def test_29_get_multi_otp(self):
        r = get_multi_otp("hotptoken")
        self.assertTrue(r.get("error") == "No count specified", r)

        r = get_multi_otp("hotptoken", count=12)
        self.assertTrue(r.get("result") is True, r)
        self.assertTrue(len(r.get("otp")) == 12, r.get("otp"))

        # unknown serial number
        with self.assertRaises(ResourceNotFoundError):
            get_multi_otp("unknown", count=12)

    def test_30_set_max_failcount(self):
        serial = "t1"
        tokenobject = init_token({"serial": serial, "genkey": 1})
        r = set_max_failcount(serial, 112)
        self.assertTrue(r == 1, r)
        self.assertTrue(tokenobject.token.maxfail == 112,
                        "{0!s}".format(tokenobject.token.maxfail))
        remove_token(serial)

    def test_31_copy_token_pin(self):
        serial1 = "tcopy1"
        tobject1 = init_token({"serial": serial1, "genkey": 1})
        r = set_pin(serial1, "secret")
        self.assertTrue(r)
        serial2 = "tcopy2"
        tobject2 = init_token({"serial": serial2, "genkey": 1})
        r = copy_token_pin(serial1, serial2)
        self.assertTrue(r)

        # Now compare the pinhash
        self.assertTrue(tobject1.token.pin_hash == tobject2.token.pin_hash,
                        "{0!s} <> {1!s}".format(tobject1.token.pin_hash,
                                                tobject2.token.pin_hash))

        remove_token(serial1)
        remove_token(serial2)

    def test_32_copy_token_user(self):
        serial1 = "tcopy1"
        init_token({"serial": serial1, "genkey": 1})
        r = assign_token(serial1, User(login="cornelius", realm=self.realm1))
        self.assertTrue(r, r)
        serial2 = "tcopy2"
        tobject2 = init_token({"serial": serial2, "genkey": 1})

        copy_token_user(serial1, serial2)
        assert isinstance(tobject2, TokenClass)
        self.assertEqual(tobject2.token.first_owner.user_id, "1000")
        self.assertEqual(tobject2.token.first_owner.resolver, self.resolvername1)

        # check if the realms where copied:
        self.assertTrue(tobject2.get_realms() == [self.realm1])

        # check exceptions
        self.assertRaises(TokenAdminError, copy_token_user, serial1, "none")
        self.assertRaises(TokenAdminError, copy_token_user, "none", serial2)

        remove_token(serial1)
        remove_token(serial2)

    def test_33_lost_token(self):
        # create a token with a user
        serial1 = "losttoken"
        init_token({"serial": serial1, "genkey": 1})
        r = assign_token(serial1, User(login="cornelius", realm=self.realm1))
        self.assertTrue(r, r)

        # call the losttoken
        with self.assertRaises(ResourceNotFoundError):
            lost_token("doesnotexist")
        validity = 10
        r = lost_token(serial1)
        end_date = datetime.datetime.now(tzlocal()) + datetime.timedelta(days=validity)
        self.assertTrue(r.get("pin"), r)
        self.assertTrue(r.get("init"), r)
        self.assertTrue(r.get("user"), r)
        self.assertTrue(r.get("serial") == "lost{0!s}".format(serial1), r)
        self.assertTrue(parser.parse(r.get("end_date")) <= end_date, r)
        remove_token("losttoken")
        remove_token("lostlosttoken")

    def test_33a_lost_token_keeps_the_replacement_of_a_serial_in_other_case(self):
        # The replacement of "CASELOST" is not one of "caselost", where the database compares with case
        if db.engine.dialect.name in ("mysql", "mariadb"):
            self.skipTest("MySQL and MariaDB compare token info values without case")
        other_replacement = init_token({"serial": "OTHERREPL", "genkey": 1})
        other_replacement.add_tokeninfo(LOST_TOKEN_FOR, "CASELOST")
        init_token({"serial": "caselost", "genkey": 1}, user=User(login="cornelius", realm=self.realm1))

        lost_token("caselost")
        self.assertTrue(get_one_token(serial="OTHERREPL").token.active)
        self.assertTrue(get_one_token(serial="lostcaselost").token.active)

        remove_token("OTHERREPL")
        remove_token("caselost")
        remove_token("lostcaselost")

    @log_capture(level=logging.DEBUG)
    def test_34_check_token_list(self, capture):
        # We can not authenticate with an unknown type
        # Such a token will not be returned by get_tokens...
        db_token = Token("serial72", tokentype="unknown")
        db_token.save()

        # set a matching OTP PIN for our hotp token
        set_pin("hotptoken", "hotppin40")
        tokenobject_list = get_tokens()

        # the HOTP token has the correct PIN but wrong otp value
        # The failcounter is increased
        hotp_tokenobject = get_tokens(serial="hotptoken")[0]
        hotp_tokenobject.set_pin("hotppin")
        hotp_tokenobject.save()
        old_failcount = hotp_tokenobject.token.failcount
        token_log.setLevel(logging.DEBUG)
        res, reply = check_token_list(tokenobject_list, "hotppin40123456")
        self.assertFalse(res)
        failcount = hotp_tokenobject.token.failcount
        self.assertEqual(failcount, old_failcount + 1, (old_failcount,
                                                        failcount))
        log_msg = str(capture)
        self.assertIn('HIDDEN', log_msg, log_msg)
        self.assertNotIn("hotppin40123456", log_msg, log_msg)
        token_log.setLevel(logging.INFO)

        # if there is no token with at least a correct pin, we increase all
        # failcounters
        hotp_tokenobject = get_tokens(serial="hotptoken")[0]
        old_failcount = hotp_tokenobject.token.failcount
        res, reply = check_token_list(tokenobject_list, "everythingiswrong")
        self.assertFalse(res)
        failcount = hotp_tokenobject.token.failcount
        self.assertEqual(failcount, old_failcount + 1, (old_failcount,
                                                        failcount))

        # Now we do some successful auth with the HOTP token
        tokenobject_list = get_tokens(serial="hotptoken")
        """                        Truncated
           Count    Hexadecimal    Decimal        HOTP
           0        4c93cf18       1284755224     755224
           1        41397eea       1094287082     287082
           2         82fef30        137359152     359152
           3        66ef7655       1726969429     969429
           4        61c5938a       1640338314     338314
           5        33c083d4        868254676     254676
           6        7256c032       1918287922     287922
           7         4e5b397         82162583     162583
           8        2823443f        673399871     399871
           9        2679dc69        645520489     520489
           10                                     403154
           11                                     481090
           12                                     868912
           13                                     736127
        """
        hotp_tokenobject = tokenobject_list[0]
        old_counter = hotp_tokenobject.token.count
        res, reply = check_token_list(tokenobject_list, "hotppin399871")
        self.assertTrue(res)
        # check if the counter increased
        self.assertTrue(old_counter < hotp_tokenobject.token.count,
                        (old_counter, hotp_tokenobject.token.count))
        # but was it also increased in the database?
        tokenobject_list_new = get_tokens(serial="hotptoken")
        hotp_tokenobject_new = tokenobject_list_new[0]
        self.assertTrue(old_counter < hotp_tokenobject_new.token.count,
                        (old_counter, hotp_tokenobject.token.count))

        # False authentication
        old_failcount = hotp_tokenobject.token.failcount
        res, reply = check_token_list(tokenobject_list, "hotppin000000")
        self.assertFalse(res)
        # check the failcounter increased
        self.assertTrue(old_failcount + 1 == hotp_tokenobject.token.failcount)
        # Successful auth. The failcount needs to be resetted
        res, reply = check_token_list(tokenobject_list, "hotppin520489")
        self.assertTrue(res)
        self.assertTrue(hotp_tokenobject.token.failcount == 0)

        # Now we disable the hotp_tokenobject. If the token is disabled,
        # we must not be able to authenticate anymore with this very token.
        old_counter = hotp_tokenobject.token.count
        hotp_tokenobject.enable(False)
        res, reply = check_token_list(tokenobject_list, "hotppin403154")
        self.assertFalse(res)
        self.assertTrue("Token is disabled" in reply.get("message"))
        self.assertEqual(old_counter, hotp_tokenobject.token.count)
        # enable the token again
        hotp_tokenobject.enable(True)

        # Set HOTP as challenge response
        set_policy("check_token_list_CR", scope=SCOPE.AUTH, action="{0!s}=HOTP".format(
            PolicyAction.CHALLENGERESPONSE))

        hotp_tokenobject.write_tokeninfo("next_pin_change", "{0!s}".format(datetime.datetime(2019, 1, 7, 0, 0)))
        hotp_tokenobject.write_tokeninfo("next_password_change", "{0!s}".format(datetime.datetime(2019, 1, 7, 0, 0)))

        # Now the HOTP is a valid C/R token
        res, reply = check_token_list(tokenobject_list, "hotppin")
        self.assertFalse(res)
        self.assertTrue("multi_challenge" in reply)
        transaction_id = reply.get("transaction_id")
        res, reply = check_token_list(tokenobject_list, "481090", options={"transaction_id": transaction_id})
        self.assertTrue(res)

        # Create a challenge, but deactivate the token in the meantime:
        hotp_tokenobject.token.counter = 9
        hotp_tokenobject.save()
        res, reply = check_token_list(tokenobject_list, "hotppin")
        self.assertFalse(res)
        self.assertTrue("multi_challenge" in reply)
        transaction_id = reply.get("transaction_id")
        # deactivate token
        hotp_tokenobject.enable(False)
        hotp_tokenobject.save()
        res, reply = check_token_list(tokenobject_list, "481090", options={"transaction_id": transaction_id})
        self.assertFalse(res)

        # Have a challenge response token, but it is disabled.
        hotp_tokenobject.token.counter = 9
        hotp_tokenobject.save()
        res, reply = check_token_list(tokenobject_list, "hotppin")
        self.assertFalse(res)
        self.assertFalse("multi_challenge" in reply)
        self.assertEqual("Token is disabled", reply.get("message"))

        hotp_tokenobject.enable()
        hotp_tokenobject.save()
        delete_policy("check_token_list_CR")

    def test_34a_check_token_list_invalid_tokens(self):
        # User has different invalid tokens
        pin = "1234"
        disabled_token = init_token({"type": "hotp", "pin": pin})
        failcounter_token = init_token({"type": "hotp", "pin": pin})
        invalid_token = init_token({"type": "hotp", "pin": pin})
        clientwait_token = init_token({"type": "hotp", "pin": pin})
        auth_max_token = init_token({"type": "hotp", "pin": pin})
        valid_token = init_token({"type": "hotp", "pin": pin})

        messages = {"Token is disabled", "Failcounter exceeded", "Outside validity period", "Token is not yet enrolled",
                    "Authentication counter exceeded"}

        tokens = [disabled_token, failcounter_token, invalid_token, clientwait_token, auth_max_token]
        tokens_with_valid = [disabled_token, failcounter_token, invalid_token, clientwait_token, auth_max_token,
                             valid_token]

        # Tokens are all valid
        # wrong pin
        success, reply = check_token_list(tokens, "invalid123456")
        self.assertFalse(success)
        self.assertEqual("wrong otp pin", reply.get("message"))
        # correct pin but invalid otp
        success, reply = check_token_list(tokens, "1234123456")
        self.assertFalse(success)
        self.assertEqual("wrong otp value", reply.get("message"))
        # correct authentication
        for token in tokens:
            success, reply = check_token_list(tokens, "1234" + token.get_otp()[2])
            self.assertTrue(success)

        # Create challenge for all tokens
        set_policy("challenge_response", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGERESPONSE}=hotp")
        success, reply = check_token_list(tokens_with_valid, "1234")
        self.assertFalse(success)
        self.assertEqual("please enter otp: ", reply.get("message"))
        transaction_id = reply.get("transaction_id")

        # Invalidate tokens
        disabled_token.enable(False)
        for i in range(10):
            failcounter_token.inc_failcount()
        start = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=10)
        end = start + datetime.timedelta(days=5)
        invalid_token.set_validity_period_start(start.isoformat())
        invalid_token.set_validity_period_end(end.isoformat())
        clientwait_token.token.rollout_state = RolloutState.CLIENTWAIT
        auth_max_token.set_count_auth(100)
        auth_max_token.set_count_auth_max(100)

        # Challenge response fails even with correct challenge
        for token in tokens:
            success, reply = check_token_list(tokens, token.get_otp()[2], options={"transaction_id": transaction_id})
            self.assertFalse(success)
            reply_messages = reply.get("message").split(", ")
            self.assertSetEqual(messages, set(reply_messages))
        # Same response for wrong challenge
        success, reply = check_token_list(tokens, "000999", options={"transaction_id": transaction_id})
        self.assertFalse(success)
        reply_messages = reply.get("message").split(", ")
        self.assertSetEqual(messages, set(reply_messages))

        # Using valid token only contains response for this token
        success, reply = check_token_list(tokens_with_valid, "000999", options={"transaction_id": transaction_id})
        self.assertFalse(success)
        self.assertEqual("Response did not match the challenge.", reply.get("message"))
        success, reply = check_token_list(tokens_with_valid, valid_token.get_otp()[2],
                                          options={"transaction_id": transaction_id})
        self.assertTrue(success)
        self.assertEqual("Found matching challenge", reply.get("message"))

        # Request challenge
        # wrong pin
        success, reply = check_token_list(tokens, "invalid")
        self.assertFalse(success)
        reply_messages = reply.get("message").split(", ")
        self.assertSetEqual(messages, set(reply_messages))
        # right pin
        success, reply = check_token_list(tokens, "1234")
        self.assertFalse(success)
        reply_messages = reply.get("message").split(", ")
        self.assertSetEqual(messages, set(reply_messages))
        self.assertIsNone(reply.get("transaction_id"))
        # Request challenge with valid token only contains response and only triggers challenge for this token
        # wrong pin
        success, reply = check_token_list(tokens_with_valid, "invalid")
        self.assertFalse(success)
        self.assertEqual("wrong otp pin", reply.get("message"))
        # correct pin
        success, reply = check_token_list(tokens_with_valid, "1234")
        self.assertFalse(success)
        self.assertEqual("please enter otp: ", reply.get("message"))
        transaction_id = reply.get("transaction_id")
        challenges = get_challenges(transaction_id=transaction_id)
        self.assertEqual(1, len(challenges))
        self.assertEqual(valid_token.get_serial(), challenges[0].serial)

        delete_policy("challenge_response")

        # Authentication pw+pin
        # wrong pin
        success, reply = check_token_list(tokens, "invalid123456")
        self.assertFalse(success)
        reply_messages = reply.get("message").split(", ")
        self.assertSetEqual(messages, set(reply_messages))
        # right pin
        success, reply = check_token_list(tokens, "1234123456")
        self.assertFalse(success)
        reply_messages = reply.get("message").split(", ")
        self.assertSetEqual(messages, set(reply_messages))
        # correct authentication
        for token in tokens:
            success, reply = check_token_list(tokens, "1234" + token.get_otp()[2])
            self.assertFalse(success)
            reply_messages = reply.get("message").split(", ")
            self.assertSetEqual(messages, set(reply_messages))
        # passing also valid token
        # wrong pin
        success, reply = check_token_list(tokens_with_valid, "invalid123456")
        self.assertFalse(success)
        self.assertEqual("wrong otp pin", reply.get("message"))
        # right pin
        success, reply = check_token_list(tokens_with_valid, "1234123456")
        self.assertFalse(success)
        self.assertEqual("wrong otp value", reply.get("message"))
        # correct authentication
        success, reply = check_token_list(tokens_with_valid, "1234" + valid_token.get_otp()[2])
        self.assertTrue(success)
        self.assertEqual("matching 1 tokens", reply.get("message"))

        # Clean up
        for token in tokens_with_valid:
            token.delete_token()

    @log_capture(level=logging.DEBUG)
    def test_35_check_serial_pass(self, capture):
        hotp_tokenobject = get_tokens(serial="hotptoken")[0]
        hotp_tokenobject.set_pin("hotppin")
        hotp_tokenobject.token.count = 10
        hotp_tokenobject.save()

        with self.assertRaises(ResourceNotFoundError):
            check_serial_pass("XXXXXXXXX", "password")

        token_log.setLevel(logging.DEBUG)
        r, reply = check_serial_pass("hotptoken", "hotppin481090")
        self.assertTrue(r)
        # the same OTP value  must not match!
        r, reply = check_serial_pass("hotptoken", passw="hotppin481090")
        self.assertFalse(r)
        log_msg = str(capture)
        self.assertIn('HIDDEN', log_msg, log_msg)
        self.assertNotIn('hotppin481090', log_msg, log_msg)
        token_log.setLevel(logging.INFO)

    def test_36_check_user_pass(self):
        user = User("shadow", realm=self.realm1)
        r, reply = check_user_pass(user, "passwordasdf")
        self.assertFalse(r)
        self.assertTrue(reply.get("message") == 'The user has no tokens '
                                                'assigned', "{0!s}".format(reply))

        user = User("cornelius", realm=self.realm1)
        r, _reply = check_user_pass(user, "hotppin868912")
        self.assertTrue(r)
        r, _reply = check_user_pass(user, "hotppin736127")
        self.assertTrue(r)

    def test_36b_check_nonascii_pin(self):
        user = User("cornelius", self.realm1)
        serial = "nonasciipin"
        init_token({"type": "hotp",
                    "otpkey": self.otpkey,
                    "pin": "ünicøde",
                    "serial": serial}, user)
        r = check_user_pass(user, "µröng287082")
        self.assertEqual(r[0], False)
        self.assertEqual(r[1]['message'], 'wrong otp pin')
        r = check_user_pass(user, "ünicøde287082")
        self.assertEqual(r[0], True)
        r = check_user_pass(user, "ünicøde666666")
        self.assertEqual(r[0], False)
        self.assertEqual(r[1]['message'], 'wrong otp value')
        remove_token(serial)

    def test_37_challenge(self):
        # We create a challenge by first sending the PIN of the HOTP token
        # then we answer the challenge by sending the OTP.

        num1 = len(get_challenges(serial="hotptoken"))
        # The correct PIN will create a challenge
        r, reply = check_serial_pass("hotptoken", "hotppin")
        self.assertTrue(r is False, r)
        num2 = len(get_challenges(serial="hotptoken"))
        # check that the challenge is created
        self.assertTrue(num1 + 1 == num2, (num1, num2))
        self.assertIsInstance(reply, dict, reply)
        transaction_id = reply.get("transaction_id", "")
        self.assertTrue(len(transaction_id) > 10, reply)

        # Challenge Response, with the transaction id
        r, reply = check_serial_pass("hotptoken", "436521",
                                     {"transaction_id": transaction_id})
        self.assertTrue(r)
        self.assertTrue(reply.get("message") == "Found matching challenge",
                        reply)

    def test_40_dynamic_policies(self):
        p = get_dynamic_policy_definitions()
        self.assertTrue("user" in p, p)
        self.assertTrue("admin" in p, p)

        p = get_dynamic_policy_definitions(scope="admin")
        self.assertTrue("enrollTOTP" in p, p)
        self.assertTrue("enrollHOTP" in p, p)
        self.assertTrue("enrollPW" in p, p)

        # The SPASS token can have his own PIN policy
        self.assertTrue("spass_otp_pin_contents" in p, p)
        self.assertTrue("spass_otp_pin_maxlength" in p, p)
        self.assertTrue("spass_otp_pin_minlength" in p, p)

        # invalid scope returns empty dict
        p = get_dynamic_policy_definitions(scope="invalid")
        self.assertDictEqual({}, p)

    def test_41_get_tokens_paginate(self):
        # create some tokens
        for serial in ["S1", "S2", "S3", "A8", "B", "X"]:
            init_token({"serial": serial, "type": "hotp",
                        "otpkey": self.otpkey,
                        "realm": self.realm1})
        token_count = 15
        # return pagination
        tokens = get_tokens_paginate(sortby=Token.serial, page=1, psize=5)
        self.assertTrue(len(tokens.get("tokens")) == 5,
                        len(tokens.get("tokens")))
        self.assertEqual(tokens.get("count"), token_count)
        self.assertTrue(tokens.get("next") == 2, tokens.get("next"))
        self.assertTrue(tokens.get("prev") is None, tokens.get("prev"))

        tokens = get_tokens_paginate(sortby=Token.serial, page=2, psize=5)
        self.assertEqual(len(tokens.get("tokens")), 5)
        self.assertEqual(tokens.get("count"), token_count)
        self.assertEqual(tokens.get("next"), 3)
        self.assertEqual(tokens.get("prev"), 1)

        tokens = get_tokens_paginate(sortby=Token.serial, page=3, psize=5)
        self.assertEqual(len(tokens.get("tokens")), 4)
        self.assertEqual(tokens.get("count"), token_count)
        self.assertEqual(tokens.get("next"), None)
        self.assertEqual(tokens.get("prev"), 2)

        # Test filtering and sorting
        tokens = get_tokens_paginate(assigned=True, page=1)
        self.assertTrue(len(tokens.get("tokens")) == 2,
                        len(tokens.get("tokens")))
        self.assertTrue(tokens.get("count") == 2, tokens.get("count"))
        self.assertTrue(tokens.get("next") is None, tokens.get("next"))
        self.assertTrue(tokens.get("prev") is None, tokens.get("prev"))

        tokens = get_tokens_paginate(sortby=Token.serial, page=1,
                                     sortdir="desc")
        # The token of an unknown type is counted, but not listed
        self.assertEqual(token_count - 1, len(tokens.get("tokens")))
        self.assertEqual(tokens.get("count"), token_count)
        self.assertTrue(tokens.get("next") is None, tokens.get("next"))
        self.assertTrue(tokens.get("prev") is None, tokens.get("prev"))

        # Test to retrieve tokens of user cornelius
        tokens = get_tokens_paginate(user=User("cornelius", "realm1"))
        self.assertTrue(len(tokens.get("tokens")) == 2,
                        len(tokens.get("tokens")))

        # test to retrieve tokens with not strict serial matching
        tokens = get_tokens_paginate(serial="hotp*")
        self.assertTrue(len(tokens.get("tokens")) == 1,
                        len(tokens.get("tokens")))

        # filter by exact serial
        hotp_token = init_token({"type": "hotp", "genkey": 1})
        init_token({"type": "totp", "genkey": 1})
        init_token({"type": "spass"})
        tokens_pag = get_tokens_paginate(serial=hotp_token.get_serial())
        tokens = tokens_pag["tokens"]
        self.assertEqual(1, len(tokens))
        self.assertEqual(hotp_token.get_serial(), tokens[0]["serial"])

        def token_types(**filters: Any) -> set[str]:
            return {token["tokentype"] for token in get_tokens_paginate(psize=100, **filters)["tokens"]}

        # filter by type list
        self.assertSetEqual({"spass", "totp"}, token_types(token_type_list=["spass", "totp"]))
        # type wildcard
        self.assertSetEqual({"hotp", "totp"}, token_types(tokentype="*otp*"))
        # filter by type list and wildcard
        self.assertSetEqual({"totp"}, token_types(token_type_list=["spass", "totp"], tokentype="*otp*"))
        # filter by type list and type
        self.assertSetEqual({"totp"}, token_types(token_type_list=["spass", "totp"], tokentype="totp"))

        # Filter by container_serial
        container_serial = init_container({"type": "generic"})["container_serial"]
        token = init_token({"type": "hotp", "genkey": 1})
        add_token_to_container(container_serial, token.get_serial())
        tokens_pag = get_tokens_paginate(container_serial=container_serial)
        self.assertEqual(1, len(tokens_pag["tokens"]))

        # Filter tokens that are not in a container
        tokens_pag = get_tokens_paginate(container_serial="")
        self.assertGreater(tokens_pag["count"], 0)
        token_serials = [t["serial"] for t in tokens_pag["tokens"]]
        self.assertNotIn(token.get_serial(), token_serials)
        for token in tokens_pag["tokens"]:
            self.assertEqual("", token["container_serial"])

        # filter for container serial in lower cases
        container_serial = init_container({"type": "generic", "container_serial": "CONT0001"})["container_serial"]
        token_in_container = init_token({"genkey": True, "type": "hotp"})
        container = find_container_by_serial(container_serial)
        container.add_token(token_in_container)
        tokens = get_tokens_paginate(container_serial="cont0001")["tokens"]
        self.assertEqual(1, len(tokens))
        self.assertEqual(token_in_container.get_serial(), tokens[0]["serial"])
        container.delete()
        token_in_container.delete_token()

        # filter for realm combined with allowed_realms (realm-scoped admin)
        self.setUp_user_realm2()
        # token_both is a member of realm1 AND realm2
        token_both = init_token({"type": "hotp", "genkey": True}, user=User("hans", self.realm2))
        token_both.set_realms([self.realm1, self.realm2])
        # An admin restricted to realm1 filtering by realm2 still sees the token:
        # the realm filter and the allowed_realms restriction are independent
        # membership tests, and the token satisfies both (in realm2, and in the
        # allowed realm1).
        tokens = get_tokens_paginate(realm=self.realm2, allowed_realms=[self.realm1])["tokens"]
        self.assertEqual(1, len(tokens))
        self.assertEqual(token_both.get_serial(), tokens[0]["serial"])
        # The token is counted once, not once per matching realm membership
        result = get_tokens_paginate(realm=self.realm2, allowed_realms=[self.realm1, self.realm2])
        self.assertEqual(1, len(result["tokens"]))
        self.assertEqual(token_both.get_serial(), result["tokens"][0]["serial"])
        self.assertEqual(len(result["tokens"]), result["count"])
        # A token that is not in any allowed realm is not returned
        token_r2 = init_token({"type": "hotp", "genkey": True})
        token_r2.set_realms([self.realm2])
        serials = [t["serial"] for t in get_tokens_paginate(realm=self.realm2,
                                                             allowed_realms=[self.realm1])["tokens"]]
        self.assertNotIn(token_r2.get_serial(), serials)
        # filter for a user which is not contained in the allowed realms, but the token itself is
        tokens = get_tokens_paginate(user=User(login="hans", realm=self.realm2), allowed_realms=[self.realm1])["tokens"]
        self.assertEqual(1, len(tokens))
        # Wildcard realm combined with allowed_realms: the token matches both
        # realm memberships, but is still counted and returned exactly once
        result = get_tokens_paginate(realm="*realm*", allowed_realms=[self.realm1, self.realm2])
        serials = [t["serial"] for t in result["tokens"]]
        self.assertEqual(1, serials.count(token_both.get_serial()))
        self.assertEqual(len(result["tokens"]), result["count"])
        # allowed_realms alone (no realm filter) restricts to the allowed realms
        serials = [t["serial"] for t in get_tokens_paginate(allowed_realms=[self.realm1])["tokens"]]
        self.assertIn(token_both.get_serial(), serials)
        self.assertNotIn(token_r2.get_serial(), serials)
        # realm and allowed_realms matching is case-insensitive
        tokens = get_tokens_paginate(realm=self.realm2.upper(),
                                     allowed_realms=[self.realm1.upper()])["tokens"]
        self.assertEqual(1, len(tokens))
        self.assertEqual(token_both.get_serial(), tokens[0]["serial"])
        token_both.delete_token()
        token_r2.delete_token()

        # Realm-only filter (no login in the user object)
        # A User with empty login but a realm set should filter by realm without raising.
        self.setUp_user_realm2()
        tok1 = init_token({"type": "hotp", "genkey": True}, user=User("hans", self.realm2))
        tok2 = init_token({"type": "hotp", "genkey": True}, user=User("cornelius", self.realm1))
        realm2_only = User(login="", realm=self.realm2)
        tokens = get_tokens_paginate(user=realm2_only)["tokens"]
        serials = [t["serial"] for t in tokens]
        self.assertIn(tok1.get_serial(), serials)
        self.assertNotIn(tok2.get_serial(), serials)
        tok1.delete_token()
        tok2.delete_token()

        # Unresolvable user raises ERR904 "user can not be found in any resolver..."
        unresolvable = User(login="no_such_user_xyz", realm=self.realm1)
        # Confirm the user is not resolvable (resolver will be None/empty)
        self.assertFalse(unresolvable.resolver)
        with self.assertRaises(UserError):
            tokens = get_tokens_paginate(user=unresolvable)["tokens"]

    def test_41a_get_tokens_paginate_comma_separated_realms(self):
        """Test that the realm parameter accepts a comma-separated list of
        realm names and returns tokens from all listed realms."""
        self.setUp_user_realms()
        self.setUp_user_realm2()
        self.setUp_user_realm3()

        tok_r1 = init_token({"type": "hotp", "genkey": True},
                            tokenrealms=[self.realm1])
        tok_r2 = init_token({"type": "hotp", "genkey": True},
                            tokenrealms=[self.realm2])
        tok_r3 = init_token({"type": "hotp", "genkey": True},
                            tokenrealms=[self.realm3])

        # Comma-separated: realm1,realm2 returns tokens from both
        tokens = get_tokens_paginate(realm=f"{self.realm1},{self.realm2}")["tokens"]
        serials = [t["serial"] for t in tokens]
        self.assertIn(tok_r1.get_serial(), serials)
        self.assertIn(tok_r2.get_serial(), serials)
        self.assertNotIn(tok_r3.get_serial(), serials)

        # Comma-separated: all three realms
        tokens = get_tokens_paginate(realm=f"{self.realm1},{self.realm2},{self.realm3}")["tokens"]
        serials = [t["serial"] for t in tokens]
        self.assertIn(tok_r1.get_serial(), serials)
        self.assertIn(tok_r2.get_serial(), serials)
        self.assertIn(tok_r3.get_serial(), serials)

        # Comma-separated with spaces should also work
        tokens = get_tokens_paginate(realm=f"{self.realm1}, {self.realm2}")["tokens"]
        serials = [t["serial"] for t in tokens]
        self.assertIn(tok_r1.get_serial(), serials)
        self.assertIn(tok_r2.get_serial(), serials)

        # Wildcard still works (not treated as comma-separated)
        tokens = get_tokens_paginate(realm="realm*")["tokens"]
        serials = [t["serial"] for t in tokens]
        self.assertIn(tok_r1.get_serial(), serials)
        self.assertIn(tok_r2.get_serial(), serials)
        self.assertIn(tok_r3.get_serial(), serials)

        # Comma-separated with wildcards in individual entries
        tokens = get_tokens_paginate(realm="realm1,realm3*")["tokens"]
        serials = [t["serial"] for t in tokens]
        self.assertIn(tok_r1.get_serial(), serials)
        self.assertNotIn(tok_r2.get_serial(), serials)
        self.assertIn(tok_r3.get_serial(), serials)

        # All wildcards in comma-separated list
        tokens = get_tokens_paginate(realm="realm1*,realm2*")["tokens"]
        serials = [t["serial"] for t in tokens]
        self.assertIn(tok_r1.get_serial(), serials)
        self.assertIn(tok_r2.get_serial(), serials)
        self.assertNotIn(tok_r3.get_serial(), serials)

        tok_r1.delete_token()
        tok_r2.delete_token()
        tok_r3.delete_token()

    def test_41b_paginate_count_with_duplicate_owner_rows(self):
        """Verify that token count is not inflated by outer-join fan-out.

        The TokenOwner outerjoin can fan out when a token has more than one
        owner row.  The count must use COUNT(DISTINCT token.id) so that it
        agrees with the .unique() de-duplication applied to the token list.

        Without the fix, get_tokens(count=True) would return 2 (one per
        joined row), while the de-duplicated token list has length 1.
        """
        self.setUp_user_realms()

        # Create a fresh token assigned to a user
        tok = init_token({"type": "hotp", "genkey": True},
                         user=User("cornelius", self.realm1))
        serial = tok.get_serial()

        # Directly insert a second TokenOwner row for the same token,
        # bypassing the application-level single-owner restriction.
        # This simulates the fan-out that any future one-to-many
        # owner relationship would cause.
        # Use select(Token.id) (not select(Token)) to avoid triggering
        # SQLAlchemy's joined-eager-loading uniqueness requirement.
        token_id = db.session.execute(
            select(Token.id).where(Token.serial == serial)
        ).scalar_one()
        second_owner = TokenOwner(
            token_id=token_id,
            user_id="9999",
            resolver=self.resolvername1,
            realmname=self.realm1,
        )
        second_owner.save()
        db.session.commit()

        # get_tokens(count=True) must return 1, not 2. The assigned filter joins the owners, which is what yields
        # a row per owner.
        count = get_tokens(serial=serial, assigned=True, count=True)
        self.assertEqual(1, count,
                         "count must reflect distinct tokens, not raw joined rows")

        # The de-duplicated token list must also have length 1
        token_list = get_tokens(serial=serial, assigned=True)
        self.assertEqual(1, len(token_list))

        # count and list length must agree
        self.assertEqual(count, len(token_list))

        # The same for the paginated list
        result = get_tokens_paginate(serial=serial, assigned=True)
        self.assertEqual(1, result["count"], result)
        self.assertEqual(1, len(result["tokens"]), result)

        # Clean up the extra owner row and the token
        db.session.delete(second_owner)
        db.session.commit()
        tok.delete_token()

    def test_41c_owners_relationship_orders_by_id(self):
        """first_owner (owners.first()) of a multi-owner token must be deterministic.

        The owners relationship is lazy='dynamic', so first_owner's plain
        "SELECT ... FROM tokenowner WHERE token_id = ?" needs its own explicit order_by to agree
        with any other query on the same table that orders explicitly (e.g. the token list
        page's batched owner lookup). Checked on the compiled statement rather than actual row
        order, since some backends (e.g. SQLite here) happen to return rows in insertion order
        even without an ORDER BY, which would hide a missing one.
        """
        self.setUp_user_realms()
        tok = init_token({"type": "hotp", "genkey": True},
                         user=User("cornelius", self.realm1))
        try:
            compiled = str(tok.token.owners.statement.compile(compile_kwargs={"literal_binds": True}))
            self.assertIn("ORDER BY tokenowner.id", compiled, compiled)
        finally:
            tok.delete_token()

    def test_42_sort_tokens(self):
        # return pagination
        tokendata = get_tokens_paginate(sortby=Token.serial, page=1, psize=5)
        self.assertTrue(len(tokendata.get("tokens")) == 5,
                        len(tokendata.get("tokens")))

        # sort ascending
        tokendata = get_tokens_paginate(sortby=Token.serial, page=1, psize=100,
                                        sortdir="asc")
        self.assertTrue(len(tokendata.get("tokens")) >= 9,
                        len(tokendata.get("tokens")))

        tokens = tokendata.get("tokens")

        self.assertTrue(tokens[0].get("serial") == "A8",
                        tokens[0])
        # SQLite and Oracle compare strings binary, putting upper case first
        if self.app.config['SQLALCHEMY_DATABASE_URI'].startswith(('sqlite', 'oracle')):
            self.assertEqual('hotptoken', tokens[-1].get("serial"), tokens[-1])
        else:
            self.assertEqual('X', tokens[-1].get("serial"), tokens[-1])

        # Reverse sorting
        tokendata = get_tokens_paginate(sortby=Token.serial, page=1, psize=100,
                                        sortdir="desc")
        tokens = tokendata.get("tokens")

        if self.app.config['SQLALCHEMY_DATABASE_URI'].startswith(('sqlite', 'oracle')):
            self.assertEqual('hotptoken', tokens[0].get("serial"), tokens[0])
        else:
            self.assertEqual('X', tokens[0].get("serial"), tokens[0])
        self.assertTrue(tokens[-1].get("serial") == "A8")

        # sort with string column
        tokendata = get_tokens_paginate(sortby="serial", page=1, psize=100,
                                        sortdir="asc")
        tokens = tokendata.get("tokens")

        if self.app.config['SQLALCHEMY_DATABASE_URI'].startswith(('sqlite', 'oracle')):
            self.assertEqual('hotptoken', tokens[-1].get("serial"), tokens[-1])
        else:
            self.assertEqual('X', tokens[-1].get("serial"), tokens[-1])
        self.assertTrue(tokens[0].get("serial") == "A8")

        tokendata = get_tokens_paginate(sortby="serial", page=1, psize=100,
                                        sortdir="desc")
        tokens = tokendata.get("tokens")

        if self.app.config['SQLALCHEMY_DATABASE_URI'].startswith(('sqlite', 'oracle')):
            self.assertEqual('hotptoken', tokens[0].get("serial"), tokens[0])
        else:
            self.assertEqual('X', tokens[0].get("serial"), tokens[0])
        self.assertTrue(tokens[-1].get("serial") == "A8")

        # Try a different sort key: sorting by id returns ascending order. Do not assume the lowest id is 1 -
        # earlier test classes sharing the DB may have already consumed lower ids, so assert the ordering, not
        # an absolute starting value.
        tokendata = get_tokens_paginate(sortby="id", page=1, psize=100)
        tokens = tokendata.get("tokens")

        # Assert ascending id order without assuming absolute id values: token
        # ids are a non-resetting sequence, so under parallel test execution
        # other tests on this worker's DB may have consumed the lower ids and
        # the lowest surviving id need not be 1.
        ids = [token.get("id") for token in tokens]
        self.assertEqual(sorted(ids), ids, ids)
        self.assertGreaterEqual(tokens[-1].get("id"), len(tokens), tokens[-1])

        # unknown sort key results in sorting by serial
        tokendata = get_tokens_paginate(sortby="unknown", page=1, psize=100)
        tokens = tokendata.get("tokens")

        self.assertEqual('A8', tokens[0].get("serial"), tokens[0])

    def test_42b_the_token_id_orders_equal_sort_values(self):
        # The serials are not in alphabetical order, so that only the id gives this order
        serials = ["QS_C", "QS_A", "QS_B"]
        for serial in serials:
            init_token({"type": "spass", "serial": serial, "description": "same"})

        # All tokens have the same type and description, so only the id gives the pages a fixed order
        for sortby in ["tokentype", "description"]:
            for sortdir, expected_serials in [("asc", serials), ("desc", serials[::-1])]:
                pages = [[token["serial"] for token in get_tokens_paginate(serial="QS*", sortby=sortby,
                                                                           sortdir=sortdir, psize=2,
                                                                           page=page)["tokens"]]
                         for page in [1, 2]]
                self.assertListEqual([expected_serials[:2], expected_serials[2:]], pages, f"{sortby} {sortdir}")

        for serial in serials:
            remove_token(serial)

    def test_43_encryptpin(self):
        serial = "ENC01"
        # encrypt pin on init
        init_token({"serial": serial,
                    "genkey": 1,
                    "pin": "Hallo",
                    "encryptpin": True})
        tokenobj = get_tokens(serial=serial)[0]
        self.assertEqual(tokenobj.token.pin_hash[0:2], "@@")

        # set a hashed pin
        set_pin(serial, "test", encrypt_pin=False)
        tokenobj = get_tokens(serial=serial)[0]
        self.assertTrue(tokenobj.token.pin_hash[0:2] != "@@")

        # set an encrypted PIN
        set_pin(serial, "test", encrypt_pin=True)
        tokenobj = get_tokens(serial=serial)[0]
        self.assertEqual(tokenobj.token.pin_hash[0:2], "@@")

        # assign the token with a PIN
        assign_token(serial, User(login="cornelius", realm=self.realm1),
                     pin="WellWell", encrypt_pin=True)
        # check if pinhash starts with "@@" to indicate the encryption
        tokenobj = get_tokens(serial=serial)[0]
        self.assertEqual(tokenobj.token.pin_hash[0:2], "@@")

    def test_44_validity_period(self):
        serial = "VAL01"
        init_token({"serial": serial,
                    "genkey": 1,
                    "pin": "Hallo"})
        tokenobj = get_tokens(serial=serial)[0]

        r = set_validity_period_start(serial, None, "2015-05-22T20:21+0200")
        self.assertEqual(r, 1)
        r = set_validity_period_end(serial, None, "2015-05-28T20:22+0200")
        self.assertEqual(r, 1)

        vp = tokenobj.get_validity_period_start()
        self.assertEqual(vp, "2015-05-22T20:21+0200")
        vp = tokenobj.get_validity_period_end()
        self.assertEqual(vp, "2015-05-28T20:22+0200")

    def test_45_check_realm_pass(self):
        self.setUp_user_realms()
        # create a bunch of tokens in the realm

        # disabled token
        serial = "inactive"
        init_token({"serial": serial,
                    "otpkey": self.otpkey,
                    "pin": serial}, User("cornelius", self.realm1))
        enable_token(serial, False)

        # not assigned token
        serial = "not_assigned"
        init_token({"serial": serial,
                    "otpkey": self.otpkey,
                    "pin": serial}, tokenrealms=[self.realm1])

        # a normal token
        serial = "assigned"
        init_token({"serial": serial,
                    "otpkey": self.otpkey,
                    "pin": serial}, User("cornelius", self.realm1))

        # check if the tokens were created accordingly
        tokens = get_tokens(realm=self.realm1, tokentype="hotp",
                            assigned=False, serial="not_assigned")
        self.assertEqual(len(tokens), 1)

        tokens = get_tokens(realm=self.realm1, tokentype="hotp",
                            active=False, serial="inactive")
        self.assertEqual(len(tokens), 1)

        tokens = get_tokens(realm=self.realm1, tokentype="hotp",
                            active=True, assigned=True, serial="assigned")
        self.assertEqual(len(tokens), 1)

        # an inactive token does not match
        r = check_realm_pass(self.realm1, "inactive" + "287082")
        self.assertEqual(r[0], False)
        # The remaining tokens are checked, but the pin does not match,
        # so we get "wrong otp pin"
        self.assertEqual(r[1].get("message"), "wrong otp pin")

        # an unassigned token does not match
        r = check_realm_pass(self.realm1, "unassigned" + "287082")
        self.assertEqual(r[0], False)
        # The remaining tokens are checked, but the pin does not match,
        # so we get "wrong otp pin"
        self.assertEqual(r[1].get("message"), "wrong otp pin")

        # a token assigned to a user does match
        r = check_realm_pass(self.realm1, "assigned" + "287082")
        # One token in the realm matches the pin and the OTP value
        self.assertEqual(r[0], True)
        # The remaining tokens are checked, but the pin does not match,
        # so we get "wrong otp pin"
        self.assertEqual(r[1].get("message"), "matching 1 tokens")

        # try an unknown realm
        r = check_realm_pass(self.realm2, "assigned" + self.valid_otp_values[2])
        self.assertFalse(r[0])
        self.assertEqual(r[1].get("message"), "There is no active and assigned "
                                              "token in this realm")

        # check for optional parameter exclude/include type
        r = check_realm_pass(self.realm1, 'assigned' + self.valid_otp_values[2],
                             exclude_types='hotp')
        self.assertFalse(r[0])
        self.assertEqual(r[1].get("message"), "There is no active and assigned "
                                              "token in this realm, included types: None, "
                                              "excluded types: hotp")

        r = check_realm_pass(self.realm1, 'assigned' + self.valid_otp_values[2],
                             include_types='totp')
        self.assertFalse(r[0])
        self.assertEqual(r[1].get("message"), "There is no active and assigned "
                                              "token in this realm, included types: totp, "
                                              "excluded types: None")

        r = check_realm_pass(self.realm1, 'assigned' + self.valid_otp_values[2],
                             exclude_types='totp')
        self.assertTrue(r[0])
        self.assertEqual(r[1].get("message"), "matching 1 tokens")

        # check that include_types precedes exclude_types
        r = check_realm_pass(self.realm1, 'assigned' + self.valid_otp_values[3],
                             include_types='hotp', exclude_types='hotp')
        self.assertTrue(r[0])
        self.assertEqual(r[1].get("message"), "matching 1 tokens")

        remove_token(serial='not_assigned')
        remove_token(serial='inactive')
        remove_token(serial='assigned')

    def test_46_init_with_validity_period(self):
        token = init_token({"type": "hotp",
                            "genkey": 1,
                            "validity_period_start": "2014-05-22T22:00+0200",
                            "validity_period_end": "2014-10-23T23:00+0200"})
        self.assertEqual(token.type, "hotp")
        start = token.get_tokeninfo("validity_period_start")
        end = token.get_tokeninfo("validity_period_end")
        self.assertEqual(start, "2014-05-22T22:00+0200")
        self.assertEqual(end, "2014-10-23T23:00+0200")

    def test_47_use_yubikey_and_hotp(self):
        # fix problem https://github.com/privacyidea/privacyidea/issues/279
        user = User("cornelius", self.realm1)
        init_token({"type": "hotp",
                    "otpkey": self.otpkey,
                    "pin": "pin47"}, user)
        init_token({"type": "yubikey",
                    "otpkey": self.yubikey_token_key,
                    "pin": "pin47"}, user)
        r = check_user_pass(user, "pin47888888")
        self.assertEqual(r[0], False)
        self.assertEqual(r[1].get('message'), "wrong otp value")

    def test_48_challenge_request_two_tokens(self):
        # test the challenge request of two tokens. One token is active,
        # the other is disabled
        user = User("cornelius", self.realm1)
        pin = "test48"
        token_a = init_token({"serial": "CR2A",
                              "type": "hotp",
                              "otpkey": self.otpkey,
                              "pin": pin}, user)
        token_b = init_token({"serial": "CR2B",
                              "type": "hotp",
                              "otpkey": self.otpkey,
                              "pin": pin}, user)
        # disable token_b
        enable_token("CR2B", False)
        # Allow HOTP for chalresp
        set_policy("test48", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGERESPONSE}=HOTP")
        r, r_dict = check_token_list([token_a, token_b], pin, user)
        self.assertFalse(r)
        self.assertTrue("message" in r_dict)
        self.assertTrue("transaction_id" in r_dict)
        transaction_id = r_dict.get("transaction_id")

        # Now we try to authenticate:
        r, r_dict = check_token_list([token_a, token_b], self.valid_otp_values[1], user,
                                     options={"transaction_id": transaction_id})
        self.assertTrue(r)

        # New challenge
        r, r_dict = check_token_list([token_a, token_b], pin, user)
        self.assertTrue("transaction_id" in r_dict)
        transaction_id = r_dict.get("transaction_id")

        # Now we run a bunch of failing responses to the challenge
        for i in range(0, 10):
            r, r_dict = check_token_list([token_a, token_b], "123456789", user,
                                         options={"transaction_id": transaction_id})
            self.assertFalse(r)
            self.assertEqual("Response did not match the challenge.", r_dict.get("message"))
        # Fail counter exceeded: Failing authentication
        r, r_dict = check_token_list([token_a, token_b], "123456789", user,
                                     options={"transaction_id": transaction_id})
        self.assertFalse(r)
        self.assertEqual(", ".join({"Failcounter exceeded", "Token is disabled"}), r_dict.get("message"))
        # Now we try the next valid value, which fails
        r, r_dict = check_token_list([token_a, token_b], self.valid_otp_values[2], user,
                                     options={"transaction_id": transaction_id})
        self.assertFalse(r)
        self.assertEqual(", ".join({"Failcounter exceeded", "Token is disabled"}), r_dict.get("message"))

        remove_token("CR2A")
        remove_token("CR2B")
        delete_policy("test48")

    def test_49_challenge_request_multiple_tokens(self):
        # Test the challenges for multiple active tokens
        user = User("cornelius", self.realm1)
        pin = "test49"
        token_a = init_token({"serial": "CR2A",
                              "type": "hotp",
                              "otpkey": OTPKE2,
                              "pin": pin}, user)
        token_b = init_token({"serial": "CR2B",
                              "type": "hotp",
                              "otpkey": self.otpkey,
                              "pin": pin}, user)
        token_c = init_token({"type": "hotp", "otpkey": self.otpkey, "pin": pin}, user)
        for i in range(0, 10):
            token_c.inc_failcount()
        set_policy("test49", scope=SCOPE.AUTH, action="{0!s}=HOTP".format(
            PolicyAction.CHALLENGERESPONSE))
        # both tokens will be a valid challenge response token!
        r, r_dict = check_token_list([token_a, token_b], pin, user)
        multi_challenge = r_dict.get("multi_challenge")
        transaction_id = r_dict.get("transaction_id")
        self.assertEqual(multi_challenge[0].get("serial"), "CR2A")
        self.assertEqual(transaction_id,
                         multi_challenge[0].get("transaction_id"))
        self.assertEqual("interactive", multi_challenge[0].get("client_mode"))
        self.assertEqual(transaction_id,
                         multi_challenge[1].get("transaction_id"))
        self.assertEqual(multi_challenge[1].get("serial"), "CR2B")
        self.assertEqual("interactive", multi_challenge[1].get("client_mode"))

        # There are two challenges in the database
        r = get_challenges(transaction_id=transaction_id)
        self.assertEqual(len(r), 2)

        # Check the second response to the challenge, the second step in
        # challenge response:
        r, r_dict = check_token_list([token_a, token_b, token_c], "287082", user,
                                     options={"transaction_id": transaction_id})
        # The response is successfull
        self.assertTrue(r)
        # The matching token was CR2B
        self.assertEqual(r_dict.get("serial"), "CR2B")
        # All challenges of the transaction_id have been deleted on
        # successful authentication
        r = get_challenges(transaction_id=transaction_id)
        self.assertEqual(len(r), 0)

        remove_token("CR2A")
        remove_token("CR2B")
        token_c.delete_token()
        delete_policy("test49")

    def test_50_otpkeyformat(self):
        otpkey = b"\x01\x02\x03\x04\x05\x06\x07\x08\x0A"
        checksum = hashlib.sha1(otpkey).digest()[:4]
        # base32check(otpkey) = 'FIQVUTQBAIBQIBIGA4EAU==='
        # hex encoding
        tokenobject = init_token({"serial": "NEW001", "type": "hotp",
                                  "otpkey": binascii.hexlify(otpkey),
                                  "otpkeyformat": "hex"},
                                 user=User(login="cornelius",
                                           realm=self.realm1))
        self.assertTrue(tokenobject.token.tokentype == "hotp",
                        tokenobject.token)
        self.assertEqual(tokenobject.token.get_otpkey().getKey(),
                         binascii.hexlify(otpkey))
        remove_token("NEW001")
        # unknown encoding
        self.assertRaisesRegex(ParameterError,
                               "Unknown OTP key format",
                               init_token,
                               {"serial": "NEW001",
                                "type": "hotp",
                                "otpkey": binascii.hexlify(otpkey),
                                "otpkeyformat": "foobar"},
                               user=User(login="cornelius",
                                         realm=self.realm1))

        # successful base32check encoding
        base32check_encoding = b32encode_and_unicode(checksum + otpkey).strip("=")
        tokenobject = init_token({"serial": "NEW002", "type": "hotp",
                                  "otpkey": base32check_encoding,
                                  "otpkeyformat": "base32check"},
                                 user=User(login="cornelius",
                                           realm=self.realm1))
        self.assertTrue(tokenobject.token.tokentype == "hotp",
                        tokenobject.token)
        self.assertEqual(tokenobject.token.get_otpkey().getKey(),
                         binascii.hexlify(otpkey))
        remove_token("NEW002")

        # successful base32check encoding, but lower case
        base32check_encoding = b32encode_and_unicode(checksum + otpkey).strip("=")
        base32check_encoding = base32check_encoding.lower()
        tokenobject = init_token({"serial": "NEW002", "type": "hotp",
                                  "otpkey": base32check_encoding,
                                  "otpkeyformat": "base32check"},
                                 user=User(login="cornelius",
                                           realm=self.realm1))
        self.assertTrue(tokenobject.token.tokentype == "hotp",
                        tokenobject.token)
        self.assertEqual(tokenobject.token.get_otpkey().getKey(),
                         binascii.hexlify(otpkey))
        remove_token("NEW002")

        # base32check encoding with padding
        base32check_encoding = b32encode_and_unicode(checksum + otpkey)
        tokenobject = init_token({"serial": "NEW003", "type": "hotp",
                                  "otpkey": base32check_encoding,
                                  "otpkeyformat": "base32check"},
                                 user=User(login="cornelius",
                                           realm=self.realm1))
        self.assertTrue(tokenobject.token.tokentype == "hotp",
                        tokenobject.token)
        self.assertEqual(tokenobject.token.get_otpkey().getKey(),
                         binascii.hexlify(otpkey))
        remove_token("NEW003")
        # invalid base32check encoding (incorrect checksum due to typo)
        base32check_encoding = b32encode_and_unicode(checksum + otpkey)
        base32check_encoding = "A" + base32check_encoding[1:]
        self.assertRaisesRegex(ParameterError,
                               "Incorrect checksum",
                               init_token,
                               {"serial": "NEW004", "type": "hotp",
                                "otpkey": base32check_encoding,
                                "otpkeyformat": "base32check"},
                               user=User(login="cornelius", realm=self.realm1))

        # invalid base32check encoding (missing four characters => incorrect checksum)
        base32check_encoding = b32encode_and_unicode(checksum + otpkey)
        base32check_encoding = base32check_encoding[:-4]
        self.assertRaisesRegex(ParameterError,
                               "Incorrect checksum",
                               init_token,
                               {"serial": "NEW005", "type": "hotp",
                                "otpkey": base32check_encoding,
                                "otpkeyformat": "base32check"},
                               user=User(login="cornelius", realm=self.realm1))

        # invalid base32check encoding (too many =)
        base32check_encoding = b32encode_and_unicode(checksum + otpkey)
        base32check_encoding += "==="
        self.assertRaisesRegex(ParameterError,
                               "Invalid base32",
                               init_token,
                               {"serial": "NEW006", "type": "hotp",
                                "otpkey": base32check_encoding,
                                "otpkeyformat": "base32check"},
                               user=User(login="cornelius", realm=self.realm1))

        # invalid base32check encoding (wrong characters)
        base32check_encoding = b32encode_and_unicode(checksum + otpkey)
        base32check_encoding = "1" + base32check_encoding[1:]
        self.assertRaisesRegex(ParameterError,
                               "Invalid base32",
                               init_token,
                               {"serial": "NEW006", "type": "hotp",
                                "otpkey": base32check_encoding,
                                "otpkeyformat": "base32check"},
                               user=User(login="cornelius", realm=self.realm1))

        # invalid key (too short)
        base32check_encoding = b32encode_and_unicode(b'Yo')
        self.assertRaisesRegex(ParameterError,
                               "Too short",
                               init_token,
                               {"serial": "NEW006", "type": "hotp",
                                "otpkey": base32check_encoding,
                                "otpkeyformat": "base32check"},
                               user=User(login="cornelius", realm=self.realm1))

    def test_51_tokenkind(self):
        # A normal token will be of kind "software"
        tok = init_token({"type": "totp", "otpkey": self.otpkey})
        kind = tok.get_tokeninfo("tokenkind")
        self.assertEqual(kind, Tokenkind.SOFTWARE)
        tok.delete_token()

        # A token, that is imported, will be of kind "hardware"
        tok = init_token({"type": "totp", "otpkey": self.otpkey},
                         tokenkind=Tokenkind.HARDWARE)
        kind = tok.get_tokeninfo("tokenkind")
        self.assertEqual(kind, Tokenkind.HARDWARE)
        tok.delete_token()

        # A yubikey initialized as HOTP is hardware
        tok = init_token({"type": "hotp", "otpkey": self.otpkey,
                          "serial": "UBOM111111"})
        kind = tok.get_tokeninfo("tokenkind")
        self.assertEqual(kind, Tokenkind.HARDWARE)
        tok.delete_token()

        # A yubikey and yubicloud tokentype is hardware
        tok = init_token({"type": "yubikey", "otpkey": self.yubikey_token_key})
        kind = tok.get_tokeninfo("tokenkind")
        self.assertEqual(kind, Tokenkind.HARDWARE)
        tok.delete_token()

        tok = init_token({"type": "yubico",
                          "yubico.tokenid": "123456789012"})
        kind = tok.get_tokeninfo("tokenkind")
        self.assertEqual(kind, Tokenkind.HARDWARE)
        tok.delete_token()

        # 4eyes, radius and remote are virtual tokens
        tok = init_token({"type": "radius", "radius.identifier": "1",
                          "radius.user": "hans"})
        kind = tok.get_tokeninfo("tokenkind")
        self.assertEqual(kind, Tokenkind.VIRTUAL)
        tok.delete_token()

        tok = init_token({"type": "remote", "remote.server": "1",
                          "radius.user": "hans"})
        kind = tok.get_tokeninfo("tokenkind")
        self.assertEqual(kind, Tokenkind.VIRTUAL)
        tok.delete_token()

        tok = init_token({"type": "4eyes", "4eyes": "realm1",
                          "separator": ","})
        kind = tok.get_tokeninfo("tokenkind")
        self.assertEqual(kind, Tokenkind.VIRTUAL)
        tok.delete_token()

    def test_52_import_token(self):
        tok = import_token("IMP001",
                           {"type": "totp",
                            "timeShift": "-122",
                            "timeStep": "30",
                            "otpkey": self.otpkey,
                            "counter": "121212"})
        self.assertEqual(tok.get_tokeninfo("timeShift"), "-122")
        self.assertEqual(tok.get_tokeninfo("timeStep"), "30")
        self.assertEqual(tok.get_otp_count(), 121212)
        remove_token("IMP001")

    def test_53_import_token(self):
        # Import token from a file with a user object
        tok = import_token("IMP002",
                           {"type": "totp",
                            "otpkey": self.otpkey,
                            "user": {"username": "cornelius",
                                     "resolver": self.resolvername1,
                                     "realm": self.realm1}})
        self.assertEqual(tok.get_user_id(), "1000")
        self.assertEqual(tok.get_user_displayname(), ('cornelius_realm1', 'Cornelius '))
        remove_token("IMP002")

    def test_54_helper_functions(self):
        user = User("cornelius", self.realm1)
        # unassign all tokens of cornelius, assign S1 and S2
        unassign_token(serial=None, user=user)
        assign_token(serial="S1", user=user)
        assign_token(serial="S2", user=user)
        self.assertEqual(get_one_token(serial="S1", user=None).token.serial, "S1")
        self.assertEqual(get_one_token(serial="hotptoken", user=None).token.serial, "hotptoken")
        self.assertEqual(get_one_token(serial="S1", user=user).token.serial, "S1")
        with self.assertRaises(ResourceNotFoundError):
            get_one_token(serial="doesnotexist", user=None)
        with self.assertRaises(ResourceNotFoundError):
            get_one_token(serial="hotptoken", user=user)
        with self.assertRaises(ResourceNotFoundError):
            get_one_token(serial="doesnotexist", user=user)
        with self.assertRaises(ResourceNotFoundError):
            get_one_token(serial="doesnotexist", user=user)
        # exact match
        with self.assertRaises(ResourceNotFoundError):
            get_one_token(serial="*", user=None)
        # more than 1 token
        with self.assertRaises(ParameterError):
            get_one_token(user=user)
        # get_tokens_from_serial_or_user tests
        shadow = User("shadow", self.realm1)
        self.assertEqual(len(get_tokens_from_serial_or_user(serial=None, user=user)), 2)
        self.assertEqual(len(get_tokens_from_serial_or_user(serial=None, user=shadow)), 0)
        self.assertEqual(len(get_tokens_from_serial_or_user(serial="S1", user=user)), 1)
        self.assertEqual(len(get_tokens_from_serial_or_user(serial="S2", user=user)), 1)
        self.assertEqual(len(get_tokens_from_serial_or_user(serial="hotptoken", user=None)), 1)
        with self.assertRaises(ResourceNotFoundError):
            get_tokens_from_serial_or_user(serial="S*", user=None)
        with self.assertRaises(ResourceNotFoundError):
            get_tokens_from_serial_or_user(serial="doesnotexist", user=None)
        with self.assertRaises(ResourceNotFoundError):
            get_tokens_from_serial_or_user(serial="S1", user=shadow)
        unassign_token(serial=None, user=user)

    def test_55_get_tokens_paginated_generator(self):
        def flatten_tokens(token_list):
            return [token.token.id for l2 in token_list for token in l2]

        # serial72 token has invalid type. Check behavior and remove it.
        self.assertEqual(list(get_tokens_paginated_generator(serial_wildcard="serial*")), [[]])
        # We need to remove the token directly in the DB since `remove_token()` would check the type
        db.session.query(Token).filter_by(serial="serial72").delete()
        db.session.commit()

        all_matching_tokens = get_tokens(serial_wildcard="S*")
        lists1 = list(get_tokens_paginated_generator(serial_wildcard="S*"))
        self.assertEqual(len(lists1), 1)
        self.assertEqual(len(lists1[0]), 6)
        lists2 = list(get_tokens_paginated_generator(serial_wildcard="S*", psize=2))
        self.assertEqual(len(lists2), 3)
        self.assertEqual(len(lists2[0]), 2)
        self.assertEqual(len(lists2[1]), 2)
        self.assertEqual(len(lists2[2]), 2)
        lists3 = list(get_tokens_paginated_generator(serial_wildcard="S*", psize=3))
        self.assertEqual(len(lists3), 2)
        self.assertEqual(len(lists3[0]), 3)
        self.assertEqual(len(lists3[1]), 3)
        lists4 = list(get_tokens_paginated_generator(serial_wildcard="S*", psize=4))
        self.assertEqual(len(lists4), 2)
        self.assertEqual(len(lists4[0]), 4)
        self.assertEqual(len(lists4[1]), 2)
        lists5 = list(get_tokens_paginated_generator(serial_wildcard="S*", psize=6))
        self.assertEqual(len(lists5), 1)
        self.assertEqual(len(lists5[0]), 6)
        self.assertEqual(set([t.token.id for t in all_matching_tokens]), set(flatten_tokens(lists1)))
        self.assertEqual(flatten_tokens(lists1), flatten_tokens(lists2))
        self.assertEqual(flatten_tokens(lists2), flatten_tokens(lists3))
        self.assertEqual(flatten_tokens(lists3), flatten_tokens(lists4))
        self.assertEqual(flatten_tokens(lists4), flatten_tokens(lists5))

        lists6 = list(get_tokens_paginated_generator(serial_wildcard="*DOESNOTEXIST*"))
        self.assertEqual(lists6, [])

    def test_56_get_tokens_paginated_generator_removal(self):
        all_serials = set(t.token.serial for t in get_tokens(serial_wildcard="S*"))
        # Test proper behavior if a matching token is deleted while paginating
        gen = get_tokens_paginated_generator(serial_wildcard="S*", psize=3)
        list1 = next(gen)
        remove_token(list1[0].token.serial)
        list2 = next(gen)
        # Check that we did not miss any tokens
        self.assertEqual(set(t.token.serial for t in list1 + list2), all_serials)

    def test_57a_check_invalid_serial(self):
        # This is an invalid serial, which will trigger an exception
        self.assertRaises(Exception, reset_token, "hans wurst")

        self.assertRaises(Exception, init_token,
                          {"serial": "invalid/chars",
                           "genkey": 1})

    def test_57b_registration_token_no_auth_counter(self):
        # Test, that a registration token is deleted even if no_auth_counter is used.
        from privacyidea.lib.config import set_privacyidea_config, delete_privacyidea_config
        set_privacyidea_config("no_auth_counter", 1)
        tok = init_token({"type": "registration"})
        serial = tok.token.serial
        detail = tok.get_init_detail()
        reg_password = detail.get("registrationcode")
        r, rdetail = check_token_list([tok], reg_password)
        self.assertTrue(r)
        self.assertEqual(rdetail["message"], "matching 1 tokens")
        delete_privacyidea_config("no_auth_counter")
        # Check that the token is deleted
        toks = get_tokens(serial=serial)
        self.assertEqual(len(toks), 0)

    def test_58_check_old_pin(self):
        serial = "pins"
        tokenobject = init_token({"serial": serial,
                                  "otpkey": "1234567890123456"})
        # now set the old pin
        from privacyidea.lib.crypto import hash
        tokenobject.token.pin_hash = hash("1234", b"1234567890")
        tokenobject.token.pin_seed = hexlify_and_unicode(b"1234567890")
        tokenobject.token.save()
        r = tokenobject.token.check_pin("1234")
        self.assertTrue(r)
        remove_token(serial)

    def test_59_weigh_token_types(self):

        class dummy_token(object):
            def __init__(self, type):
                self.type = type

        self.assertEqual(1000, weigh_token_type(dummy_token("push")))
        self.assertTrue(weigh_token_type(dummy_token("push")) > weigh_token_type(dummy_token("hotp")))
        self.assertTrue(weigh_token_type(dummy_token("push")) > weigh_token_type(dummy_token("HOTP")))
        self.assertTrue(weigh_token_type(dummy_token("PUSH")) > weigh_token_type(dummy_token("hotp")))

    def test_60_get_enroll_url(self):
        hotp_params = {'container_serial': None, 'genkey': True, 'hashlib': 'sha1', 'otplen': 6,
                       'radius.system_settings': True,
                       'rollover': False, 'timeStep': 30, 'type': 'hotp', 'validity_period_end': '',
                       'validity_period_start': ''}
        hotp = init_token(hotp_params)
        totp_params = {'container_serial': None, 'genkey': True, 'hashlib': 'sha1', 'otplen': 6,
                       'radius.system_settings': True, 'rollover': False, 'timeStep': 30, 'type': 'totp',
                       'validity_period_end': '', 'validity_period_start': ''}
        totp = init_token(totp_params)

        hotp_init = hotp.get_init_detail(hotp_params, User())
        hotp_enroll_url = hotp.get_enroll_url(User(), {})
        self.assertEqual(hotp_init["googleurl"]["value"], hotp_enroll_url)

        totp_init = totp.get_init_detail(totp_params, User())
        totp_enroll_url = totp.get_enroll_url(User(), {})
        self.assertEqual(totp_init["googleurl"]["value"], totp_enroll_url)

    def test_61_import_list_of_tokens(self):
        # Import a list of tokens
        tokens = [
            {"serial": "12345678901234567890", "type": "hotp", "otplen": "6"},
            {"serial": "12345678901234567890123456789012", "type": "totp", "otplen": "8"},
            {"serial": "987654321", "type": "hotp", "otplen": "6", "otpkey": "12345"}
        ]
        result = import_tokens(tokens)
        self.assertEqual(set(["12345678901234567890", "12345678901234567890123456789012", "987654321"]),
                         set(result.successful_tokens), result)
        imported_tokens = get_tokens()
        for token in tokens:
            serial = token["serial"]
            self.assertEqual(get_tokens(serial=serial)[0].token.serial, serial)

        # Clean up the imported tokens
        remove_token(imported_tokens[0].token.serial)
        remove_token(imported_tokens[1].token.serial)
        remove_token(imported_tokens[2].token.serial)

    def test_62_token_import_and_export(self):
        hotptoken = init_token(param={'serial': "OATH12345678",
                                      'type': 'hotp',
                                      'otpkey': self.otpkey,
                                      "otplen": '8',
                                      "description": "Hotp Token"})
        totptoken = init_token(param={'serial': "TOTP12345678",
                                      'type': 'totp',
                                      'otpkey': self.otpkey,
                                      "otplen": '8',
                                      "description": "Totp Token"})

        # Export the tokens
        exported_tokens = export_tokens([hotptoken, totptoken]).successful_tokens
        exported_tokens_str = json.dumps(exported_tokens)
        self.assertIn('"type": "hotp"', exported_tokens_str)
        self.assertIn('"serial": "OATH12345678"', exported_tokens_str)
        self.assertIn('"type": "totp"', exported_tokens_str)
        self.assertIn('"serial": "TOTP12345678"', exported_tokens_str)

        # Remove the tokens
        hotptoken.delete_token()
        totptoken.delete_token()

        # Import tokens
        imported_tokens = import_tokens(exported_tokens)
        hotptoken = get_tokens(serial="OATH12345678")[0]
        totptoken = get_tokens(serial="TOTP12345678")[0]
        self.assertEqual(len(imported_tokens.successful_tokens), 2)
        self.assertEqual(len(imported_tokens.failed_tokens), 0)
        self.assertEqual(len(imported_tokens.updated_tokens), 0)
        self.assertIn('OATH12345678', imported_tokens.successful_tokens)
        self.assertIn('TOTP12345678', imported_tokens.successful_tokens)
        self.assertEqual(hotptoken.token.serial, "OATH12345678")
        self.assertEqual(hotptoken.token.tokentype, "hotp")
        self.assertEqual(totptoken.token.serial, "TOTP12345678")
        self.assertEqual(totptoken.token.tokentype, "totp")

        # Test updating existing tokens
        hotptoken.set_description("this will be replaced by the import")
        totptoken.set_description("this will be replaced by the import")
        self.assertEqual(hotptoken.token.description, "this will be replaced by the import")
        self.assertEqual(totptoken.token.description, "this will be replaced by the import")
        db.session.commit()

        updated_tokens = import_tokens(exported_tokens, update_existing_tokens=True)
        self.assertEqual(hotptoken.token.description, "Hotp Token")
        self.assertEqual(totptoken.token.description, "Totp Token")
        self.assertEqual(len(updated_tokens.updated_tokens), 2)

        # Test not updating existing tokens
        hotptoken.set_description("this will not be replaced by the import")
        totptoken.set_description("this will not be replaced by the import")
        self.assertEqual(hotptoken.token.description, "this will not be replaced by the import")
        self.assertEqual(totptoken.token.description, "this will not be replaced by the import")
        db.session.commit()

        updated_tokens = import_tokens(exported_tokens, update_existing_tokens=False)
        self.assertEqual(hotptoken.token.description, "this will not be replaced by the import")
        self.assertEqual(totptoken.token.description, "this will not be replaced by the import")
        self.assertEqual(len(updated_tokens.failed_tokens), 2)

        # Remove the tokens
        hotptoken.delete_token()
        totptoken.delete_token()

    def test_63_token_export_with_user(self):
        # Set up a user and a token
        self.setUp_user_realm2()
        user = User("cornelius", self.realm2)
        hotptoken = init_token(param={'serial': "OATH12345678",
                                      'type': 'hotp',
                                      'otpkey': self.otpkey,
                                      "otplen": '8',
                                      "description": "Hotp Token"})
        totptoken = init_token(param={'serial': "TOTP12345678",
                                      'type': 'totp',
                                      'otpkey': self.otpkey,
                                      "otplen": '8',
                                      "description": "Totp Token"})
        assign_token(user=user, serial="OATH12345678")
        assign_token(user=user, serial="TOTP12345678")

        exported_tokens = export_tokens([hotptoken, totptoken], export_user=True).successful_tokens
        self.assertIn('"login": "cornelius"', json.dumps(exported_tokens))

        # Remove the tokens
        unassign_token(user=user, serial="OATH12345678")
        unassign_token(user=user, serial="TOTP12345678")
        hotptoken.delete_token()
        totptoken.delete_token()

        # import the tokens with user assignment
        updated_tokens = import_tokens(exported_tokens, update_existing_tokens=True, assign_to_user=True)
        hotptoken = get_tokens(serial="OATH12345678")[0]
        totptoken = get_tokens(serial="TOTP12345678")[0]

        self.assertEqual(hotptoken.owners[0].login, "cornelius")
        self.assertEqual(totptoken.owners[0].login, "cornelius")

        # unassign the tokens
        unassign_token(user=user, serial="OATH12345678")
        unassign_token(user=user, serial="TOTP12345678")

        self.assertEqual(hotptoken.token.first_owner, None)
        self.assertEqual(totptoken.token.first_owner, None)

        # check token will be assigned to the user on update
        updated_tokens = import_tokens(exported_tokens, update_existing_tokens=True, assign_to_user=True)
        self.assertEqual(hotptoken.owners[0].login, "cornelius")
        self.assertEqual(totptoken.owners[0].login, "cornelius")

        # unassign the tokens
        unassign_token(user=user, serial="OATH12345678")
        unassign_token(user=user, serial="TOTP12345678")

        self.assertEqual(hotptoken.token.first_owner, None)
        self.assertEqual(totptoken.token.first_owner, None)

        # check token will not be assigned to the user on no update
        updated_tokens = import_tokens(exported_tokens, update_existing_tokens=False, assign_to_user=True)
        self.assertEqual(hotptoken.token.first_owner, None)
        self.assertEqual(totptoken.token.first_owner, None)

    def test_64_import_tokens_missing_serial(self):
        """Test that a token entry without a serial is recorded as failed and does not crash."""
        tokens_data = [
            {"type": "hotp", "otpkey": self.otpkey, "otplen": 6, "description": "No serial"}
        ]
        result = import_tokens(tokens_data, update_existing_tokens=True)
        self.assertEqual(len(result.failed_tokens), 1)
        self.assertIsNone(result.failed_tokens[0])
        self.assertEqual(len(result.successful_tokens), 0)
        self.assertEqual(len(result.updated_tokens), 0)

        # Several serial-less entries each yield their own None entry, so the
        # failure count stays accurate and the placeholders never masquerade as serials
        tokens_data = [
            {"type": "hotp", "otpkey": self.otpkey, "description": "No serial 1"},
            {"type": "hotp", "otpkey": self.otpkey, "description": "No serial 2"},
            {"type": "hotp", "otpkey": self.otpkey, "description": "No serial 3"},
        ]
        result = import_tokens(tokens_data, update_existing_tokens=True)
        self.assertEqual(result.failed_tokens, [None, None, None])

    def test_65_import_tokens_missing_type(self):
        """Test that a token entry without a type is recorded as failed and does not crash."""
        tokens_data = [
            {"serial": "NOTYPE001", "otpkey": self.otpkey, "otplen": 6, "description": "No type"}
        ]
        result = import_tokens(tokens_data, update_existing_tokens=True)
        self.assertEqual(len(result.failed_tokens), 1)
        self.assertEqual(result.failed_tokens[0], "NOTYPE001")
        self.assertEqual(len(result.successful_tokens), 0)
        self.assertEqual(len(result.updated_tokens), 0)
        # Ensure no token was created
        self.assertEqual(get_tokens(serial="NOTYPE001"), [])

    def test_66_import_existing_token_not_deleted_on_import_failure(self):
        """Test that a pre-existing token is NOT deleted when import_token fails during update."""
        # Create a token that already exists
        existing = init_token(param={'serial': "EXISTING001",
                                     'type': 'hotp',
                                     'otpkey': self.otpkey,
                                     "otplen": '6',
                                     "description": "Pre-existing token"})
        db.session.commit()

        # Craft import data that will fail during import_token (invalid data)
        bad_token_data = [
            {"serial": "EXISTING001", "type": "hotp", "otpkey": None}
        ]

        # Mock the import_token method on the token to raise an exception
        with mock.patch.object(type(existing), "import_token", side_effect=Exception("Import failed")):
            result = import_tokens(bad_token_data, update_existing_tokens=True)

        # The token should be in failed list
        self.assertIn("EXISTING001", result.failed_tokens)
        # The pre-existing token must NOT have been deleted
        tokens = get_tokens(serial="EXISTING001")
        self.assertEqual(len(tokens), 1)
        self.assertEqual(tokens[0].token.description, "Pre-existing token")

        # Clean up
        existing.delete_token()

    def test_67_import_existing_token_not_deleted_on_user_assign_failure(self):
        """Test that a pre-existing token is NOT deleted when add_user fails during update."""
        self.setUp_user_realms()
        # Create a token that already exists
        existing = init_token(param={'serial': "EXISTING002",
                                     'type': 'hotp',
                                     'otpkey': self.otpkey,
                                     "otplen": '6',
                                     "description": "Pre-existing token 2"})
        db.session.commit()

        # Craft import data with a user that will fail assignment
        bad_token_data = [
            {"serial": "EXISTING002", "type": "hotp", "otpkey": self.otpkey,
             "user": {"login": "nonexistent_user", "resolver": "bad_resolver",
                      "realm": "bad_realm", "uid": "999"}}
        ]

        with mock.patch.object(type(existing), "add_user", side_effect=Exception("User lookup failed")):
            result = import_tokens(bad_token_data, update_existing_tokens=True, assign_to_user=True)

        # The token should be in failed list
        self.assertIn("EXISTING002", result.failed_tokens)
        # The pre-existing token must NOT have been deleted
        tokens = get_tokens(serial="EXISTING002")
        self.assertEqual(len(tokens), 1)
        self.assertEqual(tokens[0].token.description, "Pre-existing token 2")

        # Clean up
        existing.delete_token()

    def test_68_import_new_token_deleted_on_failure(self):
        """Test that a newly created token IS deleted when import_token fails."""
        # Make sure this token does NOT exist yet
        self.assertEqual(get_tokens(serial="NEWTOKEN001"), [])

        token_data = [
            {"serial": "NEWTOKEN001", "type": "hotp", "otpkey": self.otpkey}
        ]

        # Patch import_token to fail after creation
        with mock.patch("privacyidea.lib.tokens.hotptoken.HotpTokenClass.import_token",
                        side_effect=Exception("Import failed")):
            result = import_tokens(token_data, update_existing_tokens=True)

        # The token should be in failed list
        self.assertIn("NEWTOKEN001", result.failed_tokens)
        # The newly created token SHOULD be deleted on failure
        self.assertEqual(get_tokens(serial="NEWTOKEN001"), [])

    def test_69_import_update_existing_token_without_type(self):
        """Test that updating an existing token succeeds even when the entry omits a type."""
        existing = init_token(param={'serial': "UPDATE001",
                                     'type': 'hotp',
                                     'otpkey': self.otpkey,
                                     "otplen": '6',
                                     "description": "Original description"})
        db.session.commit()

        # An update entry that carries no "type" key: type is only required to create a token
        update_data = [
            {"serial": "UPDATE001", "otpkey": self.otpkey, "description": "Updated description"}
        ]
        result = import_tokens(update_data, update_existing_tokens=True)

        # The update must succeed, not be reported as failed for a missing type
        self.assertEqual(result.failed_tokens, [])
        self.assertIn("UPDATE001", result.updated_tokens)
        tokens = get_tokens(serial="UPDATE001")
        self.assertEqual(len(tokens), 1)
        self.assertEqual(tokens[0].token.description, "Updated description")

        # Clean up
        existing.delete_token()

    def test_70_import_new_token_deleted_when_tokenclass_object_fails(self):
        """Test that a create-time failure after the DB row is saved does not leave an orphan row."""
        self.assertEqual(get_tokens(serial="ORPHAN001"), [])

        token_data = [
            {"serial": "ORPHAN001", "type": "hotp", "otpkey": self.otpkey}
        ]

        # Fail right after db_token.save(), while building the token class object
        with mock.patch("privacyidea.lib.token.importexport.create_tokenclass_object",
                        side_effect=Exception("Could not build token class")):
            result = import_tokens(token_data, update_existing_tokens=True)

        self.assertIn("ORPHAN001", result.failed_tokens)
        # The persisted row must have been rolled back, not left orphaned
        self.assertEqual(get_tokens(serial="ORPHAN001"), [])


class InitTokenFailingSaveTestCase(MyTestCase):

    def test_01_a_failing_save_reports_its_own_error(self):
        # The token can not be saved, e.g. because of a duplicate primary key: init_token raises the
        # database error, leaves no token behind and the session can be used again
        def failing_save(token: Token) -> None:
            db.session.add(token)
            raise IntegrityError("INSERT INTO token", {}, Exception("duplicate primary key"))

        with mock.patch.object(Token, "save", failing_save):
            with self.assertRaises(IntegrityError):
                init_token({"type": "hotp", "genkey": 1, "serial": "SAVEFAILS"})

        self.assertEqual([], get_tokens(serial="SAVEFAILS"))

    def test_02_a_token_whose_creation_fails_after_the_save_is_removed(self):
        # The token is saved and its creation fails afterwards: init_token raises the error of the creation and
        # removes the token
        with (mock.patch.object(TokenClass, "update", side_effect=ValueError("the creation fails")),
              self.assertLogs("privacyidea.lib.token.lifecycle", level="ERROR") as logs):
            with self.assertRaises(ValueError):
                init_token({"type": "hotp", "genkey": 1, "serial": "UPDATEFAILS"})

        self.assertEqual([], get_tokens(serial="UPDATEFAILS"))
        self.assertFalse(any("Could not remove" in line for line in logs.output), logs.output)

    def test_03_a_token_that_can_not_be_removed_after_a_failed_creation_is_logged(self):
        # The token is saved, its creation fails afterwards and it can not be removed either: init_token raises the
        # error of the creation and logs the one of the removal as an error
        with (mock.patch.object(TokenClass, "update", side_effect=ValueError("the creation fails")),
              mock.patch.object(TokenClass, "delete_token", side_effect=Exception("the removal fails")),
              self.assertLogs("privacyidea.lib.token.lifecycle", level="ERROR") as logs):
            with self.assertRaises(ValueError):
                init_token({"type": "hotp", "genkey": 1, "serial": "REMOVALFAILS"})

        self.assertTrue(any("Could not remove the token REMOVALFAILS" in line and "the removal fails" in line
                            for line in logs.output), logs.output)
        remove_token("REMOVALFAILS")


class UnencodablePinTestCase(MyTestCase):
    """
    A PIN that UTF-8 can not encode, for example with a lone surrogate character, is refused like a character that the
    PIN contents policy does not allow. The lib functions refuse it before they change the token, so the event
    handlers need no check of their own. The autoassignment checks the PIN before the OTP value, so that it does not
    move the counter. passthru_assign checks the OTP value before it assigns the token, but only after the RADIUS
    server accepts the password, and RADIUSServer.request does not send a password that UTF-8 cannot encode.
    """

    def test_01_lib_functions_refuse_before_any_change(self):
        self.setUp_user_realms()
        serial = "UNENCODABLE1"
        unencodable = "\ud800"
        new_key = "3132333435363738393031323334353637383931"
        user = User("cornelius", self.realm1)
        calls = {
            "assign_token": lambda: assign_token(serial, user, pin=unencodable),
            "init_token new": lambda: init_token({"serial": "UNENCODABLE2", "type": "hotp", "genkey": 1,
                                                  "pin": unencodable}, user=user),
            "init_token rollover": lambda: init_token({"serial": serial, "type": "hotp", "otpkey": new_key,
                                                       "pin": unencodable}, user=user),
            "set_pin": lambda: set_pin(serial, unencodable),
            "set_pin_user": lambda: set_pin_user(serial, unencodable),
            "set_pin_so": lambda: set_pin_so(serial, unencodable),
        }
        for name, call in calls.items():
            with self.subTest(call=name):
                token = init_token({"serial": serial, "type": "hotp", "otpkey": self.otpkey, "pin": "oldpin"})
                before = (token.token.key_enc, token.token.pin_hash, token.token.user_pin, token.token.so_pin)
                try:
                    with self.assertRaisesRegex(PolicyError, "Not allowed character in PIN!"):
                        call()
                    token = get_one_token(serial=serial)
                    self.assertEqual(before, (token.token.key_enc, token.token.pin_hash, token.token.user_pin,
                                              token.token.so_pin))
                    self.assertIsNone(token.user)
                    self.assertFalse(token_exist("UNENCODABLE2"))
                finally:
                    remove_token(serial)

        # The mOTP token stores the parameter motppin as its user PIN
        token = init_token({"serial": serial, "type": "motp", "otpkey": self.otpkey, "motppin": "1234"})
        before = (token.token.key_enc, token.token.user_pin)
        try:
            with self.assertRaisesRegex(PolicyError, "Not allowed character in PIN!"):
                init_token({"serial": serial, "type": "motp", "otpkey": new_key, "motppin": unencodable}, user=user)
            token = get_one_token(serial=serial)
            self.assertEqual(before, (token.token.key_enc, token.token.user_pin))
            self.assertIsNone(token.user)
        finally:
            remove_token(serial)
