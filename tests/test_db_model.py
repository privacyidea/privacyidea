# SPDX-FileCopyrightText: (C) 2024 Paul Lettich <paul.lettich@netknights.it>
# SPDX-FileCopyrightText: (C) 2015 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Info: https://privacyidea.org
#
# This code is free software: you can redistribute it and/or
# modify it under the terms of the GNU Affero General Public License
# as published by the Free Software Foundation, either
# version 3 of the License, or any later version.
#
# This code is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public
# License along with this program. If not, see <http://www.gnu.org/licenses/>.
"""Test the models of the privacyIDEA database."""
import os
import warnings
from datetime import datetime
from datetime import timedelta
from typing import Any

from unittest import mock
from sqlalchemy import func, delete, select
from sqlalchemy.exc import IntegrityError

from privacyidea.lib.conditional_access.authentication_event_types import AuthEventType
from privacyidea.lib.conditional_access.engine import ConditionalAccessTarget
from privacyidea.lib.policies.conditions import (PolicyConditionClass, ConditionSection,
                                                 ConditionHandleMissingData)
from privacyidea.lib.policy import set_policy_conditions
from privacyidea.lib.token import init_token, remove_token
from privacyidea.lib.tokengroup import delete_tokengroup
from privacyidea.lib.user import User
from privacyidea.lib.utils.compare import PrimaryComparators
from privacyidea.models import (Token,
                                Resolver,
                                ResolverRealm, NodeName,
                                TokenRealm,
                                ResolverConfig,
                                Realm,
                                Config,
                                Policy,
                                Challenge, PasswordReset, ClientApplication, UserCache, PolicyDescription, AuthCache,
                                EventCounter, MonitoringStats, PolicyCondition, db,
                                Tokengroup, TokenTokengroup, Serviceid, TokenInfo,
                                ConditionalAccessPolicy, ConditionalAccessPolicyCondition,
                                ConditionalAccessPolicyStage, ConditionalAccessStageAction, AuthenticationLog,
                                AuthenticationLogReason, AuthenticationLogToken, ConditionalAccessOutcome)
from privacyidea.models.utils import utc_now
from .base import MyTestCase, clock_moved_forward, non_utc_time_zone
from .compare_helpers import recorded_compare_digest


class TokenModelTestCase(MyTestCase):
    """
    Test the token on the database level
    """

    def create_resolver_realm(self):
        r = Resolver("resolver1", "passwdresolver")
        r.save()
        self.assertTrue(r.name is not None, r.name)
        self.assertTrue(r.rtype is not None, r.rtype)
        # Add configuration to the resolver
        conf = ResolverConfig(r.id, "fileName", "tests/testdata/passwd")
        conf.save()

        # Read Resolver
        r1 = Resolver.query.filter_by(name="resolver1").first()
        self.assertTrue(r1.rtype == "passwdresolver", r1.rtype)

        realm = Realm("realm1")
        realm.save()
        # Put the resolver into the realm
        rrealm = ResolverRealm(resolver_name="resolver1",
                               realm_name="realm1")
        rrealm.save()

    def test_00_create_token(self):
        otpkey = "1234567890"
        t1 = Token(serial="serial1",
                   otpkey=otpkey,
                   tokentype="hmac")
        t1.set_description("myfirsttoken")
        t1.set_hashed_pin("1234")
        t1.otplen = 6
        tid = t1.save()

        userpin = "HalloDuda"
        t1.set_user_pin(userpin)
        t1.save()

        pin_object = t1.get_user_pin()
        self.assertTrue(pin_object.getPin() == userpin.encode('utf8'))

        t = Token.query.filter_by(id=tid).first()
        self.assertTrue(len(t.pin_hash) > 0)
        self.assertTrue(len(t.user_pin) > 0)

        otp_obj = t.get_otpkey()
        self.assertTrue(otp_obj.getKey() == otpkey.encode('utf8'))
        count = t.count
        self.assertTrue(count == 0)

        up = t.get_user_pin()
        self.assertTrue(up.getPin() == userpin.encode('utf8'))

        self.assertTrue(t.check_pin("1234"))

        t.set_user_pin(b'HalloDuDa')
        self.assertTrue(t.get_user_pin().getPin() == b'HalloDuDa')

        t.set_user_pin('HelloWörld')
        self.assertTrue(t.get_user_pin().getPin().decode('utf8') == 'HelloWörld')

        t.set_hashed_pin(b'1234')
        self.assertTrue(t.check_pin(b'1234'))

        t.set_hashed_pin('HelloWörld')
        self.assertTrue(t.check_pin('HelloWörld'))

        t.pin_hash = None
        self.assertTrue(t.check_pin(''))
        self.assertFalse(t.check_pin(None))
        self.assertFalse(t.check_pin('1234'))

        t.pin_hash = ''
        self.assertTrue(t.check_pin(''))
        self.assertFalse(t.check_pin('1234'))

        t.set_hashed_pin('')
        self.assertTrue(len(t.pin_hash) > 0)
        self.assertTrue(t.check_pin(''))
        self.assertFalse(t.check_pin('1234'))

        # Delete the token
        remove_token(t1.serial)
        t = Token.query.filter_by(id=tid).first()
        self.assertTrue(t is None)

    def test_01_create_a_token_with_a_realm(self):
        """
        Create a token with a user and a tokenrealm in the database
        When we create a token with a user, the tokenrealm is filled in
        automatically.
        """
        self.create_resolver_realm()
        # Now we have a user cornelius@realm1
        # userid=1009
        # resolver=resolver1
        # realm=realm1

        # create token and also assign the user and realm
        init_token({"type": "hotp", "serial": "serial2"},
                   user=User(uid=1009, realm=self.realm1, resolver=self.resolvername1))
        t2 = Token.query.filter_by(serial="serial2").first()
        self.assertEqual(t2.first_owner.resolver, "resolver1")
        # check the realm list of the token
        realm_found = False
        for realm_entry in t2.realm_list:
            if realm_entry.realm.name == "realm1":
                realm_found = True
        self.assertTrue(realm_found)

        # set the pin in a hashed way
        t2.set_pin("thepin")
        t2.save()
        r = t2.check_pin("wrongpin")
        self.assertFalse(r)
        r = t2.check_pin("thepin")
        self.assertTrue(r)

        # save the pin in an encrypted way
        t2.set_pin("thepin", hashed=False)
        t2.save()
        r = t2.check_pin("wrongpin")
        self.assertTrue(r is False)
        r = t2.check_pin("thepin")
        self.assertTrue(r)
        pin = t2.get_pin()
        self.assertEqual("thepin", pin)
        t2.set_pin('pinwithä', hashed=False)
        self.assertEqual(t2.get_pin(), 'pinwithä')

        # set the so pin
        (enc, iv) = t2.set_so_pin("topsecret")
        self.assertTrue(len(enc) > 0)
        self.assertTrue(len(iv) > 0)

        (enc, iv) = t2.set_so_pin(b"topsecret")
        self.assertTrue(enc)
        self.assertTrue(iv)

        (enc, iv) = t2.set_so_pin("topsecrät")
        self.assertTrue(enc)
        self.assertTrue(iv)

        # get token information
        token_dict = t2.get()
        self.assertIsInstance(token_dict, dict)
        self.assertTrue(token_dict.get("resolver") == "resolver1")
        # THe realm list is contained in realms
        self.assertTrue("realm1" in token_dict.get("realms"))

        resolver = t2.get("resolver")
        self.assertTrue(resolver == "resolver1")

        # retrieve a value, that does not exist
        nonexist = t2.get("nonexist")
        self.assertTrue(nonexist is None)

        # setting normal values
        t2.count_window = 100
        t2.otplen = 8
        t2.set_description("De scription")
        t2.save()
        TokenInfo(t2.id, "info", "value").save()
        t3 = Token.query.filter_by(serial="serial2").first()
        self.assertEqual(100, t3.count_window)
        self.assertEqual(8, t3.otplen)
        self.assertEqual("De scription", t3.description)
        self.assertEqual("value", t3.get_info().get("info"))

        # test the string representation
        s = f"{t3!s}"
        self.assertEqual("serial2", s)

        # update token type
        t2.update_type("totp")
        self.assertTrue(t2.get("tokentype") == "totp")

        old_key = t2.key_enc
        old_pin = t2.pin_hash
        t2.update_token(description="New Text", otpkey="1234",
                        pin="new pin")
        self.assertTrue(t2.get("description") == "New Text")
        # The key has changed
        self.assertTrue(t2.key_enc != old_key)
        self.assertTrue(t2.pin_hash != old_pin)

        t2.set_otpkey(b'12345')
        self.assertEqual(b'12345', t2.get_otpkey().getKey(), t2)
        t2.failcount = 5
        t2.set_otpkey('Hellö', reset_failcount=True)
        self.assertTrue(t2.failcount == 0, t2)
        self.assertEqual('Hellö', t2.get_otpkey().getKey().decode('utf8'), t2)

        # key too long
        k = os.urandom(1500)
        t2.set_otpkey(k)
        self.assertGreater(len(t2.key_enc), Token.key_enc.property.columns[0].type.length)

        # SQLite supports writing too long data, all others don't.
        if db.engine.name != 'sqlite':
            self.assertRaises(Exception, db.session.commit)
            db.session.rollback()

        # set an empty token description
        self.assertEqual(t2.set_description(desc=None), '')

    def test_02_config_model(self):
        c = Config("splitRealm", True,
                   Type="string", Description="something")

        cid = c.save()
        self.assertTrue(cid == "splitRealm", cid)
        self.assertTrue(f"{c!s}" == "<splitRealm (string)>", c)

        # delete the config
        config = Config.query.filter_by(Key="splitRealm").first()
        self.assertTrue(config.delete() == "splitRealm")
        q = Config.query.filter_by(Key="splitRealm").all()
        # the list is empty
        self.assertTrue(len(q) == 0, q)

    def test_03_create_and_delete_realm(self):
        realmname = "realm23"
        r = Realm(realmname)
        r.save()

        qr = Realm.query.filter_by(name=realmname).first()
        self.assertTrue(qr.name == realmname)

        # delete realm
        qr.delete()
        # no realm left
        q = Realm.query.filter_by(name=realmname).all()
        self.assertTrue(len(q) == 0)

    def test_04_legacy_pin_hash_is_upgraded_on_a_successful_check(self):
        token = Token(serial="serial_legacy_pin", tokentype="hmac")
        token.save()
        pin = "legacyPIN"
        # A PIN stored in the legacy format is a plain hash of the PIN and the pin_seed,
        # which the current verification does not recognize.
        legacy_hash = token.get_hashed_pin(pin)
        token.pin_hash = legacy_hash
        token.save()

        # The PIN verifies against the legacy hash, and the stored hash is rewritten in the
        # current format, which is also what ends up in the database.
        self.assertTrue(token.check_pin(pin))
        self.assertNotEqual(legacy_hash, token.pin_hash)
        stored = Token.query.filter_by(serial="serial_legacy_pin").first()
        self.assertEqual(token.pin_hash, stored.pin_hash)

        # The rewritten hash accepts the same PIN and nothing else.
        self.assertTrue(token.check_pin(pin))
        self.assertFalse(token.check_pin("wrongPIN"))

        # A failed check against a legacy hash leaves the stored hash alone.
        token.pin_hash = legacy_hash
        token.save()
        self.assertFalse(token.check_pin("wrongPIN"))
        self.assertEqual(legacy_hash, token.pin_hash)

        token.delete()

    def test_04a_encrypted_pin_is_compared_in_constant_time(self):
        token = Token(serial="serial_encrypted_pin", tokentype="hmac")
        token.set_pin("1234", hashed=False)
        token.save()
        self.assertTrue(token.is_pin_encrypted())

        with recorded_compare_digest() as spy:
            self.assertFalse(token.check_pin("1235"))
        self.assertTrue(spy.saw("1234", "1235"))
        self.assertTrue(token.check_pin("1234"))

        token.delete()

    def test_04b_legacy_pin_hash_is_compared_in_constant_time(self):
        token = Token(serial="serial_legacy_pin_compare", tokentype="hmac")
        token.save()
        token.pin_hash = token.get_hashed_pin("1234")
        token.save()
        stored_hash = token.pin_hash

        with recorded_compare_digest() as spy:
            self.assertFalse(token.check_pin("1235"))
        self.assertTrue(spy.saw(stored_hash, token.get_hashed_pin("1235")))

        token.delete()

    def test_05_get_set_realm(self):
        t1 = Token(serial="serial1123")
        t1.save()
        realms = t1.get_realms()
        self.assertTrue(len(realms) == 0)

        statement = select(Realm).filter_by(name="realm1")
        realm_db = db.session.execute(statement).scalar_one_or_none()
        token_realm = TokenRealm(token_id=t1.id, realm_id=realm_db.id)
        db.session.add(token_realm)
        db.session.commit()
        realms = t1.get_realms()
        self.assertTrue(len(realms) == 1)

    def test_10_delete_resolver_realm(self):
        resolvername = "res1"
        realmname = "r1"
        # create a resolver
        r = Resolver(resolvername, "passwdresolver")
        _rid = r.save()
        # create a realm with this resolver
        realm = Realm(realmname)
        _realm_id = realm.save()
        rr = ResolverRealm(realm_name=realmname,
                           resolver_name=resolvername)
        rr_id = rr.save()
        self.assertTrue(rr_id > 0, rr_id)
        # check how many resolvers are in the realm
        db_realm = Realm.query.filter_by(name=realmname).first()
        self.assertTrue(len(db_realm.resolver_list) == 1,
                        len(db_realm.resolver_list))
        # remove the resolver from the realm
        # we can do this by deleting rr_id
        rr.delete()
        # check how many resolvers are in the realm
        self.assertTrue(len(db_realm.resolver_list) == 0,
                        len(db_realm.resolver_list))
        # delete the realm
        db_realm.delete()

    def test_11a_policy_description_last_update_is_utc(self):
        with non_utc_time_zone():
            before = utc_now()
            description = PolicyDescription(1, name="pol11a", object_type="policy", description="text")
        self.assertAlmostEqual(before, description.last_update, delta=timedelta(seconds=5))

    def test_11_policy(self):
        p = Policy("pol1", active="true",
                   scope="selfservice", action="action1",
                   realm="*")
        p.save()
        self.assertTrue(p.action == "action1", p)
        self.assertTrue("action1" in p.get().get("action"), p)
        self.assertTrue("action1" in p.get("action"), p)
        self.assertEqual(p.get()["conditions"], [])

        p2 = Policy("pol1", active="false",
                    scope="selfservice", action="action1",
                    realm="*")
        self.assertFalse(p2.active, p2.active)

        # update
        self.assert_empty_string(p.user)
        p.user = "cornelius"
        p.resolver = "*"
        p.client = "0.0.0.0"
        p.time = "anytime"
        p.pinode = "pinode1, pinode2"
        p.save()
        self.assertTrue(p.user == "cornelius", p.user)
        self.assertEqual(p.pinode, "pinode1, pinode2")

        # save admin policy
        p3 = Policy("pol3", active="false", scope="admin",
                    adminrealm='superuser', action="*", pinode="pinode3")
        self.assertEqual(p3.adminrealm, "superuser")
        self.assertEqual(p3.pinode, "pinode3")
        p3.save()

        # set conditions
        conditions = [
            PolicyConditionClass(ConditionSection.USERINFO, "type", PrimaryComparators.EQUALS, "foobar", False),
            PolicyConditionClass(ConditionSection.HTTP_REQUEST_HEADER, "user_agent", PrimaryComparators.EQUALS,
                                 "abcd", True)]
        set_policy_conditions(conditions, p3)
        expected = [(ConditionSection.USERINFO, "type", PrimaryComparators.EQUALS, "foobar", False,
                     ConditionHandleMissingData.default().value),
                    (ConditionSection.HTTP_REQUEST_HEADER, "user_agent", PrimaryComparators.EQUALS, "abcd", True,
                     ConditionHandleMissingData.default().value)]
        self.assertEqual(expected, p3.get_conditions_tuples())
        self.assertEqual(expected, p3.get()["conditions"])
        self.assertEqual(2, PolicyCondition.query.count())

        set_policy_conditions(
            [PolicyConditionClass(ConditionSection.USERINFO, "type", PrimaryComparators.EQUALS, "baz", True)],
            p3)
        p3.save()
        self.assertEqual([(ConditionSection.USERINFO, "type", PrimaryComparators.EQUALS, "baz", True,
                           ConditionHandleMissingData.default().value)], p3.get()["conditions"])
        self.assertEqual(1, len(p3.conditions))
        self.assertEqual("baz", p3.conditions[0].Value)
        self.assertEqual(1, PolicyCondition.query.count())

        # Check that the change has been persisted to the database
        p3_reloaded1 = Policy.query.filter_by(name="pol3").one()
        self.assertEqual(["pinode3"], p3_reloaded1.get()["pinode"])
        self.assertEqual([("userinfo", "type", PrimaryComparators.EQUALS, "baz", True,
                           ConditionHandleMissingData.default().value)], p3_reloaded1.get()["conditions"])
        self.assertEqual(1, len(p3_reloaded1.conditions))
        self.assertEqual("baz", p3_reloaded1.conditions[0].Value)
        self.assertEqual(1, PolicyCondition.query.count())

        set_policy_conditions([], p3)
        p3.save()
        self.assertEqual([], p3.get()["conditions"])
        self.assertEqual([], Policy.query.filter_by(name="pol3").one().get()["conditions"])
        self.assertEqual(0, PolicyCondition.query.count())

        # Test policies with adminusers
        p = Policy("pol1admin", active="true",
                   scope="admin", action="action1",
                   adminuser="jan, hein, klaas, pit")
        r = p.save()
        adminusers = p.get("adminuser")
        self.assertEqual(["jan", "hein", "klaas", "pit"], adminusers)
        p2 = Policy.query.filter_by(id=r).one()
        self.assertEqual("jan, hein, klaas, pit", p2.adminuser)

    def test_12_challenge(self):
        c = Challenge("S123456")
        self.assertEqual(20, len(c.transaction_id), c.transaction_id)
        self.assertEqual(20, len(c.get_transaction_id()), c.transaction_id)

        c.set_data({"some": "data"})
        self.assertDictEqual({"some": "data"}, c.get_data())
        self.assertIn("some", c.data)
        c.set_session("session")
        self.assertEqual("session", c.get_session(), c.session)
        c.set_challenge("challenge")
        self.assertEqual("challenge", c.get_challenge(), c.challenge)

        self.assertIn("otp_received", f"{c}")
        self.assertIn("transaction_id", f"{c}")
        self.assertIn("timestamp", f"{c}")

        # test with timestamp=True, which results in something like this:
        timestamp = '2014-11-29 21:56:43.057293'
        self.assertEqual(len(timestamp), len(c.get(True).get("timestamp")), c.get(True))
        # otp_status
        c.set_otp_status(valid=False)
        self.assertTrue(c.get_otp_status()[0], c.get_otp_status())
        self.assertFalse(c.get_otp_status()[1], c.get_otp_status())

    def test_13_challenge_timestamp_default_is_per_insert(self):
        # The timestamp column default must be the utc_now callable, evaluated on every
        # INSERT - not utc_now() evaluated once at import time. With the latter, every row
        # that relies on the column default would receive the process-start time. For the
        # challenge table that value feeds straight into is_valid()/expiration, so a frozen
        # default would silently misjudge challenge validity.
        timestamp_default = Challenge.__table__.c.timestamp.default
        self.assertTrue(
            timestamp_default.is_callable,
            f"challenge.timestamp default is frozen at import ({timestamp_default.arg!r}); "
            f"it must be 'default=utc_now' (a callable), not 'default=utc_now()'")

    def test_15_add_and_delete_tokeninfo(self):
        t1 = Token("serialTI")
        t1.save()

        token_info = {"key1": "value1",
                      "key2": "value2",
                      "key3": "value3"}
        for key, value in token_info.items():
            info = TokenInfo(t1.id, key, value)
            db.session.add(info)
        db.session.commit()

        t2 = Token.query.filter_by(serial="serialTI").first()
        t2info = t2.get_info()
        self.assertTrue(t2info.get("key2") == "value2", t2info)

        statement = delete(TokenInfo).where(TokenInfo.token_id == t2.id, TokenInfo.Key == "key2")
        db.session.execute(statement)
        db.session.commit()
        t2info = t2.get_info()
        self.assertTrue(t2info.get("key2") is None, t2info)

    def test_18_add_and_delete_password_reset(self):
        p1 = PasswordReset("recoverycode", "cornelius",
                           "realm",
                           expiration=datetime.now() + timedelta(seconds=120))
        p1.save()
        p2 = PasswordReset.query.filter_by(username="cornelius",
                                           realm="realm").first()
        self.assertTrue(p2.recoverycode, "recoverycode")

    def test_21_add_update_delete_clientapp(self):
        # MySQLs DATETIME type supports only seconds so we have to mock now()
        current_time = datetime(2018, 3, 4, 5, 6, 8)
        with mock.patch('privacyidea.models.subscription.utc_now') as mock_now:
            mock_now.return_value = current_time

            app = ClientApplication(ip="1.2.3.4", hostname="host1",
                                    clienttype="PAM", node="localnode")
            db.session.add(app)
            db.session.flush()

        c = db.session.scalars(select(ClientApplication).where(ClientApplication.ip == "1.2.3.4")).first()
        self.assertEqual(c.hostname, "host1")
        self.assertEqual(c.ip, "1.2.3.4")
        self.assertEqual(c.clienttype, "PAM")

        self.assertIn("localnode", repr(c))

    def test_22_clientapp_lastseen_default_is_utc(self):
        with non_utc_time_zone():
            before = utc_now()
            app = ClientApplication(ip="192.0.2.22", hostname="host22.example.org",
                                    clienttype="PAM", node="localnode")
            db.session.add(app)
            db.session.flush()
        self.assertAlmostEqual(before, app.lastseen, delta=timedelta(seconds=5))
        db.session.rollback()

    def test_23_usercache(self):
        username = "cornelius"
        resolver = "resolver1"
        user_id = 1
        # we don't need a timestamp with microseconds here, the MySQL DATETIME
        # type doesn't support it out of the box anyway
        timestamp = datetime.now().replace(microsecond=0)

        # create a user in the cache
        cached_user = UserCache(username, username, resolver, user_id, timestamp)
        self.assertTrue(cached_user)
        cached_user.save()

        # search a user in the cache
        find_user = UserCache.query.filter(UserCache.username ==
                                           username).first()
        self.assertTrue(find_user)
        self.assertEqual(find_user.user_id, str(user_id))
        self.assertEqual(find_user.resolver, resolver)
        self.assertEqual(find_user.timestamp, timestamp)  # TODO: Sensible, or might we have a small loss of precision?

        # search the user by his used_login
        # search a user in the cache
        find_user = UserCache.query.filter(UserCache.used_login ==
                                           username).first()
        self.assertTrue(find_user)
        self.assertEqual(find_user.user_id, str(user_id))
        self.assertEqual(find_user.resolver, resolver)

        # delete the user from the cache
        r = find_user.delete()
        self.assertTrue(r)
        find_user = UserCache.query.filter(UserCache.username ==
                                           username).first()
        self.assertFalse(find_user)

    def test_25_eventcounter(self):
        # A node name rather than the empty default: node is NOT NULL, and Oracle stores
        # an empty string as NULL, so an empty node cannot be written there at all
        counter = EventCounter("test_counter", 10, "Node1")
        counter.save()
        counter2 = EventCounter.query.filter_by(counter_name="test_counter").first()
        self.assertEqual(counter2.counter_value, 10)
        self.assertEqual(counter2.node, "Node1")

        counter2.increase()
        counter2.increase()

        counter3 = EventCounter.query.filter_by(counter_name="test_counter").first()
        self.assertEqual(counter3.counter_value, 12)

        counter3.decrease()

        counter4 = EventCounter.query.filter_by(counter_name="test_counter").first()
        self.assertEqual(counter4.counter_value, 11)

        counter4.decrease()

        counter5 = EventCounter.query.filter_by(counter_name="test_counter").first()
        self.assertEqual(counter5.counter_value, 10)

        counter6 = EventCounter("test_counter", 4, "othernode")
        counter6.save()
        self.assertEqual(counter6.counter_value, 4)
        self.assertEqual(counter6.node, "othernode")

        counter_value = db.session.query(func.sum(EventCounter.counter_value)).filter(
            EventCounter.counter_name == "test_counter").one()[0]
        self.assertEqual(counter_value, 14)

        counters7 = EventCounter.query.filter_by(counter_name="test_counter").all()
        self.assertEqual(len(counters7), 2)

        counter8 = EventCounter.query.filter_by(counter_name="test_counter", node="othernode")
        counter8.delete()

        counters9 = EventCounter.query.filter_by(counter_name="test_counter").all()
        self.assertEqual(len(counters9), 1)
        counters9[0].delete()

        counter10 = EventCounter.query.filter_by(counter_name="test_counter").first()
        self.assertEqual(counter10, None)

    def test_28_column_defaults_use_no_deprecated_utcnow(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            before = utc_now()
            entry = AuthCache("user28", "realm28", "resolver28", "hash28")
            db.session.add(entry)
            db.session.flush()
        utcnow_warnings = [w for w in caught if "utcnow" in str(w.message)]
        self.assertEqual([], [str(w.message) for w in utcnow_warnings])
        self.assertAlmostEqual(before, entry.first_auth, delta=timedelta(seconds=5))
        self.assertAlmostEqual(before, entry.last_auth, delta=timedelta(seconds=5))
        db.session.rollback()

    def test_27_monitoring_stats(self):
        # Simple test to write data to the monitoring stats table
        key1 = "user_count"
        key2 = "successful_auth"
        utcnow = datetime.utcnow()
        MonitoringStats(utcnow - timedelta(seconds=1), key1, 15).save()
        MonitoringStats(utcnow, key1, 21).save()
        MonitoringStats(utcnow, key2, 123).save()

        self.assertEqual(MonitoringStats.query.filter_by(stats_key=key1).count(), 2)
        self.assertEqual(MonitoringStats.query.filter_by(stats_key=key2).count(), 1)

        # Delete all entries
        MonitoringStats.query.delete()
        self.assertEqual(MonitoringStats.query.filter_by(stats_key=key1).count(), 0)
        self.assertEqual(MonitoringStats.query.filter_by(stats_key=key2).count(), 0)


class TokenModelTestCaseDeleting(MyTestCase):

    def test_01_create_and_delete_resolver(self):
        r = Resolver("try_delete", "passwdresolver")
        rid = r.save()
        self.assertTrue(r.name is not None, r.name)
        self.assertTrue(r.rtype is not None, r.rtype)
        # Add configuration to the resolver
        conf = ResolverConfig(r.id, "fileName", "this_very_specific_file_try_delete")
        conf.save()

        # Read Resolver
        r1 = Resolver.query.filter_by(name="try_delete").first()
        self.assertTrue(r1.rtype == "passwdresolver", r1.rtype)
        self.assertEqual(rid, r1.id)

        # Get the option
        rc = ResolverConfig.query.filter_by(Value="this_very_specific_file_try_delete").first()
        self.assertTrue(rc)
        self.assertEqual(rc.resolver_id, rid)

        # Now delete the Resolver and check, if there is no config left
        reso = Resolver.query.filter_by(name="try_delete").first()
        reso.delete()
        rc = ResolverConfig.query.filter_by(Value="this_very_specific_file_try_delete").first()
        self.assertIsNone(rc)


class TokengroupTestCase(MyTestCase):

    def test_01_create_update_delete_tokengroup(self):
        tg = Tokengroup("gruppe1", "coolest group ever")
        self.assertIsInstance(tg, Tokengroup)
        rid = tg.save()
        self.assertGreaterEqual(rid, 1)

        # Test, if it does exist
        r = Tokengroup.query.filter_by(name="gruppe1").all()
        self.assertEqual(len(r), 1)
        self.assertIsInstance(r[0], Tokengroup)

        # delete
        r = tg.delete()
        self.assertEqual(r, rid)

        # Test, if it is gone
        r = Tokengroup.query.filter_by(name="gruppe1").all()
        self.assertEqual(len(r), 0)

    def test_02_assign_tokens_to_tokengroup(self):
        # create token groups
        tg1 = Tokengroup("gruppe1", "coolest group ever")
        self.assertIsInstance(tg1, Tokengroup)
        rid = tg1.save()
        self.assertGreaterEqual(rid, 1)
        tg2 = Tokengroup("gruppe2", "2nd group")
        self.assertIsInstance(tg2, Tokengroup)
        rid = tg2.save()
        self.assertGreaterEqual(rid, 1)

        # create tokens
        tok1 = Token(tokentype="spass", serial="tok1")
        tok1.save()
        tok2 = Token(tokentype="spass", serial="tok2")
        tok2.save()
        self.assertEqual(tok1.serial, "tok1")
        self.assertEqual(tok2.serial, "tok2")

        # assign tokens to token groups
        TokenTokengroup(token_id=tok1.id, tokengroupname="gruppe1").save()
        TokenTokengroup(token_id=tok1.id, tokengroupname="gruppe2").save()
        TokenTokengroup(token_id=tok2.id, tokengroup_id=tg2.id).save()
        ttg = TokenTokengroup.query.all()
        self.assertEqual(len(ttg), 3)

        ttg = TokenTokengroup.query.filter_by(token_id=tok1.id).all()
        self.assertEqual(len(ttg), 2)

        ttg = TokenTokengroup.query.filter_by(token_id=tok2.id).all()
        self.assertEqual(len(ttg), 1)

        self.assertEqual(len(tok1.tokengroup_list), 2)
        self.assertEqual(len(tok2.tokengroup_list), 1)

        self.assertEqual(tok2.tokengroup_list[0].name, "gruppe2")

        # cleanup
        remove_token(tok1.serial)
        remove_token(tok2.serial)
        delete_tokengroup(tg1.name)
        delete_tokengroup(tg2.name)


class ServiceidTestCase(MyTestCase):

    def test_01_create_update_delete_servicid(self):
        si = Serviceid("webserver", "The group of all our webservers")
        self.assertIsInstance(si, Serviceid)
        rid = si.save()
        self.assertGreaterEqual(rid, 1)

        # Test, if it does exist
        r = Serviceid.query.filter_by(name="webserver").all()
        self.assertEqual(len(r), 1)
        self.assertIsInstance(r[0], Serviceid)
        self.assertEqual("The group of all our webservers", r[0].Description)

        # update the description
        r[0].Description = "New description"
        r[0].save()

        # Check it:
        r = Serviceid.query.filter_by(name="webserver").all()
        self.assertEqual(len(r), 1)
        self.assertIsInstance(r[0], Serviceid)
        self.assertEqual("New description", r[0].Description)

        # delete
        r = si.delete()
        self.assertEqual(r, rid)

        # Test, if it is gone
        r = Serviceid.query.filter_by(name="webserver").all()
        self.assertEqual(len(r), 0)


class ResolverRealmTestCase(MyTestCase):

    def test_01_resolver_realm_with_nodes(self):
        nd1_uuid = "8e4272a9-9037-40df-8aa3-976e4a04b5a9"
        nd2_uuid = "d1d7fde6-330f-4c12-88f3-58a1752594bf"
        node1 = NodeName(id=nd1_uuid, name="Node1")
        node2 = NodeName(id=nd2_uuid, name="Node2")
        db.session.add_all([node1, node2])

        res = Resolver("resolver1", "passwdresolver")
        res.save()
        # Add configuration to the resolver
        ResolverConfig(res.id, "fileName", "tests/testdata/passwd").save()

        re1 = Realm("realm1")
        re1.save()

        # Put the resolver into the realm by name
        ResolverRealm(resolver_name="resolver1",
                      realm_name="realm1").save()

        self.assertIn(res.id, [x.resolver.id for x in re1.resolver_list])
        self.assert_empty_string(re1.resolver_list[0].node_uuid, re1.resolver_list[0])
        re1.delete()

        re2 = Realm("realm2")
        re2.save()
        ResolverRealm(resolver_name="resolver1",
                      realm_name="realm2", node_uuid=nd1_uuid).save()
        self.assertIn(res.id, [x.resolver.id for x in re2.resolver_list])
        self.assertEqual(re2.resolver_list[0].node_uuid, nd1_uuid, re1.resolver_list[0])
        re2.delete()

        db.session.delete(node1)
        db.session.delete(node2)

    def test_02_nodename_lastseen_default_is_taken_per_row(self):
        node1 = NodeName(id="3f0d1c52-6a3b-4d1e-9c55-0a1b2c3d4e51", name="Node02a")
        node2 = NodeName(id="3f0d1c52-6a3b-4d1e-9c55-0a1b2c3d4e52", name="Node02b")
        # The default is the utc_now callable, evaluated on every INSERT, not a value frozen at import time
        lastseen_default = NodeName.__table__.c.lastseen.default
        self.assertTrue(lastseen_default.is_callable, lastseen_default.arg)
        self.assertIs(utc_now, lastseen_default.arg.__wrapped__)
        db.session.add(node1)
        db.session.flush()
        # MySQL stores whole seconds only, so the second row is written two seconds later on a moved clock
        with clock_moved_forward(2):
            db.session.add(node2)
            db.session.flush()
        self.assertIsNone(node1.lastseen.tzinfo)
        self.assertIsNone(node2.lastseen.tzinfo)
        self.assertNotEqual(node1.lastseen, node2.lastseen)
        self.assertAlmostEqual(utc_now(), node2.lastseen, delta=timedelta(seconds=5))
        db.session.rollback()

    # TODO: add resolver realm config with ids and different nodes
    # TODO: same nodes with different timestamps


class ConditionalAccessPolicyModelTestCase(MyTestCase):

    def test_01_create_policy_with_stages_and_actions(self):
        policy = ConditionalAccessPolicy(name="Default MFA Lock Policy",
                               counter_types_to_track=[AuthEventType.MFA_FAIL],
                               time_window_seconds=3600,
                               target=ConditionalAccessTarget.USER,
                               priority=1)
        policy_id = policy.save()
        self.assertGreaterEqual(policy_id, 1)

        # Check the defaults
        policy = ConditionalAccessPolicy.query.filter_by(name="Default MFA Lock Policy").one()
        self.assertTrue(policy.enabled)
        self.assertFalse(policy.dry_run)
        self.assertEqual(["MFA_FAIL"], policy.counter_types_to_track)
        self.assertEqual(3600, policy.time_window_seconds)
        self.assertEqual(1, policy.priority)

        # Add two stages with different thresholds
        stage5 = ConditionalAccessPolicyStage(policy_id=policy_id, failure_threshold=5)
        stage5.save()
        stage15 = ConditionalAccessPolicyStage(policy_id=policy_id, failure_threshold=15)
        stage15.save()

        # Stages are ordered by descending threshold, so the most severe stage comes first
        self.assertEqual([15, 5], [s.failure_threshold for s in policy.stages])
        self.assertEqual(policy_id, stage5.policy.id)

        # Add actions to a stage
        ConditionalAccessStageAction(stage_id=stage15.id, action_type="LOCK_USER",
                           action_value=600).save()
        ConditionalAccessStageAction(stage_id=stage15.id, action_type="EMAIL_ADMIN",
                           action_value={"template_id": 4}).save()
        self.assertEqual(2, len(stage15.actions))
        action = ConditionalAccessStageAction.query.filter_by(stage_id=stage15.id,
                                                    action_type="EMAIL_ADMIN").one()
        self.assertEqual({"template_id": 4}, action.action_value)
        self.assertEqual(stage15.id, action.stage.id)

    def test_02_delete_policy_cascades(self):
        policy = ConditionalAccessPolicy.query.filter_by(name="Default MFA Lock Policy").one()
        policy_id = policy.delete()

        # The stages and actions are deleted along with the policy
        self.assertEqual([], ConditionalAccessPolicy.query.filter_by(id=policy_id).all())
        self.assertEqual([], ConditionalAccessPolicyStage.query.filter_by(policy_id=policy_id).all())
        self.assertEqual([], ConditionalAccessStageAction.query.all())

    def test_03_counter_types_to_track_is_a_list(self):
        # A policy can track several counter types: the counter_types_to_track association proxy over the
        # normalized child table round-trips the list, preserving order.
        policy = ConditionalAccessPolicy(name="Multi counter policy",
                               counter_types_to_track=[AuthEventType.PASSWORD_FAIL, AuthEventType.MFA_FAIL,
                                                       AuthEventType.TOKEN_ONLY_FAIL],
                               time_window_seconds=900,
                               target=ConditionalAccessTarget.USER,
                               priority=2)
        policy.save()

        reloaded = ConditionalAccessPolicy.query.filter_by(name="Multi counter policy").one()
        self.assertEqual([AuthEventType.PASSWORD_FAIL, AuthEventType.MFA_FAIL, AuthEventType.TOKEN_ONLY_FAIL],
                         reloaded.counter_types_to_track)
        reloaded.delete()

    def test_04_conditions_round_trip_and_cascade(self):
        # A policy carries its applicability conditions as child rows, the JSON value
        # holding the list the set-membership operators compare against.
        policy = ConditionalAccessPolicy(name="Realm scoped policy",
                               counter_types_to_track=[AuthEventType.MFA_FAIL],
                               time_window_seconds=600,
                               target=ConditionalAccessTarget.USER,
                               priority=3,
                               conditions=[
                                   ConditionalAccessPolicyCondition(condition_type="USER_REALM", operator="IN",
                                                          value=["sales", "support"]),
                                   ConditionalAccessPolicyCondition(condition_type="USER_ROLE", operator="NOT_IN",
                                                          value=["admin-internal"]),
                               ])
        policy_id = policy.save()

        reloaded = ConditionalAccessPolicy.query.filter_by(name="Realm scoped policy").one()
        self.assertEqual(2, len(reloaded.conditions))
        realm_condition, role_condition = reloaded.conditions
        self.assertEqual("USER_REALM", realm_condition.condition_type)
        self.assertEqual("IN", realm_condition.operator)
        self.assertListEqual(["sales", "support"], realm_condition.value)
        self.assertEqual("NOT_IN", role_condition.operator)
        self.assertEqual(policy_id, realm_condition.policy.id)

        # Deleting the policy takes its conditions with it.
        reloaded.delete()
        self.assertEqual([], ConditionalAccessPolicyCondition.query.filter_by(policy_id=policy_id).all())

    def test_05_condition_is_unique_per_type(self):
        # Conditions are ANDed: two of the same type on one policy would only narrow to a contradiction, so the
        # (policy_id, condition_type) constraint rejects them (every other required column here is already filled in).
        policy = ConditionalAccessPolicy(name="Duplicate condition policy",
                               counter_types_to_track=[AuthEventType.MFA_FAIL],
                               time_window_seconds=600,
                               target=ConditionalAccessTarget.USER,
                               priority=4,
                               conditions=[
                                   ConditionalAccessPolicyCondition(condition_type="USER_REALM", operator="IN",
                                                          value=["sales"]),
                                   ConditionalAccessPolicyCondition(condition_type="USER_REALM", operator="NOT_IN",
                                                          value=["support"]),
                               ])
        db.session.add(policy)
        self.assertRaises(IntegrityError, db.session.commit)
        db.session.rollback()


class ConditionalAccessOutcomeTestCase(MyTestCase):
    """
    The conditional-access outcome table: the history of what the engine did, one row per executed action, hanging off
    the authentication_log row of the request that caused it.
    """

    def tearDown(self):
        # Children first: nothing cascades on SQLite.
        db.session.rollback()
        db.session.query(ConditionalAccessOutcome).delete()
        db.session.query(AuthenticationLogToken).delete()
        db.session.query(AuthenticationLogReason).delete()
        db.session.query(AuthenticationLog).delete()
        db.session.commit()
        super().tearDown()

    def _authentication_log_row(self, event_type: str = AuthEventType.PASSWORD_FAIL) -> int:
        """Write a parent authentication_log row and return its id."""
        entry = AuthenticationLog(event_type=str(event_type), username="cornelius", realm="realm1",
                                  resolver="resolver1", uid="1000", source_ip="10.0.0.1")
        return entry.save()

    def _make_outcome(self, auth_log_id: int, **overrides: Any) -> ConditionalAccessOutcome:
        """An outcome carrying everything the engine always knows, so a test only states what it is about."""
        fields = {"auth_log_id": auth_log_id, "action_type": "LOCK_USER",
                  "policy_name": "Brute Force PIN Lock", "threshold": 5, "event_count": 6}
        return ConditionalAccessOutcome(**{**fields, **overrides})

    def _store(self, outcome: ConditionalAccessOutcome) -> int:
        """
        Store an outcome and return its id. Spelled out rather than ``outcome.save()``: this model deliberately has no
        MethodsMixin, because production writes must go on the conditional-access session (see record_outcomes).
        """
        db.session.add(outcome)
        db.session.commit()
        return outcome.id

    def test_01_minimal_outcome_and_defaults(self):
        auth_log_id = self._authentication_log_row()
        outcome_id = self._store(self._make_outcome(auth_log_id))
        self.assertGreaterEqual(outcome_id, 1)

        outcome = ConditionalAccessOutcome.query.filter_by(id=outcome_id).one()
        self.assertEqual(auth_log_id, outcome.auth_log_id)
        self.assertEqual("LOCK_USER", outcome.action_type)
        # An enforced action unless flagged otherwise.
        self.assertFalse(outcome.dry_run)
        # The only two columns that may be empty: an unnamed stage, and an action with nothing of its own to record.
        self.assertIsNone(outcome.stage_name)
        self.assertIsNone(outcome.info)


    def test_02_full_outcome_round_trip_and_to_dict(self):
        auth_log_id = self._authentication_log_row()
        info = {"expires_at": "2026-08-07T12:34:56+00:00"}
        outcome_id = self._store(self._make_outcome(auth_log_id, dry_run=True, stage_name="Second strike", info=info))

        outcome = ConditionalAccessOutcome.query.filter_by(id=outcome_id).one()
        self.assertTrue(outcome.dry_run)
        self.assertEqual("Brute Force PIN Lock", outcome.policy_name)
        self.assertEqual("Second strike", outcome.stage_name)
        self.assertEqual(5, outcome.threshold)
        self.assertEqual(6, outcome.event_count)
        # The action-specific bag round-trips as the dict it was given.
        self.assertEqual(info, outcome.info)

        outcome_dict = outcome.to_dict()
        self.assertEqual(info, outcome_dict["info"])
        # Every column is emitted; what to display is the view's decision. There is no timestamp of its own - the
        # authentication-log entry this is nested under carries it.
        self.assertSetEqual(set(ConditionalAccessOutcome.__table__.columns.keys()), set(outcome_dict))
        self.assertNotIn("timestamp", outcome_dict)

    def test_03_an_action_with_nothing_to_record_has_no_info(self):
        # EMAIL_* / DENY create no restriction, and a permanent lock has no expiry, so there is nothing
        # action-specific to store: the column stays NULL rather than holding an empty dict.
        auth_log_id = self._authentication_log_row()
        outcome = self._make_outcome(auth_log_id, action_type="EMAIL_ADMIN")
        self._store(outcome)

        self.assertIsNone(outcome.info)
        self.assertIsNone(outcome.to_dict()["info"])


    def test_04_schema_contract(self):
        table = ConditionalAccessOutcome.__table__
        # The parent link is mandatory: an outcome without the request that caused it is not meaningful, and the
        # subject columns this table does not carry are only reachable through it.
        self.assertFalse(table.c.auth_log_id.nullable)
        foreign_keys = list(table.c.auth_log_id.foreign_keys)
        self.assertEqual(1, len(foreign_keys))
        self.assertEqual("authentication_log.id", foreign_keys[0].target_fullname)
        # The history of a request dies with the request. Only MySQL/MariaDB and PostgreSQL enforce this; the lib
        # delete paths remove the child rows explicitly so SQLite behaves the same.
        self.assertEqual("CASCADE", foreign_keys[0].ondelete)
        # The policy is identified by name only. An outcome must survive the deletion of its policy, and an id could not
        # be trusted afterwards: SQLite and MySQL/MariaDB can hand a deleted policy's id to the next one.
        self.assertNotIn("policy_id", table.c)
        # Two indexes, each backing a query the feature makes: the batched fetch by parent (which the delete paths use
        # too), and the action-first history.
        self.assertSetEqual({"ix_ca_outcome_authlog", "ix_ca_outcome_action"},
                            {index.name for index in table.indexes})
        # The subject and the time live on the parent row and are deliberately not repeated here; there is no stage id
        # because update_conditional_access_policy replaces a policy's stages, so the threshold identifies the stage.
        self.assertSetEqual({"id", "auth_log_id", "action_type", "dry_run", "policy_name",
                             "threshold", "event_count", "stage_name", "info"},
                            set(table.columns.keys()))
        # Everything a triggered stage knows is mandatory; only an unnamed stage and an action with nothing of its own
        # to record may be empty.
        self.assertSetEqual({"stage_name", "info"},
                            {name for name, column in table.columns.items() if column.nullable})

    def test_05_mandatory_columns_are_enforced_by_the_database(self):
        # The NOT NULL constraints are the contract, not just a docstring: a half-described outcome must not be
        # storable. event_count stands in for the four mandatory policy fields.
        auth_log_id = self._authentication_log_row()
        incomplete = self._make_outcome(auth_log_id)
        incomplete.event_count = None
        db.session.add(incomplete)
        self.assertRaises(IntegrityError, db.session.commit)
        db.session.rollback()

        self.assertEqual([], ConditionalAccessOutcome.query.filter_by(auth_log_id=auth_log_id).all())
