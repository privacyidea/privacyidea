"""
This test file tests the lib.auth_cache.py

The lib.auth_cache.py only depends on the database model.
"""
from unittest import mock

from .base import MyTestCase

from privacyidea.lib.authcache import (add_to_cache, delete_from_cache,
                                       update_cache, verify_in_cache,
                                       cleanup, get_idle_limit, parse_auth_cache_value)
from passlib.hash import argon2, pbkdf2_sha512
from privacyidea.lib.auth import create_db_admin, verify_db_admin
from privacyidea.lib.crypto import (DEFAULT_HASH_ALGO_LIST, DEFAULT_HASH_ALGO_PARAMS, _auth_cache_secret,
                                    hash_auth_cache_entry, hash_with_pepper, pass_hash, verify_auth_cache_entry,
                                    verify_pass_hash, verify_with_pepper)
from privacyidea.models import Admin, AuthCache, db
import datetime


class AuthCacheTestCase(MyTestCase):
    """
    Test the policies on a database level
    """
    password = "secret123456"
    username = "hans"
    realm = "realm"
    resolver = "resolver"

    def setUp(self):
        super().setUp()
        # These tests read and write the authcache table directly, which is empty
        # when Redis holds the cached authentications instead
        self.pin_to_database("auth")

    def _grandpa_secret(self):
        """What the cache hashes for the password of the user "grandpa"."""
        return _auth_cache_secret("grandpa", self.realm, self.resolver, self.password)

    def _grandpa_hash(self):
        return hash_auth_cache_entry("grandpa", self.realm, self.resolver, self.password)

    def _clear_cache(self):
        """
        Remove every entry, so that a test verifies against its own rows only.

        cleanup() deletes the entries whose last authentication is older than the given number
        of minutes, and every entry is older than zero minutes ago.
        """
        cleanup(0)
        self.assertEqual(0, AuthCache.query.count())

    def test_01_write_update_delete_cache(self):
        teststart = datetime.datetime.utcnow()

        r = add_to_cache(self.username, self.realm, self.resolver, self.password)

        self.assertTrue(r > 0)

        auth = AuthCache.query.filter(AuthCache.id == r).first()
        self.assertEqual(auth.username, self.username)
        self.assertTrue(verify_auth_cache_entry(auth.authentication, self.username, self.realm, self.resolver,
                                                self.password))

        self.assertTrue(auth.first_auth > teststart)
        self.assertEqual(auth.last_auth, auth.first_auth)

        update_cache(r)
        auth = AuthCache.query.filter(AuthCache.id == r).first()
        self.assertTrue(auth.last_auth > teststart)

        r_delete = delete_from_cache(self.username, self.realm, self.resolver,
                                     self.password)
        self.assertEqual(r, r_delete)

        auth = AuthCache.query.filter(AuthCache.username ==
                                      self.username).first()
        self.assertEqual(auth, None)

    def test_02_verify_cache(self):
        # Verify if no entry in cache
        r = verify_in_cache(self.username, self.realm, self.resolver,
                            self.password)
        self.assertFalse(r)

        # Add Entry to cache
        ac_id = add_to_cache(self.username, self.realm, self.resolver, self.password)

        auth = AuthCache.query.filter(AuthCache.id == ac_id).first()
        last_auth1 = auth.last_auth
        auth_count1 = auth.auth_count
        self.assertEqual(0, auth_count1)

        first_auth = datetime.datetime.utcnow() - datetime.timedelta(hours=4)
        last_auth = datetime.datetime.utcnow() - datetime.timedelta(minutes=5)

        r = verify_in_cache(self.username, self.realm, self.resolver,
                            self.password, first_auth=first_auth,
                            last_auth=last_auth, max_auths=1)
        self.assertTrue(r)

        # The last_auth was increased!
        auth = AuthCache.query.filter(AuthCache.id == ac_id).first()
        last_auth2 = auth.last_auth
        auth_count2 = auth.auth_count
        self.assertTrue(last_auth2 > last_auth1)
        self.assertEqual(1, auth_count2)

        r = verify_in_cache(self.username, self.realm, self.resolver,
                            self.password, first_auth=first_auth,
                            last_auth=last_auth, max_auths=1)
        self.assertFalse(r)

    def test_03_delete_old_entries(self):
        # Create a VERY old authcache entry
        AuthCache("grandpa", self.realm, self.resolver, self._grandpa_hash(),
                  first_auth=datetime.datetime.utcnow() - datetime.timedelta(
                      days=10),
                  last_auth=datetime.datetime.utcnow() - datetime.timedelta(
                      days=2)).save()

        r = verify_in_cache(
            "grandpa", self.realm, self.resolver,
            self.password,
            first_auth=datetime.datetime.utcnow() - datetime.timedelta(hours=4),
            last_auth=datetime.datetime.utcnow() - datetime.timedelta(
                minutes=5))
        # Verification for grandpa fails.
        self.assertFalse(r)
        # The verify_in_cache should have deleted old grandpa entries:
        r = AuthCache.query.filter(AuthCache.username == "grandpa").first()
        self.assertEqual(r, None)

    def test_04_cleanup_authcache(self):
        self._clear_cache()
        # Create some entries:
        AuthCache("grandpa", self.realm, self.resolver, self._grandpa_hash(),
                  first_auth=datetime.datetime.utcnow() - datetime.timedelta(
                      days=10),
                  last_auth=datetime.datetime.utcnow() - datetime.timedelta(
                      days=2)).save()
        AuthCache("grandpa", self.realm, self.resolver, self._grandpa_hash(),
                  first_auth=datetime.datetime.utcnow() - datetime.timedelta(
                      minutes=10),
                  last_auth=datetime.datetime.utcnow() - datetime.timedelta(
                      minutes=2)).save()

        # Now we delete entries, that are older than 20 minutes. Only the 2 days old
        # should be deleted. Not the 2 minutes old.
        r = cleanup(10)
        self.assertEqual(1, r)

    def test_01a_the_stored_entry_is_hashed_with_the_pepper(self):
        self.addCleanup(cleanup, 0)
        with mock.patch.dict(self.app.config, {"PI_PEPPER": "live-check-pepper"}):
            entry_id = add_to_cache(self.username, self.realm, self.resolver, self.password)
            stored = AuthCache.query.filter(AuthCache.id == entry_id).one().authentication
            self.assertTrue(verify_auth_cache_entry(stored, self.username, self.realm, self.resolver, self.password))
            self.assertFalse(verify_pass_hash(self.password, stored))
            self.assertFalse(verify_with_pepper(stored, self.password))
            self.assertTrue(verify_in_cache(self.username, self.realm, self.resolver, self.password))

    def test_01b_an_entry_hashed_without_the_pepper_is_not_accepted(self):
        self.addCleanup(cleanup, 0)
        with mock.patch.dict(self.app.config, {"PI_PEPPER": "live-check-pepper"}):
            self._store_entry(pass_hash(self.password))
            self.assertFalse(verify_in_cache("grandpa", self.realm, self.resolver, self.password))
            # a real authentication caches a peppered entry, which then verifies
            add_to_cache("grandpa", self.realm, self.resolver, self.password)
            self.assertTrue(verify_in_cache("grandpa", self.realm, self.resolver, self.password))

    def test_01d_a_peppered_entry_is_deleted_by_its_password(self):
        self.addCleanup(cleanup, 0)
        with mock.patch.dict(self.app.config, {"PI_PEPPER": "live-check-pepper"}):
            self._clear_cache()
            add_to_cache(self.username, self.realm, self.resolver, self.password)
            self.assertEqual(1, AuthCache.query.filter(AuthCache.username == self.username).count())
            # No limit and no time window, so only the matching password can delete the entry
            self.assertEqual(1, delete_from_cache(self.username, self.realm, self.resolver, self.password))
            self.assertEqual(0, AuthCache.query.filter(AuthCache.username == self.username).count())

    def _copy_entry(self, entry_id, **changes):
        """Store the hash of an entry a second time, with the given columns changed, the way
        a database writer would move it to another account."""
        entry = AuthCache.query.filter(AuthCache.id == entry_id).one()
        columns = {"username": entry.username, "realm": entry.realm, "resolver": entry.resolver}
        columns.update(changes)
        now = datetime.datetime.utcnow()
        return AuthCache(columns["username"], columns["realm"], columns["resolver"], entry.authentication,
                         first_auth=now, last_auth=now).save()

    def test_01e_an_entry_does_not_authenticate_another_user(self):
        self.addCleanup(cleanup, 0)
        with mock.patch.dict(self.app.config, {"PI_PEPPER": "live-check-pepper"}):
            self._clear_cache()
            entry_id = add_to_cache(self.username, self.realm, self.resolver, self.password)
            self._copy_entry(entry_id, username="mallory")
            self._copy_entry(entry_id, realm="otherrealm")
            self._copy_entry(entry_id, resolver="otherresolver")
            self.assertFalse(verify_in_cache("mallory", self.realm, self.resolver, self.password))
            self.assertFalse(verify_in_cache(self.username, "otherrealm", self.resolver, self.password))
            self.assertFalse(verify_in_cache(self.username, self.realm, "otherresolver", self.password))
            # Positive control: the entry still authenticates the user it was made for
            self.assertTrue(verify_in_cache(self.username, self.realm, self.resolver, self.password))

    def test_01f_an_entry_does_not_work_as_an_admin_password(self):
        self.addCleanup(cleanup, 0)
        self.addCleanup(lambda: (Admin.query.filter(Admin.username == "cacheadmin").delete(),
                                 db.session.commit()))
        with mock.patch.dict(self.app.config, {"PI_PEPPER": "live-check-pepper"}):
            create_db_admin("cacheadmin", password="admin-password")
            self.assertTrue(verify_db_admin("cacheadmin", "admin-password"))
            entry_id = add_to_cache(self.username, self.realm, self.resolver, self.password)
            admin = Admin.query.filter(Admin.username == "cacheadmin").one()
            admin.password = AuthCache.query.filter(AuthCache.id == entry_id).one().authentication
            db.session.commit()
            self.assertFalse(verify_db_admin("cacheadmin", self.password))

    def test_01g_an_entry_hashed_like_an_admin_password_is_not_accepted(self):
        self.addCleanup(cleanup, 0)
        with mock.patch.dict(self.app.config, {"PI_PEPPER": "live-check-pepper"}):
            self._store_entry(hash_with_pepper(self.password))
            self.assertFalse(verify_in_cache("grandpa", self.realm, self.resolver, self.password))

    def test_05_old_hashes(self):
        from privacyidea.lib.crypto import hash
        # Test that old hashes do not break the code
        self._clear_cache()
        # Add an entry with an old password hash
        AuthCache("grandpa", self.realm, self.resolver, hash("old password", seed=""),
                  first_auth=datetime.datetime.utcnow() - datetime.timedelta(
                      minutes=10),
                  last_auth=datetime.datetime.utcnow() - datetime.timedelta(
                      minutes=2)).save()

        r = verify_in_cache("grandpa", self.realm, self.resolver, "old password")
        self.assertFalse(r)

    def test_05a_the_configured_hash_parameters_are_used(self):
        # The cache hashes with the algorithm and the parameters that PI_HASH_ALGO_LIST and
        # PI_HASH_ALGO_PARAMS configure, so an installation that tunes them tunes this too.
        # The expectation is built the way pass_hash() builds it, from the defaults of the
        # crypto module with the configured values on top.
        hash_algo_params = dict(DEFAULT_HASH_ALGO_PARAMS)
        hash_algo_params.update(self.app.config.get("PI_HASH_ALGO_PARAMS", {}))
        stored_hash = hash_auth_cache_entry(self.username, self.realm, self.resolver, self.password)
        self.assertTrue(stored_hash.startswith("$argon2"), stored_hash)
        # The whole parameter block, so that m=8 does not match a hash carrying m=80
        expected_parameters = (f"m={hash_algo_params.get('argon2__memory_cost', argon2.memory_cost)},"
                               f"t={hash_algo_params.get('argon2__rounds', argon2.default_rounds)},"
                               f"p={hash_algo_params.get('argon2__parallelism', argon2.parallelism)}")
        self.assertIn(expected_parameters, stored_hash, stored_hash)

    def _store_entry(self, authentication):
        """
        Store one entry inside the policy window and make sure it is the only one, so that a
        verification can only succeed by reading this entry.
        """
        self._clear_cache()
        AuthCache("grandpa", self.realm, self.resolver, authentication,
                  first_auth=datetime.datetime.utcnow() - datetime.timedelta(minutes=10),
                  last_auth=datetime.datetime.utcnow() - datetime.timedelta(minutes=2)).save()
        self.assertEqual(1, AuthCache.query.count())

    def _assert_entry_is_usable(self):
        """
        A wrong password leaves the stored entry alone and the right one verifies against it.

        The wrong password comes first on purpose: a miss goes on to delete_from_cache(),
        which reads the entry with the second of the two verifications. If that one could not
        read the entry it would take it for an unreadable one and delete it, and the
        verification below would then fail for a completely different reason.
        """
        self.assertFalse(verify_in_cache("grandpa", self.realm, self.resolver, "wrong password"))
        self.assertEqual(1, AuthCache.query.count())
        self.assertTrue(verify_in_cache("grandpa", self.realm, self.resolver, self.password))

    def test_05b_entries_hashed_with_other_parameters_still_verify(self):
        # A hash carries the parameters it was made with, so entries that an installation
        # wrote before its parameters changed are still usable.
        other_parameters = argon2.using(rounds=2, memory_cost=16, parallelism=1)
        self._store_entry(other_parameters.hash(self._grandpa_secret()))

        self._assert_entry_is_usable()

    def test_05c_entries_of_another_configured_algorithm_still_verify(self):
        # Every algorithm of PI_HASH_ALGO_LIST can be read, not only the first one, so
        # reordering the list does not invalidate the entries that are already stored.
        algo_list = self.app.config.get("PI_HASH_ALGO_LIST") or DEFAULT_HASH_ALGO_LIST
        self.assertIn("pbkdf2_sha512", algo_list)
        self._store_entry(pbkdf2_sha512.using(rounds=1000).hash(self._grandpa_secret()))

        self._assert_entry_is_usable()

    def test_05ca_a_malformed_entry_is_discarded_rather_than_raising(self):
        # An entry can be recognised as Argon2 and still be unreadable, for instance after
        # the column truncated it. passlib raises a plain ValueError for that and
        # UnknownHashError only for a value it cannot place at all, so both have to be
        # treated as an entry that can never verify again.
        self._store_entry(self._grandpa_hash()[:-6])

        self.assertFalse(verify_in_cache("grandpa", self.realm, self.resolver, self.password))
        # The entry it could not read is gone, so the next authentication is not answered
        # from a poisoned row
        self.assertEqual(0, AuthCache.query.count())

    def test_05e_an_overlong_password_is_cached(self):
        # The hash algorithm only sees the fixed-length HMAC of the password, so a password
        # beyond its size limit is cached like any other.
        self._clear_cache()

        self.assertTrue(add_to_cache("grandpa", self.realm, self.resolver, "x" * 5000) > 0)
        self.assertTrue(verify_in_cache("grandpa", self.realm, self.resolver, "x" * 5000))

    def test_05d_an_overlong_password_does_not_remove_the_entries(self):
        # A wrong password far beyond the size limit of the hash algorithm does not match and
        # says nothing about the stored entry, which has to survive the attempt.
        self._store_entry(self._grandpa_hash())

        self.assertFalse(verify_in_cache("grandpa", self.realm, self.resolver, "x" * 5000))
        self.assertEqual(1, AuthCache.query.count())
        self.assertTrue(verify_in_cache("grandpa", self.realm, self.resolver, self.password))

    def test_06_delete_other_invalid_entries(self):
        # Test deletion of expired entries
        r1 = add_to_cache(self.username, self.realm, self.resolver, "somethingDifferent")
        r2 = add_to_cache(self.username, self.realm, self.resolver, self.password)

        auth1 = AuthCache.query.filter(AuthCache.id == r1).first()
        auth2 = AuthCache.query.filter(AuthCache.id == r2).first()
        last_valid_cache_time = auth1.first_auth
        new_valid_cache_time = auth2.first_auth

        self.assertFalse(auth1.first_auth == auth2.first_auth)

        # delete entries where password matches or first_auth is older than last_valid_cache_time
        delete_from_cache(self.username, self.realm, self.resolver, self.password,
                          last_valid_cache_time=last_valid_cache_time)

        auth = AuthCache.query.filter(AuthCache.username == self.username).first()
        # r2 should have been deleted since the password matches,
        # r1 is still there since it's first_auth is equal to last_valid_cache_time
        self.assertEqual(auth.id, r1)

        # by setting the last_valid_cache_time to the first_auth of r2, the
        # entry r1 should be deleted as well
        delete_from_cache(self.username, self.realm, self.resolver, 'unknown_pw',
                          last_valid_cache_time=new_valid_cache_time)

        auth = AuthCache.query.filter(AuthCache.username == self.username).first()
        self.assertEqual(None, auth)

        # Test deletion if max_auths is reached
        r1 = add_to_cache(self.username, self.realm, self.resolver, self.password)
        r2 = add_to_cache(self.username, self.realm, self.resolver, "somethingDifferent")

        update_cache(r2)
        update_cache(r2)

        auth2 = AuthCache.query.filter(AuthCache.id == r2).first()

        self.assertEqual(2, auth2.auth_count)
        # this deletes the entries matching the password and max_auth
        delete_from_cache(self.username, self.realm, self.resolver, self.password, max_auths=2)

        auth = AuthCache.query.filter(AuthCache.username == self.username).first()
        self.assertEqual(auth, None)


class AuthCachePolicyValueTestCase(MyTestCase):
    """
    Reading the value of an auth_cache policy.
    """

    def test_01_parse_the_value(self):
        self.assertEqual((datetime.timedelta(hours=4), None, 0), parse_auth_cache_value("4h"))
        self.assertEqual((datetime.timedelta(hours=4), datetime.timedelta(minutes=5), 0),
                         parse_auth_cache_value("4h/5m"))
        self.assertEqual((datetime.timedelta(minutes=2), None, 3), parse_auth_cache_value("2m/3"))
        self.assertRaises(TypeError, parse_auth_cache_value, "forever")
        self.assertRaises(TypeError, parse_auth_cache_value, "4h/soon")

    def test_02_idle_limit(self):
        # An entry is dead once it has been unused for longer than the shorter of the two intervals.
        self.assertEqual(datetime.timedelta(days=2), get_idle_limit("2d"))
        self.assertEqual(datetime.timedelta(minutes=5), get_idle_limit("4h/5m"))
        self.assertEqual(datetime.timedelta(hours=1), get_idle_limit("1h/2h"))
        self.assertEqual(datetime.timedelta(hours=8), get_idle_limit("8h/3"))
