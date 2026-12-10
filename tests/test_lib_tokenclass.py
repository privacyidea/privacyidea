"""
This test file tests the lib.tokenclass

The lib.tokenclass depends on the DB model and lib.user
"""
import threading
import time
from datetime import datetime, timezone, timedelta

import responses
from dateutil.tz import tzlocal
from mock import mock
from sqlalchemy import select

import privacyidea
from privacyidea.lib.challenge import get_challenges
from privacyidea.lib.config import set_privacyidea_config, get_token_class_dict
from privacyidea.lib.container import init_container, add_token_to_container
from privacyidea.lib.crypto import geturandom
from privacyidea.lib.error import TokenAdminError, ParameterError, PolicyError
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.realm import (set_realm)
from privacyidea.lib.resolver import save_resolver
from privacyidea.lib.challenge_types import ChallengeSession
from privacyidea.lib.token import init_token, assign_tokengroup, remove_token, get_one_token
from privacyidea.lib.tokenclass import (TokenClass, DATE_FORMAT, AUTH_DATE_FORMAT, lock_token_row)
from privacyidea.lib.tokens.questionnairetoken import QuestionnaireTokenClass
from privacyidea.lib.tokens.radiustoken import RadiusTokenClass
from privacyidea.lib.tokens.totptoken import TotpTokenClass
from privacyidea.lib.tokengroup import set_tokengroup
from privacyidea.lib.user import (User)
from privacyidea.lib.utils import hexlify_and_unicode, text_column_equals, to_unicode
from privacyidea.models import (Token,
                                Config,
                                Challenge, Realm, TokenOwner, db, TokenRealm, Tokengroup, TokenTokengroup, TokenInfo,
                                TokenContainer, TokenContainerToken)
from .base import MyTestCase, FakeFlaskG, run_in_parallel

PWFILE = "tests/testdata/passwords"


class TokenBaseTestCase(MyTestCase):
    '''
    Test the token on the database level
    '''
    resolvername1 = "resolver1"
    resolvername2 = "Resolver2"
    resolvername3 = "reso3"
    realm1 = "realm1"
    realm2 = "realm2"
    serial1 = "SE123456"
    serial2 = "SE222222"

    # add_user, get_user, reset, set_user_identifiers

    def test_00_create_user_realm(self):
        self.setUp_user_realms()
        user = User(login="root",
                    realm=self.realm1,
                    resolver=self.resolvername1)

        user_str = "{0!s}".format(user)
        self.assertTrue(user_str == "<root.resolver1@realm1>", user_str)

        self.assertFalse(user.is_empty())
        self.assertTrue(User().is_empty())

        user_repr = "{0!r}".format(user)
        expected = "User(login='root', realm='realm1', resolver='resolver1')"
        self.assertTrue(user_repr == expected, user_repr)

    def test_01_create_token(self):
        db_token = Token(self.serial1, tokentype="unknown")
        db_token.save()
        token = TokenClass(db_token)
        self.assertTrue(token.token.serial == self.serial1, token)
        self.assertTrue(token.token.tokentype == "unknown", token.token)
        self.assertTrue(token.type == "unknown", token)

        token.set_type("newtype")
        self.assertTrue(token.token.tokentype == "newtype", token.token)
        self.assertTrue(token.type == "newtype", token)
        self.assertTrue(token.get_type() == "newtype", token)

        self.assertTrue(token.get_class_prefix() == "UNK", token)
        self.assertTrue(token.get_class_type() is None, token)
        token.save()

        info = token.get_class_info()
        self.assertTrue(info == {}, "{0!s}".format(info))

    def test_02_set_user(self):
        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)
        self.assertTrue(token.token.tokentype == "newtype",
                        token.token.tokentype)
        self.assertTrue(token.type == "newtype", token.type)

        token.add_user(User(login="cornelius", realm=self.realm1))

        user_object = token.user
        self.assertTrue(user_object.login == "cornelius", user_object)
        self.assertTrue(user_object.resolver == self.resolvername1, user_object)
        assignment_date = token.get_tokeninfo("assignment_date")
        self.assertTrue(assignment_date, assignment_date)
        current_date = datetime.now(timezone.utc)
        delta = current_date - datetime.fromisoformat(assignment_date)
        self.assertTrue(delta.total_seconds() < 10, delta)

    def test_03_reset_failcounter(self):
        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)
        token.token.failcount = 10
        token.reset()
        self.assertTrue(token.token.failcount == 0,
                        token.token.failcount)

    def test_04_base_methods(self):
        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)
        self.assertTrue(token.check_otp("123456", 1, 10) == -1)
        self.assertTrue(token.get_otp() == (-2, 0, 0, 0))
        res = token.get_multi_otp()
        self.assertTrue(res[0] is False, res)

        c = token.create_challenge("transactionid")
        self.assertTrue(c[0], c)
        self.assertTrue("transactionid" in c[2], c)

        c = token.create_challenge()
        self.assertTrue(c[0], c)

        transaction_id = c[2]
        self.assertEqual(len(transaction_id), 20)
        # Now we create the challenge with the same transaction_id for
        # another token.
        db_token2 = Token(self.serial2, tokentype="spass")
        db_token2.save()
        token2 = TokenClass(db_token2)
        c = token2.create_challenge(transaction_id)
        self.assertEqual(c[2], transaction_id)

        # Now there should be two entries with the same transaction_id
        r = get_challenges(transaction_id=transaction_id)
        self.assertEqual(len(r), 2)

        # set the description
        token.set_description("something new")
        self.assertTrue(token.token.description == "something new",
                        token.token)

        # set defaults
        token.set_defaults()
        self.assertTrue(token.token.otplen == 6)
        self.assertTrue(token.token.sync_window == 1000)

        token.resync("1234", "3456")

        token.token.count_window = 17
        self.assertTrue(token.get_otp_count_window() == 17)

        token.token.count = 18
        self.assertTrue(token.get_otp_count() == 18)

        token.token.active = False
        self.assertTrue(token.is_active() is False)

        token.token.failcount = 7
        self.assertTrue(token.get_failcount() == 7)
        token.set_failcount(8)
        self.assertTrue(token.token.failcount == 8)

        token.token.maxfail = 12
        self.assertTrue(token.get_max_failcount() == 12)

        # Set token to be active
        token.token.active = True
        # Set failcounter high
        token.token.failcount = 13
        r = token.is_fit_for_challenge([])
        self.assertFalse(r)
        # reset failcount
        token.token.failcount = 8

        self.assertTrue(token.get_user_id() == token.token.first_owner.user_id)

        self.assertTrue(token.get_serial() == "SE123456", token.token.serial)
        self.assertTrue(token.get_tokentype() == "newtype",
                        token.token.tokentype)

        token.set_so_pin("sopin")
        token.set_user_pin("userpin")
        token.set_otpkey("123456")
        token.set_otplen(8)
        token.set_otp_count(1000)
        self.assertTrue(len(token.token.so_pin) == 32,
                        token.token.so_pin)
        self.assertTrue(len(token.token.user_pin) == 32,
                        token.token.user_pin)
        self.assertTrue(len(token.token.key_enc) == 32,
                        token.token.key_enc)
        self.assertTrue(token.get_otplen() == 8)
        self.assertTrue(token.token.count == 1000,
                        token.token.count)

        token.set_maxfail(1000)
        self.assertTrue(token.token.maxfail == 1000)

        token.set_count_window(52)
        self.assertTrue(token.get_count_window() == 52)

        token.set_sync_window(53)
        self.assertTrue(token.get_sync_window() == 53)
        # since we need this token later, we need to persist its data to the db
        token.save()

    def test_06_set_pin(self):
        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)
        token.set_pin("hallo")
        (ph1, pseed) = token.get_pin_hash_seed()
        # check the database
        token.set_pin("blubber")
        ph2 = token.token.pin_hash
        self.assertTrue(ph1 != ph2)
        token.set_pin_hash_seed(ph1, pseed)

    def test_07_enable(self):
        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)
        token.enable(False)
        self.assertTrue(token.token.active is False)
        token.enable()
        self.assertTrue(token.token.active)

    def test_05_get_set_realms(self):
        self.setUp_user_realm2()
        token = init_token({"type": "hotp"})
        realms = token.get_realms()
        self.assertEqual(0, len(realms), realms)

        # set multiple realms
        token.set_realms([self.realm1, self.realm2])
        realms = token.get_realms()
        self.assertSetEqual({self.realm1, self.realm2}, set(realms))

        # Set one existing realm removes the remaining ones
        with mock.patch("logging.Logger.debug") as mock_log:
            token.set_realms([self.realm1])
            realms = token.get_realms()
            self.assertSetEqual({self.realm1}, set(realms))
            mock_log.assert_any_call(f"Remove realm {self.realm2} from token {token.get_serial()} due to setting "
                                     f"new realms ({self.realm1}).")

        # Add realm keeps existing realms
        token.set_realms([self.realm2], add=True)
        realms = token.get_realms()
        self.assertSetEqual({self.realm1, self.realm2}, set(realms))

        # Set empty list removes all realms
        token.set_realms([self.realm1])
        with mock.patch("logging.Logger.debug") as mock_log:
            token.set_realms([])
            realms = token.get_realms()
            self.assertTrue(len(realms) == 0, realms)
            mock_log.assert_any_call(f"Remove realm {self.realm1} from token {token.get_serial()} due to setting new "
                                     "realms ().")

        # Set new realm keeps the users realm anyway
        token.add_user(User("hans", self.realm1))
        self.assertSetEqual({self.realm1}, set(token.get_realms()))
        with mock.patch("logging.Logger.info") as mock_log:
            token.set_realms([self.realm2])
            self.assertEqual({self.realm2, self.realm1}, set(token.get_realms()))
            mock_log.assert_any_call(f"The realms ({self.realm1}) of assigned users cannot be removed from the token "
                                     f"{token.get_serial()}.")

        # Set non-existing realm
        with mock.patch("logging.Logger.warning") as mock_log:
            token.set_realms(["random"])
            self.assertEqual({self.realm1}, set(token.get_realms()))
            mock_log.assert_any_call(f"Realm random does not exist. Cannot add it to token {token.get_serial()}.")

        token.delete_token()

    def test_99_delete_token(self):
        # Clear token db
        db_tokens = db.session.scalars(select(Token)).unique().all()
        for db_token in db_tokens:
            token = TokenClass(db_token)
            token.delete_token()

        token = init_token({"type": "hotp", "serial": self.serial1})
        # set relationships
        self.setUp_user_realms()
        user = User("hans", self.realm1)
        token.add_user(user)
        token.set_tokeninfo({"key": "value"})
        Challenge(serial=self.serial1)
        db.session.commit()
        set_tokengroup("group")
        assign_tokengroup(self.serial1, "group")
        container_serial = init_container({"type": "generic"})["container_serial"]
        add_token_to_container(container_serial, self.serial1)

        token.delete_token()

        token = db.session.scalar(select(Token).where(Token.serial == self.serial1))
        self.assertIsNone(token, "Token was not deleted.")

        # Check relationships are deleted
        realm = db.session.scalar(select(Realm).where(Realm.name == self.realm1))
        self.assertIsNotNone(realm, "Realm was deleted.")
        owner = db.session.scalar(
            select(TokenOwner).where(TokenOwner.realm_id == realm.id, TokenOwner.resolver == user.resolver,
                                     TokenOwner.user_id == user.uid))
        self.assertIsNone(owner, "TokenOwner relationship was not deleted.")
        token_realm = db.session.scalar(select(TokenRealm).where(TokenRealm.realm_id == realm.id))
        self.assertIsNone(token_realm, "TokenRealm relationships were not deleted.")
        challenge = db.session.scalar(select(Challenge).where(Challenge.serial == self.serial1))
        self.assertIsNone(challenge, "Challenge was not deleted.")
        token_group = db.session.scalar(select(Tokengroup).where(Tokengroup.name == "group"))
        self.assertIsNotNone(token_group, "Tokengroup was deleted.")
        token_token_group = db.session.scalar(
            select(TokenTokengroup).where(TokenTokengroup.tokengroup_id == token_group.id))
        self.assertIsNone(token_token_group, "TokenTokengroup relationship was not deleted.")
        token_info = db.session.scalar(select(TokenInfo).where(TokenInfo.Key == "key",
                                                               text_column_equals(TokenInfo.Value, "value")))
        self.assertIsNone(token_info, "TokenInfo was not deleted.")
        container = db.session.scalar(select(TokenContainer).where(TokenContainer.serial == container_serial))
        self.assertIsNotNone(container, "TokenContainer was deleted.")
        token_container = db.session.scalar(
            select(TokenContainerToken).where(TokenContainerToken.container_id == container.id))
        self.assertIsNone(token_container, "TokenContainerToken was not deleted.")

    def test_08_info(self):
        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)
        token.set_hashlib("sha1")
        tinfo = token.token.get_info()
        self.assertTrue("hashlib" in tinfo, tinfo)

    def test_09_failcount(self):
        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)
        start = token.token.failcount
        end = token.inc_failcount()
        self.assertTrue(end == start + 1, (end, start))

    def test_10_get_hashlib(self):
        # check if functions are returned
        for hl in ["sha1", "md5", "sha256", "sha512",
                   "sha224", "sha384", "", None]:
            self.assertTrue(hasattr(TokenClass.get_hashlib(hl),
                                    '__call__'),
                            TokenClass.get_hashlib(hl))

    def test_11_tokeninfo(self):
        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)
        token.add_tokeninfo("key1", "value2")
        info1 = token.get_tokeninfo()
        self.assertTrue("key1" in info1, info1)
        token.add_tokeninfo("key2", "value3")
        info2 = token.get_tokeninfo()
        self.assertTrue("key2" in info2, info2)
        token.set_tokeninfo(info1)
        info2 = token.get_tokeninfo()
        self.assertTrue("key2" not in info2, info2)
        self.assertTrue(token.get_tokeninfo("key1") == "value2",
                        info2)

        # auth counter
        token.set_count_auth_success_max(200)
        token.set_count_auth_max(1000)
        token.set_count_auth_success(100)
        token.inc_count_auth_success()
        token.set_count_auth(200)
        token.inc_count_auth()
        self.assertTrue(token.get_count_auth_success_max() == 200)
        self.assertTrue(token.get_count_auth_success() == 101)
        self.assertTrue(token.get_count_auth_max() == 1000)
        self.assertTrue(token.get_count_auth() == 201)

        self.assertTrue(token.check_auth_counter())
        token.set_count_auth_max(10)
        self.assertFalse(token.check_auth_counter())
        token.set_count_auth_max(1000)
        token.set_count_auth_success_max(10)
        self.assertFalse(token.check_auth_counter())

        # set the max counter to 0 means authentication is allowed
        # 0 is unlimited
        token.set_count_auth_max(0)
        token.set_count_auth_success_max(0)
        self.assertEqual(token.check_auth_counter(), True)

        # handle validity end date
        token.set_validity_period_end("2014-12-30T16:00+0400")
        end = token.get_validity_period_end()
        self.assertTrue(end == "2014-12-30T16:00+0400", end)
        self.assertRaises(TokenAdminError,
                          token.set_validity_period_end, "wrong date")
        # handle validity start date
        token.set_validity_period_start("2014-12-30T16:00+0400")
        start = token.get_validity_period_start()
        self.assertTrue(start == "2014-12-30T16:00+0400", start)
        self.assertRaises(TokenAdminError,
                          token.set_validity_period_start, "wrong date")

        self.assertFalse(token.check_validity_period())
        # delete the validity period end by passing an empty string
        token.set_validity_period_end('')
        end = token.get_validity_period_end()
        self.assertTrue(end == "", end)
        self.assertTrue(token.check_validity_period())

        # try the same for the validity period start
        start_date_5d = datetime.now(tzlocal()) + timedelta(5)
        token.set_validity_period_start(start_date_5d.strftime(DATE_FORMAT))
        self.assertFalse(token.check_validity_period())
        token.set_validity_period_start('')
        self.assertTrue(token.check_validity_period())

        token.set_validity_period_end("2015-05-22T22:00:00.000Z")
        end = token.get_validity_period_end()
        self.assertEqual(end, "2015-05-22T22:00+0000")

        token.set_validity_period_start("2015-05-22T22:00:00.000Z")
        start = token.get_validity_period_start()
        self.assertEqual(start, "2015-05-22T22:00+0000")

        # check validity period
        # +5 days
        end_date = datetime.now(tzlocal()) + timedelta(5)
        end = end_date.strftime(DATE_FORMAT)
        token.set_validity_period_end(end)
        # - 5 days
        start_date = datetime.now(tzlocal()) - timedelta(5)
        start = start_date.strftime(DATE_FORMAT)
        token.set_validity_period_start(start)
        self.assertTrue(token.check_validity_period())

        # check before start date
        # +5 days
        end_date = datetime.now(tzlocal()) + timedelta(5)
        end = end_date.strftime(DATE_FORMAT)
        token.set_validity_period_end(end)
        # + 2 days
        start_date = datetime.now(tzlocal()) + timedelta(2)
        start = start_date.strftime(DATE_FORMAT)
        token.set_validity_period_start(start)
        self.assertFalse(token.check_validity_period())

        # check after enddate
        # -1 day
        end_date = datetime.now(tzlocal()) - timedelta(1)
        end = end_date.strftime(DATE_FORMAT)
        token.set_validity_period_end(end)
        # - 10 days
        start_date = datetime.now(tzlocal()) - timedelta(10)
        start = start_date.strftime(DATE_FORMAT)
        token.set_validity_period_start(start)
        self.assertFalse(token.check_validity_period())

    def test_11_old_validity_time(self):
        old_time_1 = "11/04/17 22:00"  # April 4th
        old_time_2 = "24/04/17 22:00"  # April 24th
        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)
        token.write_tokeninfo("validity_period_start", old_time_1)
        token.write_tokeninfo("validity_period_end", old_time_2)
        info = token.get_tokeninfo()
        self.assertEqual(info.get("validity_period_start"), old_time_1)
        self.assertEqual(info.get("validity_period_end"), old_time_2)
        e = token.get_validity_period_end()
        self.assertTrue(e.startswith("2017-04-24T22:00"), e)
        s = token.get_validity_period_start()
        self.assertTrue(s.startswith("2017-04-11T22:00"), s)

        # old date format has problems with check_validity_date
        start_date = datetime.now() - timedelta(days=15)
        end_date = datetime.now() + timedelta(days=15)
        start = start_date.strftime("%d/%m/%Y")
        end = end_date.strftime("%d/%m/%Y")
        # Need to write the old format to the database
        token.write_tokeninfo("validity_period_start", start)
        token.write_tokeninfo("validity_period_end", end)
        r = token.check_validity_period()
        self.assertTrue(r)

    def test_11_tokeninfo_with_type(self):
        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)
        token.add_tokeninfo("radius.secret", "secret", value_type="password")
        info1 = token.get_tokeninfo()
        self.assertIn("radius.secret", info1, info1)
        self.assertIn("radius.secret.type", info1, info1)
        # We get the encrypted value
        self.assertEqual(65, len(info1.get("radius.secret")), info1)
        # Now we get the tokenvalues, decrypted
        info2 = token.get_tokeninfo(decrypted=True)
        # and we can see the plain text value
        self.assertEqual("secret", info2.get("radius.secret"), info2)
        self.assertEqual("password", info2.get("radius.secret.type"), info2)

        info = token.get_tokeninfo("radius.secret")
        self.assertEqual(info, "secret", info)

    def test_11_tokeninfo_encrypt(self):
        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)

        token.add_tokeninfo("radius.secret", "topSecret",
                            value_type="password")
        info1 = token.get_tokeninfo()
        self.assertTrue("radius.secret" in info1, info1)
        self.assertTrue("radius.secret.type" in info1, info1)
        # get_tokeninfo without parameters does not decrypt!
        self.assertNotEqual(info1.get("radius.secret"), "topSecret",
                            info1.get("radius.secret"))

        # get_tokeninfo with parameter does decrypt!
        info = token.get_tokeninfo("radius.secret")
        self.assertEqual(info, "topSecret", info)

        # The same with set_tokeninfo
        token.set_tokeninfo({"radius.secret": "otherSecret",
                             "radius.secret.type": "password"})
        info1 = token.get_tokeninfo()
        self.assertIn("radius.secret", info1, info1)
        self.assertIn("radius.secret.type", info1, info1)
        # get_tokeninfo without parameters does not decrypt!
        self.assertNotEqual(info1.get("radius.secret"), "otherSecret",
                            info1)

        # get_tokeninfo with parameter does decrypt!
        info = token.get_tokeninfo("radius.secret")
        self.assertEqual(info, "otherSecret", info)

    def test_11_tokeninfo_type_is_kept_on_overwrite(self):
        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)

        token.add_tokeninfo("radius.secret", "firstSecret", value_type="password")
        # A caller that does not know about the type of the key overwrites only the value. The entry stays
        # encrypted, so the value is not readable from the raw token info and decrypts to the new plaintext.
        token.add_tokeninfo("radius.secret", "secondSecret")

        raw_info = token.get_tokeninfo()
        self.assertEqual("password", raw_info.get("radius.secret.type"), raw_info)
        self.assertNotEqual("secondSecret", raw_info.get("radius.secret"), raw_info)
        self.assertEqual("secondSecret", token.get_tokeninfo("radius.secret"))

        # A key that has no type keeps having none
        token.add_tokeninfo("plainkey", "one")
        token.add_tokeninfo("plainkey", "two")
        raw_info = token.get_tokeninfo()
        self.assertNotIn("plainkey.type", raw_info, raw_info)
        self.assertEqual("two", raw_info.get("plainkey"), raw_info)

    def test_11_tokeninfo_overwrite_saves_the_string_of_the_value(self):
        """
        A value that is not a string is saved as its string. An entry that is overwritten saves the same string as
        a new entry, so that for example True is saved as "True" on every database engine.
        """
        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)
        for value, expected_value in ((True, "True"), (False, "False"), (5, "5"), (b"bytes", "bytes")):
            with self.subTest(value=value):
                token.add_tokeninfo_dict({"converted_key": value})
                self.assertEqual(expected_value, token.get_tokeninfo("converted_key"))
                token.add_tokeninfo_dict({"converted_key": value})
                db.session.expire_all()
                self.assertEqual(expected_value, token.get_tokeninfo("converted_key"))
        token.remove_tokeninfo("converted_key")

    def test_11_remove_tokeninfo_keys(self):
        """
        remove_tokeninfo_keys deletes only the given keys of the token. Without commit, a rollback keeps the entries.
        An empty list deletes nothing.
        """
        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)
        token.add_tokeninfo_dict({"remove_key_1": "1", "remove_key_2": "2", "keep_key": "3"})

        token.remove_tokeninfo_keys(["remove_key_1", "remove_key_2", "missing_key"], commit_db_session=False)
        db.session.rollback()
        self.assertEqual("1", token.get_tokeninfo("remove_key_1"))
        self.assertEqual("2", token.get_tokeninfo("remove_key_2"))

        token.remove_tokeninfo_keys([])
        self.assertEqual("1", token.get_tokeninfo("remove_key_1"))

        token.remove_tokeninfo_keys(["remove_key_1", "remove_key_2", "missing_key"])
        db.session.rollback()
        self.assertIsNone(token.get_tokeninfo("remove_key_1"))
        self.assertIsNone(token.get_tokeninfo("remove_key_2"))
        self.assertEqual("3", token.get_tokeninfo("keep_key"))
        token.remove_tokeninfo("keep_key")

    def test_11_tokeninfo_type_suffix_is_reserved(self):
        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)

        # The ".type" entries of the token info are synthesized from the Type column, a stored key of that name
        # would shadow them and make the value be read with the wrong type.
        self.assertRaises(ParameterError, token.add_tokeninfo, "somekey.type", "password")

        token.add_tokeninfo("somekey", "somevalue")
        raw_info = token.get_tokeninfo()
        self.assertNotIn("somekey.type", raw_info, raw_info)
        self.assertEqual("somevalue", token.get_tokeninfo("somekey"))

    # Token info keys the server writes that are deliberately not owned by a token class. Each one is a switch
    # an administrator sets on a single token, so it stays free-form and can be written through the token info
    # endpoints. A new key must be classified rather than silently end up on either side, which is what the
    # test below enforces.
    FREE_FORM_WRITTEN_KEYS = frozenset()

    # Token info keys that are declared although the running server never writes them, with the reason:
    #   original_tokentype, original_active, deprecated_in: a database migration writes them when it retires a
    #     token type and reads them back when it is reverted, so an administrator must not be able to rewrite
    #     the recorded origin of a token. Note that the scan below skips the migrations, so a key that only a
    #     migration writes has to be listed here.
    #   privatekey, pkcs12_password: a certificate token enrolled before the private key stopped being stored
    #     in the token info can still carry them, and they are read to keep such a token working. They are the
    #     private key of the token and the password of its container, so they are not writable either.
    DECLARED_WITHOUT_A_WRITER = frozenset({"original_tokentype", "original_active", "deprecated_in",
                                           "privatekey", "pkcs12_password"})

    def test_11_every_tokeninfo_key_the_server_writes_is_declared(self):
        """
        A token info key the server writes itself belongs to a token class and must appear in some class'
        declaration, otherwise it stays writable through the generic token info endpoints. A key the server only
        ever reads is configuration an administrator sets, and must not be declared, otherwise there is no way
        left to set it.

        This walks the source of the whole package, collects the keys passed to the writers and to
        get_tokeninfo, and checks both directions. A key that is written and is meant to stay free-form has to
        be listed in FREE_FORM_WRITTEN_KEYS, so that adding one is a decision and not an oversight.

        Keys that are built at runtime (the questions of a questionnaire token, the TANs of a TAN token, the
        refill token of a FIDO2 token) cannot be read from the source and are covered by a declared prefix or by
        a class that overrides is_owned_tokeninfo_key.
        """
        import ast
        import importlib
        import pathlib

        writers = {"write_tokeninfo", "remove_tokeninfo", "add_tokeninfo", "delete_tokeninfo", "set_tokeninfo"}
        readers = {"get_tokeninfo"}
        package_root = pathlib.Path(privacyidea.__file__).parent

        declared_keys = set()
        declared_prefixes = set()
        for token_class in get_token_class_dict()[0].values():
            keys, prefixes = token_class._collect_tokeninfo_declaration("owned_tokeninfo_keys",
                                                                       "owned_tokeninfo_prefixes")
            declared_keys.update(keys)
            declared_prefixes.update(prefixes)

        def resolve(node: ast.expr, module_globals: dict, local_strings: dict) -> str | None:
            """Resolve a call argument to a string, if it is a literal or a constant reference."""
            if isinstance(node, ast.Constant):
                return node.value if isinstance(node.value, str) else None
            if isinstance(node, ast.Name):
                value = module_globals.get(node.id, local_strings.get(node.id))
                return value if isinstance(value, str) else None
            if isinstance(node, ast.Attribute):
                if isinstance(node.value, ast.Name):
                    if node.value.id == "self":
                        # A key held in a class attribute, e.g. self.EMAIL_ADDRESS_KEY
                        return local_strings.get(node.attr)
                    base = module_globals.get(node.value.id)
                    value = getattr(base, node.attr, None) if base is not None else None
                    return value if isinstance(value, str) else None
            return None

        def collect_module_strings(tree: ast.AST, module_globals: dict) -> tuple:
            """
            Return the names that hold a string literal, and the set of keys the module writes without naming
            them at the call site.

            A key reaches a writer through a name, a class attribute, a loop over a list of keys, or a dict
            that is built first and handed to add_tokeninfo_dict afterwards. None of those show the key at the
            call site, so they are collected separately. This over-approximates what is written, which is the
            safe direction: it can only make the check that a read-only key is not declared more forgiving,
            never wrong.
            """
            names, indirect = {}, set()
            takes_a_dict = any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                               and n.func.attr in ("add_tokeninfo_dict", "set_tokeninfo")
                               for n in ast.walk(tree))
            for node in ast.walk(tree):
                if isinstance(node, (ast.Assign, ast.AnnAssign)):
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                        for target in targets:
                            if isinstance(target, ast.Name):
                                names[target.id] = node.value.value
                            elif isinstance(target, ast.Attribute):
                                names[target.attr] = node.value.value
                if isinstance(node, ast.For):
                    # for key in ["a", "b"] and for key, default in [("a", 1), ("b", 2)]
                    elements = node.iter.elts if isinstance(node.iter, (ast.List, ast.Tuple)) else []
                    for element in elements:
                        candidates = element.elts if isinstance(element, ast.Tuple) else [element]
                        for candidate in candidates[:1]:
                            if isinstance(candidate, ast.Constant) and isinstance(candidate.value, str):
                                indirect.add(candidate.value)
                if takes_a_dict and isinstance(node, ast.Dict):
                    # The dict is written as a whole, so every key of it is written
                    for key in node.keys:
                        resolved = resolve(key, module_globals, {}) if key is not None else None
                        if resolved:
                            indirect.add(resolved)
            return names, indirect

        # "written" holds the keys a writer is called with and names the call site, which is what the check
        # that every written key is declared reports. "possibly_written" additionally holds the keys that
        # reach a writer indirectly, which cannot be pinned to a call site and is only used to keep the check
        # that a read-only key is not declared from reporting a key that is in fact written.
        written, only_read, possibly_written = {}, {}, set()
        for source_path in sorted(package_root.rglob("*.py")):
            if "migrations" in source_path.parts:
                continue
            tree = ast.parse(source_path.read_text(encoding="utf-8"))
            module_name = ".".join(
                ("privacyidea",) + source_path.relative_to(package_root).with_suffix("").parts)
            try:
                module_globals = vars(importlib.import_module(module_name))
            except Exception:
                # A module that cannot be imported here contributes no resolvable keys
                module_globals = {}
            local_strings, indirect_writes = collect_module_strings(tree, module_globals)
            location = str(source_path.relative_to(package_root.parent))
            possibly_written.update(indirect_writes)
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                is_method_call = isinstance(node.func, ast.Attribute)
                name = node.func.attr if is_method_call else getattr(node.func, "id", None)
                if name not in writers | readers:
                    continue
                # The module level helpers in lib/token/attributes.py take the serial before the key
                key_index = 0 if is_method_call else 1
                if len(node.args) <= key_index:
                    continue
                key = resolve(node.args[key_index], module_globals, local_strings)
                if key is None:
                    continue
                bucket = written if name in writers else only_read
                bucket.setdefault(key, []).append(f"{location}:{node.lineno}")

        def is_declared(key: str) -> bool:
            return key in declared_keys or any(key.startswith(prefix) for prefix in declared_prefixes)

        # A key the server writes belongs to a token class, unless it is knowingly kept free-form
        undeclared = {key: locations[0] for key, locations in written.items()
                      if not is_declared(key) and key not in self.FREE_FORM_WRITTEN_KEYS}
        self.assertEqual({}, undeclared,
                         "Token info keys the server writes but no token class declares. Declare them, or add "
                         f"them to FREE_FORM_WRITTEN_KEYS if an administrator is meant to set them: {undeclared}")

        # A key the server only reads is set by an administrator, so declaring it would leave no way to set it.
        # A key covered by a declared prefix is exempt: a prefix stands for the keys of a namespace that are
        # generated at runtime and can therefore not be seen at a call site at all.
        wrongly_declared = {key: locations[0] for key, locations in only_read.items()
                            if key not in written
                            and key not in possibly_written
                            and key not in self.DECLARED_WITHOUT_A_WRITER
                            and key in declared_keys
                            and not any(key.startswith(prefix) for prefix in declared_prefixes)}
        self.assertEqual({}, wrongly_declared,
                         "Token info keys the server only reads but a token class declares, which leaves no "
                         f"way to set them: {wrongly_declared}")

    def test_11_owned_tokeninfo_key_lookup(self):
        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)

        # Declared on the base class, so every token class owns it
        self.assertTrue(token.is_owned_tokeninfo_key("tokenkind"))
        # Free-form metadata is not owned
        self.assertFalse(token.is_owned_tokeninfo_key("mynote"))

        # A class declares only its own keys, the effective set is the union over the hierarchy
        self.assertTrue(TotpTokenClass.is_owned_tokeninfo_key("timeStep"))
        self.assertTrue(TotpTokenClass.is_owned_tokeninfo_key("2step_difficulty"))
        self.assertTrue(TotpTokenClass.is_owned_tokeninfo_key("tokenkind"))
        self.assertFalse(TotpTokenClass.is_owned_tokeninfo_key("timeStep_of_something_else"))

        # A whole namespace can be declared as a prefix
        self.assertTrue(RadiusTokenClass.is_owned_tokeninfo_key("radius.server"))
        self.assertTrue(RadiusTokenClass.is_owned_tokeninfo_key("radius.anything_added_later"))
        self.assertFalse(TotpTokenClass.is_owned_tokeninfo_key("radius.server"))

        # A questionnaire token owns every key, its questions are the keys and are chosen at enrollment
        self.assertTrue(QuestionnaireTokenClass.is_owned_tokeninfo_key("What is your favourite colour?"))
        self.assertTrue(QuestionnaireTokenClass.is_owned_tokeninfo_key("mynote"))

    def test_11_owned_tokeninfo_keys_are_not_writable_from_a_request(self):
        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)
        token.write_tokeninfo("tokenkind", "software")

        # A generic write, the way the token info endpoints do it, cannot touch a key the token class owns,
        # neither to change it nor to remove it
        self.assertRaises(PolicyError, token.add_tokeninfo, "tokenkind", "hardware")
        self.assertRaises(PolicyError, token.delete_tokeninfo, "tokenkind")
        self.assertEqual("software", token.get_tokeninfo("tokenkind"))

        # Deleting the whole token info would take the owned keys with it
        self.assertRaises(PolicyError, token.delete_tokeninfo)
        self.assertEqual("software", token.get_tokeninfo("tokenkind"))

        # Server side code writes the same key through the writer
        token.write_tokeninfo("tokenkind", "hardware")
        self.assertEqual("hardware", token.get_tokeninfo("tokenkind"))

        # Free-form metadata stays writable and removable through the generic write
        token.add_tokeninfo("a note", "some text")
        self.assertEqual("some text", token.get_tokeninfo("a note"))
        token.delete_tokeninfo("a note")
        self.assertIsNone(token.get_tokeninfo("a note"))

    def test_11_a_refill_token_can_be_deleted_but_not_changed(self):
        # The offline machine application supports HOTP, WebAuthn and passkey tokens, so only those carry a
        # refill token. An HOTP token has one entry, a FIDO2 token one per machine it is offline on.
        hotp_token = init_token({"serial": "REFILL001", "type": "hotp", "genkey": 1})
        hotp_token.write_tokeninfo("refilltoken", "theRefillToken")
        hotp_token.write_tokeninfo("offline_counter", "100")

        # The value of a refill token is issued by the server, so a request cannot set it
        self.assertRaises(PolicyError, hotp_token.add_tokeninfo, "refilltoken", "chosenValue")
        self.assertEqual("theRefillToken", hotp_token.get_tokeninfo("refilltoken"))

        # Removing it only takes the refill capability away, which an administrator may do
        hotp_token.delete_tokeninfo("refilltoken")
        self.assertIsNone(hotp_token.get_tokeninfo("refilltoken"))

        # Every other owned key stays undeletable
        self.assertRaises(PolicyError, hotp_token.delete_tokeninfo, "offline_counter")

        passkey_token = init_token({"serial": "REFILL002", "type": "passkey"})
        passkey_token.write_tokeninfo("refilltoken_somemachine", "theOtherRefillToken")
        self.assertRaises(PolicyError, passkey_token.add_tokeninfo, "refilltoken_somemachine", "chosen")
        passkey_token.delete_tokeninfo("refilltoken_somemachine")
        self.assertIsNone(passkey_token.get_tokeninfo("refilltoken_somemachine"))

        # A token type that cannot be offline has no refill token, so the key is free-form there
        spass_token = init_token({"serial": "REFILL003", "type": "spass"})
        spass_token.add_tokeninfo("refilltoken", "just a note")
        self.assertEqual("just a note", spass_token.get_tokeninfo("refilltoken"))

        for serial in ("REFILL001", "REFILL002", "REFILL003"):
            remove_token(serial)

    def test_12_inc_otp_counter(self):
        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)

        token.set_otp_count(10)
        self.assertTrue(token.token.count == 10, token.token.count)
        # increase counter by 1
        token.inc_otp_counter()
        self.assertTrue(token.token.count == 11, token.token.count)
        # increase counter to 21
        Config(Key="DefaultResetFailCount", Value=True).save()
        token.inc_otp_counter(counter=20)
        self.assertTrue(token.token.count == 21, token.token.count)

    def test_13_check_otp(self):
        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)
        self.assertTrue(token.check_otp_exist("123456") == -1)

    def test_14_split_pin_pass(self):
        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)

        token.token.otplen = 6
        # postpend pin
        from privacyidea.lib.config import set_prepend_pin
        set_prepend_pin(False)
        (_res, pin, value) = token.split_pin_pass("123456test")
        self.assertTrue(pin == "test", pin)
        self.assertTrue(value == "123456", value)
        # prepend pin
        set_prepend_pin(True)
        res, pin, value = token.split_pin_pass("test123456")
        self.assertTrue(pin == "test", pin)
        self.assertTrue(value == "123456", value)
        # too short
        res, pin, value = token.split_pin_pass("12345")
        self.assertFalse(res)
        self.assertEqual("12345", value)
        self.assertEqual("", pin)

    def test_15_check_pin(self):
        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)
        token.set_pin("test")
        self.assertTrue(token.check_pin("test"))
        self.assertFalse(token.check_pin("wrong pin"))

    def test_15_status_validation(self):
        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)
        token.status_validation_fail()
        token.status_validation_success()

    def test_16_init_detail(self):
        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)
        token.add_init_details("otpkey", hexlify_and_unicode("secretkey"))
        detail = token.get_init_detail()
        self.assertTrue("otpkey" in detail, detail)

        # but the otpkey must not be written to token.token.info (DB)
        self.assertTrue("otpkey" not in token.token.get_info(),
                        token.token.get_info())

        token.set_init_details({"detail1": "value1"})
        self.assertTrue("detail1" in token.get_init_details(),
                        token.get_init_details())

    def test_16_tokeninfo(self):
        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)
        token.set_tokeninfo({"something": "else"})
        ti = token.get_tokeninfo()
        self.assertTrue("something" in ti, ti)
        token.add_tokeninfo("nochwas", "Wert")
        ti = token.get_tokeninfo()
        self.assertTrue("something" in ti, ti)
        self.assertTrue("nochwas" in ti, ti)

    def test_17_update_token(self):
        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)
        # Failed update: genkey and otpkey used at the same time
        self.assertRaises(Exception,
                          token.update,
                          {"otpkey": "123456",
                           "genkey": "1"})

        token.update({"otpkey": "123456",
                      "pin": "654321",
                      "otplen": 6})
        self.assertTrue(token.check_pin("654321"))
        self.assertTrue(token.token.otplen == 6)

        # save pin encrypted
        token.update({"genkey": 1,
                      "pin": "secret",
                      "encryptpin": "true"})
        # check if the PIN is encrypted
        self.assertTrue(token.token.pin_hash.startswith("@@"),
                        token.token.pin_hash)

        # update token without otpkey
        token.update({"description": "test"})

    def test_18_challenges(self):
        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)
        transaction_id = "123456789"

        db_token.set_pin("test")
        # No challenge request, since we have the wrong pin
        req = token.is_challenge_request("testX", User(login="cornelius",
                                                       realm=self.realm1))
        self.assertFalse(req, req)
        # A challenge request, since we have the correct pin
        req = token.is_challenge_request("test",
                                         User(login="cornelius",
                                              realm=self.realm1))
        self.assertTrue(req, req)

        resp = token.is_challenge_response("test123456",
                                           User(login="cornelius",
                                                realm=self.realm1))
        self.assertFalse(resp, resp)

        # A the token has not DB entry in the challenges table, basically
        # "is_cahllenge_response"
        resp = token.is_challenge_response("test123456",
                                           User(login="cornelius",
                                                realm=self.realm1),
                                           options={"transaction_id": transaction_id})
        self.assertTrue(resp)
        # ... but is does not "has_db_challenge_response"
        resp = token.has_db_challenge_response("test123456",
                                               User(login="cornelius",
                                                    realm=self.realm1),
                                               options={"transaction_id": transaction_id})
        self.assertFalse(resp)

        # Create a challenge
        C = Challenge(serial=self.serial1, transaction_id=transaction_id, challenge="12")
        C.save()
        resp = token.is_challenge_response("test123456",
                                           User(login="cornelius",
                                                realm=self.realm1),
                                           options={"transaction_id": transaction_id})
        self.assertTrue(resp)

        # test if challenge is valid
        self.assertTrue(C.is_valid())

    def test_19_pin_otp_functions(self):
        db_token = Token.query.filter_by(serial=self.serial1).first()
        db_token.set_pin("test")
        token = TokenClass(db_token)
        self.assertTrue(db_token.otplen == 6, 6)
        (res, pin, otp) = token.split_pin_pass("test123456")
        self.assertTrue(pin == "test", pin)
        self.assertTrue(otp == "123456", otp)
        self.assertTrue(token.check_pin(pin), pin)
        self.assertTrue(token.check_otp("123456") == -1)

        res = token.authenticate("test123456")
        self.assertTrue(res == (True, -1, None), res)

    def test_20_check_challenge_response(self):
        db_token = Token.query.filter_by(serial=self.serial1).first()
        db_token.set_pin("test")
        token = TokenClass(db_token)
        r = token.check_challenge_response(user=None,
                                           passw="123454")
        # check that challenge does not match
        self.assertTrue(r == -1)

        # create a challenge and match the transaction_id
        c = Challenge(self.serial1, transaction_id="mytransaction",
                      challenge="Blah, what now?")
        # save challenge to the database
        c.save()
        r = token.check_challenge_response(user=None,
                                           passw="123454",
                                           options={"state": "mytransaction"})
        # The challenge matches, but the OTP does not match!
        self.assertTrue(r == -1, r)

        # test the challenge janitor
        c1 = Challenge(self.serial1, transaction_id="t1", validitytime=0)
        c1.save()
        c2 = Challenge(self.serial1, transaction_id="t2", validitytime=0)
        c2.save()
        c3 = Challenge(self.serial1, transaction_id="t3", validitytime=0)
        c3.save()
        c4 = Challenge(self.serial1, transaction_id="t4", validitytime=0)
        c4.save()
        # Delete potentiall expired challenges
        token.challenge_janitor()
        # Check, that the challenge does not exist anymore
        r = Challenge.query.filter(Challenge.transaction_id == "t1").count()
        self.assertTrue(r == 0, r)

    def test_21_get_token_data_as_dict(self):
        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)
        token_data = token.get_as_dict()

        self.assertIn("info", token_data, token_data)
        self.assertEqual(token_data.get("user_id"), "1000", token_data)
        self.assertEqual(token_data.get("tokentype"), "newtype", token_data)
        self.assertEqual(token_data.get("count_window"), 52, token_data)

    def test_22_store_tokeninfo_longer_than_2000_byte(self):
        data = "ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAACAQDJy0rLoxqc8SsY8DVAFi" \
               "jMsQyCvhBu4K40hdZOacXK4O6OgnacnSKN56MP6pzz2+4svzvDzwvkFsvf3" \
               "4pbsgDF67PPSCsimmjEQjf0UfamBKh0cl181CbPYsph3UTBOCgHh3FFDXBd" \
               "uPK4DQzEVQpmqe80h+lsvQ81qPYagbRW6fpd0uWn9H7a/qiLQZsiKLL07HGB" \
               "+NwWue4os0r9s4qxeG76K6QM7nZKyC0KRAz7CjAf+0X7YzCOu2pzyxVdj/" \
               "T+KArFcMmq8Vdz24mhcFFXTzU3wveas1A9rwamYWB+Spuohh/OrK3wDsrry" \
               "StKQv7yofgnPMsTdaL7XxyQVPCmh2jVl5ro9BPIjTXsre9EUxZYFVr3EIECR" \
               "DNWy3xEnUHk7Rzs734Rp6XxGSzcSLSju8/MBzUVe35iXfXDRcqTcoA0700pI" \
               "b1ANYrPUO8Up05v4EjIyBeU61b4ilJ3PNcEVld6FHwP3Z7F068ef4DXEC/d" \
               "7pibrp4Up61WYQIXV/utDt3NDg/Zf3iqoYcJNM/zIZx2j1kQQwqtnbGqxJM" \
               "rL6LtClmeWteR4420uZxafLE9AtAL4nnMPuubC87L0wJ88un9teza/N02K" \
               "JMHy01Yz3iJKt3Ou9eV6kqOei3kvLs5dXmriTHp6g9whtnN6/Liv9SzZPJ" \
               "Ts8YfThi34Wccrw== NetKnights GmbH"

        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)

        token.add_tokeninfo("sshkey", data, value_type="password")

        sshkey = token.get_tokeninfo("sshkey")
        self.assertEqual(sshkey, data, sshkey)

    def test_98_revoke(self):
        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)
        token.revoke()
        self.assertTrue(token.is_revoked())
        self.assertTrue(token.is_locked())
        self.assertTrue(token.token.active is False)
        # A revoked token can not be enabled anymore
        self.assertRaises(Exception, token.enable)

    def test_32_test_config(self):
        r = TokenClass.test_config()
        self.assertEqual(r[0], False)
        self.assertEqual(r[1], "Not implemented")

    def test_33_get_setting_type(self):
        r = TokenClass.get_setting_type("something")
        self.assertEqual(r, "")

    def test_34_get_default_settings(self):
        r = TokenClass.get_default_settings(FakeFlaskG(), {})
        self.assertEqual(r, {})

    def test_35_next_pin_change(self):
        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)
        token.set_next_pin_change("12d")
        r = token.get_tokeninfo("next_pin_change")
        self.assertLessEqual(datetime.strptime(r, DATE_FORMAT),
                             datetime.now(tzlocal()) + timedelta(days=12),
                             r)

        token.set_next_pin_change("12d", password=True)
        r = token.get_tokeninfo("next_password_change")
        self.assertLessEqual(datetime.strptime(r, DATE_FORMAT),
                             datetime.now(tzlocal()) + timedelta(days=12),
                             r)
        # The password must not be changed
        r = token.is_pin_change(password=True)
        self.assertFalse(r)

        datestring = "03/04/01 10:00"
        token.write_tokeninfo("next_pin_change", datestring)
        r = token.is_pin_change()
        self.assertTrue(r)

        # An interval that is not a number of days, or that no date can hold, removes the date and logs a warning.
        # An old date stays in no case.
        for interval in ("3m", "1y", "99999999999d"):
            for password in (False, True):
                with self.subTest(interval=interval, password=password):
                    key = "next_password_change" if password else "next_pin_change"
                    token.set_next_pin_change("-1d", password=password)
                    with self.assertLogs("privacyidea.lib.tokenclass", level="WARNING") as captured:
                        token.set_next_pin_change(interval, password=password)
                    self.assertIn("is not a number of days", captured.output[0])
                    self.assertIsNone(token.get_tokeninfo(key))

    def test_36_change_pin(self):
        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)
        # Set a pin change date that is already over.
        token.set_next_pin_change("-1d")
        # check that the pin needs to be changed
        r = token.is_pin_change()
        self.assertEqual(r, True)

    def test_37_is_orphaned(self):
        resolver = "orphreso"
        realm = "orphrealm"
        rid = save_resolver({"resolver": resolver,
                             "type": "passwdresolver",
                             "fileName": PWFILE})
        self.assertTrue(rid > 0, rid)
        (added, failed) = set_realm(realm, [{'name': resolver}])
        self.assertTrue(len(failed) == 0)
        self.assertTrue(len(added) == 1)

        # Assign token to user "cornelius" "realm1", "resolver1" "uid=1000
        token = init_token({"type": "spass", "serial": "orphaned"},
                           user=User(uid="1000", realm=realm, resolver=resolver))
        orph = token.is_orphaned()
        self.assertFalse(orph)
        # clean up token
        token.delete_token()

        # Assign a token to a user in a resolver. user_id does not exist
        token = init_token({"type": "spass", "serial": "orphaned"})
        TokenOwner(token_id=token.token.id,
                   user_id=872812, resolver=resolver,
                   realmname=realm).save()
        token.set_realms([realm])

        # testing for default exception
        orph = token.is_orphaned()
        self.assertTrue(orph)
        # clean up token
        token.delete_token()

        # Use HTTP resolver to generate an exception
        config = {
            "resolver": "http",
            "type": "httpresolver",
            'endpoint': 'http://localhost:8080/get-data',
            'method': responses.GET,
            'requestMapping': """{"id": "{userid}"}""",
            'responseMapping': """{"username": "{data.the_username}"}""",
            'hasSpecialErrorHandler': False}
        rid = save_resolver(config)
        self.assertGreater(rid, 0, rid)
        (added, failed) = set_realm("http-realm", [{'name': "http"}])
        self.assertTrue(len(failed) == 0)
        self.assertTrue(len(added) == 1)

        token = init_token({"type": "spass"})
        TokenOwner(token_id=token.token.id,
                   user_id=872812, resolver="http",
                   realmname="http-realm").save()
        token.set_realms(["http-realm"])

        # testing for exception_default=True
        orph = token.is_orphaned(orphaned_on_error=True)
        self.assertTrue(orph)
        # testing for exception_default=False
        orph = token.is_orphaned(orphaned_on_error=False)
        self.assertFalse(orph)

        # clean up token
        token.delete_token()

        # A token, with a realm, that does not exist anymore
        token = init_token({"type": "spass", "serial": "orphaned"})
        token.add_user(User(uid="1000", realm=realm, resolver=resolver))
        # delete the realm
        Realm.query.filter_by(name=realm).first().delete()
        orph = token.is_orphaned()
        self.assertTrue(orph)

        # clean up token
        token.delete_token()

        # A token whose owner belongs to a resolver that does not exist anymore is orphaned. This is certain,
        # unlike an error of the user store, so it does not depend on orphaned_on_error.
        token = init_token({"type": "spass", "serial": "orphaned"})
        TokenOwner(token_id=token.token.id, user_id="1000", resolver="deletedresolver").save()
        self.assertTrue(token.is_orphaned(orphaned_on_error=False))
        self.assertTrue(token.is_orphaned(orphaned_on_error=True))
        token.delete_token()

    def test_38_last_auth(self):
        token = init_token({"type": "hotp", "genkey": True},
                           user=User(login="root", realm=self.realm1, resolver=self.resolvername1))

        # set last auth and check correct format
        last_auth = datetime(year=2025, month=3, day=21, hour=7, minute=24, second=12, microsecond=164578,
                             tzinfo=timezone.utc)
        token.write_tokeninfo(PolicyAction.LASTAUTH, last_auth.strftime(AUTH_DATE_FORMAT))
        self.assertEqual("2025-03-21 07:24:12.164578+0000", token.get_tokeninfo(PolicyAction.LASTAUTH))
        # microseconds are also included if they are 0
        last_auth = datetime(year=2025, month=3, day=21, hour=16, minute=3, second=8, microsecond=0,
                             tzinfo=timezone.utc)
        token.write_tokeninfo(PolicyAction.LASTAUTH, last_auth.strftime(AUTH_DATE_FORMAT))
        self.assertEqual("2025-03-21 16:03:08.000000+0000", token.get_tokeninfo(PolicyAction.LASTAUTH))

        tdelta = timedelta(days=1)
        # Written as text: the token info is a CLOB on Oracle, which refuses a bound datetime
        token.write_tokeninfo(PolicyAction.LASTAUTH, str(datetime.now(tzlocal()) - tdelta))
        r = token.check_last_auth_newer("10h")
        self.assertFalse(r)
        r = token.check_last_auth_newer("2d")
        self.assertTrue(r)

        # Old time format
        # lastauth_alt = datetime.utcnow().isoformat()
        token.write_tokeninfo(PolicyAction.LASTAUTH, str(datetime.now(timezone.utc) - tdelta))
        r = token.check_last_auth_newer("10h")
        self.assertFalse(r)
        r = token.check_last_auth_newer("2d")
        self.assertTrue(r)

        # Test a fault last_auth entry does not compute to True
        token.write_tokeninfo(PolicyAction.LASTAUTH, "faulty format")
        r = token.check_last_auth_newer("10h")
        self.assertFalse(r)

        token.delete_token()

    def test_39_generate_sym_key(self):
        db_token = Token("symkey", tokentype="no_matter")
        db_token.save()
        token_obj = TokenClass(db_token)
        key = token_obj.generate_symmetric_key("1234567890", "abc")
        self.assertEqual(key, "1234567abc")
        self.assertRaises(Exception, token_obj.generate_symmetric_key,
                          "1234", "1234")
        self.assertRaises(Exception, token_obj.generate_symmetric_key,
                          "1234", "12345")

        # Now run the init/update process
        # 1. step
        token_obj.update({"2stepinit": "1", "genkey": "1"})

        self.assertEqual(db_token.rollout_state, "clientwait")
        self.assertEqual(db_token.active, False)
        serial = db_token.serial
        details = token_obj.init_details

        # 2. step
        client_component = "AAAAAA"
        token_obj.update({"serial": serial, "otpkey": client_component})
        self.assert_empty_string(db_token.rollout_state)
        self.assertEqual(db_token.active, True)

        # Given a client component of K bytes, the base algorithm
        # simply replaces the last K bytes of the server component
        # with the client component.
        server_component = details.get("otpkey")[:-len(client_component)]
        expected_otpkey = server_component + client_component

        self.assertEqual(to_unicode(db_token.get_otpkey().getKey()), expected_otpkey)

        token_obj.delete_token()

    def test_40_failcounter_exceeded(self):
        from privacyidea.lib.tokenclass import (FAILCOUNTER_EXCEEDED,
                                                FAILCOUNTER_CLEAR_TIMEOUT)
        db_token = Token("failcounter", tokentype="spass")
        db_token.save()
        token_obj = TokenClass(db_token)
        for i in range(0, 11):
            token_obj.inc_failcount()
        now = datetime.now(tzlocal()).strftime(DATE_FORMAT)
        # Now the FAILCOUNTER_EXCEEDED is set
        ti = token_obj.get_tokeninfo(FAILCOUNTER_EXCEEDED)
        # We only compare the date
        self.assertEqual(ti[:10], now[:10])
        # and the timezone
        self.assertEqual(ti[-5:], now[-5:])
        # reset the failcounter
        token_obj.reset()
        ti = token_obj.get_tokeninfo(FAILCOUNTER_EXCEEDED)
        self.assertEqual(ti, None)

        # Now check with failcounter clear, with timeout 5 minutes
        set_privacyidea_config(FAILCOUNTER_CLEAR_TIMEOUT, 5)
        token_obj.set_failcount(10)
        failed_recently = (datetime.now(tzlocal()) -
                           timedelta(minutes=3)).strftime(DATE_FORMAT)
        token_obj.write_tokeninfo(FAILCOUNTER_EXCEEDED, failed_recently)

        r = token_obj.check_reset_failcount()
        # the fail is only 3 minutes ago, so we will not reset and check will
        #  be false
        self.assertFalse(r)

        # Set the timeout to a shorter value
        set_privacyidea_config(FAILCOUNTER_CLEAR_TIMEOUT, 2)
        r = token_obj.check_reset_failcount()
        # The fail is longer ago.
        self.assertTrue(r)

        # The tokeninfo of this token is deleted and the failcounter is 0
        self.assertEqual(token_obj.get_tokeninfo(FAILCOUNTER_EXCEEDED), None)
        self.assertEqual(token_obj.get_failcount(), 0)

        token_obj.delete_token()

    def test_40a_advance_otp_count(self):
        db_token = Token("advancecount", tokentype="hotp")
        db_token.save()
        token_obj = TokenClass(db_token)
        token_obj.set_otp_count(5)

        # A higher value moves the counter
        self.assertTrue(token_obj.advance_otp_count(6))
        self.assertEqual(6, get_one_token(serial="advancecount").token.count)
        # The same value and a lower one do not, and leave the counter where it is
        self.assertFalse(token_obj.advance_otp_count(6))
        self.assertFalse(token_obj.advance_otp_count(3))
        self.assertEqual(6, get_one_token(serial="advancecount").token.count)

        # set_otp_count stays unconditional, for the callers that bring their own counter
        token_obj.set_otp_count(2)
        self.assertEqual(2, get_one_token(serial="advancecount").token.count)
        token_obj.delete_token()

    def test_40b_inc_failcount_stops_at_maxfail(self):
        from privacyidea.lib.tokenclass import FAILCOUNTER_EXCEEDED
        db_token = Token("failcountstop", tokentype="spass")
        db_token.save()
        token_obj = TokenClass(db_token)
        token_obj.set_maxfail(3)

        self.assertEqual(1, token_obj.inc_failcount())
        self.assertEqual(2, token_obj.inc_failcount())
        self.assertIsNone(token_obj.get_tokeninfo(FAILCOUNTER_EXCEEDED))
        # The attempt that reaches maxfail writes the timestamp
        self.assertEqual(3, token_obj.inc_failcount())
        exceeded_at = token_obj.get_tokeninfo(FAILCOUNTER_EXCEEDED)
        self.assertIsNotNone(exceeded_at)

        # Further attempts neither count nor write the timestamp again
        self.assertEqual(3, token_obj.inc_failcount())
        self.assertEqual(3, token_obj.inc_failcount())
        self.assertEqual(exceeded_at, token_obj.get_tokeninfo(FAILCOUNTER_EXCEEDED))
        token_obj.delete_token()

    def test_41_import_csv(self):
        # sha1
        r = TokenClass.get_import_csv(["ser1", geturandom(20, True), "hotp", "6"])
        self.assertEqual(r["hashlib"], "sha1")
        # sha224
        r = TokenClass.get_import_csv(["ser1", geturandom(28, True), "hotp", "6"])
        self.assertEqual(r["hashlib"], "sha224")
        # sha256
        r = TokenClass.get_import_csv(["ser1", geturandom(32, True), "hotp", "8"])
        self.assertEqual(r["hashlib"], "sha256")
        # sha384
        r = TokenClass.get_import_csv(["ser1", geturandom(48, True), "totp", " 8 "])
        self.assertEqual(r["hashlib"], "sha384")
        self.assertEqual(r["type"], "totp")
        self.assertEqual(r["otplen"], "8")
        # sha512
        r = TokenClass.get_import_csv(["ser1", geturandom(64, True), "totp", "8"])
        self.assertEqual(r["hashlib"], "sha512")

    def test_42_has_further_challenge(self):
        db_token = Token("furhterchallenge", tokentype="spass")
        db_token.save()
        token_obj = TokenClass(db_token)
        self.assertFalse(token_obj.has_further_challenge())
        token_obj.delete_token()

    def test_42a_a_challenge_used_by_another_request_is_not_accepted(self):
        """The answer verifies, but another request removed the challenge first, so it is not accepted."""
        token = init_token({"type": "hotp", "otpkey": self.otpkey, "serial": "LOSTCHAL"})
        transaction_id = token.create_challenge()[2]
        options = {"transaction_id": transaction_id}

        self.assertEqual(1, token.check_challenge_response(passw="287082", options=dict(options)))

        transaction_id = token.create_challenge()[2]
        with mock.patch("privacyidea.lib.tokenclass.consume_challenge", return_value=False):
            self.assertEqual(-1, token.check_challenge_response(passw="359152",
                                                                options={"transaction_id": transaction_id}))
        remove_token("LOSTCHAL")

    def test_42b_an_enrollment_step_used_by_another_request_does_not_enroll(self):
        """The second step of an enrollment claims its challenge first, so the request that lost it does not
        overwrite what the other one enrolled."""
        token = init_token({"type": "hotp", "otpkey": self.otpkey, "serial": "LOSTENROLL"})
        challenge = Challenge(token.token.serial, challenge="enroll", session=ChallengeSession.ENROLLMENT)
        challenge.save()

        with (mock.patch("privacyidea.lib.tokenclass.consume_challenge", return_value=False),
              mock.patch.object(TokenClass, "enroll_via_validate_2nd_step") as enroll):
            otp_counter = token.check_challenge_response(passw="anything",
                                                         options={"transaction_id": challenge.transaction_id})
        self.assertEqual(-1, otp_counter)
        enroll.assert_not_called()
        remove_token("LOSTENROLL")

    def test_43_remove_token_owner(self):
        # Create a token and assign a user to it
        db_token = Token.query.filter_by(serial=self.serial1).first()
        token = TokenClass(db_token)
        token.add_user(User(login="cornelius", realm=self.realm1))

        # Check that the user is assigned
        user_object = token.user
        self.assertTrue(user_object.login == "cornelius", user_object)
        self.assertTrue(user_object.resolver == self.resolvername1, user_object)

        # Remove the user from the token
        removed_user = token.remove_user()
        self.assertEqual(removed_user.login, "cornelius", removed_user)
        self.assertEqual(token.user, None, token.user)


class LockTokenRowTestCase(MyTestCase):
    """
    The lock of a token row is held until the commit.
    """

    def test_second_request_gets_the_lock_after_the_commit(self):
        token_id = init_token({"type": "hotp", "serial": "LOCKROW", "otpkey": self.otpkey}).token.id
        self.addCleanup(remove_token, "LOCKROW")
        first_has_the_lock = threading.Event()
        order = []

        def first() -> None:
            lock_token_row(Token.id == token_id)
            first_has_the_lock.set()
            time.sleep(0.5)
            order.append("first commits")
            db.session.commit()

        def second() -> None:
            first_has_the_lock.wait(5)
            lock_token_row(Token.id == token_id)
            order.append("second has the lock")
            db.session.commit()

        results = run_in_parallel(self.app, [first, second])
        self.assertListEqual([None, None], results)
        self.assertListEqual(["first commits", "second has the lock"], order)
