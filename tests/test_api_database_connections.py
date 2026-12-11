# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
A request never waits for a connection of a pool while it holds a connection of the same pool.

The conditional-access session and the metric session read and write beside ``db.session``. If a request took two
connections of one pool at once, a server with as many threads as connections would run the pool empty: every thread
holds one connection and waits for a second one. These tests count the connections that a request holds per pool.
The conditional-access session is closed early to give its connection back, and a failed close must not change the
request.
"""
import threading
import unittest
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from unittest import mock

from flask import Response, request
from sqlalchemy import event, func, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from privacyidea.api.lib.utils import log_authentication
from privacyidea.config import TestingConfig
from privacyidea.lib.auth import create_db_admin, delete_db_admin
from privacyidea.lib.conditional_access.authentication_event_types import AuthEventType
from privacyidea.lib.conditional_access.engine import ConditionalAccessAction, ConditionalAccessTarget
from privacyidea.lib.conditional_access.policy import (create_conditional_access_policy,
                                                       delete_conditional_access_policy)
from privacyidea.lib.conditional_access.state import unlock_user_by_username
from privacyidea.lib.metrics import get_metrics
from privacyidea.lib.realm import set_default_realm
from privacyidea.lib.token import get_tokens, init_token, remove_token
from privacyidea.lib.user import User
from privacyidea.models import AuthenticationLog, db
from privacyidea.models.audit import Audit
from privacyidea.models.db import get_secondary_engine, is_in_memory_sqlite
from .base import MyApiTestCase

#: An in-memory SQLite database exists only on the connection that created it. Both sessions then share one
#: engine, a pool takes no size options, and the audit module writes to an in-memory database of its own.
IN_MEMORY_DATABASE = is_in_memory_sqlite(TestingConfig.SQLALCHEMY_DATABASE_URI)
SKIP_REASON = "The test needs a database that more than one connection can reach."


@contextmanager
def peak_connections() -> Iterator[Counter]:
    """
    Count the connections that the current thread holds at once, per pool of the app.

    :return: a counter that maps "request" (the pool of ``db.session``) and "secondary" to the most connections the
        thread held at once while the block ran
    """
    thread = threading.get_ident()
    held = Counter()
    peaks = Counter()
    listeners = []

    def listen(name: str, engine: Engine) -> None:
        def checkout(*_args: object) -> None:
            if threading.get_ident() == thread:
                held[name] += 1
                peaks[name] = max(peaks[name], held[name])

        def checkin(*_args: object) -> None:
            if threading.get_ident() == thread:
                held[name] -= 1

        for identifier, listener in (("checkout", checkout), ("checkin", checkin)):
            event.listen(engine.pool, identifier, listener)
            listeners.append((engine.pool, identifier, listener))

    listen("request", db.engine)
    listen("secondary", get_secondary_engine())
    try:
        yield peaks
    finally:
        for pool, identifier, listener in listeners:
            event.remove(pool, identifier, listener)


class _UserTokenMixin:
    serial = "CONN01"
    username = "cornelius"

    def _set_up_user_and_token(self) -> None:
        self.setUp_user_realms()
        set_default_realm(self.realm1)
        if not get_tokens(serial=self.serial):
            init_token({"serial": self.serial, "type": "hotp", "otpkey": self.otpkey, "pin": "pin"},
                       user=User(self.username, self.realm1))

    def _validate_check(self, password: str) -> Response:
        with self.app.test_request_context("/validate/check", method="POST",
                                           data={"user": self.username, "pass": password}):
            return self.app.full_dispatch_request()

    def _authentication_log_rows(self) -> int:
        db.session.commit()
        return db.session.scalar(select(func.count()).select_from(AuthenticationLog))

    def _lock_on_wrong_pin(self) -> Response:
        self.lock_policy_id = create_conditional_access_policy(
            name="lock_on_wrong_pin", time_window_seconds=3600,
            counter_types_to_track=[str(AuthEventType.PIN_FAIL)],
            stages=[{"failure_threshold": 1, "error_message": None,
                     "actions": [{"action_type": str(ConditionalAccessAction.LOCK_USER), "action_value": 600}]}],
            target=ConditionalAccessTarget.USER, priority=1)
        return self._validate_check("wrongpin755224")

    def _refused_by_lock(self) -> Response:
        # The next OTP value is valid, so only the lock can refuse it.
        response = self._validate_check("pin287082")
        self.assertFalse(response.json["result"]["value"], response.json)
        return response

    def _remove_lock_policy_and_token(self) -> None:
        if getattr(self, "lock_policy_id", None):
            delete_conditional_access_policy(self.lock_policy_id)
        unlock_user_by_username(self.username, self.realm1)
        remove_token(self.serial)

    @staticmethod
    def _resolver_timing_samples() -> int:
        return sum(entry["count"] for entry in get_metrics(name="resolver_op_duration_seconds"))


@unittest.skipIf(IN_MEMORY_DATABASE, SKIP_REASON)
class RequestConnectionsTestCase(_UserTokenMixin, MyApiTestCase):
    """
    Each request holds at most one connection of each pool. The table has a request for each way in which a request
    uses the conditional-access session or the metric session: the check of the lock before the authentication, the
    writes at teardown, the write during the request, the reads of the admin endpoints, and the metric flush and reads.
    """

    def setUp(self) -> None:
        super().setUp()
        self._set_up_user_and_token()

    def _get(self, path: str) -> Response:
        with self.app.test_request_context(path, method="GET", headers={"Authorization": self.at}):
            return self.app.full_dispatch_request()

    def _auth(self, username: str, password: str) -> Response:
        with self.app.test_request_context("/auth", method="POST",
                                           data={"username": username, "password": password}):
            return self.app.full_dispatch_request()

    def _immediate_authentication_log_write(self) -> Response:
        # What push_wait does: it writes the CHALLENGE_TRIGGERED row while the request still runs and holds the
        # connection of db.session, and then waits for the answer of the smartphone.
        with self.app.test_request_context("/validate/check", method="POST",
                                           data={"user": self.username, "pass": "pin"}):
            self.app.preprocess_request()
            user = User(self.username, self.realm1)
            self.assertTrue(get_tokens(user=user))
            log_authentication(AuthEventType.CHALLENGE_TRIGGERED, request, user=user, serial=self.serial,
                               transaction_id="12345678901234567890", immediate=True)
            self.assertTrue(get_tokens(user=user))
            return Response(status=200)

    def _fallback_from_admin_to_user(self) -> Response:
        # A local admin with the name of a user: the wrong admin password makes /auth check the user, and the
        # conditional-access gate checks the lock of that user once more.
        create_db_admin(self.username, password="adminpassword")
        try:
            return self._auth(self.username, "test")
        finally:
            delete_db_admin(self.username)

    def test_01_each_request_holds_at_most_one_connection_per_pool(self):
        period = "start_time=2026-01-01T00:00:00Z&end_time=2026-01-02T00:00:00Z"
        requests: dict[str, Callable[[], Response]] = {
            "/validate/check, success": lambda: self._validate_check("pin755224"),
            "/validate/check, wrong OTP value": lambda: self._validate_check("pin000000"),
            "/auth, local admin": lambda: self._auth(self.testadmin, self.testadminpw),
            "/auth, user": lambda: self._auth(self.username, "test"),
            "/auth, fallback from the admin to the user": self._fallback_from_admin_to_user,
            "authentication log entry written during the request": self._immediate_authentication_log_write,
            "GET /authenticationlog/": lambda: self._get("/authenticationlog/"),
            "GET /authenticationlog/statistics": lambda: self._get(f"/authenticationlog/statistics?{period}"),
            "GET /conditionalaccess/outcomes/statistics":
                lambda: self._get(f"/conditionalaccess/outcomes/statistics?{period}"),
            "GET /system/health/resolver_timing": lambda: self._get("/system/health/resolver_timing"),
            # The user stays locked, so these come last.
            "/validate/check, a stage locks the user": self._lock_on_wrong_pin,
            "/validate/check, refused by the lock": self._refused_by_lock,
            "GET /conditionalaccess/lock/users": lambda: self._get("/conditionalaccess/lock/users"),
        }
        try:
            for name, send in requests.items():
                with self.subTest(name):
                    # The test shares db.session with the requests, so the count starts with no connection held.
                    db.session.commit()
                    db.session.close()
                    with peak_connections() as peaks:
                        response = send()
                    self.assertEqual(200, response.status_code, response.get_data(as_text=True))
                    self.assertEqual(1, peaks["request"], peaks)
                    self.assertLessEqual(peaks["secondary"], 1, peaks)
        finally:
            self._remove_lock_policy_and_token()

    def test_02_a_successful_authentication_uses_the_secondary_pool(self):
        # Makes sure that the count above sees the conditional-access session and the metric session at all.
        db.session.commit()
        db.session.close()
        with peak_connections() as peaks:
            response = self._validate_check("pin755224")
        self.assertTrue(response.json["result"]["value"], response.json)
        self.assertEqual(1, peaks["secondary"], peaks)
        self.assertIsNot(db.engine, get_secondary_engine())
        self.assertEqual(db.engine.url, get_secondary_engine().url)
        remove_token(self.serial)


class _OneConnectionPerPoolConfig(TestingConfig):
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_size": 1, "max_overflow": 0, "pool_timeout": 2}


@unittest.skipIf(IN_MEMORY_DATABASE, SKIP_REASON)
class OneConnectionPerPoolTestCase(_UserTokenMixin, MyApiTestCase):
    """
    A pool with one connection serves the requests. Before the secondary engine, the conditional-access
    session waited for the connection that db.session held: the request failed after the pool timeout, and the
    authentication log entry and the metrics were lost.
    """

    @classmethod
    def setUpClass(cls) -> None:
        with mock.patch.dict("privacyidea.config.config", {"testing": _OneConnectionPerPoolConfig}):
            super().setUpClass()

    def setUp(self) -> None:
        super().setUp()
        self._set_up_user_and_token()

    def test_01_authentication_with_one_connection_per_pool(self):
        self.assertEqual(1, db.engine.pool.size())
        self.assertEqual(1, get_secondary_engine().pool.size())
        rows_before = self._authentication_log_rows()
        samples_before = self._resolver_timing_samples()

        success = self._validate_check("pin755224")
        self.assertEqual(200, success.status_code, success.get_data(as_text=True))
        self.assertTrue(success.json["result"]["value"], success.json)
        failure = self._validate_check("pin000000")
        self.assertEqual(200, failure.status_code, failure.get_data(as_text=True))
        self.assertFalse(failure.json["result"]["value"], failure.json)

        self.assertEqual(rows_before + 2, self._authentication_log_rows())
        # The requests look the user up in the resolver, and the teardown writes the timings.
        self.assertGreater(self._resolver_timing_samples(), samples_before)
        remove_token(self.serial)


class _SessionOnADroppedConnection(Session):
    """
    A session whose close fails as it does when the database dropped the connection during an open read transaction:
    the rollback in ``Session.close()`` raises, after SQLAlchemy gave the connection back to the pool.
    """

    def close(self) -> None:
        super().close()
        raise OperationalError("ROLLBACK", {}, Exception("(2013, 'Lost connection to MySQL server during query')"))


@unittest.skipIf(IN_MEMORY_DATABASE, SKIP_REASON)
class FailedCloseTestCase(_UserTokenMixin, MyApiTestCase):
    """
    A failed close of the conditional-access session changes nothing about the request. The pre-check closes it in a
    ``finally`` block after its decision, and the teardown closes it before the audit entry and the finalizers. Each
    close raises if the database dropped the connection.
    """

    def setUp(self) -> None:
        super().setUp()
        self._set_up_user_and_token()

    def _audit_rows(self) -> int:
        db.session.commit()
        return db.session.scalar(select(func.count()).select_from(Audit))

    def test_01_every_close_of_the_conditional_access_session_fails(self):
        requests: dict[str, tuple[Callable[[], Response], bool]] = {
            "/validate/check, success": (lambda: self._validate_check("pin755224"), True),
            "/validate/check, wrong OTP value": (lambda: self._validate_check("pin000000"), False),
            "/validate/check, a stage locks the user": (self._lock_on_wrong_pin, False),
            "/validate/check, refused by the lock": (self._refused_by_lock, False),
        }
        samples_before = self._resolver_timing_samples()
        try:
            for name, (send, authenticated) in requests.items():
                with self.subTest(name):
                    audit_rows_before = self._audit_rows()
                    log_rows_before = self._authentication_log_rows()
                    with (mock.patch("privacyidea.lib.conditional_access.session.Session",
                                     _SessionOnADroppedConnection),
                          self.assertLogs("privacyidea.lib.conditional_access.session", level="WARNING") as logs):
                        response = send()
                    self.assertEqual(200, response.status_code, response.get_data(as_text=True))
                    self.assertEqual(authenticated, response.json["result"]["value"], response.json)
                    for action in ("Releasing the connection of the conditional-access session",
                                   "Closing the conditional-access session"):
                        self.assertTrue(any(f"{action} failed" in line for line in logs.output), logs.output)
                    self.assertEqual(audit_rows_before + 1, self._audit_rows())
                    self.assertEqual(log_rows_before + 1, self._authentication_log_rows())
            # The finalizers of the requests write the resolver timings.
            self.assertGreater(self._resolver_timing_samples(), samples_before)
        finally:
            self._remove_lock_policy_and_token()
