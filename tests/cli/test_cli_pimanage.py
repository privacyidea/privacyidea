# (c) NetKnights GmbH 2024,  https://netknights.it
#
# This code is free software; you can redistribute it and/or
# modify it under the terms of the GNU AFFERO GENERAL PUBLIC LICENSE
# as published by the Free Software Foundation; either
# version 3 of the License, or any later version.
#
# This code is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU AFFERO GENERAL PUBLIC LICENSE for more details.
#
# You should have received a copy of the GNU Affero General Public
# License along with this program.  If not, see <http://www.gnu.org/licenses/>.
#
# SPDX-FileCopyrightText: 2024 Paul Lettich <paul.lettich@netknights.it>
#
# SPDX-License-Identifier: AGPL-3.0-or-later
import base64
import contextlib
import copy
import csv
import datetime as dt
import errno
import io
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import tarfile
from collections.abc import Callable, Iterator
from typing import Any
from unittest.mock import MagicMock
from unittest import mock

import pytest
import sqlalchemy as sa
from click.testing import Result
from flask import Flask
from sqlalchemy.orm.session import close_all_sessions

from privacyidea.app import ENV_KEY, create_app
from privacyidea.cli.pimanage import cli as pi_manage
from privacyidea.lib.conditional_access.authentication_event_types import AuthEventType
from privacyidea.lib.conditional_access.engine import ConditionalAccessAction, ConditionalAccessTarget
from privacyidea.lib.conditional_access.policy import create_conditional_access_policy
from privacyidea.lib.auth import create_db_admin, delete_db_admin, get_db_admin
from privacyidea.lib.lifecycle import call_finalizers
from privacyidea.lib.error import ResourceNotFoundError
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policy import SCOPE, delete_policy, get_policies, set_policy
from privacyidea.lib.realm import delete_realm, set_realm
from privacyidea.lib.security.default import DefaultSecurityModule
from privacyidea.lib.resolver import (save_resolver, delete_resolver,
                                      get_resolver_list)
from privacyidea.lib.clients import create_client
from privacyidea.lib.token import get_one_token, remove_token
from privacyidea.models import (db, Audit, AuthCache, Challenge, AuthenticationLog, Client, ConditionalAccessOutcome,
                                Realm, RememberedDevice)
from privacyidea.models.audit import AUDIT_ENTRY_VERSION_UTC
from privacyidea.models.metric_aggregate import MetricAggregate
from privacyidea.models.conditional_access_policy import (BlockList, ConditionalAccessPolicy,
                                                          ConditionalAccessPolicyStage, UserLockState)
from privacyidea.models.utils import utc_now
from .base import CliTestCase
from ..base import _reset_database, non_utc_time_zone
from ..base import PWFILE


@contextlib.contextmanager
def _deleted_row_counts(table_name: str) -> Iterator[list[int]]:
    """
    Record how many rows each DELETE statement on ``table_name`` removes, on every engine,
    including the ones a command creates for itself.
    """
    deleted_row_counts = []

    def record(connection: sa.engine.Connection, cursor: Any, statement: str, parameters: Any, context: Any,
               executemany: bool) -> None:
        if statement.lstrip().upper().startswith(f"DELETE FROM {table_name.upper()}"):
            deleted_row_counts.append(cursor.rowcount)

    sa.event.listen(sa.engine.Engine, "after_cursor_execute", record)
    try:
        yield deleted_row_counts
    finally:
        sa.event.remove(sa.engine.Engine, "after_cursor_execute", record)


class PIManageAdminTestCase(CliTestCase):
    # TODO: test admin create/delete/change/list with a given test config
    def test_01_pimanage_admin_help(self):
        runner = self.app.test_cli_runner()
        result = runner.invoke(pi_manage, ["admin"])
        self.assertIn("Register a new administrator in the database.",
                      result.output, result)
        self.assertIn("Change the email address or the password of an",
                      result.output, result)
        self.assertIn("Delete an existing administrator.",
                      result.output, result)
        self.assertIn("List all administrators.",
                      result.output, result)

    def test_02_delete_unknown_admin_fails_cleanly(self):
        runner = self.app.test_cli_runner()
        result = runner.invoke(pi_manage, ["admin", "delete", "unknown_cli_admin"])
        self.assertEqual(1, result.exit_code, result.output)
        self.assertIsInstance(result.exception, SystemExit, result.exception)
        self.assertIn("unknown_cli_admin", result.output)

    def test_03_add_admin_with_empty_password_is_refused(self):
        runner = self.app.test_cli_runner()
        result = runner.invoke(pi_manage, ["admin", "add", "cli_nopw_admin", "--password", ""])
        self.assertEqual(1, result.exit_code, result.output)
        self.assertIn("password", result.output.lower())
        self.assertIsNone(get_db_admin("cli_nopw_admin"))

    def test_04_change_admin_with_empty_password_keeps_the_password(self):
        create_db_admin("cli_change_admin", "old@example.com", "secret")
        password_hash = get_db_admin("cli_change_admin").password
        runner = self.app.test_cli_runner()
        result = runner.invoke(pi_manage, ["admin", "change", "cli_change_admin", "-e", "new@example.com",
                                           "--password", ""])
        self.assertEqual(0, result.exit_code, result.output)
        admin = get_db_admin("cli_change_admin")
        self.assertEqual("new@example.com", admin.email)
        self.assertEqual(password_hash, admin.password)
        delete_db_admin("cli_change_admin")

    def test_05_change_unknown_admin_with_empty_password_is_refused(self):
        # change creates an unknown administrator, but not one without a password
        runner = self.app.test_cli_runner()
        result = runner.invoke(pi_manage, ["admin", "change", "cli_new_nopw_admin", "--password", ""])
        self.assertEqual(1, result.exit_code, result.output)
        self.assertIn("password", result.output.lower())
        self.assertIsNone(get_db_admin("cli_new_nopw_admin"))


class PIManageAuditTestCase(CliTestCase):
    """
    Tests for ``pi-manage audit rotate`` and ``pi-manage audit dump``.
    """

    # The first matching rule decides: monitoring checks go at once, token enrollments are kept for ten years and
    # everything else for 30 days.
    ROTATE_CONFIG = ("- rotate: 0\n"
                     "  user: nagios\n"
                     "  action: /validate/check\n"
                     "- rotate: 3650\n"
                     "  action: ^POST /token/init\n"
                     "- rotate: 30\n"
                     "  action: .*\n")

    def tearDown(self) -> None:
        Audit.query.delete()
        db.session.commit()
        super().tearDown()

    def _insert(self, action: str = "GET /token/", age_days: float = 0, user: str = "") -> int:
        # One audit entry written age_days days ago. The id is read before the commit, so that no read transaction
        # stays open while the command changes the table through an engine of its own.
        entry = Audit(action=action, user=user, date=dt.datetime.now() - dt.timedelta(days=age_days))
        db.session.add(entry)
        db.session.flush()
        entry_id = entry.id
        db.session.commit()
        return entry_id

    def _insert_config_entries(self) -> dict[str, int]:
        # One entry for each case the rules of ROTATE_CONFIG tell apart, by the name of the case.
        return {"monitoring check": self._insert("POST /validate/check", age_days=0.01, user="nagios"),
                "user check": self._insert("POST /validate/check", age_days=1, user="alice"),
                "monitoring token list": self._insert("GET /token/", age_days=1, user="nagios"),
                "old enrollment": self._insert("POST /token/init", age_days=100, user="bob"),
                "old token list": self._insert("GET /token/", age_days=100, user="bob")}

    def _remaining_ids(self) -> set[int]:
        entry_ids = {entry_id for (entry_id,) in db.session.query(Audit.id)}
        # End the read transaction, so that a later read sees what a command deleted in the meantime.
        db.session.commit()
        return entry_ids

    def _rotate(self, *arguments: str) -> Result:
        return self.app.test_cli_runner().invoke(pi_manage, ["audit", "rotate", *arguments])

    def _rotate_with_config(self, *arguments: str) -> Result:
        with tempfile.TemporaryDirectory() as tmp_dir:
            config_file = pathlib.Path(tmp_dir) / "audit.yaml"
            config_file.write_text(self.ROTATE_CONFIG)
            return self._rotate("--config", str(config_file), *arguments)

    def _dump(self, *arguments: str) -> tuple[Result, list[list[str]]]:
        # Run audit dump into a file and return the result together with the rows of the file.
        with tempfile.TemporaryDirectory() as tmp_dir:
            dump_file = pathlib.Path(tmp_dir) / "audit.csv"
            result = self.app.test_cli_runner().invoke(pi_manage, ["audit", "dump", "-f", str(dump_file),
                                                                   *arguments])
            if not dump_file.exists():
                # The file is only created when there is something to write.
                return result, []
            with dump_file.open(newline="") as dump:
                return result, list(csv.reader(dump))

    @contextlib.contextmanager
    def _separate_audit_database(self) -> Iterator[sa.engine.Engine]:
        # An audit table in a database of its own, configured as PI_AUDIT_SQL_URI.
        import unittest.mock as mock

        with tempfile.TemporaryDirectory() as tmp_dir:
            audit_uri = f"sqlite:///{tmp_dir}/audit.sqlite"
            audit_engine = sa.create_engine(audit_uri)
            Audit.__table__.create(audit_engine)
            try:
                with mock.patch.dict(self.app.config, {"PI_AUDIT_SQL_URI": audit_uri}):
                    yield audit_engine
            finally:
                audit_engine.dispose()

    @staticmethod
    def _insert_into(audit_engine: sa.engine.Engine, action: str, age_days: float) -> None:
        with audit_engine.begin() as connection:
            connection.execute(Audit.__table__.insert().values(
                action=action, date=dt.datetime.now() - dt.timedelta(days=age_days)))

    @staticmethod
    def _actions_in(audit_engine: sa.engine.Engine) -> list[str]:
        with audit_engine.connect() as connection:
            return sorted(connection.execute(sa.select(Audit.__table__.c.action)).scalars())

    def test_01_pimanage_audit_help(self):
        runner = self.app.test_cli_runner()
        result = runner.invoke(pi_manage, ["audit"])
        self.assertIn("Dump the audit log in csv format.", result.output, result)
        self.assertIn("Clean the SQL audit log.", result.output, result)

    def test_02_rotate_above_the_high_watermark_deletes_the_oldest_entries(self):
        entry_ids = [self._insert() for _ in range(10)]

        res = self._rotate("--highwatermark", "8", "--lowwatermark", "3")

        self.assertEqual(0, res.exit_code, res.output)
        self.assertIn("More than 8 entries, deleting...", res.output)
        remaining_ids = self._remaining_ids()
        self.assertEqual(set(), remaining_ids & set(entry_ids[:6]), "the oldest entries must be deleted")
        self.assertEqual(set(entry_ids[-3:]), remaining_ids & set(entry_ids[-3:]), "the newest entries must stay")

    def test_03_rotate_above_the_high_watermark_keeps_low_watermark_entries(self):
        entry_ids = [self._insert() for _ in range(10)]

        res = self._rotate("--highwatermark", "8", "--lowwatermark", "3")

        self.assertEqual(0, res.exit_code, res.output)
        self.assertEqual(set(entry_ids[-3:]), self._remaining_ids())

    def test_03b_rotate_keeps_low_watermark_entries_when_the_ids_have_gaps(self):
        # Every second entry is gone, as after a deletion or with the id increment of Galera
        entry_ids = [self._insert() for _ in range(12)]
        Audit.query.filter(Audit.id.in_(entry_ids[1::2])).delete()
        db.session.commit()
        kept_ids = entry_ids[::2]

        res = self._rotate("--highwatermark", "4", "--lowwatermark", "3")

        self.assertEqual(0, res.exit_code, res.output)
        self.assertIn("3 entries deleted.", res.output)
        self.assertEqual(set(kept_ids[-3:]), self._remaining_ids())

        # A low watermark of 0 deletes all entries, one above the number of entries deletes none
        res = self._rotate("--highwatermark", "2", "--lowwatermark", "4", "--dryrun")
        self.assertIn("Would delete 0 entries.", res.output)
        res = self._rotate("--highwatermark", "2", "--lowwatermark", "0")
        self.assertIn("3 entries deleted.", res.output)
        self.assertEqual(set(), self._remaining_ids())

        res = self._rotate("--lowwatermark", "-1")
        self.assertEqual(2, res.exit_code, res.output)

    def test_04_rotate_up_to_the_high_watermark_leaves_the_log_untouched(self):
        # The rotation only starts when the log holds more entries than the high watermark.
        entry_ids = {self._insert() for _ in range(8)}

        res = self._rotate("--highwatermark", "8", "--lowwatermark", "3")

        self.assertEqual(0, res.exit_code, res.output)
        self.assertNotIn("deleting", res.output)
        self.assertEqual(entry_ids, self._remaining_ids())

    def test_05_rotate_by_watermarks_dryrun_announces_what_the_rotation_deletes(self):
        entry_ids = {self._insert() for _ in range(10)}

        res = self._rotate("--highwatermark", "8", "--lowwatermark", "3", "--dryrun")

        self.assertEqual(0, res.exit_code, res.output)
        self.assertEqual(entry_ids, self._remaining_ids(), "--dryrun must not delete anything")
        announced = re.search(r"Would delete (\d+) entries\.", res.output)
        self.assertIsNotNone(announced, res.output)

        res = self._rotate("--highwatermark", "8", "--lowwatermark", "3")

        self.assertIn(f"{announced.group(1)} entries deleted.", res.output)
        self.assertEqual(len(entry_ids) - int(announced.group(1)), len(self._remaining_ids()))

    def test_06_rotate_by_age(self):
        self._insert(age_days=10)
        recent_id = self._insert(age_days=1)

        res = self._rotate("--age", "5")

        self.assertEqual(0, res.exit_code, res.output)
        self.assertIn("1 entries deleted.", res.output)
        self.assertEqual({recent_id}, self._remaining_ids())

    def test_07_rotate_by_age_dryrun(self):
        entry_ids = {self._insert(age_days=10), self._insert(age_days=1)}

        res = self._rotate("--age", "5", "--dryrun")

        self.assertEqual(0, res.exit_code, res.output)
        self.assertIn("Would delete 1 entries.", res.output)
        self.assertEqual(entry_ids, self._remaining_ids(), "--dryrun must not delete anything")

    def test_08_rotate_by_age_in_chunks(self):
        # Five old entries in chunks of two take two full and one partial DELETE.
        for _ in range(5):
            self._insert(age_days=10)
        recent_id = self._insert(age_days=1)

        with _deleted_row_counts(Audit.__tablename__) as deleted_row_counts:
            res = self._rotate("--age", "5", "--chunksize", "2")

        self.assertEqual(0, res.exit_code, res.output)
        self.assertIn("5 entries deleted.", res.output)
        self.assertEqual([2, 2, 1], deleted_row_counts)
        self.assertEqual({recent_id}, self._remaining_ids())

    def test_09_rotate_by_config_applies_the_first_matching_rule(self):
        # An entry is kept by the first rule whose conditions it all meets, even if a later rule would delete it.
        entry_ids = self._insert_config_entries()

        res = self._rotate_with_config()

        self.assertEqual(0, res.exit_code, res.output)
        self.assertIn("Cleaning up 2 entries.", res.output)
        self.assertEqual({entry_ids["user check"], entry_ids["monitoring token list"], entry_ids["old enrollment"]},
                         self._remaining_ids())

    def test_10_rotate_by_config_dryrun(self):
        entry_ids = self._insert_config_entries()

        res = self._rotate_with_config("--dryrun")

        self.assertEqual(0, res.exit_code, res.output)
        self.assertIn("I would clean up 2 entries!", res.output)
        self.assertEqual(set(entry_ids.values()), self._remaining_ids(), "--dryrun must not delete anything")

    def test_11_rotate_by_config_in_chunks(self):
        entry_ids = self._insert_config_entries()

        with _deleted_row_counts(Audit.__tablename__) as deleted_row_counts:
            res = self._rotate_with_config("--chunksize", "1")

        self.assertEqual(0, res.exit_code, res.output)
        self.assertEqual(2, sum(deleted_row_counts), deleted_row_counts)
        self.assertEqual(1, max(deleted_row_counts), deleted_row_counts)
        self.assertEqual({entry_ids["user check"], entry_ids["monitoring token list"], entry_ids["old enrollment"]},
                         self._remaining_ids())

    def test_11b_rotate_by_config_deletes_at_most_1000_entries_per_statement(self):
        # Oracle refuses a list of more than 1000 values in one IN condition
        old_date = dt.datetime.now() - dt.timedelta(days=100)
        db.session.execute(Audit.__table__.insert(), [{"action": "GET /token/", "date": old_date}] * 1001)
        db.session.commit()

        with _deleted_row_counts(Audit.__tablename__) as deleted_row_counts:
            res = self._rotate_with_config()

        self.assertEqual(0, res.exit_code, res.output)
        self.assertIn("Cleaning up 1001 entries.", res.output)
        self.assertEqual([1000, 1], deleted_row_counts)
        self.assertEqual(set(), self._remaining_ids())

    def test_12_rotate_by_config_debug_names_the_rule_that_deletes_an_entry(self):
        entry_ids = self._insert_config_entries()

        res = self._rotate_with_config("--debug", "--dryrun")

        self.assertEqual(0, res.exit_code, res.output)
        self.assertIn(f"investigating log entry {entry_ids['old enrollment']}", res.output)
        self.assertIn(f"Deleting {entry_ids['monitoring check']} due to rule "
                      "{'rotate': 0, 'user': 'nagios', 'action': '/validate/check'}", res.output)
        self.assertNotIn(f"Deleting {entry_ids['old enrollment']} ", res.output)

    def test_13_rotate_works_on_the_audit_database(self):
        # With PI_AUDIT_SQL_URI the audit log lives in a database of its own, and that is the one that is rotated.
        main_database_id = self._insert(age_days=10)
        with self._separate_audit_database() as audit_engine:
            self._insert_into(audit_engine, "GET /old", age_days=10)
            self._insert_into(audit_engine, "GET /recent", age_days=1)

            res = self._rotate("--age", "5")

            self.assertEqual(0, res.exit_code, res.output)
            self.assertEqual(["GET /recent"], self._actions_in(audit_engine))
        self.assertEqual({main_database_id}, self._remaining_ids())

    def test_14_dryrun_counts_the_entries_of_the_audit_database(self):
        # All entries are in the audit database, none in the main database.
        with self._separate_audit_database() as audit_engine:
            for _ in range(3):
                self._insert_into(audit_engine, "GET /old", age_days=10)

            res = self._rotate("--age", "5", "--dryrun")
            self.assertEqual(0, res.exit_code, res.output)
            self.assertIn("Would delete 3 entries.", res.output)

            res = self._rotate("--highwatermark", "2", "--lowwatermark", "1", "--dryrun")
            self.assertEqual(0, res.exit_code, res.output)
            announced = re.search(r"Would delete (\d+) entries\.", res.output)
            self.assertIsNotNone(announced, res.output)
            res = self._rotate("--highwatermark", "2", "--lowwatermark", "1")
            self.assertIn(f"{announced.group(1)} entries deleted.", res.output)

    def test_15_dump_writes_the_entries_as_csv(self):
        old_id = self._insert("POST /token/init", age_days=10)
        recent_id = self._insert("GET /token/", age_days=0.01)

        res, rows = self._dump()

        self.assertEqual(0, res.exit_code, res.output)
        # The first column holds the id of the entry, the fifth one the action.
        self.assertEqual([[str(old_id), "POST /token/init"], [str(recent_id), "GET /token/"]],
                         [[row[0], row[4]] for row in rows])

    def test_16_dump_with_timelimit_leaves_out_older_entries(self):
        self._insert("POST /token/init", age_days=10)
        recent_id = self._insert("GET /token/", age_days=0.01)

        res, rows = self._dump("-t", "5d")

        self.assertEqual(0, res.exit_code, res.output)
        self.assertEqual([str(recent_id)], [row[0] for row in rows])

    def test_17_dump_rejects_an_unparsable_timelimit(self):
        res = self.app.test_cli_runner().invoke(pi_manage, ["audit", "dump", "-t", "five days"])

        self.assertEqual(2, res.exit_code, res.output)
        self.assertIn("Could not parse timelimit (five days)", res.output)

    @contextlib.contextmanager
    def _unmigrated_audit_database(self, old_entries: int, recent_entries: int) -> Iterator[sa.engine.Engine]:
        # A copy of tests/testdata/audit.sqlite as PI_AUDIT_SQL_URI. Its table has no column entry_version, as in an
        # audit database that was not migrated. The entries are written with plain SQL, because the model would
        # insert the missing column.
        import shutil
        import sqlite3
        import unittest.mock as mock

        with tempfile.TemporaryDirectory() as tmp_dir:
            audit_file = pathlib.Path(tmp_dir) / "audit.sqlite"
            shutil.copyfile(pathlib.Path(__file__).parent.parent / "testdata" / "audit.sqlite", audit_file)
            now = dt.datetime.now()
            with contextlib.closing(sqlite3.connect(audit_file)) as connection:
                columns = [column[1] for column in connection.execute("PRAGMA table_info(pidea_audit)")]
                self.assertNotIn("entry_version", columns)
                # The fixture holds entries of its own, the tests count only the ones written here.
                connection.execute("DELETE FROM pidea_audit")
                for age_days, count in ((10, old_entries), (0.01, recent_entries)):
                    for _ in range(count):
                        connection.execute("INSERT INTO pidea_audit (date, action) VALUES (?, ?)",
                                           ((now - dt.timedelta(days=age_days)).isoformat(sep=" "), "GET /token/"))
                connection.commit()
            audit_uri = f"sqlite:///{audit_file}"
            audit_engine = sa.create_engine(audit_uri)
            try:
                with mock.patch.dict(self.app.config, {"PI_AUDIT_SQL_URI": audit_uri}):
                    yield audit_engine
            finally:
                audit_engine.dispose()

    @staticmethod
    def _entry_count(audit_engine: sa.engine.Engine) -> int:
        with audit_engine.connect() as connection:
            return connection.execute(sa.text("SELECT COUNT(*) FROM pidea_audit")).scalar_one()

    def test_18_rotate_dryrun_counts_on_an_unmigrated_audit_db(self):
        with self._unmigrated_audit_database(old_entries=3, recent_entries=2) as audit_engine:
            res = self._rotate("--age", "5", "--dryrun")
            self.assertIsNone(res.exception, res.output)
            self.assertEqual(0, res.exit_code, res.output)
            self.assertIn("Would delete 3 entries.", res.output)

            res = self._rotate("--highwatermark", "1", "--lowwatermark", "0", "--dryrun")
            self.assertIsNone(res.exception, res.output)
            self.assertEqual(0, res.exit_code, res.output)
            self.assertIn("Would delete 5 entries.", res.output)

            self.assertEqual(5, self._entry_count(audit_engine), "--dryrun must not delete anything")

    def test_18a_rotate_by_config_on_an_unmigrated_audit_db(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            config_file = pathlib.Path(tmp_dir) / "audit.yaml"
            # A rule without a condition besides rotate never matches, so the rule needs one that every entry meets.
            config_file.write_text("- rotate: 1\n  action: .*\n")
            with self._unmigrated_audit_database(old_entries=3, recent_entries=2) as audit_engine:
                res = self._rotate("--config", str(config_file), "--dryrun")
                self.assertIsNone(res.exception, res.output)
                self.assertEqual(0, res.exit_code, res.output)
                self.assertRegex(res.output, r"Rule .* matched 3 times\.")
                self.assertEqual(5, self._entry_count(audit_engine), "--dryrun must not delete anything")

                res = self._rotate("--config", str(config_file))
                self.assertIsNone(res.exception, res.output)
                self.assertEqual(0, res.exit_code, res.output)
                self.assertRegex(res.output, r"Rule .* matched 3 times\.")
                self.assertEqual(2, self._entry_count(audit_engine))

    def _insert_entries_around_one_day(self) -> dict[str, int]:
        # Entries marked with AUDIT_ENTRY_VERSION_UTC are written in UTC, unmarked ones in local time of the server.
        # Of each kind one entry is 22 hours old and one 26 hours old, each on its own clock.
        utc = utc_now()
        local = dt.datetime.now()
        entry_ids = {}
        for action, date, entry_version in (("marked_younger", utc - dt.timedelta(hours=22), AUDIT_ENTRY_VERSION_UTC),
                                            ("marked_older", utc - dt.timedelta(hours=26), AUDIT_ENTRY_VERSION_UTC),
                                            ("unmarked_younger", local - dt.timedelta(hours=22), None),
                                            ("unmarked_older", local - dt.timedelta(hours=26), None)):
            entry = Audit(action=action, date=date, entry_version=entry_version)
            db.session.add(entry)
            db.session.flush()
            entry_ids[action] = entry.id
        db.session.commit()
        return entry_ids

    def test_19_rotate_by_age_uses_the_utc_clock(self):
        # In UTC-6 (UTC-5 in summer) a marked entry looks six hours younger on the local clock, so the one that is
        # 26 hours old in UTC would be kept by a rotation that measures it in local time.
        with non_utc_time_zone("America/Chicago"):
            entry_ids = self._insert_entries_around_one_day()

            res = self._rotate("--age", "1")

        self.assertIsNone(res.exception, res.output)
        self.assertEqual(0, res.exit_code, res.output)
        self.assertEqual({entry_ids["marked_younger"], entry_ids["unmarked_younger"]}, self._remaining_ids())
        # The cut-off is told in UTC with its offset
        self.assertRegex(res.output, r"Deleting entries older than .*\+00:00")

    def test_20_rotate_by_config_uses_the_utc_clock(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            config_file = pathlib.Path(tmp_dir) / "audit.yaml"
            # A rule without a condition besides rotate never matches, so the rule needs one that every entry meets.
            config_file.write_text("- rotate: 1\n  action: .*\n")
            with non_utc_time_zone("America/Chicago"):
                entry_ids = self._insert_entries_around_one_day()

                res = self._rotate("--config", str(config_file))

        self.assertIsNone(res.exception, res.output)
        self.assertEqual(0, res.exit_code, res.output)
        self.assertEqual({entry_ids["marked_younger"], entry_ids["unmarked_younger"]}, self._remaining_ids())
        self.assertRegex(res.output, r"Rule .* matched 2 times\.")

    def test_21_dump_refuses_an_audit_module_that_can_not_be_read(self):
        # The logger audit module only writes, it has no entries to dump.
        import unittest.mock as mock

        with mock.patch.dict(self.app.config, {"PI_AUDIT_MODULE": "privacyidea.lib.auditmodules.loggeraudit"}):
            res = self.app.test_cli_runner().invoke(pi_manage, ["audit", "dump"])

        self.assertEqual(1, res.exit_code, res.output)
        self.assertIsInstance(res.exception, SystemExit, res.exception)
        self.assertIn("privacyidea.lib.auditmodules.loggeraudit can not be dumped", res.output)

    def test_22_rotate_uses_the_engine_options_of_the_audit_module(self):
        # Like the SQL audit module, rotate takes the engine options from PI_AUDIT_SQL_OPTIONS and falls back to
        # SQLALCHEMY_ENGINE_OPTIONS. pool_pre_ping is understood by every database the tests run against.
        import unittest.mock as mock

        for config_key in ["PI_AUDIT_SQL_OPTIONS", "SQLALCHEMY_ENGINE_OPTIONS"]:
            with self.subTest(config_key=config_key), \
                    mock.patch.dict(self.app.config, {config_key: {"pool_pre_ping": True}}), \
                    mock.patch("privacyidea.cli.pimanage.audit.create_engine",
                               wraps=sa.create_engine) as create_engine:
                if config_key == "SQLALCHEMY_ENGINE_OPTIONS":
                    self.app.config.pop("PI_AUDIT_SQL_OPTIONS", None)
                res = self._rotate("--age", "5")

                self.assertEqual(0, res.exit_code, res.output)
                self.assertIs(True, create_engine.call_args.kwargs.get("pool_pre_ping"))

    def test_23_rotate_rejects_a_chunksize_below_one(self):
        for chunksize in ["0", "-1"]:
            res = self._rotate("--age", "5", "--chunksize", chunksize)
            self.assertEqual(2, res.exit_code, res.output)
            self.assertIn("--chunksize", res.output)


class PIManageBackupTestCase(CliTestCase):
    def test_01_pimanage_backup_help(self):
        runner = self.app.test_cli_runner()
        result = runner.invoke(pi_manage, ["backup", "create", "-h"])
        self.assertIn("-d, --directory DIRECTORY", result.output, result)
        self.assertIn("-c, --config_dir DIRECTORY", result.output, result)
        self.assertIn("-r, --radius_dir DIRECTORY", result.output, result)
        self.assertIn("-e, --enckey", result.output, result)
        result = runner.invoke(pi_manage, ["backup", "restore", "-h"])
        self.assertIn("Usage: cli backup restore [OPTIONS] BACKUP_FILE",
                      result.output, result)
        self.assertIn("--keep-db-uri", result.output, result)

    @staticmethod
    def _make_fake_tarfile(live_pi_cfg: pathlib.Path, backup_uri: str, include_cfg: bool = True,
                           include_sql: bool = True, include_enckey: bool = False,
                           dump_suffix: str = ".sqlite", archived_config: str | None = None) -> Callable:
        """
        Return a context manager that replaces ``tarfile.open`` with a fake
        that simulates:

        1. Iterating members – yields fake members whose ``name`` attributes
           match the relative paths inside the archive. Which members appear
           is controlled by ``include_cfg`` / ``include_sql`` /
           ``include_enckey`` so tests can exercise the missing-file branches.

        2. ``extractfile`` – returns the archived pi.cfg (with ``backup_uri``)
           for the pi.cfg member, which the restore reads before it extracts
           anything.

        3. ``extractall`` – writes the backup content (``backup_uri``) into
           ``live_pi_cfg`` and creates a placeholder SQL file, mimicking a
           real extraction.

        The ``backup_restore`` command opens the archive twice (once to list,
        once to extract), so the fake supports both uses.

        ``dump_suffix`` selects the database engine the archive claims to come
        from, which has to match the engine of ``backup_uri``: ".sqlite" for
        SQLite, ".sql" for MySQL/MariaDB, ".pgsql" for PostgreSQL.

        ``archived_config`` replaces the content of the archived pi.cfg, which
        is otherwise built from ``backup_uri``.
        """
        import unittest.mock as mock

        sql_file_path = live_pi_cfg.parent / f"dbdump-20240101-1200{dump_suffix}"
        cfg_rel = str(live_pi_cfg).lstrip("/")
        sql_rel = str(sql_file_path).lstrip("/")
        enckey_rel = str(live_pi_cfg.parent / "enckey").lstrip("/")

        def make_member(name):
            m = mock.MagicMock()
            m.name = name
            return m

        if archived_config is None:
            archived_config = (
                f'SQLALCHEMY_DATABASE_URI = {repr(backup_uri)}\n' if backup_uri else ''
            ) + 'SECRET_KEY = "secret"\n'

        members = []
        if include_cfg:
            members.append(make_member(cfg_rel))
        if include_sql:
            members.append(make_member(sql_rel))
        if include_enckey:
            members.append(make_member(enckey_rel))

        @contextlib.contextmanager
        def fake_tarfile_open(*args, **kwargs):
            tf = mock.MagicMock()
            # Fresh iterator each open() so the listing pass and the
            # extraction pass both see the same members.
            tf.__iter__.return_value = iter(list(members))

            def fake_extractfile(member: mock.MagicMock) -> io.BytesIO | None:
                return io.BytesIO(archived_config.encode()) if member.name == cfg_rel else None

            def fake_extractall(path="/", **kw):
                live_pi_cfg.write_text(archived_config)
                sql_file_path.write_text("-- sql dump placeholder\n")

            tf.extractfile = fake_extractfile
            tf.extractall = fake_extractall
            yield tf

        return fake_tarfile_open

    def _run_restore_with_mocks(self, live_pi_cfg, backup_uri, live_uri):
        """
        Invoke ``backup restore --keep-db-uri fake.tgz`` with all external
        calls mocked so the test is fully self-contained:

        - ``tarfile.open`` is replaced by :meth:`_make_fake_tarfile` which
          fakes archive listing (iteration) and extraction.
        - ``shutil.copyfile`` is patched out because for SQLite URIs the
          restore command would try to copy the dump to the database path
          which does not exist in the test environment. The extracted dump
          itself lies in the temporary directory and is removed for real.

        Before invoking the command, ``live_pi_cfg`` is written with
        ``live_uri`` so that ``--keep-db-uri`` has an existing config to read.
        After extraction the fake tar overwrites it with ``backup_uri``;
        the command should then patch it back to ``live_uri``.
        """
        import unittest.mock as mock

        # Pre-populate the live config that --keep-db-uri will read BEFORE
        # extraction.  The fake tar extraction will overwrite this with
        # backup_uri; the command must then restore it to live_uri.
        live_pi_cfg.write_text(
            f'SQLALCHEMY_DATABASE_URI = {repr(live_uri)}\n'
            'SECRET_KEY = "secret"\n'
        )

        runner = self.app.test_cli_runner()
        with mock.patch("privacyidea.cli.pimanage.backup.tarfile.open",
                        side_effect=self._make_fake_tarfile(live_pi_cfg, backup_uri)):
            with mock.patch("privacyidea.cli.pimanage.backup.shutil.copyfile"):
                return runner.invoke(
                    pi_manage,
                    ["backup", "restore", "--keep-db-uri", "fake.tgz"],
                )

    def test_02_keep_db_uri_replaces_backup_uri_in_config(self):
        """
        Core --keep-db-uri behaviour: after a restore the pi.cfg on disk must
        contain the *live* URI (the one that was there before the restore), not
        the URI that was stored inside the backup archive.
        """
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp = pathlib.Path(tmp_dir)
            live_pi_cfg = tmp / "pi.cfg"

            live_uri = "sqlite:////live/data.sqlite"
            backup_uri = "sqlite:////backup/data.sqlite"

            result = self._run_restore_with_mocks(live_pi_cfg, backup_uri, live_uri)

            # Assert the command completed successfully before checking file contents.
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIsNone(result.exception, result.exception)

            final_text = live_pi_cfg.read_text()
            # The live URI must survive the restore.
            self.assertIn(repr(live_uri), final_text, final_text)
            # The backup URI must have been replaced.
            self.assertNotIn(repr(backup_uri), final_text, final_text)
            # The operator must be told which source was used.
            self.assertIn("using database URI from live config", result.output, result.output)
            # No enckey member in the fake archive -> the operator must be warned
            # so they don't silently end up with a backup missing the encryption key.
            self.assertIn("NO FILE 'enckey' CONTAINED", result.output, result.output)

    def test_03_keep_db_uri_live_config_unreadable_falls_back_to_backup(self):
        """
        When --keep-db-uri is given but the live pi.cfg cannot be parsed
        (e.g. it is syntactically broken), the restore must:

        - emit a warning so the operator knows why the flag was ignored, and
        - complete successfully using the URI from the backup archive.
        """
        import unittest.mock as mock

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp = pathlib.Path(tmp_dir)
            live_pi_cfg = tmp / "pi.cfg"
            backup_uri = "sqlite:////backup/data.sqlite"

            # Write a syntactically invalid Python file so Flask's from_pyfile
            # raises a SyntaxError, triggering the fallback path.
            live_pi_cfg.write_text("this is not valid python !!!\n")

            runner = self.app.test_cli_runner()
            with mock.patch("privacyidea.cli.pimanage.backup.tarfile.open",
                            side_effect=self._make_fake_tarfile(live_pi_cfg, backup_uri)):
                with mock.patch("privacyidea.cli.pimanage.backup.shutil.copyfile"):
                    result = runner.invoke(
                        pi_manage,
                        ["backup", "restore", "--keep-db-uri", "fake.tgz"],
                    )

            # Assert the command completed successfully.
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIsNone(result.exception, result.exception)

            # A warning about the read failure must appear in the output.
            self.assertIn("could not read live config", result.output, result.output)
            # The operator must also be told the backup URI is being used.
            self.assertIn("Using database URI from backup", result.output, result.output)

    def test_04_missing_config_file_exits(self):
        """
        If the archive does not contain a pi.cfg, the restore must abort with
        exit code 2 and a clear error message – it must NOT fall through to
        the extraction step.
        """
        import unittest.mock as mock

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp = pathlib.Path(tmp_dir)
            live_pi_cfg = tmp / "pi.cfg"

            fake = self._make_fake_tarfile(
                live_pi_cfg, "sqlite:////backup/data.sqlite",
                include_cfg=False, include_sql=True,
            )
            runner = self.app.test_cli_runner()
            with mock.patch("privacyidea.cli.pimanage.backup.tarfile.open",
                            side_effect=fake):
                result = runner.invoke(pi_manage,
                                       ["backup", "restore", "fake.tgz"])

            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("Missing config file pi.cfg", result.output, result.output)
            # The fake's extractall would have created the SQL file; ensure we
            # bailed out before extraction.
            self.assertFalse((tmp / "dbdump-20240101-1200.sqlite").exists())

    def test_05_missing_sql_file_exits(self):
        """
        If the archive contains pi.cfg but no SQL dump, the restore must abort
        with exit code 2.
        """
        import unittest.mock as mock

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp = pathlib.Path(tmp_dir)
            live_pi_cfg = tmp / "pi.cfg"

            fake = self._make_fake_tarfile(
                live_pi_cfg, "sqlite:////backup/data.sqlite",
                include_cfg=True, include_sql=False,
            )
            runner = self.app.test_cli_runner()
            with mock.patch("privacyidea.cli.pimanage.backup.tarfile.open",
                            side_effect=fake):
                result = runner.invoke(pi_manage,
                                       ["backup", "restore", "fake.tgz"])

            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("Missing database dump", result.output, result.output)
            self.assertFalse((tmp / "dbdump-20240101-1200.sqlite").exists())

    def test_06_unreadable_archive_exits(self):
        """
        If ``tarfile.open`` fails (corrupt archive, missing file, ...) the
        restore must abort with exit code 2 and surface the underlying error.
        """
        import tarfile as _tarfile
        import unittest.mock as mock

        runner = self.app.test_cli_runner()
        with mock.patch("privacyidea.cli.pimanage.backup.tarfile.open",
                        side_effect=_tarfile.ReadError("not a gzip file")):
            result = runner.invoke(pi_manage,
                                   ["backup", "restore", "fake.tgz"])

        self.assertEqual(result.exit_code, 2, result.output)
        self.assertIn("Unable to open backup file", result.output, result.output)
        self.assertIn("not a gzip file", result.output, result.output)

    def test_07_write_mysql_defaults_handles_missing_password(self):
        """
        A SQLALCHEMY_DATABASE_URI without a password yields
        url.password is None. _write_mysql_defaults must still produce a
        valid mysql defaults file (Python 3.12+ ConfigParser requires string
        values).
        """
        import configparser
        from sqlalchemy.engine.url import make_url
        from privacyidea.cli.pimanage.backup import _write_mysql_defaults

        with tempfile.TemporaryDirectory() as tmp_dir:
            defaults_file = pathlib.Path(tmp_dir) / "mysql.cnf"
            # URI without password — url.password is None
            url = make_url("mysql+pymysql://privacyidea@127.0.0.1/privacyidea_test")
            self.assertIsNone(url.password)

            _write_mysql_defaults(defaults_file, url)

            cp = configparser.ConfigParser(interpolation=None)
            cp.read(defaults_file)
            self.assertEqual('"privacyidea"', cp["client"]["user"])
            self.assertEqual('""', cp["client"]["password"])

        # A percent-encoded password reaches the client decoded, and the '%' it
        # decodes to must be written verbatim — the default ConfigParser
        # BasicInterpolation would otherwise reject it.
        with tempfile.TemporaryDirectory() as tmp_dir:
            defaults_file = pathlib.Path(tmp_dir) / "mysql.cnf"
            url = make_url("mysql+pymysql://privacyidea:ab%25cd@127.0.0.1/privacyidea_test")
            self.assertEqual("ab%cd", url.password)

            _write_mysql_defaults(defaults_file, url)

            cp = configparser.ConfigParser(interpolation=None)
            cp.read(defaults_file)
            self.assertEqual('"ab%cd"', cp["client"]["password"])

    def test_07a_mysql_defaults_quotes_values_for_the_option_file_parser(self):
        """
        Values in a MySQL option file are quoted, their backslashes doubled and
        their double quotes escaped: an unquoted value ends at a '#', which
        would truncate the password, the option file parser expands backslash
        escapes inside the value, and an unescaped '"' ends the quoted part, so
        that a '#' behind it starts a comment again.
        """
        import configparser
        from sqlalchemy.engine.url import make_url
        from privacyidea.cli.pimanage.backup import _write_mysql_defaults

        for encoded, quoted in [("ab%23cd", '"ab#cd"'),
                                ("ab%5Ccd", '"ab\\\\cd"'),
                                ("ab%22cd", '"ab\\"cd"'),
                                ("ab%22%23cd", '"ab\\"#cd"'),
                                ("ab cd", '"ab cd"')]:
            with tempfile.TemporaryDirectory() as tmp_dir:
                defaults_file = pathlib.Path(tmp_dir) / "mysql.cnf"
                url = make_url(f"mysql+pymysql://privacyidea:{encoded}@127.0.0.1/privacyidea_test")

                _write_mysql_defaults(defaults_file, url)

                cp = configparser.ConfigParser(interpolation=None)
                cp.read(defaults_file)
                self.assertEqual(quoted, cp["client"]["password"], encoded)

    def test_08_backup_create_aborts_on_dump_failure(self):
        """
        A failed mysqldump must NOT be packaged as a successful backup. The
        command must exit non-zero and write no backup file. This guards against
        the silent-failure mode where a non-zero mysqldump exit (e.g. a MariaDB
        Galera cluster rejecting LOCK TABLE on sequences) was ignored and a
        partial/empty dump got tar'd up and reported as "Backup written".
        """
        import unittest.mock as mock

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp = pathlib.Path(tmp_dir)
            backup_dir = tmp / "backup"
            config_dir = tmp / "config"
            config_dir.mkdir()
            enc_file = tmp / "enckey"
            enc_file.write_bytes(b"x" * 96)

            def failing_run(cmd, **kwargs):
                # Simulate mysqldump writing a partial dump and then exiting
                # non-zero, so the cleanup that removes the partial file runs.
                if "-r" in cmd:
                    pathlib.Path(cmd[cmd.index("-r") + 1]).write_text("-- partial\n")
                result = mock.MagicMock()
                result.returncode = 1
                return result

            runner = self.app.test_cli_runner()
            with mock.patch.dict(self.app.config, {
                "SQLALCHEMY_DATABASE_URI": "mysql+pymysql://u:p@localhost/pi_test",
                "PI_ENCFILE": str(enc_file)}):
                with mock.patch("privacyidea.cli.pimanage.backup.subprocess.run",
                                side_effect=failing_run):
                    result = runner.invoke(pi_manage, [
                        "backup", "create",
                        "-d", str(backup_dir),
                        "-c", str(config_dir)])

            self.assertNotEqual(result.exit_code, 0, result.output)
            self.assertIn("Database dump failed", result.output, result.output)
            written = list(backup_dir.glob("*.tgz")) if backup_dir.exists() else []
            self.assertEqual(written, [],
                             f"a backup file was written despite the dump failing: {written}")
            # The partial dump must be cleaned up, not left behind.
            leftover = list(backup_dir.glob("*.sql")) if backup_dir.exists() else []
            self.assertEqual(leftover, [],
                             f"a partial dump file was left behind: {leftover}")

    def test_09_backup_restore_aborts_on_mysql_failure(self):
        """
        A failed `mysql` restore must exit non-zero and keep the extracted dump
        file for inspection/retry instead of deleting it and reporting success.
        """
        import unittest.mock as mock

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp = pathlib.Path(tmp_dir)
            live_pi_cfg = tmp / "pi.cfg"
            backup_uri = "mysql+pymysql://u:p@localhost/pi_test"
            # The fake tar extraction (re)creates this dump alongside pi.cfg.
            sqlfile = tmp / "dbdump-20240101-1200.sql"

            def failing_mysql(cmd, **kwargs):
                # The only subprocess in the mysql restore path is `mysql`; make
                # it fail so the abort-and-keep-dump branch runs.
                result = mock.MagicMock()
                result.returncode = 1
                return result

            runner = self.app.test_cli_runner()
            with mock.patch("privacyidea.cli.pimanage.backup.tarfile.open",
                            side_effect=self._make_fake_tarfile(live_pi_cfg, backup_uri,
                                                                dump_suffix=".sql")):
                with mock.patch("privacyidea.cli.pimanage.backup.shutil.which", return_value="/usr/bin/mysql"):
                    with mock.patch("privacyidea.cli.pimanage.backup.subprocess.run",
                                    side_effect=failing_mysql):
                        result = runner.invoke(pi_manage, [
                            "backup", "restore", "ignored.tgz"])

            self.assertNotEqual(result.exit_code, 0, result.output)
            self.assertIn("Database restore failed", result.output, result.output)
            # The dump must be kept for inspection, not unlinked.
            self.assertTrue(sqlfile.exists(),
                            "dump file was deleted despite the restore failing")

    def test_10_backend_family_covers_all_drivers_of_an_engine(self):
        """
        The engine is derived from the SQLAlchemy backend name, so every driver
        of a supported engine maps to the same backup implementation, and an
        engine without backup support is rejected with a readable message.
        """
        from privacyidea.cli.pimanage.backup import (MYSQL, POSTGRESQL, SQLITE, _backend_family,
                                                     _database_url)

        for uri, expected in [
                ("sqlite:////var/lib/privacyidea/data.sqlite", SQLITE),
                ("mysql+pymysql://u:p@127.0.0.1/pi", MYSQL),
                ("mysql+mysqldb://u:p@127.0.0.1/pi", MYSQL),
                ("mariadb+pymysql://u:p@127.0.0.1/pi", MYSQL),
                ("postgresql://u:p@127.0.0.1/pi", POSTGRESQL),
                ("postgresql+psycopg2://u:p@127.0.0.1/pi", POSTGRESQL),
                ("postgresql+psycopg://u:p@127.0.0.1/pi", POSTGRESQL)]:
            self.assertEqual(expected, _backend_family(_database_url(uri)), uri)

        with self.assertRaises(SystemExit) as cm:
            _backend_family(_database_url("oracle+oracledb://u:p@127.0.0.1/pi"))
        self.assertEqual(2, cm.exception.code)

    def test_11_database_url_rejects_unusable_uris(self):
        """
        A missing, unparsable or database-less URI aborts with exit code 2
        instead of running a client command against nothing, and the password is
        not echoed while doing so.
        """
        from privacyidea.cli.pimanage.backup import _database_url

        for uri in [None, "", "://nonsense", "mysql+pymysql://u:secret@127.0.0.1/"]:
            with self.assertRaises(SystemExit) as cm:
                _database_url(uri)
            self.assertEqual(2, cm.exception.code, uri)

    def test_12_postgresql_dump_and_restore_command(self):
        """
        The PostgreSQL dump is taken with pg_dump and replayed with psql. The
        dump has to be replayable into a database that still holds the old
        schema (--clean --if-exists) and by a role that owns neither the schema
        nor its objects (--no-owner, --no-privileges, --no-comments), the
        restore has to be all-or-nothing (--single-transaction with
        ON_ERROR_STOP), and neither command may wait for a password prompt
        (--no-password). The password is passed in the environment, never on the
        command line.
        """
        import unittest.mock as mock
        from privacyidea.cli.pimanage.backup import (_dump_postgresql, _restore_postgresql,
                                                     _database_url)

        url = _database_url("postgresql+psycopg2://pi:se%40cret@db.example.net:5433/pi_test?sslmode=require")

        with tempfile.TemporaryDirectory() as tmp_dir:
            sqlfile = pathlib.Path(tmp_dir) / "dbdump-20240101-1200.pgsql"
            sqlfile.write_text("-- dump\n")
            calls = []

            def record(cmd: list[str], **kwargs: Any) -> mock.MagicMock:
                calls.append((cmd, kwargs))
                result = mock.MagicMock()
                result.returncode = 0
                return result

            with mock.patch("privacyidea.cli.pimanage.backup.subprocess.run", side_effect=record):
                _dump_postgresql(url, sqlfile)
                _restore_postgresql(url, sqlfile)

        dump_cmd, dump_kwargs = calls[0]
        restore_cmd, restore_kwargs = calls[1]

        self.assertEqual("pg_dump", dump_cmd[0])
        for option in ["--clean", "--if-exists", "--no-owner", "--no-privileges", "--no-comments",
                       "--no-password"]:
            self.assertIn(option, dump_cmd)
        self.assertEqual("pi_test", dump_cmd[dump_cmd.index("--dbname") + 1])
        self.assertEqual("db.example.net", dump_cmd[dump_cmd.index("--host") + 1])
        self.assertEqual("5433", dump_cmd[dump_cmd.index("--port") + 1])
        self.assertEqual("pi", dump_cmd[dump_cmd.index("--username") + 1])

        self.assertEqual("psql", restore_cmd[0])
        self.assertIn("--single-transaction", restore_cmd)
        self.assertIn("--no-psqlrc", restore_cmd)
        self.assertEqual("ON_ERROR_STOP=on", restore_cmd[restore_cmd.index("--set") + 1])
        self.assertIn("--no-password", restore_cmd)

        for cmd, kwargs in (calls[0], calls[1]):
            # The decoded password goes into the environment, so it shows up
            # neither in the process list nor in a file inside the backup.
            self.assertEqual("se@cret", kwargs["env"]["PGPASSWORD"])
            self.assertEqual("require", kwargs["env"]["PGSSLMODE"])
            self.assertNotIn("se@cret", " ".join(cmd))

        # A successful restore consumes the extracted dump.
        self.assertFalse(sqlfile.exists())

    def test_13_postgresql_connection_args_follow_the_driver(self):
        """
        The client is pointed at the database the driver of privacyIDEA would
        connect to: a URI without host and port connects over the local socket,
        so neither option may be passed; a host in the query part replaces the
        host of the URI; and a host given more than once - the failover syntax
        of SQLAlchemy - reaches the client as the multi-host list of libpq,
        instead of only its last entry. Connection parameters that cannot be
        applied are reported instead of being dropped silently.
        """
        from privacyidea.cli.pimanage.backup import (_database_url, _postgresql_connection_args,
                                                     _postgresql_driver_parameters, _postgresql_env)

        def args_and_env(uri: str) -> tuple[list[str], dict[str, str]]:
            parameters = _postgresql_driver_parameters(_database_url(uri))
            return _postgresql_connection_args(parameters), _postgresql_env(parameters)

        args, env = args_and_env("postgresql:///pi_test?keepalives=1")
        self.assertNotIn("--host", args)
        self.assertNotIn("--port", args)
        self.assertNotIn("--username", args)
        self.assertNotIn("PGPASSWORD", env)

        # A socket directory given in the query is where privacyIDEA connects.
        args, _ = args_and_env("postgresql:///pi_test?host=/var/run/postgresql")
        self.assertEqual("/var/run/postgresql", args[args.index("--host") + 1])

        # ... and it replaces the host of the URI, rather than being ignored.
        args, _ = args_and_env("postgresql://pi@dbhost:5432/pi_test?host=/var/run/postgresql")
        self.assertEqual("/var/run/postgresql", args[args.index("--host") + 1])
        self.assertNotIn("dbhost", args)

        # A repeated host is a list of servers to try, not a single host.
        args, _ = args_and_env("postgresql://pi@/pi_test?host=h1:5432&host=h2:5433")
        self.assertEqual("h1,h2", args[args.index("--host") + 1])
        self.assertEqual("5432,5433", args[args.index("--port") + 1])

    def test_14_postgresql_dump_failure_keeps_no_partial_dump(self):
        """
        A failed pg_dump must not be packaged as a successful backup: the
        command exits non-zero, no archive is written and the partial dump is
        removed.
        """
        import unittest.mock as mock

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp = pathlib.Path(tmp_dir)
            backup_dir = tmp / "backup"
            config_dir = tmp / "config"
            config_dir.mkdir()
            enc_file = tmp / "enckey"
            enc_file.write_bytes(b"x" * 96)

            def failing_run(cmd: list[str], **kwargs: Any) -> mock.MagicMock:
                # pg_dump writes a partial dump and then exits non-zero, so the
                # cleanup that removes the partial file runs.
                pathlib.Path(cmd[cmd.index("--file") + 1]).write_text("-- partial\n")
                result = mock.MagicMock()
                result.returncode = 1
                return result

            runner = self.app.test_cli_runner()
            with mock.patch.dict(self.app.config, {
                    "SQLALCHEMY_DATABASE_URI": "postgresql+psycopg2://u:p@localhost/pi_test",
                    "PI_ENCFILE": str(enc_file)}):
                with mock.patch("privacyidea.cli.pimanage.backup.subprocess.run",
                                side_effect=failing_run):
                    result = runner.invoke(pi_manage, [
                        "backup", "create",
                        "-d", str(backup_dir),
                        "-c", str(config_dir)])

            self.assertNotEqual(result.exit_code, 0, result.output)
            self.assertIn("Database dump failed", result.output, result.output)
            written = list(backup_dir.glob("*.tgz")) if backup_dir.exists() else []
            self.assertEqual([], written,
                             f"a backup file was written despite the dump failing: {written}")
            leftover = list(backup_dir.glob("*.pgsql")) if backup_dir.exists() else []
            self.assertEqual([], leftover,
                             f"a partial dump file was left behind: {leftover}")

    def test_15_missing_client_command_names_the_package(self):
        """
        On an installation without the database client package, the command
        names the missing binary and the package to install instead of failing
        with a traceback.
        """
        import unittest.mock as mock

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp = pathlib.Path(tmp_dir)
            config_dir = tmp / "config"
            config_dir.mkdir()
            enc_file = tmp / "enckey"
            enc_file.write_bytes(b"x" * 96)

            runner = self.app.test_cli_runner()
            with mock.patch.dict(self.app.config, {
                    "SQLALCHEMY_DATABASE_URI": "postgresql+psycopg2://u:p@localhost/pi_test",
                    "PI_ENCFILE": str(enc_file)}):
                with mock.patch("privacyidea.cli.pimanage.backup.subprocess.run",
                                side_effect=FileNotFoundError("pg_dump")):
                    result = runner.invoke(pi_manage, [
                        "backup", "create",
                        "-d", str(tmp / "backup"),
                        "-c", str(config_dir)])

            self.assertEqual(2, result.exit_code, result.output)
            self.assertIn("Could not find the 'pg_dump' command", result.output, result.output)
            self.assertIn("postgresql-client", result.output, result.output)

    def test_16_restore_refuses_a_dump_from_another_engine(self):
        """
        A dump can only be replayed by the engine that wrote it. Restoring a
        MySQL dump onto a PostgreSQL URI has to abort before any client command
        runs and before any file of the archive is extracted, so neither the
        target database nor the configuration on disk is changed.
        """
        import unittest.mock as mock

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp = pathlib.Path(tmp_dir)
            live_pi_cfg = tmp / "pi.cfg"
            backup_uri = "postgresql+psycopg2://u:p@localhost/pi_test"

            runner = self.app.test_cli_runner()
            with mock.patch("privacyidea.cli.pimanage.backup.tarfile.open",
                            side_effect=self._make_fake_tarfile(live_pi_cfg, backup_uri,
                                                                dump_suffix=".sql")):
                with mock.patch("privacyidea.cli.pimanage.backup.subprocess.run") as run_mock:
                    result = runner.invoke(pi_manage, ["backup", "restore", "ignored.tgz"])

            self.assertEqual(2, result.exit_code, result.output)
            self.assertIn("MySQL/MariaDB dump", result.output, result.output)
            self.assertIn("PostgreSQL", result.output, result.output)
            self.assertIn("Nothing was restored", result.output, result.output)
            run_mock.assert_not_called()
            # The fake extraction would have written both files.
            self.assertFalse(live_pi_cfg.exists(), "the configuration was extracted despite the refusal")
            self.assertFalse((tmp / "dbdump-20240101-1200.sql").exists(),
                             "the dump was extracted despite the refusal")

    def test_16b_keep_db_uri_refuses_another_engine_without_touching_the_config(self):
        """
        With --keep-db-uri the engine of the live URI is the one the dump has to
        match. A mismatch aborts with the live pi.cfg left exactly as it was.
        """
        import unittest.mock as mock

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp = pathlib.Path(tmp_dir)
            live_pi_cfg = tmp / "pi.cfg"
            live_config = 'SQLALCHEMY_DATABASE_URI = "postgresql+psycopg2://u:p@localhost/pi_live"\n'
            live_pi_cfg.write_text(live_config)

            runner = self.app.test_cli_runner()
            with mock.patch("privacyidea.cli.pimanage.backup.tarfile.open",
                            side_effect=self._make_fake_tarfile(live_pi_cfg, "sqlite:////backup/data.sqlite")):
                result = runner.invoke(pi_manage, ["backup", "restore", "--keep-db-uri", "ignored.tgz"])

            self.assertEqual(2, result.exit_code, result.output)
            self.assertIn("SQLite dump", result.output, result.output)
            self.assertEqual(live_config, live_pi_cfg.read_text())
            self.assertFalse((tmp / "dbdump-20240101-1200.sqlite").exists())

    def test_16c_restore_needs_the_client_command_before_extracting(self):
        """
        Without the client command that replays the dump, the restore names the
        package to install and aborts before any file of the archive is
        extracted.
        """
        import unittest.mock as mock

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp = pathlib.Path(tmp_dir)
            live_pi_cfg = tmp / "pi.cfg"

            runner = self.app.test_cli_runner()
            with mock.patch("privacyidea.cli.pimanage.backup.tarfile.open",
                            side_effect=self._make_fake_tarfile(live_pi_cfg, "postgresql://u:p@localhost/pi_test",
                                                                dump_suffix=".pgsql")):
                with mock.patch("privacyidea.cli.pimanage.backup.shutil.which", return_value=None):
                    with mock.patch("privacyidea.cli.pimanage.backup.subprocess.run") as run_mock:
                        result = runner.invoke(pi_manage, ["backup", "restore", "ignored.tgz"])

            self.assertEqual(2, result.exit_code, result.output)
            self.assertIn("Could not find the 'psql' command", result.output, result.output)
            self.assertIn("postgresql-client", result.output, result.output)
            run_mock.assert_not_called()
            self.assertFalse(live_pi_cfg.exists())
            self.assertFalse((tmp / "dbdump-20240101-1200.pgsql").exists())

    def test_16d_archived_config_without_database_uri_is_refused(self):
        """
        A pi.cfg in the archive that names no database is reported before any
        file of the archive is extracted.
        """
        import unittest.mock as mock

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp = pathlib.Path(tmp_dir)
            live_pi_cfg = tmp / "pi.cfg"

            runner = self.app.test_cli_runner()
            with mock.patch("privacyidea.cli.pimanage.backup.tarfile.open",
                            side_effect=self._make_fake_tarfile(live_pi_cfg, "")):
                result = runner.invoke(pi_manage, ["backup", "restore", "ignored.tgz"])

            self.assertEqual(2, result.exit_code, result.output)
            self.assertIn("No SQLALCHEMY_DATABASE_URI found", result.output, result.output)
            self.assertFalse(live_pi_cfg.exists())
            self.assertFalse((tmp / "dbdump-20240101-1200.sqlite").exists())

    def test_16e_archived_config_linking_out_of_the_archive_is_refused(self):
        """
        A pi.cfg in the archive that is a symbolic link to a file outside the
        archive is reported as unreadable before any file of the archive is
        extracted. The link is not followed to the file it names on the
        restoring machine, even though that file exists and is a valid
        configuration.
        """
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp = pathlib.Path(tmp_dir)
            restore_dir = tmp / "restore"
            outside_config = tmp / "outside" / "pi.cfg"
            outside_config.parent.mkdir()
            outside_config.write_text(f"SQLALCHEMY_DATABASE_URI = {f'sqlite:///{tmp}/outside/data.sqlite'!r}\n")
            dump_file = restore_dir / "dbdump-20240101-1200.sqlite"
            dump_content = b"-- sql dump placeholder\n"
            archive_file = tmp / "backup.tgz"
            with tarfile.open(archive_file, "w:gz") as archive:
                config_link = tarfile.TarInfo(str(restore_dir / "pi.cfg").lstrip("/"))
                config_link.type = tarfile.SYMTYPE
                config_link.linkname = "../outside/pi.cfg"
                archive.addfile(config_link)
                dump_member = tarfile.TarInfo(str(dump_file).lstrip("/"))
                dump_member.size = len(dump_content)
                archive.addfile(dump_member, io.BytesIO(dump_content))

            runner = self.app.test_cli_runner()
            result = runner.invoke(pi_manage, ["backup", "restore", str(archive_file)])

            self.assertEqual(2, result.exit_code, result.output)
            self.assertIn(f"The config file {restore_dir / 'pi.cfg'} in the backup file cannot be read.",
                          result.output, result.output)
            self.assertFalse(os.path.lexists(restore_dir / "pi.cfg"), "the link was extracted despite the refusal")
            self.assertFalse(dump_file.exists(), "the dump was extracted despite the refusal")
            self.assertFalse((tmp / "outside" / "data.sqlite").exists())

    def test_16g_archive_with_a_special_file_is_refused_before_extracting(self):
        """
        A backup holds regular files, directories and links. An archive that also contains e.g. a FIFO is refused
        before any of its files is extracted.
        """
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp = pathlib.Path(tmp_dir)
            restore_dir = tmp / "restore"
            config_content = f"SQLALCHEMY_DATABASE_URI = {f'sqlite:///{tmp}/data.sqlite'!r}\n".encode()
            dump_content = b"-- sql dump placeholder\n"
            archive_file = tmp / "backup.tgz"
            with tarfile.open(archive_file, "w:gz") as archive:
                for name, content in [("pi.cfg", config_content), ("dbdump-20240101-1200.sqlite", dump_content)]:
                    member = tarfile.TarInfo(str(restore_dir / name).lstrip("/"))
                    member.size = len(content)
                    archive.addfile(member, io.BytesIO(content))
                fifo = tarfile.TarInfo(str(restore_dir / "fifo").lstrip("/"))
                fifo.type = tarfile.FIFOTYPE
                archive.addfile(fifo)

            runner = self.app.test_cli_runner()
            result = runner.invoke(pi_manage, ["backup", "restore", str(archive_file)])

            self.assertEqual(2, result.exit_code, result.output)
            self.assertIn("nothing was restored", result.output, result.output)
            self.assertIn("fifo: not a regular file, directory or link", result.output, result.output)
            self.assertFalse(restore_dir.exists(), "files were extracted despite the refusal")

    def test_16h_extraction_keeps_links_to_absolute_paths_and_permissions(self):
        """
        A configuration can link to a file outside of it by its absolute path, e.g. the certificates of a FreeRADIUS
        configuration. Such a link is restored, and so are the permissions of the files, e.g. of the encryption key.
        """
        from privacyidea.cli.pimanage.backup import _extract_backup, _refused_member

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp = pathlib.Path(tmp_dir)
            restore_dir = tmp / "restore"
            key_content = b"0123456789abcdef"
            archive_file = tmp / "backup.tgz"
            with tarfile.open(archive_file, "w:gz") as archive:
                link = tarfile.TarInfo(str(restore_dir / "ca.pem").lstrip("/"))
                link.type = tarfile.SYMTYPE
                link.linkname = "/etc/ssl/certs/ca-certificates.crt"
                archive.addfile(link)
                key = tarfile.TarInfo(str(restore_dir / "enckey").lstrip("/"))
                key.size = len(key_content)
                key.mode = 0o400
                archive.addfile(key, io.BytesIO(key_content))

            with tarfile.open(archive_file, "r:gz") as archive:
                self.assertEqual([None, None], [_refused_member(member) for member in archive])
                _extract_backup(archive)

            self.assertTrue((restore_dir / "ca.pem").is_symlink())
            self.assertEqual("/etc/ssl/certs/ca-certificates.crt", os.readlink(restore_dir / "ca.pem"))
            self.assertEqual(key_content, (restore_dir / "enckey").read_bytes())
            self.assertEqual(0o400, (restore_dir / "enckey").stat().st_mode & 0o777)

    def test_16f_archived_config_that_is_no_python_is_refused(self):
        """
        A pi.cfg in the archive that cannot be parsed is reported together with
        the parse error before any file of the archive is extracted, and the
        live pi.cfg stays exactly as it was.
        """
        import unittest.mock as mock

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp = pathlib.Path(tmp_dir)
            live_pi_cfg = tmp / "pi.cfg"
            live_config = 'SQLALCHEMY_DATABASE_URI = "sqlite:////live/data.sqlite"\n'
            live_pi_cfg.write_text(live_config)
            broken_config = 'SQLALCHEMY_DATABASE_URI = "sqlite:////backup/data.sqlite"\nSECRET_KEY = "unterminated\n'

            runner = self.app.test_cli_runner()
            with mock.patch("privacyidea.cli.pimanage.backup.tarfile.open",
                            side_effect=self._make_fake_tarfile(live_pi_cfg, "", archived_config=broken_config)):
                result = runner.invoke(pi_manage, ["backup", "restore", "ignored.tgz"])

            self.assertEqual(2, result.exit_code, result.output)
            self.assertIn(f"The config file {live_pi_cfg} in the backup file cannot be read: ",
                          result.output, result.output)
            self.assertEqual(live_config, live_pi_cfg.read_text())
            self.assertFalse((tmp / "dbdump-20240101-1200.sqlite").exists())

    def test_16a_mysql_defaults_file_stays_out_of_the_config_directory(self):
        """
        The option file holding the database password is written to a temporary
        directory, not to the configuration directory: the latter is packed into
        the archive, and a file left there would keep the password on disk after
        the command has ended.
        """
        import unittest.mock as mock

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp = pathlib.Path(tmp_dir)
            backup_dir = tmp / "backup"
            config_dir = tmp / "config"
            config_dir.mkdir()
            enc_file = tmp / "enckey"
            enc_file.write_bytes(b"x" * 96)
            defaults_files = []

            def record(cmd: list[str], **kwargs: Any) -> mock.MagicMock:
                defaults_file = [a for a in cmd if a.startswith("--defaults-file=")][0]
                path = pathlib.Path(defaults_file.split("=", 1)[1])
                defaults_files.append(path)
                # The file has to exist while the client runs, and hold the password.
                self.assertIn("s3cret", path.read_text())
                pathlib.Path(cmd[cmd.index("-r") + 1]).write_text("-- dump\n")
                result = mock.MagicMock()
                result.returncode = 0
                return result

            runner = self.app.test_cli_runner()
            with mock.patch.dict(self.app.config, {
                    "SQLALCHEMY_DATABASE_URI": "mysql+pymysql://u:s3cret@localhost/pi_test",
                    "PI_ENCFILE": str(enc_file)}):
                with mock.patch("privacyidea.cli.pimanage.backup.subprocess.run",
                                side_effect=record):
                    result = runner.invoke(pi_manage, [
                        "backup", "create",
                        "-d", str(backup_dir),
                        "-c", str(config_dir)])

            self.assertEqual(0, result.exit_code, result.output)
            # Neither in the configuration directory nor in the archive ...
            self.assertFalse((config_dir / "mysql.cnf").exists())
            archive = list(backup_dir.glob("*.tgz"))[0]
            with tarfile.open(archive, "r:gz") as tf:
                self.assertEqual([], [m.name for m in tf if m.name.endswith("mysql.cnf")])
            # ... and gone from the temporary directory once the command is done.
            self.assertFalse(defaults_files[0].exists())

    def test_17_mysql_restore_streams_the_dump_without_decoding(self):
        """
        The dump is handed to the mysql client as an open binary file. It
        therefore reaches the client byte for byte, whatever encoding it was
        written in, and its size is bounded by the disk rather than by the
        memory of the restoring process.
        """
        import unittest.mock as mock
        from privacyidea.cli.pimanage.backup import _database_url, _restore_mysql

        # Latin-1 encoded content, which cannot be decoded as UTF-8.
        dump_bytes = "INSERT INTO t VALUES ('Müller');\n".encode("latin1")

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp = pathlib.Path(tmp_dir)
            sqlfile = tmp / "dbdump-20240101-1200.sql"
            sqlfile.write_bytes(dump_bytes)
            seen = {}

            def record(cmd: list[str], **kwargs: Any) -> mock.MagicMock:
                seen["stdin"] = kwargs["stdin"].read()
                result = mock.MagicMock()
                result.returncode = 0
                return result

            with mock.patch("privacyidea.cli.pimanage.backup.subprocess.run", side_effect=record):
                _restore_mysql(_database_url("mysql+pymysql://u:p@localhost/pi_test"), sqlfile)

            self.assertEqual(dump_bytes, seen["stdin"])
            # A successful restore consumes the extracted dump.
            self.assertFalse(sqlfile.exists())

    def _run_mysql_backup_create(self, backup_dir: pathlib.Path, config_dir: pathlib.Path,
                                 enc_file: pathlib.Path, *args: str) -> Result:
        """Run ``backup create`` against a MySQL URI with a mocked mysqldump."""

        def fake_dump(cmd: list[str], **kwargs: Any) -> mock.MagicMock:
            pathlib.Path(cmd[cmd.index("-r") + 1]).write_text("-- dump\n")
            result = mock.MagicMock()
            result.returncode = 0
            return result

        runner = self.app.test_cli_runner()
        with mock.patch.dict(self.app.config, {
                "SQLALCHEMY_DATABASE_URI": "mysql+pymysql://u:p@localhost/pi_test",
                "PI_ENCFILE": str(enc_file)}):
            with mock.patch("privacyidea.cli.pimanage.backup.subprocess.run", side_effect=fake_dump):
                return runner.invoke(pi_manage, ["backup", "create", "-d", str(backup_dir),
                                                 "-c", str(config_dir), *args])

    def test_18_backup_create_twice_in_the_same_minute(self):
        """
        The archive name has a resolution of one minute. A second backup within
        that minute must fail with a clear message instead of a traceback, keep
        the first archive and leave no unencrypted database dump behind.
        """
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp = pathlib.Path(tmp_dir)
            backup_dir = tmp / "backup"
            config_dir = tmp / "config"
            config_dir.mkdir()
            enc_file = tmp / "enckey"
            enc_file.write_bytes(b"x" * 96)

            with mock.patch("privacyidea.cli.pimanage.backup.datetime") as fake_datetime:
                fake_datetime.now.return_value = dt.datetime(2024, 1, 1, 12, 0)
                first = self._run_mysql_backup_create(backup_dir, config_dir, enc_file)
                self.assertEqual(0, first.exit_code, first.output)
                archive = backup_dir / "privacyidea-backup-20240101-1200.tgz"
                archive_content = archive.read_bytes()

                second = self._run_mysql_backup_create(backup_dir, config_dir, enc_file)

            self.assertEqual(2, second.exit_code, second.output)
            self.assertIn("already exists", second.output, second.output)
            self.assertEqual(archive_content, archive.read_bytes())
            self.assertEqual([], list(backup_dir.glob("dbdump-*")))

    def test_18c_concurrent_backup_in_the_same_minute_keeps_the_other_dump(self):
        """
        A second backup that starts while the first one of the same minute still
        writes its archive stops before it writes a dump, so it can not destroy
        the dump of the first one.
        """
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp = pathlib.Path(tmp_dir)
            backup_dir = tmp / "backup"
            backup_dir.mkdir()
            config_dir = tmp / "config"
            config_dir.mkdir()
            enc_file = tmp / "enckey"
            enc_file.write_bytes(b"x" * 96)
            # The first backup has created its archive and its dump, but has not finished yet
            (backup_dir / "privacyidea-backup-20240101-1200.tgz").write_bytes(b"in progress")
            other_dump = backup_dir / "dbdump-20240101-1200.sql"
            other_dump.write_text("-- dump of the first backup\n")
            exists = pathlib.Path.exists

            def archive_not_there_yet(path):
                return False if path.suffix == ".tgz" else exists(path)

            with mock.patch("privacyidea.cli.pimanage.backup.datetime") as fake_datetime, \
                    mock.patch.object(pathlib.Path, "exists", archive_not_there_yet):
                fake_datetime.now.return_value = dt.datetime(2024, 1, 1, 12, 0)
                result = self._run_mysql_backup_create(backup_dir, config_dir, enc_file)

            self.assertEqual(2, result.exit_code, result.output)
            self.assertIn("already exists", result.output, result.output)
            self.assertEqual("-- dump of the first backup\n", other_dump.read_text())

    def test_18e_archive_in_the_config_directory_does_not_contain_itself(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp = pathlib.Path(tmp_dir)
            config_dir = tmp / "config"
            config_dir.mkdir()
            (config_dir / "pi.cfg").write_text("# config\n")
            backup_dir = config_dir / "backup"
            enc_file = tmp / "enckey"
            enc_file.write_bytes(b"x" * 96)
            result = self._run_mysql_backup_create(backup_dir, config_dir, enc_file)
            self.assertEqual(0, result.exit_code, result.output)
            archive = next(backup_dir.glob("*.tgz"))
            with tarfile.open(archive) as tf:
                names = tf.getnames()
            self.assertFalse([name for name in names if name.endswith(".tgz")], names)
            self.assertTrue([name for name in names if name.endswith("pi.cfg")], names)

    def test_18f_archive_in_the_config_directory_leaves_out_earlier_backups(self):
        # The archive contains the dump once and no earlier archive or dump from the backup directory,
        # also if the backup directory is the config directory itself
        for backup_subdirectory in ["backup", ""]:
            with self.subTest(backup_subdirectory=backup_subdirectory), tempfile.TemporaryDirectory() as tmp_dir:
                tmp = pathlib.Path(tmp_dir)
                config_dir = tmp / "config"
                config_dir.mkdir()
                (config_dir / "pi.cfg").write_text("# config\n")
                (config_dir / "notes-backup.tgz").write_text("not written by backup create\n")
                backup_dir = config_dir / backup_subdirectory
                backup_dir.mkdir(exist_ok=True)
                (backup_dir / "privacyidea-backup-20200101-0000.tgz").write_bytes(b"earlier archive")
                (backup_dir / "dbdump-20200101-0000.sql").write_text("-- earlier dump\n")
                enc_file = tmp / "enckey"
                enc_file.write_bytes(b"x" * 96)
                result = self._run_mysql_backup_create(backup_dir, config_dir, enc_file)
                self.assertEqual(0, result.exit_code, result.output)
                archive = next(path for path in backup_dir.glob("privacyidea-backup-*.tgz")
                               if "20200101" not in path.name)
                with tarfile.open(archive) as tf:
                    file_names = [pathlib.PurePosixPath(name).name for name in tf.getnames()]
                self.assertEqual(1, len([name for name in file_names if name.startswith("dbdump-")]), file_names)
                self.assertNotIn("dbdump-20200101-0000.sql", file_names)
                self.assertNotIn("privacyidea-backup-20200101-0000.tgz", file_names)
                self.assertIn("pi.cfg", file_names)
                self.assertIn("notes-backup.tgz", file_names)

    def test_18d_dump_is_only_readable_by_its_owner(self):
        # The dump holds the token seeds unencrypted, also inside the archive
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp = pathlib.Path(tmp_dir)
            backup_dir = tmp / "backup"
            config_dir = tmp / "config"
            config_dir.mkdir()
            enc_file = tmp / "enckey"
            enc_file.write_bytes(b"x" * 96)
            old_umask = os.umask(0o022)
            try:
                result = self._run_mysql_backup_create(backup_dir, config_dir, enc_file)
                # The umask of the process is restored afterwards
                self.assertEqual(0o022, os.umask(0o022))
            finally:
                os.umask(old_umask)
            self.assertEqual(0, result.exit_code, result.output)
            archive = next(backup_dir.glob("*.tgz"))
            with tarfile.open(archive) as tf:
                dump_member = next(m for m in tf.getmembers() if "dbdump-" in m.name)
            self.assertEqual(0o600, dump_member.mode & 0o777)

    def test_18b_failed_backup_leaves_no_archive(self):
        """
        The archive holds pi.cfg and the database dump. It is only readable by
        its owner while it is written, and a partial archive is removed if
        writing it fails.
        """
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp = pathlib.Path(tmp_dir)
            backup_dir = tmp / "backup"
            config_dir = tmp / "config"
            config_dir.mkdir()
            enc_file = tmp / "enckey"
            enc_file.write_bytes(b"x" * 96)
            archive_modes = []
            add = tarfile.TarFile.add

            def failing_add(tf, name, *args, **kwargs):
                archive_modes.extend(p.stat().st_mode & 0o777 for p in backup_dir.glob("*.tgz"))
                if pathlib.Path(name) == config_dir:
                    raise OSError("No space left on device")
                return add(tf, name, *args, **kwargs)

            with mock.patch.object(tarfile.TarFile, "add", failing_add):
                result = self._run_mysql_backup_create(backup_dir, config_dir, enc_file)

            self.assertNotEqual(0, result.exit_code, result.output)
            self.assertTrue(archive_modes)
            self.assertEqual({0o600}, set(archive_modes))
            self.assertEqual([], list(backup_dir.iterdir()))

    def test_19_enckey_outside_the_config_directory_is_reported(self):
        """
        With --enckey, the key is only part of the archive if it lies in the
        config directory. Otherwise the operator must be told it is missing.
        """
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp = pathlib.Path(tmp_dir)
            config_dir = tmp / "config"
            config_dir.mkdir()
            outside_key = tmp / "enckey"
            outside_key.write_bytes(b"x" * 96)
            inside_key = config_dir / "enckey"
            inside_key.write_bytes(b"x" * 96)

            result = self._run_mysql_backup_create(tmp / "backup1", config_dir, outside_key, "-e")
            self.assertEqual(0, result.exit_code, result.output)
            self.assertNotIn("Including encryption key in backup", result.output, result.output)
            self.assertIn(f"{outside_key} is not in the config directory", result.output, result.output)

            result = self._run_mysql_backup_create(tmp / "backup2", config_dir, inside_key, "-e")
            self.assertEqual(0, result.exit_code, result.output)
            self.assertIn("Including encryption key in backup", result.output, result.output)

    def test_20_keep_db_uri_without_live_config_warns(self):
        """
        --keep-db-uri without a config file at the restore location falls back
        to the URI of the backup, which the operator must be told about.
        """
        with tempfile.TemporaryDirectory() as tmp_dir:
            live_pi_cfg = pathlib.Path(tmp_dir) / "pi.cfg"
            runner = self.app.test_cli_runner()
            with mock.patch("privacyidea.cli.pimanage.backup.tarfile.open",
                            side_effect=self._make_fake_tarfile(live_pi_cfg, "sqlite:////backup/data.sqlite")):
                with mock.patch("privacyidea.cli.pimanage.backup.shutil.copyfile"):
                    result = runner.invoke(pi_manage, ["backup", "restore", "--keep-db-uri", "fake.tgz"])

            self.assertEqual(0, result.exit_code, result.output)
            self.assertIn(f"--keep-db-uri: no live config found at {live_pi_cfg}", result.output, result.output)
            self.assertIn("Using database URI from backup", result.output, result.output)

    def test_21_restore_extraction_failure_is_reported(self):
        """
        A file that cannot be written during extraction (e.g. a read-only key
        file when not running as root) aborts the restore with a clear message
        instead of a traceback, before the database is touched.
        """
        with tempfile.TemporaryDirectory() as tmp_dir:
            live_pi_cfg = pathlib.Path(tmp_dir) / "pi.cfg"
            fake_open = self._make_fake_tarfile(live_pi_cfg, "sqlite:////backup/data.sqlite")

            # The dump is extracted before the extraction fails
            dump = pathlib.Path(tmp_dir) / "dbdump-20240101-1200.sqlite"

            def extract_the_dump_and_fail(*args: Any, **kwargs: Any) -> None:
                dump.write_text("seeds")
                raise PermissionError(13, "Permission denied", "/etc/privacyidea/enckey")

            @contextlib.contextmanager
            def failing_extract(*args: Any, **kwargs: Any) -> Iterator[mock.MagicMock]:
                with fake_open(*args, **kwargs) as tf:
                    tf.extractall = mock.MagicMock(side_effect=extract_the_dump_and_fail)
                    yield tf

            runner = self.app.test_cli_runner()
            with mock.patch("privacyidea.cli.pimanage.backup.tarfile.open", side_effect=failing_extract):
                with mock.patch("privacyidea.cli.pimanage.backup.shutil.copyfile") as copyfile:
                    result = runner.invoke(pi_manage, ["backup", "restore", "fake.tgz"])

            self.assertEqual(2, result.exit_code, result.output)
            self.assertIn("Extracting the backup file failed", result.output, result.output)
            self.assertIn("/etc/privacyidea/enckey", result.output, result.output)
            copyfile.assert_not_called()
            # The unencrypted dump is not left behind
            self.assertFalse(dump.exists())


class PIManageRealmTestCase(CliTestCase):
    def test_01_pimanage_realm_help(self):
        runner = self.app.test_cli_runner()
        result = runner.invoke(pi_manage, ["config", "realm", "-h"])
        self.assertIn("clear_default", result.output, result)

    def test_02_pimanage_realm_crud(self):
        save_resolver({"resolver": "resolver1",
                       "type": "passwdresolver",
                       "fileName": PWFILE})
        runner = self.app.test_cli_runner()
        # create a realm with an existing resolver
        result = runner.invoke(pi_manage, ["config", "realm", "create", "realm1", "resolver1"])
        self.assertIn("Successfully created realm 'realm1' with resolver: ['resolver1'].",
                      result.output, result)
        # create a realm with an existing and non-existing resolver
        result = runner.invoke(pi_manage, ["config", "realm", "create", "realm2", "resolver1", "reso2"])
        self.assertIn("Realm 'realm2' created. Following resolvers could not be "
                      "assigned: ['reso2']", result.output, result)
        result = runner.invoke(pi_manage, ["config", "realm", "list"])
        self.assertIn("realm1", result.output)
        self.assertIn("resolver1", result.output)
        self.assertIn("realm2", result.output)
        result = runner.invoke(pi_manage, ["config", "realm", "delete", "realm1"])
        self.assertIn("Realm 'realm1' successfully deleted.", result.output, result)
        result = runner.invoke(pi_manage, ["config", "realm", "delete", "realm2"])
        self.assertIn("Realm 'realm2' successfully deleted.", result.output, result)
        self.assertEqual(0, result.exit_code, result.output)
        # A realm that does not exist is reported with a non-zero exit code, so that a script notices it
        result = runner.invoke(pi_manage, ["config", "realm", "delete", "realm2"])
        self.assertIn("Could not delete realm 'realm2'", result.output, result)
        self.assertEqual(1, result.exit_code, result.output)
        delete_resolver("resolver1")

    def test_03_pimanage_realm_delete_custom_attributes(self):
        from privacyidea.lib.user import User
        from privacyidea.models import CustomUserAttribute
        save_resolver({"resolver": "resolver1",
                       "type": "passwdresolver",
                       "fileName": PWFILE})
        runner = self.app.test_cli_runner()
        runner.invoke(pi_manage, ["config", "realm", "create", "realm1", "resolver1"])
        User("cornelius", "realm1").set_attribute("department", "sales")

        # Declining the confirmation leaves the realm in place and is reported with a non-zero exit code.
        result = runner.invoke(pi_manage, ["config", "realm", "delete", "realm1"], input="n\n")
        self.assertIn("custom user attributes", result.output, result.output)
        self.assertIn("department", result.output, result.output)
        self.assertEqual(1, result.exit_code, result.output)
        self.assertEqual(1, CustomUserAttribute.query.filter_by(Key="department").count())

        # The flag deletes the realm and its custom attributes together.
        result = runner.invoke(pi_manage,
                               ["config", "realm", "delete", "realm1", "--delete-custom-attributes"])
        self.assertIn("Realm 'realm1' successfully deleted.", result.output, result.output)
        self.assertEqual(0, CustomUserAttribute.query.filter_by(Key="department").count())
        delete_resolver("resolver1")

    def test_04_pimanage_realm_delete_ca_policy_reference(self):
        from privacyidea.lib.conditional_access.policy import delete_conditional_access_policy
        from privacyidea.lib.realm import get_realms
        from privacyidea.lib.user import User
        save_resolver({"resolver": "resolver1", "type": "passwdresolver", "fileName": PWFILE})
        set_realm("carealm", [{"name": "resolver1"}])
        policy_id = create_conditional_access_policy(
            name="cli_ca_realm_pol", time_window_seconds=3600, counter_types_to_track=["MFA_FAIL"],
            stages=[{"failure_threshold": 3,
                     "actions": [{"action_type": "LOCK_USER", "action_value": {"duration_seconds": 600}}]}],
            target="user", priority=4711,
            conditions=[{"condition_type": "USER_REALM", "operator": "IN", "value": ["carealm"]}])
        runner = self.app.test_cli_runner()
        try:
            # Declining the confirmation keeps the realm and exits non-zero without a traceback
            result = runner.invoke(pi_manage, ["config", "realm", "delete", "carealm"], input="n\n")
            self.assertEqual(1, result.exit_code, result.output)
            self.assertIsInstance(result.exception, SystemExit, result.exception)
            self.assertIn("cli_ca_realm_pol", result.output, result.output)
            self.assertIn("carealm", get_realms())

            # Both confirmations (custom attributes, then conditional-access policies) in one go
            User("cornelius", "carealm").set_attribute("department", "sales")
            result = runner.invoke(pi_manage, ["config", "realm", "delete", "carealm"], input="y\ny\n")
            self.assertEqual(0, result.exit_code, result.output)
            self.assertIn("Realm 'carealm' successfully deleted.", result.output, result.output)
            self.assertNotIn("carealm", get_realms())

            # The flags delete the realm without asking
            set_realm("carealm", [{"name": "resolver1"}])
            result = runner.invoke(pi_manage, ["config", "realm", "delete", "carealm",
                                               "--ignore-conditional-access-policies"])
            self.assertEqual(0, result.exit_code, result.output)
            self.assertNotIn("carealm", get_realms())
        finally:
            delete_conditional_access_policy(policy_id)
            if "carealm" in get_realms():
                delete_realm("carealm", delete_custom_attributes=True, confirm_ca_policies=True)
            delete_resolver("resolver1")

    def test_05_pimanage_realm_unknown_is_reported(self):
        runner = self.app.test_cli_runner()
        result = runner.invoke(pi_manage, ["config", "realm", "delete", "nosuchrealm"])
        self.assertEqual(1, result.exit_code, result.output)
        self.assertIn("Could not", result.output, result.output)
        result = runner.invoke(pi_manage, ["config", "realm", "set_default", "nosuchrealm"])
        self.assertIn("Could not", result.output, result.output)


class PIManageBaseTestCase(CliTestCase):
    def test_01_pimanage_help(self):
        runner = self.app.test_cli_runner()
        result = runner.invoke(pi_manage, ["-h"])
        self.assertIn("Management script for the privacyIDEA application.", result.output, result)
        self.assertIn("Check out our docs at https://privacyidea.readthedocs.io/ for more details",
                      result.output, result)
        self.assertIn("config", result.output, result)
        self.assertIn("backup", result.output, result)
        self.assertIn("audit", result.output, result)
        self.assertIn("admin", result.output, result)
        self.assertIn("api", result.output, result)
        self.assertIn("db", result.output, result)
        self.assertIn("setup", result.output, result)
        self.assertNotIn("rotate_audit", result.output, result)
        self.assertNotIn("createdb", result.output, result)
        self.assertNotIn("create_tables", result.output, result)
        self.assertNotIn("dropdb", result.output, result)
        self.assertNotIn("drop_tables", result.output, result)
        self.assertNotIn("realm", result.output, result)
        self.assertNotIn("resolver", result.output, result)


class PIManageConfigTestCase(CliTestCase):
    def test_01_pimanage_config_help(self):
        runner = self.app.test_cli_runner()
        result = runner.invoke(pi_manage, ["config", "-h"])
        self.assertIn("Manage the privacyIDEA server configuration", result.output, result)
        self.assertIn("ca", result.output, result)
        self.assertIn("realm", result.output, result)
        self.assertIn("resolver", result.output, result)
        self.assertIn("event", result.output, result)
        self.assertIn("policy", result.output, result)
        self.assertIn("authcache", result.output, result)
        self.assertIn("hsm", result.output, result)
        self.assertIn("challenge", result.output, result)
        self.assertIn("export", result.output, result)
        self.assertIn("import", result.output, result)
        self.assertNotIn("exporter", result.output, result)


class PIManageTokenTestCase(CliTestCase):
    def test_01_pimanage_token_help(self):
        runner = self.app.test_cli_runner()
        result = runner.invoke(pi_manage, ["token"])
        self.assertIn("Commands to manage token in privacyIDEA", result.output, result)
        self.assertIn("Import tokens from a file", result.output, result)

    def test_02_pimanage_token_import_into_realms(self):
        save_resolver({"resolver": "resolver1",
                       "type": "passwdresolver",
                       "fileName": PWFILE})
        set_realm("realm1", resolvers=[{"name": "resolver1"}])
        set_realm("realm2", resolvers=[{"name": "resolver1"}])
        runner = self.app.test_cli_runner()
        result = runner.invoke(pi_manage, ["token", "import", "tests/testdata/import.oath",
                                           "-t", "realm1", "-t", "realm2"])
        self.assertEqual(0, result.exit_code, result.output)
        for serial in ["token01", "token02", "token03"]:
            self.assertEqual(["realm1", "realm2"], sorted(get_one_token(serial=serial).get_realms()))
            remove_token(serial)
        delete_realm("realm1")
        delete_realm("realm2")
        delete_resolver("resolver1")

    def test_03_pimanage_token_import_into_unknown_realm_fails(self):
        save_resolver({"resolver": "resolver1",
                       "type": "passwdresolver",
                       "fileName": PWFILE})
        set_realm("realm1", resolvers=[{"name": "resolver1"}])
        runner = self.app.test_cli_runner()
        result = runner.invoke(pi_manage, ["token", "import", "tests/testdata/import.oath",
                                           "-t", "realm1", "-t", "unknown_realm"])
        self.assertEqual(1, result.exit_code, result.output)
        self.assertIsInstance(result.exception, SystemExit, result.exception)
        self.assertIn("unknown_realm", result.output)
        # Nothing was imported
        for serial in ["token01", "token02", "token03"]:
            self.assertRaises(ResourceNotFoundError, get_one_token, serial=serial)
        delete_realm("realm1")
        delete_resolver("resolver1")

    def test_04_pimanage_token_import_unknown_token_type_fails(self):
        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False) as import_file:
            import_file.write("token01, 3132333435363738393031323334353637383930, hotp, 6\n"
                              "token02, 3132333435363738393031323334353637383930, unknowntype, 6\n")
        try:
            runner = self.app.test_cli_runner()
            result = runner.invoke(pi_manage, ["token", "import", import_file.name])
        finally:
            os.unlink(import_file.name)
        self.assertEqual(1, result.exit_code, result.output)
        self.assertIsInstance(result.exception, SystemExit, result.exception)
        self.assertIn("Unknown token type 'unknowntype' of token token02.", result.output)
        self.assertRaises(ResourceNotFoundError, get_one_token, serial="token01")

    def test_05_pimanage_token_import_into_realm_given_in_upper_case(self):
        # Realm names are case-insensitive, the tokens get the realm also if the name is given in another case
        save_resolver({"resolver": "resolver1",
                       "type": "passwdresolver",
                       "fileName": PWFILE})
        set_realm("realm1", resolvers=[{"name": "resolver1"}])
        runner = self.app.test_cli_runner()
        result = runner.invoke(pi_manage, ["token", "import", "tests/testdata/import.oath", "-t", "Realm1"])
        self.assertEqual(0, result.exit_code, result.output)
        for serial in ["token01", "token02", "token03"]:
            self.assertEqual(["realm1"], get_one_token(serial=serial).get_realms())
            remove_token(serial)
        delete_realm("realm1")
        delete_resolver("resolver1")


@pytest.fixture(scope="function")
def create_user_resolver(app):
    """Create a user resolver"""
    with app.app_context():
        save_resolver({"resolver": "testresolver",
                       "type": "passwdresolver",
                       "fileName": "tests/testdata/passwords"})


@pytest.fixture(scope="class")
def app():
    """Create and configure app instance for testing"""
    app = create_app(config_name="testing", config_file="", silent=True)
    with app.app_context():
        _reset_database()

    yield app

    with app.app_context():
        call_finalizers()
        close_all_sessions()
        db.engine.dispose()


class TestPIManageSetupClass:
    # What python-gnupg's gen_key_input() returns for a 3072 bit key of create_pgp_keys: the key parameters, closed
    # by %commit.
    GPG_KEY_INPUT = ("Key-Type: RSA\nKey-Length: 3072\nName-Real: privacyIDEA Server\n"
                     "Name-Comment: Import\nName-Email: privacyidea@localhost\n%commit\n")
    EXISTING_PGP_KEY = {"uids": ["privacyIDEA Server (Import)"],
                        "fingerprint": "0123456789ABCDEF0123456789ABCDEF01234567"}

    def test_01_pimanage_setup_help(self, app):
        runner = app.test_cli_runner()
        result = runner.invoke(pi_manage, ["setup"])
        assert "Commands to set up the privacyIDEA server for production" in result.output
        assert "create_audit_keys  Create the RSA signing keys for the audit log." in result.output
        assert "create_enckey      Create a key for encrypting the sensitive database..." in result.output
        assert "create_pgp_keys    Generate PGP keys to allow encrypted token import." in result.output
        assert "create_tables      Initially create the tables in the database." in result.output
        assert "drop_tables        This drops all the privacyIDEA database tables." in result.output
        assert "encrypt_enckey     Additionally encrypt the encryption key" in result.output

    def test_02_pimanage_setup_drop_tables(self, app):
        with app.app_context():
            # First check that the database is empty
            inspector = sa.inspect(db.engine)
            assert "token" in inspector.get_table_names()
        runner = app.test_cli_runner()
        result = runner.invoke(pi_manage, ["setup", "drop_tables", "-d", "yes"])
        assert "Dropping all database tables!" in result.output
        with app.app_context():
            inspector = sa.inspect(db.engine)
            assert inspector.get_table_names() == []

    def test_03_pimanage_setup_create_enckey_on_fresh_install(self, tmp_path):
        # On a fresh installation pi.cfg exists but the enckey does not yet, and pi-manage builds
        # its app from pi.cfg before the command runs. A separate process runs the real pi-manage
        # app factory, which the test app of the other tests bypasses.
        enckey = tmp_path / "enckey"
        config_file = tmp_path / "pi.cfg"
        config_file.write_text(f"PI_ENCFILE = {str(enckey)!r}\n"
                               f"PI_LOGFILE = {str(tmp_path / 'privacyidea.log')!r}\n"
                               "SQLALCHEMY_DATABASE_URI = 'sqlite://'\n")
        env = {**os.environ, ENV_KEY: str(config_file)}

        def create_enckey() -> subprocess.CompletedProcess:
            return subprocess.run([sys.executable, "-c", "from privacyidea.cli.pimanage import cli; cli()",
                                   "setup", "create_enckey"],
                                  env=env, cwd=pathlib.Path(__file__).parents[2], capture_output=True, text=True,
                                  timeout=120)

        result = create_enckey()
        assert result.returncode == 0, result.stderr
        assert f"Encryption key written to {enckey}" in result.stdout
        key = enckey.read_bytes()
        assert len(key) == 96
        assert enckey.stat().st_mode & 0o777 == 0o400

        result = create_enckey()
        assert result.returncode == 1, result.stderr
        assert "We do not overwrite it!" in result.stdout
        assert enckey.read_bytes() == key

    def _create_pgp_keys(self, app: Flask, gpg_home: pathlib.Path, existing_keys: list[dict],
                         arguments: list[str]) -> tuple[Result, MagicMock]:
        """
        Run ``setup create_pgp_keys`` with ``PI_GNUPG_HOME`` pointing to ``gpg_home`` and
        python-gnupg replaced by a mock whose keyring holds ``existing_keys``. Return the result
        of the command and the mocked GPG object, which records the key generation.
        """
        import unittest.mock as mock

        runner = app.test_cli_runner()
        with mock.patch.dict(app.config, {"PI_GNUPG_HOME": str(gpg_home)}):
            with mock.patch("privacyidea.cli.pimanage.pi_setup.gnupg.GPG", autospec=True) as gpg_class:
                gpg = gpg_class.return_value
                gpg.list_keys.return_value = existing_keys
                gpg.gen_key_input.return_value = self.GPG_KEY_INPUT
                result = runner.invoke(pi_manage, ["setup", "create_pgp_keys", *arguments])
        gpg_class.assert_called_once_with(gnupghome=str(gpg_home))
        return result, gpg

    def test_04_create_pgp_keys_generates_a_key_without_passphrase(self, app, tmp_path):
        # The key directory does not exist yet and is created. The generated key has no passphrase, since the
        # server has to use it unattended to decrypt token import files.
        gpg_home = tmp_path / "gpg"
        result, gpg = self._create_pgp_keys(app, gpg_home, [], ["--keysize", "3072"])

        assert result.exit_code == 0, result.output
        assert gpg_home.is_dir()
        assert "existing keys" not in result.output
        gpg.list_keys.assert_called_once_with(True)
        assert gpg.gen_key_input.call_args.kwargs["key_length"] == 3072
        gpg.gen_key.assert_called_once_with(self.GPG_KEY_INPUT.replace("%commit\n", "%no-protection\n%commit\n"))

    def test_05_create_pgp_keys_refuses_to_add_a_key_without_force(self, app, tmp_path):
        result, gpg = self._create_pgp_keys(app, tmp_path, [self.EXISTING_PGP_KEY], [])

        assert result.exit_code == 1, result.output
        assert "There are already private keys" in result.output
        assert "use the parameter --force" in result.output
        assert self.EXISTING_PGP_KEY["fingerprint"] in result.output
        gpg.gen_key.assert_not_called()

    def test_06_create_pgp_keys_with_force_adds_a_key_and_keeps_the_existing_ones(self, app, tmp_path):
        result, gpg = self._create_pgp_keys(app, tmp_path, [self.EXISTING_PGP_KEY], ["--force"])

        assert result.exit_code == 0, result.output
        assert "Generating a new PGP key, the existing keys are kept." in result.output
        gpg.gen_key.assert_called_once()
        gpg.delete_keys.assert_not_called()

    def test_07_create_pgp_keys_creates_the_key_directory_only_accessible_by_the_owner(self, app, tmp_path):
        gpg_home = tmp_path / "gpg"
        result, _gpg = self._create_pgp_keys(app, gpg_home, [], [])

        assert result.exit_code == 0, result.output
        assert gpg_home.stat().st_mode & 0o777 == 0o700

    @pytest.mark.parametrize("enckey_b64", [base64.b64encode(b"x" * 32).decode(), "no+valid+base64!"])
    def test_08_create_enckey_rejects_an_invalid_key_without_writing_the_key_file(self, app, tmp_path, enckey_b64):
        enckey = tmp_path / "enckey"
        runner = app.test_cli_runner()
        with mock.patch.dict(app.config, {"PI_ENCFILE": str(enckey)}):
            result = runner.invoke(pi_manage, ["setup", "create_enckey", "--enckey_b64", enckey_b64])
            assert result.exit_code == 1, result.output
            assert isinstance(result.exception, SystemExit), result.exception
            assert not enckey.exists()

            # A retry with a valid key is not refused
            valid_key = os.urandom(96)
            result = runner.invoke(pi_manage, ["setup", "create_enckey",
                                               "--enckey_b64", base64.b64encode(valid_key).decode()])
            assert result.exit_code == 0, result.output
            assert enckey.read_bytes() == valid_key

    def test_08c_create_enckey_creates_the_key_file_read_only(self, app, tmp_path):
        # The key file is created with its final permissions, it is never readable for others in between
        enckey = tmp_path / "enckey"
        with mock.patch.dict(app.config, {"PI_ENCFILE": str(enckey)}), \
                mock.patch.object(pathlib.Path, "chmod"):
            result = app.test_cli_runner().invoke(pi_manage, ["setup", "create_enckey"])
        assert result.exit_code == 0, result.output
        assert enckey.stat().st_mode & 0o777 == 0o400
        assert len(enckey.read_bytes()) == 96

    def test_08b_create_enckey_accepts_a_wrapped_base64_key(self, app, tmp_path):
        # The base64 command wraps its output after 76 characters
        enckey = tmp_path / "enckey"
        valid_key = os.urandom(96)
        wrapped = base64.encodebytes(valid_key).decode()
        assert "\n" in wrapped.strip()
        with mock.patch.dict(app.config, {"PI_ENCFILE": str(enckey)}):
            result = app.test_cli_runner().invoke(pi_manage, ["setup", "create_enckey", "--enckey_b64", wrapped])
        assert result.exit_code == 0, result.output
        assert enckey.read_bytes() == valid_key

    def test_08d_create_enckey_removes_the_key_file_if_the_write_fails(self, app, tmp_path):
        # A key file that could not be written is removed, so that a second run can create the key
        enckey = tmp_path / "enckey"
        real_fdopen = os.fdopen

        class FullDiskFile:
            def __init__(self, fd: int) -> None:
                self.fd = fd

            def __enter__(self) -> "FullDiskFile":
                return self

            def __exit__(self, *exc_info: object) -> None:
                os.close(self.fd)

            def write(self, data: bytes) -> int:
                raise OSError(errno.ENOSPC, "No space left on device")

        def fdopen_on_full_disk(fd: int, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
            if mode == "wb":
                return FullDiskFile(fd)
            return real_fdopen(fd, mode, *args, **kwargs)

        runner = app.test_cli_runner()
        with mock.patch.dict(app.config, {"PI_ENCFILE": str(enckey)}):
            with mock.patch("privacyidea.cli.pimanage.pi_setup.os.fdopen", side_effect=fdopen_on_full_disk):
                result = runner.invoke(pi_manage, ["setup", "create_enckey"])
            assert result.exit_code == 1, result.output
            assert isinstance(result.exception, SystemExit), result.exception
            assert "Could not write the encryption key" in result.output
            assert not enckey.exists()

            result = runner.invoke(pi_manage, ["setup", "create_enckey"])
            assert result.exit_code == 0, result.output
            assert len(enckey.read_bytes()) == 96

    def test_09_encrypt_enckey_restricts_the_permissions_of_a_new_output_file(self, app, tmp_path):
        enckey = tmp_path / "enckey"
        enckey.write_bytes(os.urandom(96))
        outfile = tmp_path / "enckey.enc"
        runner = app.test_cli_runner()
        result = runner.invoke(pi_manage, ["setup", "encrypt_enckey", str(enckey), "-o", str(outfile),
                                           "--password", "test1234"])
        assert result.exit_code == 0, result.output
        assert outfile.read_text().strip()
        assert outfile.stat().st_mode & 0o777 == 0o600

        # The owner can write the file again, e.g. with a new password
        result = runner.invoke(pi_manage, ["setup", "encrypt_enckey", str(enckey), "-o", str(outfile),
                                           "--password", "other1234"])
        assert result.exit_code == 0, result.output
        assert outfile.stat().st_mode & 0o777 == 0o600

    def test_09b_encrypt_enckey_keeps_owner_and_permissions_of_an_existing_output_file(self, app, tmp_path):
        # The server may read the file through its group, so the permissions of an existing file are kept
        enckey = tmp_path / "enckey"
        key = os.urandom(96)
        enckey.write_bytes(key)
        outfile = tmp_path / "enckey.enc"
        outfile.write_text("old")
        outfile.chmod(0o640)
        inode = outfile.stat().st_ino
        result = app.test_cli_runner().invoke(pi_manage, ["setup", "encrypt_enckey", str(enckey),
                                                          "-o", str(outfile), "--password", "test1234"])
        assert result.exit_code == 0, result.output
        assert DefaultSecurityModule.password_decrypt(outfile.read_text().strip(), "test1234") == key
        assert outfile.stat().st_mode & 0o777 == 0o640
        assert outfile.stat().st_ino == inode

    def test_09d_encrypt_enckey_refuses_to_write_into_the_key_file(self, app, tmp_path):
        # The key would be lost if writing the encrypted key into the key file failed
        enckey = tmp_path / "enckey"
        key = os.urandom(96)
        enckey.write_bytes(key)
        runner = app.test_cli_runner()
        for target in [enckey, tmp_path / "." / "enckey"]:
            result = runner.invoke(pi_manage, ["setup", "encrypt_enckey", str(enckey), "-o", str(target),
                                               "--password", "test1234"])
            assert result.exit_code == 1, result.output
            assert "key file itself" in result.output
            assert enckey.read_bytes() == key

    def test_09e_encrypt_enckey_reports_an_output_file_it_can_not_write(self, app, tmp_path):
        enckey = tmp_path / "enckey"
        enckey.write_bytes(os.urandom(96))
        outfile = tmp_path / "missing" / "enckey.enc"
        result = app.test_cli_runner().invoke(pi_manage, ["setup", "encrypt_enckey", str(enckey),
                                                          "-o", str(outfile), "--password", "test1234"])
        assert result.exit_code == 1, result.output
        assert "Could not write the encrypted key" in result.output
        assert isinstance(result.exception, SystemExit), result.exception

    def test_09c_encrypt_enckey_writes_to_stdout(self, app, tmp_path):
        enckey = tmp_path / "enckey"
        key = os.urandom(96)
        enckey.write_bytes(key)
        result = app.test_cli_runner().invoke(pi_manage, ["setup", "encrypt_enckey", str(enckey),
                                                          "--password", "test1234"])
        assert result.exit_code == 0, result.output
        assert DefaultSecurityModule.password_decrypt(result.stdout.strip(), "test1234") == key

    def test_10_deprecated_dropdb_names_the_new_command(self, app):
        runner = app.test_cli_runner()
        result = runner.invoke(pi_manage, ["dropdb", "--help"])
        assert "Please use 'pi-manage setup drop_tables' instead." in result.output


class TestPIManageDotenv:
    def test_01_pimanage_leaves_a_dotenv_file_alone(self, app, tmp_path, monkeypatch):
        # Flask's CLI loads a .env from the working directory or any parent into os.environ, where it
        # would stay for the rest of the test process and configure every app created afterwards.
        # Flask only does so when python-dotenv is installed.
        pytest.importorskip("dotenv")
        (tmp_path / ".env").write_text("PRIVACYIDEA_DOTENV_PROBE=loaded\n")
        monkeypatch.chdir(tmp_path)
        with mock.patch.dict(os.environ):
            result = app.test_cli_runner().invoke(pi_manage, ["setup", "--help"])
            assert result.exit_code == 0, result.output
            assert "PRIVACYIDEA_DOTENV_PROBE" not in os.environ


class TestPIManageConfigExport:
    """Test export functions of pi-manage"""

    @pytest.mark.usefixtures("create_user_resolver")
    def test_pimanage_config_export(self, app, tmp_path):
        # Unfortunately capturing stdout/stderr doesn't work with pytest and the
        # cli_runner, so we need to write the output to a file
        outfile = tmp_path / "outfile.txt"
        runner = app.test_cli_runner()
        result = runner.invoke(pi_manage, ["config", "export", "-o", outfile])
        assert not result.exception
        out_text = outfile.read_text()
        assert "testresolver" in out_text
        assert "privacyIDEA_version" in out_text
        assert "periodictask" in out_text

        # Export only resolver configuration
        result = runner.invoke(pi_manage, ["config", "export", "-t", "resolver", "-o", outfile])
        assert not result.exception
        out_text = outfile.read_text()
        assert "testresolver" in out_text
        assert "privacyIDEA_version" in out_text
        assert "periodictask" not in out_text

    def test_pimanage_config_export_censor(self, app, tmp_path):
        # With --censor secrets are replaced with the __CENSORED__ placeholder
        from privacyidea.lib.smtpserver import add_smtpserver, delete_smtpserver
        outfile = tmp_path / "censor.json"
        runner = app.test_cli_runner()
        with app.app_context():
            add_smtpserver("censor_smtp", server="mail.example", password="supersecret")

        # without --censor the password is exported in clear text
        result = runner.invoke(pi_manage, ["config", "export", "-t", "smtpserver", "-o", outfile])
        assert not result.exception
        assert "supersecret" in outfile.read_text()

        # with --censor the password is replaced and no longer present in clear text
        result = runner.invoke(pi_manage, ["config", "export", "-t", "smtpserver", "--censor", "-o", outfile])
        assert not result.exception
        censored_text = outfile.read_text()
        assert "supersecret" not in censored_text
        assert "__CENSORED__" in censored_text

        with app.app_context():
            delete_smtpserver("censor_smtp")

    def test_pimanage_config_export_censor_all_types(self, app, tmp_path):
        # --censor with the default (all types) must not break: exporters that
        # do not support censoring (no secrets) are simply called without it.
        outfile = tmp_path / "all.json"
        runner = app.test_cli_runner()
        result = runner.invoke(pi_manage, ["config", "export", "--censor", "-o", outfile])
        assert not result.exception, result.output
        out_text = outfile.read_text()
        assert "privacyIDEA_version" in out_text
        # the stderr note about same-instance-only re-import is shown
        assert "__CENSORED__" in result.output


# Helpers of the TestPIManageConfigImport tests for the import plan (--replace, --dry-run, --interactive).
# The class shares one app and database, so these tests name every object they create "cli-imp-..." and
# remove all of them again.
CLI_IMP = "cli-imp-"
CLI_IMP_REALM_RESOLVER = "cli-imp-realmres"
CLI_IMP_SMS_PROVIDER = "privacyidea.lib.smsprovider.HttpSMSProvider.HttpSMSProvider"
INTERACTIVE_NEEDS_FILE = "--interactive needs an input file (-i FILE) and a terminal."
CONFIG_NOTE = "System settings (type 'config') are not replaced: keys missing from the import are kept."

# The 12 import types, in import order.
CLI_IMP_TYPES = ["resolver", "config", "realm", "event", "radiusserver", "smtpserver", "policy", "machineresolver",
                 "caconnector", "smsgateway", "periodictask", "privacyideaserver"]
# Exporters returning a list name their entries in this field, the others return a dict keyed by name.
_CLI_IMP_LIST_NAME_FIELD = {"policy": "name", "event": "name", "periodictask": "name",
                            "caconnector": "connectorname"}
# Dependent objects first.
_CLI_IMP_CLEANUP_ORDER = ["policy", "event", "periodictask", "privacyideaserver", "smsgateway", "caconnector",
                          "machineresolver", "smtpserver", "radiusserver", "realm", "config", "resolver"]


def _cli_imp_entry_name(typ: str, entry: dict) -> str:
    return entry[_CLI_IMP_LIST_NAME_FIELD[typ]]


def _cli_imp_names(typ: str, typ_data) -> set:
    """The names of the entries in the export (or import) data of one type."""
    if typ in _CLI_IMP_LIST_NAME_FIELD:
        return {_cli_imp_entry_name(typ, entry) for entry in typ_data}
    return set(typ_data)


def _cli_imp_entry(typ: str, typ_data, name: str) -> dict:
    if typ in _CLI_IMP_LIST_NAME_FIELD:
        return next(entry for entry in typ_data if _cli_imp_entry_name(typ, entry) == name)
    return typ_data[name]


def _cli_imp_without(typ: str, typ_data, names: set):
    """The export data of one type without the entries of the given names."""
    if typ in _CLI_IMP_LIST_NAME_FIELD:
        return [entry for entry in typ_data if _cli_imp_entry_name(typ, entry) not in names]
    return {key: value for key, value in typ_data.items() if key not in names}


def _cli_imp_only(typ: str, typ_data, names: set):
    """The export data of one type with only the entries of the given names."""
    if typ in _CLI_IMP_LIST_NAME_FIELD:
        return [entry for entry in typ_data if _cli_imp_entry_name(typ, entry) in names]
    return {key: value for key, value in typ_data.items() if key in names}


def _cli_imp_export(runner, outfile: pathlib.Path, *types: str) -> dict:
    """Export the given types (all without types) with the CLI and return the parsed data."""
    args = ["config", "export", "-o", str(outfile)]
    for typ in types:
        args += ["-t", typ]
    result = runner.invoke(pi_manage, args)
    assert result.exit_code == 0, result.output
    return json.loads(outfile.read_text())


def _cli_imp_delete(typ: str, name: str):
    """Delete the object of ``typ`` with this name (all of them for event and periodictask)."""
    from privacyidea.lib.caconnector import delete_caconnector
    from privacyidea.lib.config import delete_privacyidea_config
    from privacyidea.lib.event import delete_event
    from privacyidea.lib.machineresolver import delete_resolver as delete_machine_resolver
    from privacyidea.lib.periodictask import delete_periodic_task
    from privacyidea.lib.privacyideaserver import delete_privacyideaserver
    from privacyidea.lib.radiusserver import delete_radius
    from privacyidea.lib.realm import delete_realm
    from privacyidea.lib.smsprovider.SMSProvider import delete_smsgateway
    from privacyidea.lib.smtpserver import delete_smtpserver
    from privacyidea.lib.utils.export import EXPORT_FUNCTIONS
    if typ in ("event", "periodictask"):
        for entry in EXPORT_FUNCTIONS[typ]():
            if entry["name"] == name:
                (delete_event if typ == "event" else delete_periodic_task)(entry["id"])
        return
    {"policy": delete_policy,
     "privacyideaserver": delete_privacyideaserver,
     "smsgateway": delete_smsgateway,
     "caconnector": delete_caconnector,
     "machineresolver": delete_machine_resolver,
     "smtpserver": delete_smtpserver,
     "radiusserver": delete_radius,
     "realm": delete_realm,
     "config": delete_privacyidea_config,
     "resolver": delete_resolver}[typ](name)


def _cli_imp_names_on_system(typ: str) -> set:
    from privacyidea.lib.utils.export import EXPORT_FUNCTIONS
    return _cli_imp_names(typ, EXPORT_FUNCTIONS[typ]())


def _cli_imp_cleanup(app: Flask):
    """Remove every token and configuration object named cli-imp-..., whatever a test left behind."""
    from privacyidea.lib.token import get_tokens, remove_token
    with app.app_context():
        db.session.rollback()
        for token in get_tokens(serial_wildcard="CLIIMP*"):
            remove_token(token.token.serial)
        for typ in _CLI_IMP_CLEANUP_ORDER:
            for name in _cli_imp_names_on_system(typ):
                if str(name).startswith(CLI_IMP):
                    _cli_imp_delete(typ, name)


def _cli_imp_change(container: dict, key: str, value, field: str) -> str:
    container[key] = value
    return field


def _cli_imp_type_table() -> dict:
    """
    The 12 import types: how to create an entry on this system and how to change one in the import data.
    The change function returns the name of the changed field as the plan prints it.
    """
    from privacyidea.lib.caconnector import save_caconnector
    from privacyidea.lib.config import set_privacyidea_config
    from privacyidea.lib.event import set_event
    from privacyidea.lib.machineresolver import save_resolver as save_machine_resolver
    from privacyidea.lib.periodictask import set_periodic_task
    from privacyidea.lib.privacyideaserver import add_privacyideaserver
    from privacyidea.lib.radiusserver import add_radius
    from privacyidea.lib.realm import set_realm
    from privacyidea.lib.smsprovider.SMSProvider import set_smsgateway
    from privacyidea.lib.smtpserver import add_smtpserver

    def create_realm(name):
        if CLI_IMP_REALM_RESOLVER not in get_resolver_list():
            save_resolver({"resolver": CLI_IMP_REALM_RESOLVER, "type": "passwdresolver", "fileName": PWFILE})
        set_realm(name, resolvers=[{"name": CLI_IMP_REALM_RESOLVER}])

    return {
        "resolver": (
            lambda n: save_resolver({"resolver": n, "type": "passwdresolver", "fileName": PWFILE}),
            lambda e: _cli_imp_change(e["data"], "fileName", "tests/testdata/passwd-duplicate-name",
                                      "data.fileName")),
        "config": (
            lambda n: set_privacyidea_config(n, "value-1"),
            lambda e: _cli_imp_change(e, "Value", "value-2", "Value")),
        "realm": (
            create_realm,
            lambda e: _cli_imp_change(e["resolver"][0], "priority", 7, "resolver")),
        "event": (
            lambda n: set_event(n, ["token_init"], "UserNotification", "sendmail", conditions={}),
            lambda e: _cli_imp_change(e, "ordering", 3, "ordering")),
        "radiusserver": (
            lambda n: add_radius(n, server="radius.example.org", secret="radius-secret"),
            lambda e: _cli_imp_change(e, "port", 1645, "port")),
        "smtpserver": (
            lambda n: add_smtpserver(n, server="mail.example.org", password="smtp-pw"),
            lambda e: _cli_imp_change(e, "port", 587, "port")),
        "policy": (
            lambda n: set_policy(n, scope=SCOPE.AUTH, action=PolicyAction.PASSTHRU),
            lambda e: _cli_imp_change(e, "priority", 5, "priority")),
        "machineresolver": (
            lambda n: save_machine_resolver({"name": n, "type": "hosts", "filename": "tests/testdata/hosts"}),
            lambda e: _cli_imp_change(e["data"], "filename", "/etc/cli-imp-hosts", "data.filename")),
        "caconnector": (
            lambda n: save_caconnector({"caconnector": n, "type": "local",
                                        "cakey": "/opt/cli-imp/key.pem", "cacert": "/opt/cli-imp/cert.pem"}),
            lambda e: _cli_imp_change(e["data"], "cakey", "/opt/cli-imp/other-key.pem", "data.cakey")),
        "smsgateway": (
            lambda n: set_smsgateway(n, CLI_IMP_SMS_PROVIDER, options={"URL": "https://sms.example.org"}),
            lambda e: _cli_imp_change(e, "description", "changed by the import", "description")),
        "periodictask": (
            lambda n: set_periodic_task(n, "*/5 * * * *", ["pi1"], "SimpleStats",
                                        options={"total_tokens": "True"}),
            lambda e: _cli_imp_change(e, "interval", "*/10 * * * *", "interval")),
        "privacyideaserver": (
            lambda n: add_privacyideaserver(n, url="https://pi.example.org"),
            lambda e: _cli_imp_change(e, "url", "https://pi2.example.org", "url")),
    }


def _cli_imp_plan_name(typ: str, name: str) -> str:
    """The name of an entry as a plan line prints it, with the handler module for event."""
    return f'"{name}" (UserNotification)' if typ == "event" else f'"{name}"'


class TestPIManageConfigImport:
    """Test import functions of pi-manage.

    Reads the data from a file (``-i``) instead of <stdin>, because the click
    test runner does not connect its simulated input to the ``sys.stdin``
    default bound at decoration time. Uses uniquely named objects and cleans up,
    so the tests do not depend on (or leak) global configuration state.
    """

    def test_01_import_resolver_success(self, app, tmp_path):
        infile = tmp_path / "resolver.json"
        infile.write_text(json.dumps({"resolver": {"cliimpresolver": {
            "type": "passwdresolver", "resolvername": "cliimpresolver",
            "data": {"fileName": "tests/testdata/passwords"}}}}))
        runner = app.test_cli_runner()
        result = runner.invoke(pi_manage, ["config", "import", "-i", str(infile)])
        assert result.exit_code == 0, result.output
        # the version-warning message (note: the exact wording contains "the")
        assert "Unable to determine the version of exported data." in result.output
        assert "Importing configuration type 'resolver'." in result.output
        assert "Could not successfully import data of type resolver" not in result.output
        with app.app_context():
            res_dict = get_resolver_list()
            assert "cliimpresolver" in res_dict
            assert res_dict["cliimpresolver"]["type"] == "passwdresolver"
            delete_resolver("cliimpresolver")

    def test_02_import_unknown_format_exits(self, app, tmp_path):
        infile = tmp_path / "garbage.txt"
        # unbalanced brackets are rejected by all of json, yaml and python
        infile.write_text("{[}")
        runner = app.test_cli_runner()
        result = runner.invoke(pi_manage, ["config", "import", "-i", str(infile)])
        assert result.exit_code == 1, result.output
        assert "Could not determine input format" in result.output

    def test_03_import_failure_exits_nonzero_with_hint(self, app, tmp_path):
        # A policy with an action that does not exist in this version fails. The
        # import must exit non-zero (regression) and suggest --skip-invalid.
        infile = tmp_path / "badpolicy.json"
        infile.write_text(json.dumps({"policy": [
            {"name": "clibadpol", "scope": "admin", "action": {"enrollU2F": True}}]}))
        runner = app.test_cli_runner()
        result = runner.invoke(pi_manage, ["config", "import", "-i", str(infile)])
        assert result.exit_code == 1, result.output
        assert "Could not successfully import data of type policy" in result.output
        assert "Failed configuration types: policy" in result.output
        assert "--skip-invalid" in result.output

    def test_04_import_failure_is_partial(self, app, tmp_path):
        # A bad policy must not prevent a valid policy in the same file from
        # being imported.
        infile = tmp_path / "mixed.json"
        infile.write_text(json.dumps({"policy": [
            {"name": "clibadpol2", "scope": "admin", "action": {"enrollU2F": True}},
            {"name": "cligoodpol", "scope": "admin", "action": {"enable": True}}]}))
        runner = app.test_cli_runner()
        result = runner.invoke(pi_manage, ["config", "import", "-i", str(infile)])
        assert result.exit_code == 1, result.output
        from privacyidea.lib.policy import PolicyClass, delete_policy
        with app.app_context():
            names = [p["name"] for p in PolicyClass().match_policies()]
            assert "cligoodpol" in names
            assert "clibadpol2" not in names
            delete_policy("cligoodpol")

    def test_05_import_skip_invalid(self, app, tmp_path):
        # With --skip-invalid the invalid action is dropped and the policy is
        # imported with its remaining valid actions; exit code is 0.
        infile = tmp_path / "skip.json"
        infile.write_text(json.dumps({"policy": [
            {"name": "climixedpol", "scope": "admin",
             "action": {"enrollU2F": True, "disable": True}}]}))
        runner = app.test_cli_runner()
        result = runner.invoke(pi_manage, ["config", "import", "-i", str(infile), "--skip-invalid"])
        assert result.exit_code == 0, result.output
        from privacyidea.lib.policy import PolicyClass, delete_policy
        with app.app_context():
            pols = {p["name"]: p["action"] for p in PolicyClass().match_policies()}
            assert "climixedpol" in pols
            assert "disable" in pols["climixedpol"]
            assert "enrollU2F" not in pols["climixedpol"]
            delete_policy("climixedpol")

    def test_06_censor_roundtrip_same_instance(self, app, tmp_path):
        # A censored export re-imported into the SAME instance keeps the stored
        # secret unchanged (the placeholder means "keep existing").
        from privacyidea.lib.smtpserver import add_smtpserver, delete_smtpserver, list_smtpservers
        outfile = tmp_path / "censored.json"
        runner = app.test_cli_runner()
        with app.app_context():
            add_smtpserver("cliroundtrip", server="mail.example", password="keepmesecret")
        # export censored
        result = runner.invoke(pi_manage, ["config", "export", "-t", "smtpserver", "--censor", "-o", outfile])
        assert result.exit_code == 0, result.output
        assert "keepmesecret" not in outfile.read_text()
        # re-import the censored export
        result = runner.invoke(pi_manage, ["config", "import", "-i", str(outfile)])
        assert result.exit_code == 0, result.output
        with app.app_context():
            # the original secret must be preserved, not overwritten with the placeholder
            assert list_smtpservers("cliroundtrip")["cliroundtrip"]["password"] == "keepmesecret"
            delete_smtpserver("cliroundtrip")

    def test_07_yaml_format_roundtrip(self, app, tmp_path):
        # Export as YAML restricted to one object (-n), then re-import it. The
        # import auto-detects the YAML format.
        outfile = tmp_path / "cfg.yaml"
        runner = app.test_cli_runner()
        with app.app_context():
            save_resolver({"resolver": "cliyamlres", "type": "passwdresolver",
                           "fileName": "tests/testdata/passwords"})
        result = runner.invoke(pi_manage, ["config", "export", "-t", "resolver",
                                           "-n", "cliyamlres", "-f", "yaml", "-o", outfile])
        assert result.exit_code == 0, result.output
        with app.app_context():
            delete_resolver("cliyamlres")
        result = runner.invoke(pi_manage, ["config", "import", "-i", str(outfile)])
        assert result.exit_code == 0, result.output
        with app.app_context():
            assert "cliyamlres" in get_resolver_list()
            delete_resolver("cliyamlres")

    def test_08_import_ambiguous_event_handler_name_exits_nonzero(self, app, tmp_path):
        from privacyidea.lib.event import EventConfiguration, delete_event, set_event

        def exported(name, event):
            return {"id": 1, "name": name, "event": [event], "handlermodule": "UserNotification",
                    "action": "sendmail", "ordering": 0, "active": True, "position": "post",
                    "abort_on_error": False, "condition": "", "options": {}, "conditions": {}}

        with app.app_context():
            for event in ("token_assign", "token_revoke"):
                set_event("cliimpevent", event, "UserNotification", "sendmail")
        infile = tmp_path / "events.json"
        infile.write_text(json.dumps({"event": [exported("cliimpevent", "token_init"),
                                                exported("cliimpother", "token_init")]}))
        runner = app.test_cli_runner()
        result = runner.invoke(pi_manage, ["config", "import", "-i", str(infile)])
        assert result.exit_code == 1, result.output
        assert "Failed configuration types: event" in result.output
        assert 'Skipped ambiguous event handlers: "cliimpevent" with handler module "UserNotification".' \
            in result.output
        with app.app_context():
            events = {(e["name"], tuple(e["event"])): e["id"] for e in EventConfiguration().events}
            assert set(events) == {("cliimpevent", ("token_assign",)), ("cliimpevent", ("token_revoke",)),
                                   ("cliimpother", ("token_init",))}
            for event_id in events.values():
                delete_event(event_id)


    def test_10_replace_import_reports_undeletable_entries(self, app, tmp_path):
        # --replace deletes the entries missing from the import in reverse import order, without forcing: a
        # realm with a token owner and a resolver used by that realm stay and are reported, exit 1.
        from privacyidea.lib.policy import PolicyClass
        from privacyidea.lib.realm import get_realms, set_realm
        from privacyidea.lib.smtpserver import add_smtpserver, list_smtpservers
        from privacyidea.lib.token import init_token
        from privacyidea.lib.user import User
        resolver, realm = "cli-imp-und-res", "cli-imp-und-realm"
        policy, smtpserver = "cli-imp-und-pol", "cli-imp-und-smtp"
        types = ("policy", "realm", "resolver", "smtpserver")
        runner = app.test_cli_runner()
        try:
            with app.app_context():
                save_resolver({"resolver": resolver, "type": "passwdresolver", "fileName": PWFILE})
                set_realm(realm, resolvers=[{"name": resolver}])
                init_token({"type": "spass", "serial": "CLIIMPUND1"}, user=User("cornelius", realm))
                set_policy(policy, scope=SCOPE.AUTH, action=PolicyAction.PASSTHRU)
                add_smtpserver(smtpserver, server="mail.example.org")
            # The import holds everything else of these types, so only the objects of this test are missing.
            data = _cli_imp_export(runner, tmp_path / "export.json", *types)
            mine = {resolver, realm, policy, smtpserver}
            for typ in types:
                data[typ] = _cli_imp_without(typ, data[typ], mine)
            infile = tmp_path / "import.json"
            infile.write_text(json.dumps(data))

            args = ["config", "import", "-i", str(infile), "--replace"]
            for typ in types:
                args += ["-t", typ]
            result = runner.invoke(pi_manage, args)

            assert result.exit_code == 1, result.output
            lines = result.output.splitlines()
            for typ, name in (("policy", policy), ("realm", realm), ("resolver", resolver),
                              ("smtpserver", smtpserver)):
                assert f'  delete {typ} "{name}"' in lines, result.output
            assert f'Could not delete realm "{realm}": ' in result.output, result.output
            assert f'Could not delete resolver "{resolver}": ' in result.output, result.output
            assert f'Could not delete policy "{policy}"' not in result.output
            assert f'Could not delete smtpserver "{smtpserver}"' not in result.output
            with app.app_context():
                assert policy not in {p["name"] for p in PolicyClass().list_policies()}
                assert smtpserver not in list_smtpservers()
                assert realm in get_realms()
                assert resolver in get_resolver_list()
        finally:
            _cli_imp_cleanup(app)

    def test_11_replace_deletes_surplus_event_handlers(self, app, tmp_path):
        # Two handlers "cli-imp-event"/UserNotification on this system, one in the import: with --replace the
        # surplus handler is deleted in the transaction of import_event, so the group is not skipped as ambiguous.
        from privacyidea.lib.event import EventConfiguration, set_event
        name = "cli-imp-event"
        runner = app.test_cli_runner()
        try:
            with app.app_context():
                for event in ("token_assign", "token_revoke"):
                    set_event(name, [event], "UserNotification", "sendmail", conditions={})
            data = _cli_imp_export(runner, tmp_path / "export.json", "event")
            first = min(_cli_imp_only("event", data["event"], {name}), key=lambda e: e["id"])
            first.update({"event": ["token_init"], "ordering": 4})
            data["event"] = [first]
            infile = tmp_path / "import.json"
            infile.write_text(json.dumps(data))
            args = ["config", "import", "-i", str(infile), "--replace", "-t", "event", "-n", name]

            result = runner.invoke(pi_manage, args)

            assert result.exit_code == 0, result.output
            assert "Skipped ambiguous event handlers" not in result.output
            lines = result.output.splitlines()
            assert f'  delete event "{name}" (UserNotification)' in lines, result.output
            with app.app_context():
                handlers = [e for e in EventConfiguration().events if e["name"] == name]
                assert len(handlers) == 1, handlers
                assert handlers[0]["event"] == ["token_init"]
                assert handlers[0]["ordering"] == 4
                assert handlers[0]["handlermodule"] == "UserNotification"

            # the same import again plans nothing but unchanged
            result = runner.invoke(pi_manage, args)
            assert result.exit_code == 0, result.output
            lines = result.output.splitlines()
            assert f'  unchanged event "{name}" (UserNotification)' in lines, result.output
            assert not [line for line in lines if line.startswith(("  create ", "  update ", "  delete "))], \
                result.output
        finally:
            _cli_imp_cleanup(app)

    @pytest.mark.parametrize("typ", CLI_IMP_TYPES)
    def test_12_dry_run_prints_plan_for_every_type(self, app, tmp_path, typ):
        # --dry-run prints the plan and changes nothing: one entry changed, one new, and with --replace one
        # missing (deleted, but never for config).
        from privacyidea.lib.utils.export import EXPORT_FUNCTIONS
        create, change = _cli_imp_type_table()[typ]
        name_a, name_b, name_c = (f"cli-imp-dry-{typ}-{suffix}" for suffix in "abc")
        runner = app.test_cli_runner()
        try:
            with app.app_context():
                for name in (name_a, name_b, name_c):
                    create(name)
            data = _cli_imp_export(runner, tmp_path / "export.json", typ)
            with app.app_context():
                _cli_imp_delete(typ, name_b)
            changed_field = change(_cli_imp_entry(typ, data[typ], name_a))
            data[typ] = _cli_imp_without(typ, data[typ], {name_c})
            infile = tmp_path / "import.json"
            infile.write_text(json.dumps(data))
            with app.app_context():
                before = copy.deepcopy(EXPORT_FUNCTIONS[typ]())

            result = runner.invoke(pi_manage, ["config", "import", "-i", str(infile), "-t", typ,
                                               "--replace", "--dry-run"])

            assert result.exit_code == 0, result.output
            lines = result.output.splitlines()
            assert f"  update {typ} {_cli_imp_plan_name(typ, name_a)}: {changed_field}" in lines, result.output
            assert f"  create {typ} {_cli_imp_plan_name(typ, name_b)}" in lines, result.output
            if typ == "config":
                assert f"  {CONFIG_NOTE}" in lines, result.output
                assert not [line for line in lines if line.startswith("  delete ")], result.output
            else:
                assert f"  delete {typ} {_cli_imp_plan_name(typ, name_c)}" in lines, result.output
            assert "Dry run: nothing was changed." in lines, result.output
            assert f"Importing configuration type '{typ}'." not in result.output
            with app.app_context():
                assert EXPORT_FUNCTIONS[typ]() == before
        finally:
            _cli_imp_cleanup(app)

    def test_13_repeated_replace_import_is_stable(self, app, tmp_path):
        # Export, change one entry and add one, import with --replace, export and import again: the second
        # plan is unchanged for every object, and both exports are equal without instance specific fields.
        from privacyidea.lib.policy import PolicyClass
        table = _cli_imp_type_table()
        names = {typ: f"cli-imp-rt-{typ}" for typ in table}
        new_policy = "cli-imp-rt-policy-new"
        runner = app.test_cli_runner()

        def mine(export):
            # the objects of this test, without the fields specific to an instance
            result = {}
            for typ in table:
                entries = copy.deepcopy(_cli_imp_only(typ, export[typ], {n for n in _cli_imp_names(typ, export[typ])
                                                                          if str(n).startswith(CLI_IMP)}))
                for entry in (entries if isinstance(entries, list) else entries.values()):
                    for key in ("id", "last_update", "last_runs"):
                        entry.pop(key, None)
                result[typ] = sorted(entries, key=lambda e: json.dumps(e, sort_keys=True)) \
                    if isinstance(entries, list) else entries
            return result

        try:
            with app.app_context():
                for typ, (create, _change) in table.items():
                    create(names[typ])
            data = _cli_imp_export(runner, tmp_path / "export1.json")
            _cli_imp_entry("smtpserver", data["smtpserver"], names["smtpserver"])["port"] = 587
            added = copy.deepcopy(_cli_imp_entry("policy", data["policy"], names["policy"]))
            added["name"] = new_policy
            data["policy"].append(added)
            infile = tmp_path / "import1.json"
            infile.write_text(json.dumps(data))

            result = runner.invoke(pi_manage, ["config", "import", "-i", str(infile), "--replace"])
            assert result.exit_code == 0, result.output
            lines = result.output.splitlines()
            assert f'  update smtpserver "{names["smtpserver"]}": port' in lines, result.output
            assert f'  create policy "{new_policy}"' in lines, result.output

            second = _cli_imp_export(runner, tmp_path / "export2.json")
            result = runner.invoke(pi_manage, ["config", "import", "-i", str(tmp_path / "export2.json"),
                                               "--replace"])
            assert result.exit_code == 0, result.output
            lines = result.output.splitlines()
            mine_lines = [line for line in lines if f'"{CLI_IMP}' in line]
            expected = {f"  unchanged {typ} {_cli_imp_plan_name(typ, name)}" for typ, name in names.items()}
            expected |= {f'  unchanged policy "{new_policy}"', f'  unchanged resolver "{CLI_IMP_REALM_RESOLVER}"'}
            assert set(mine_lines) == expected, result.output
            assert len(mine_lines) == len(expected), result.output

            third = _cli_imp_export(runner, tmp_path / "export3.json")
            assert mine(second) == mine(third)
            with app.app_context():
                assert new_policy in {p["name"] for p in PolicyClass().list_policies()}
        finally:
            _cli_imp_cleanup(app)

    def test_13a_replace_import_makes_the_default_realm_follow_the_file(self, app, tmp_path):
        from privacyidea.lib.realm import get_default_realm, get_realms, set_default_realm, set_realm
        realm_a, realm_b = "cli-imp-def-a", "cli-imp-def-b"
        runner = app.test_cli_runner()
        try:
            with app.app_context():
                save_resolver({"resolver": CLI_IMP_REALM_RESOLVER, "type": "passwdresolver", "fileName": PWFILE})
                set_realm(realm_a, resolvers=[{"name": CLI_IMP_REALM_RESOLVER}])
                set_realm(realm_b, resolvers=[{"name": CLI_IMP_REALM_RESOLVER}])
                set_default_realm(realm_a)
            data = _cli_imp_export(runner, tmp_path / "export.json", "realm")
            data["realm"] = _cli_imp_without("realm", data["realm"], {realm_a})
            _cli_imp_entry("realm", data["realm"], realm_b)["default"] = False
            infile = tmp_path / "import.json"
            infile.write_text(json.dumps(data))
            args = ["config", "import", "-i", str(infile), "--replace", "-t", "realm"]

            result = runner.invoke(pi_manage, args + ["--dry-run"])
            assert result.exit_code == 0, result.output
            assert any(line.lstrip().startswith("default realm") for line in result.output.splitlines()), \
                result.output
            with app.app_context():
                assert get_default_realm() == realm_a

            for run in (1, 2):
                result = runner.invoke(pi_manage, args)
                assert result.exit_code == 0, (run, result.output)
                lines = result.output.splitlines()
                if run == 2:
                    assert f'  unchanged realm "{realm_b}"' in lines, result.output
                assert not any(line.startswith("  update realm") and realm_b in line for line in lines), \
                    (run, result.output)
                with app.app_context():
                    assert realm_a not in get_realms(), run
                    assert realm_b in get_realms(), run
                    assert not get_default_realm(), run
        finally:
            _cli_imp_cleanup(app)

    def test_14_interactive_needs_input_file_and_terminal(self, app, tmp_path):
        # --interactive reads the answer from the terminal, so it refuses <stdin> as input and a missing
        # terminal (the test runner has none) before reading anything.
        from privacyidea.lib.smtpserver import list_smtpservers
        name = "cli-imp-int-smtp"
        content = json.dumps({"smtpserver": {name: {"server": "mail.example.org"}}})
        infile = tmp_path / "import.json"
        infile.write_text(content)
        runner = app.test_cli_runner()
        try:
            for label, args in (("without -i", []), ("-i -", ["-i", "-"]), ("-i FILE", ["-i", str(infile)])):
                result = runner.invoke(pi_manage, ["config", "import", "--interactive"] + args, input=content)
                assert result.exit_code == 1, (label, result.output)
                assert INTERACTIVE_NEEDS_FILE in result.output, (label, result.output)
                assert "Importing configuration type" not in result.output, (label, result.output)
                with app.app_context():
                    assert name not in list_smtpservers(), label

            # --interactive asks before applying, --dry-run never applies: together they are a usage error
            result = runner.invoke(pi_manage, ["config", "import", "-i", str(infile), "--interactive",
                                               "--dry-run"])
            assert result.exit_code == 2, result.output
            assert "--interactive" in result.output and "--dry-run" in result.output, result.output
            assert "No such option" not in result.output, result.output
            with app.app_context():
                assert name not in list_smtpservers()
        finally:
            _cli_imp_cleanup(app)

    def test_15_interactive_asks_once_before_applying(self, app, tmp_path):
        # With a terminal --interactive prints the plan and asks once: "n" aborts with exit 1 and changes
        # nothing, "y" applies the import. A plan of unchanged entries only is applied without asking.
        from privacyidea.cli.pimanage import pi_config
        from privacyidea.lib.smtpserver import list_smtpservers
        name = "cli-imp-ask-smtp"
        infile = tmp_path / "import.json"
        infile.write_text(json.dumps({"smtpserver": {name: {"server": "mail.example.org"}}}))
        args = ["config", "import", "-i", str(infile), "--interactive"]
        runner = app.test_cli_runner()
        try:
            # create=True: the helper is part of the change under test
            with mock.patch.object(pi_config, "_is_interactive", return_value=True, create=True):
                result = runner.invoke(pi_manage, args, input="n\n")
                assert result.exit_code == 1, result.output
                assert f'  create smtpserver "{name}"' in result.output.splitlines(), result.output
                assert result.output.count("Apply this import plan?") == 1, result.output
                assert "Aborted!" in result.output, result.output
                with app.app_context():
                    assert name not in list_smtpservers()

                result = runner.invoke(pi_manage, args, input="y\n")
                assert result.exit_code == 0, result.output
                assert result.output.count("Apply this import plan?") == 1, result.output
                with app.app_context():
                    assert list_smtpservers(name)[name]["server"] == "mail.example.org"

                result = runner.invoke(pi_manage, args, input="")
                assert result.exit_code == 0, result.output
                assert f'  unchanged smtpserver "{name}"' in result.output.splitlines(), result.output
                assert "Apply this import plan?" not in result.output, result.output
        finally:
            _cli_imp_cleanup(app)

    def test_16_interactive_refuses_stdin_even_with_a_terminal(self, app):
        # A terminal does not help when the data comes from <stdin>: the answer could not be read.
        from privacyidea.cli.pimanage import pi_config
        from privacyidea.lib.smtpserver import list_smtpservers
        name = "cli-imp-stdin-smtp"
        content = json.dumps({"smtpserver": {name: {"server": "mail.example.org"}}})
        runner = app.test_cli_runner()
        try:
            with mock.patch.object(pi_config, "_is_interactive", return_value=True, create=True):
                # Without -i the default is the sys.stdin of the import time, which the test runner replaces
                # while invoking, so only an explicit "-i -" is reliable here.
                result = runner.invoke(pi_manage, ["config", "import", "--interactive", "-i", "-"], input=content)
                assert result.exit_code == 1, result.output
                assert INTERACTIVE_NEEDS_FILE in result.output, result.output
                assert "Importing configuration type" not in result.output, result.output
                with app.app_context():
                    assert name not in list_smtpservers()
        finally:
            _cli_imp_cleanup(app)

    def test_17_reads_stdin_detects_stdin_streams(self, tmp_path):
        from privacyidea.cli.pimanage import pi_config

        class Named:
            def __init__(self, name):
                self.name = name

        assert pi_config._reads_stdin(sys.stdin)
        assert pi_config._reads_stdin(sys.__stdin__)
        assert pi_config._reads_stdin(Named("<stdin>"))
        assert pi_config._reads_stdin(Named("-"))
        regular = tmp_path / "import.json"
        regular.write_text("{}")
        with open(regular) as fh:
            assert not pi_config._reads_stdin(fh)

    @pytest.mark.parametrize("typ, stored, spelling", [
        ("resolver", "cli-imp-spell-res", "CLI-IMP-Spell-RES"),
        ("realm", "cli-imp-spell-realm", " CLI IMP Spell Realm"),
    ])
    def test_18_replace_with_another_spelling_of_the_name_updates_the_entry(self, app, tmp_path, typ, stored,
                                                                            spelling):
        # A sibling missing from the import shows that --replace -n leaves the entries it does not name alone.
        from privacyidea.lib.utils.export import EXPORT_FUNCTIONS
        changed_value = {"resolver": lambda e: e["data"]["fileName"],
                         "realm": lambda e: e["resolver"][0]["priority"]}
        create, change = _cli_imp_type_table()[typ]
        sibling = f"{stored}-sibling"
        runner = app.test_cli_runner()
        try:
            with app.app_context():
                create(stored)
                create(sibling)
            data = _cli_imp_export(runner, tmp_path / "export.json", typ)
            imported = _cli_imp_entry(typ, data[typ], stored)
            field = change(imported)
            data[typ] = _cli_imp_without(typ, data[typ], {sibling})
            infile = tmp_path / "import.json"
            infile.write_text(json.dumps(data))

            result = runner.invoke(pi_manage, ["config", "import", "-i", str(infile), "-t", typ, "--replace",
                                               "-n", spelling])

            assert result.exit_code == 0, result.output
            lines = result.output.splitlines()
            assert f'  update {typ} "{stored}": {field}' in lines, result.output
            assert not [line for line in lines if line.startswith(("  create ", "  delete "))], result.output
            with app.app_context():
                on_system = {name for name in _cli_imp_names_on_system(typ) if name.lower() == stored.lower()}
                assert on_system == {stored}, on_system
                assert sibling in _cli_imp_names_on_system(typ)
                stored_entry = _cli_imp_entry(typ, EXPORT_FUNCTIONS[typ](), stored)
                assert changed_value[typ](stored_entry) == changed_value[typ](imported)
        finally:
            _cli_imp_cleanup(app)

    def test_09_import_smtp_and_radius_continue_after_invalid_identifier(self, app, tmp_path):
        # An identifier the API can not address is rejected, but the servers
        # after it in the same file are still imported.
        smtp = {"server": "mail.example", "sender": "pi@example.com"}
        radius = {"server": "1.2.3.4", "secret": "testing123", "dictionary": "tests/testdata/dictionary"}
        infile = tmp_path / "servers.json"
        infile.write_text(json.dumps({
            "smtpserver": {"cligood": smtp, "cli/relay": smtp, "cliafter": smtp},
            "radiusserver": {"cligood": radius, "cli/relay": radius, "cliafter": radius}}))
        runner = app.test_cli_runner()
        result = runner.invoke(pi_manage, ["config", "import", "-i", str(infile)])
        assert result.exit_code == 1, result.output
        # Both types have the same import priority, so their order is not fixed
        failed_types = result.output.split("Failed configuration types: ")[1].split(".")[0].split(", ")
        assert sorted(failed_types) == ["radiusserver", "smtpserver"]
        assert 'Could not import the following SMTP servers: "cli/relay"' in result.output
        assert 'Could not import the following RADIUS servers: "cli/relay"' in result.output
        from privacyidea.lib.radiusserver import delete_radius, list_radiusservers
        from privacyidea.lib.smtpserver import delete_smtpserver, list_smtpservers
        with app.app_context():
            for servers in (list_smtpservers(), list_radiusservers()):
                assert "cligood" in servers
                assert "cliafter" in servers
                assert "cli/relay" not in servers
            for name in ("cligood", "cliafter"):
                delete_smtpserver(name)
                delete_radius(name)

    def test_20_import_python_literal_keeps_none(self, app, tmp_path):
        # A python dict literal is also valid YAML. It must be parsed as python,
        # otherwise None would be imported as the string "None".
        infile = tmp_path / "policy.py"
        infile.write_text("{'policy': [{'name': 'clipypol', 'scope': 'admin', "
                          "'action': 'enable', 'realm': None, 'active': True}]}")
        runner = app.test_cli_runner()
        result = runner.invoke(pi_manage, ["config", "import", "-i", str(infile)])
        assert result.exit_code == 0, result.output
        from privacyidea.lib.policy import PolicyClass, delete_policy
        with app.app_context():
            pols = {p["name"]: p for p in PolicyClass().match_policies()}
            assert "clipypol" in pols
            assert pols["clipypol"]["realm"] == [], pols["clipypol"]["realm"]
            delete_policy("clipypol")

    def test_21_import_non_dict_data_exits(self, app, tmp_path):
        # Plain text is a valid YAML scalar, but not an importable configuration
        infile = tmp_path / "plain.txt"
        infile.write_text("hello world, this is no policy")
        runner = app.test_cli_runner()
        result = runner.invoke(pi_manage, ["config", "import", "-i", str(infile)])
        assert result.exit_code == 1, result.output
        assert "Could not determine input format" in result.output

    def test_22_import_yaml_the_python_parser_can_not_handle(self, app, tmp_path):
        # This is valid YAML, but too deeply nested for the Python parser, which is tried before YAML
        infile = tmp_path / "nested.yaml"
        infile.write_text("{'nothing': " + "-" * 100000 + "1}")
        runner = app.test_cli_runner()
        result = runner.invoke(pi_manage, ["config", "import", "-i", str(infile)])
        assert result.exit_code == 0, result.output
        assert result.exception is None, result.exception

    @pytest.mark.parametrize("content", ["{}", "--- {}\n"])
    def test_23_import_empty_dict_has_nothing_to_import(self, app, tmp_path, content):
        # An empty dictionary is a valid input in every format, it only contains nothing to import
        infile = tmp_path / "empty.txt"
        infile.write_text(content)
        runner = app.test_cli_runner()
        result = runner.invoke(pi_manage, ["config", "import", "-i", str(infile)])
        assert result.exit_code == 0, result.output
        assert result.exception is None, result.exception
        assert "The input is an empty dictionary. There is nothing to import." in result.output
        assert "Could not determine input format" not in result.output

    def test_24_a_handler_whose_webhook_is_refused_is_reported_without_the_skip_hint(self, app, tmp_path):
        # The event handler is imported, so the message says so, and --skip-invalid does not help against it
        from privacyidea.lib.event import delete_event
        from privacyidea.models import EventHandler
        infile = tmp_path / "webhooks.json"
        infile.write_text(json.dumps({
            "webhook": {"cli-hook-bad": {"url": "https://bad.example.org", "content_type": "a/" + "b" * 110}},
            "event": [{"name": "cli-ev-named", "active": True, "ordering": 0, "position": "post",
                       "event": ["validate_check"], "handlermodule": "WebHook", "action": "post_webhook",
                       "condition": "", "conditions": {}, "options": {"webhook": "cli-hook-bad"}}]}))
        runner = app.test_cli_runner()
        try:
            result = runner.invoke(pi_manage, ["config", "import", "-i", str(infile)])

            assert result.exit_code == 1, result.output
            assert ('After the import of type event: Event handler "cli-ev-named" is imported and names the webhook '
                    '"cli-hook-bad"') in result.output
            assert "Could not successfully import data of type event" not in result.output
            assert "Could not successfully import data of type webhook" in result.output
        finally:
            with app.app_context():
                for handler in EventHandler.query.filter_by(name="cli-ev-named").all():
                    delete_event(handler.id)


class PIManageChallengeTestCase(CliTestCase):
    """
    Tests for ``pi-manage config challenge cleanup``.
    """

    def _init_challenges(self):
        # Insert two expired and one still-valid challenge.
        Challenge(serial='0', validitytime=0).save()
        Challenge(serial='1', validitytime=0).save()
        Challenge(serial='2', validitytime=300).save()

    def tearDown(self):
        Challenge.query.delete()
        db.session.commit()
        super().tearDown()

    def test_01_help(self):
        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["config", "challenge", "cleanup", "-h"])
        self.assertEqual(res.exit_code, 0, res.output)
        self.assertIn("Clean up all expired challenges", res.output, res)

    def test_02_dryrun(self):
        self._init_challenges()
        before = Challenge.query.count()

        runner = self.app.test_cli_runner()
        res = runner.invoke(
            pi_manage,
            ["config", "challenge", "cleanup", "--dryrun"],
        )

        self.assertEqual(res.exit_code, 0, res.output)
        self.assertIn("Would delete 2 challenge entries", res.output, res)
        self.assertEqual(Challenge.query.count(), before, "rows were deleted during --dryrun")

    def test_03_cleanup_expired(self):
        self._init_challenges()

        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["config", "challenge", "cleanup"])

        self.assertEqual(res.exit_code, 0, res.output)
        self.assertEqual(Challenge.query.count(), 1, "exactly one valid challenge must remain")
        self.assertIn("entries deleted.", res.output, res)

    def test_04_cleanup_age(self):
        self._init_challenges()

        three_min_ago = dt.datetime.utcnow() - dt.timedelta(minutes=3)
        Challenge.query.update({Challenge.timestamp: three_min_ago})
        db.session.commit()

        runner = self.app.test_cli_runner()
        res = runner.invoke(
            pi_manage,
            ["config", "challenge", "cleanup", "--age", "1"],
        )

        self.assertEqual(res.exit_code, 0, res.output)
        self.assertEqual(Challenge.query.count(), 0, "table should be empty after --age")
        self.assertIn("entries deleted", res.output, res)

    def test_05_age_zero_deletes_all_challenges_and_says_so(self):
        """
        ``--age 0`` selects every challenge, including the still valid one, and
        the output describes that instead of claiming to delete only expired
        challenges - in the dry run as well as in the cleanup.
        """
        self._init_challenges()
        runner = self.app.test_cli_runner()

        res = runner.invoke(pi_manage, ["config", "challenge", "cleanup", "--age", "0", "--dryrun"])
        self.assertEqual(0, res.exit_code, res.output)
        self.assertIn("Deleting challenges older than", res.output, res.output)
        self.assertNotIn("Deleting expired challenges", res.output, res.output)
        self.assertIn("Would delete 3 challenge entries", res.output, res.output)
        self.assertEqual(3, Challenge.query.count())

        res = runner.invoke(pi_manage, ["config", "challenge", "cleanup", "--age", "0"])
        self.assertEqual(0, res.exit_code, res.output)
        self.assertIn("Deleting challenges older than", res.output, res.output)
        self.assertNotIn("Deleting expired challenges", res.output, res.output)
        self.assertIn("3 entries deleted", res.output, res.output)
        self.assertEqual(0, Challenge.query.count())

    def test_06_chunksize_below_one_is_rejected(self):
        self._init_challenges()
        runner = self.app.test_cli_runner()

        for chunksize in ["0", "-1"]:
            res = runner.invoke(pi_manage, ["config", "challenge", "cleanup", "--chunksize", chunksize])
            self.assertEqual(2, res.exit_code, res.output)
            self.assertIn("--chunksize", res.output)
            self.assertEqual(3, Challenge.query.count())


class PIManageAuthCacheTestCase(CliTestCase):
    """
    Tests for ``pi-manage config authcache cleanup``.
    """

    def _insert(self, username: str, idle: dt.timedelta) -> None:
        # One authcache entry, first and last used idle ago.
        used = utc_now() - idle
        db.session.add(AuthCache(username, "realm1", "resolver1", "hash", first_auth=used, last_auth=used))
        db.session.commit()

    def _remaining(self) -> set[str]:
        return {entry.username for entry in AuthCache.query.all()}

    def tearDown(self) -> None:
        for name in ("authcache_short", "authcache_long", "authcache_invalid"):
            try:
                delete_policy(name)
            except ResourceNotFoundError:
                pass
        AuthCache.query.delete()
        db.session.commit()
        super().tearDown()

    def test_01_without_policy_all_entries_are_removed(self):
        self._insert("recent", dt.timedelta(minutes=1))
        self._insert("old", dt.timedelta(days=3))

        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["config", "authcache", "cleanup"])

        self.assertEqual(0, res.exit_code, res.output)
        self.assertIn("No active auth_cache policy accepts cached entries", res.output)
        self.assertIn("2 entries deleted from authcache", res.output)
        self.assertEqual(set(), self._remaining())

    def test_02_idle_limit_of_the_policy(self):
        # "4h/5m" stops accepting an entry that has not been used for 5 minutes.
        set_policy("authcache_short", scope=SCOPE.AUTH, action=f"{PolicyAction.AUTH_CACHE}=4h/5m")
        self._insert("recent", dt.timedelta(minutes=1))
        self._insert("idle", dt.timedelta(minutes=10))

        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["config", "authcache", "cleanup"])

        self.assertEqual(0, res.exit_code, res.output)
        self.assertIn("not used for 5 minutes", res.output)
        self.assertEqual({"recent"}, self._remaining())

    def test_03_long_policy_keeps_entries_idle_for_hours(self):
        # "2d" accepts an entry for two days after its first use, however long it has been idle.
        set_policy("authcache_long", scope=SCOPE.AUTH, action=f"{PolicyAction.AUTH_CACHE}=2d")
        self._insert("idle_hours", dt.timedelta(hours=9))
        self._insert("expired", dt.timedelta(days=3))

        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["config", "authcache", "cleanup"])

        self.assertEqual(0, res.exit_code, res.output)
        self.assertIn(f"not used for {2 * 24 * 60} minutes", res.output)
        self.assertEqual({"idle_hours"}, self._remaining())

    def test_04_the_most_generous_policy_wins(self):
        # The entries do not say which policy wrote them, so a policy limited to some clients counts as well.
        set_policy("authcache_short", scope=SCOPE.AUTH, action=f"{PolicyAction.AUTH_CACHE}=4h/5m")
        set_policy("authcache_long", scope=SCOPE.AUTH, client="10.0.0.0/8", action=f"{PolicyAction.AUTH_CACHE}=12h/3")
        self._insert("idle_hours", dt.timedelta(hours=9))
        self._insert("expired", dt.timedelta(hours=13))

        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["config", "authcache", "cleanup"])

        self.assertEqual(0, res.exit_code, res.output)
        self.assertEqual({"idle_hours"}, self._remaining())

    def test_05_inactive_and_invalid_policies_are_left_out(self):
        set_policy("authcache_long", scope=SCOPE.AUTH, action=f"{PolicyAction.AUTH_CACHE}=2d", active=False)
        set_policy("authcache_invalid", scope=SCOPE.AUTH, action=f"{PolicyAction.AUTH_CACHE}=forever")
        self._insert("idle_hours", dt.timedelta(hours=9))

        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["config", "authcache", "cleanup"])

        self.assertEqual(0, res.exit_code, res.output)
        self.assertIn("Ignoring the invalid auth_cache value 'forever' of the policies authcache_invalid", res.output)
        self.assertEqual(set(), self._remaining())

    def test_06_minutes_overrides_the_policies(self):
        set_policy("authcache_long", scope=SCOPE.AUTH, action=f"{PolicyAction.AUTH_CACHE}=2d")
        self._insert("recent", dt.timedelta(minutes=1))
        self._insert("idle_hours", dt.timedelta(hours=9))

        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["config", "authcache", "cleanup", "--minutes", "480"])

        self.assertEqual(0, res.exit_code, res.output)
        self.assertNotIn("auth_cache policy", res.output)
        self.assertEqual({"recent"}, self._remaining())


class PIManageMetricsTestCase(CliTestCase):
    """
    Tests for ``pi-manage config metrics cleanup``.
    """

    def _insert(self, age_hours: float) -> None:
        # One metric row whose window started age_hours hours ago.
        db.session.add(MetricAggregate(metric_name="cli_cleanup_test", labels_key='{"resolver":"test"}', node="n1",
                                       window_start=utc_now() - dt.timedelta(hours=age_hours)))
        db.session.commit()

    def tearDown(self) -> None:
        MetricAggregate.query.delete()
        db.session.commit()
        super().tearDown()

    def test_01_help(self):
        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["config", "metrics", "cleanup", "-h"])
        self.assertEqual(0, res.exit_code, res.output)
        self.assertIn("Delete metric rows older than", res.output)

    def test_02_dryrun(self):
        self._insert(age_hours=48)
        self._insert(age_hours=0.1)

        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["config", "metrics", "cleanup", "--dryrun"])

        self.assertEqual(0, res.exit_code, res.output)
        self.assertIn("Would delete 1 metric rows older than 24 hours", res.output)
        self.assertEqual(2, MetricAggregate.query.count(), "--dryrun must not delete anything")

    def test_03_cleanup_default_keeps_the_last_24_hours(self):
        self._insert(age_hours=48)
        self._insert(age_hours=0.1)

        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["config", "metrics", "cleanup"])

        self.assertEqual(0, res.exit_code, res.output)
        self.assertIn("Deleted 1 metric rows older than 24 hours", res.output)
        self.assertEqual(1, MetricAggregate.query.count(), "only the recent row must remain")

    def test_04_cleanup_older_than_hours(self):
        self._insert(age_hours=3)
        self._insert(age_hours=0.1)

        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["config", "metrics", "cleanup", "--older-than-hours", "2"])

        self.assertEqual(0, res.exit_code, res.output)
        self.assertEqual(1, MetricAggregate.query.count(), "only the row younger than 2 hours must remain")

    def test_05_older_than_hours_below_one_is_rejected(self):
        # Zero hours would delete the 5-minute window that is still being written.
        self._insert(age_hours=0.1)

        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["config", "metrics", "cleanup", "--older-than-hours", "0"])

        self.assertNotEqual(0, res.exit_code, res.output)
        self.assertIn("--older-than-hours", res.output)
        self.assertEqual(1, MetricAggregate.query.count())


class PIManageRememberedDeviceTestCase(CliTestCase):
    """
    Tests for ``pi-manage config remembered_device cleanup``.
    """

    def setUp(self) -> None:
        realm = Realm("cli_device_realm")
        realm.save()
        self.realm_id = realm.id
        client, _api_key = create_client("cli device client", "privacyidea-cp")
        self.client_id = client.id

    def tearDown(self) -> None:
        RememberedDevice.query.delete()
        Client.query.delete()
        Realm.query.filter_by(name="cli_device_realm").delete()
        db.session.commit()
        super().tearDown()

    def _insert(self, series_id: str, expires_in: dt.timedelta) -> None:
        # One remembered device that expires expires_in from now (in the past for a negative value).
        db.session.add(RememberedDevice(series_id, f"device-{series_id}", self.client_id, "resolver1", series_id,
                                        self.realm_id, expires_at=utc_now() + expires_in))
        db.session.commit()

    def _remaining(self) -> set[str]:
        return {device.series_id for device in RememberedDevice.query.all()}

    def test_01_help(self):
        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["config", "remembered_device", "cleanup", "-h"])
        self.assertEqual(0, res.exit_code, res.output)
        self.assertIn("Delete all expired remembered devices", res.output)

    def test_02_dryrun_counts_the_expired_devices_and_deletes_nothing(self):
        self._insert("expired1", -dt.timedelta(days=1))
        self._insert("expired2", -dt.timedelta(seconds=10))
        self._insert("valid", dt.timedelta(days=1))

        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["config", "remembered_device", "cleanup", "--dryrun"])

        self.assertEqual(0, res.exit_code, res.output)
        self.assertIn("Would delete 2 expired remembered-device entries.", res.output)
        self.assertEqual({"expired1", "expired2", "valid"}, self._remaining())

    def test_03_cleanup_deletes_only_the_expired_devices(self):
        self._insert("expired1", -dt.timedelta(days=1))
        self._insert("expired2", -dt.timedelta(seconds=10))
        self._insert("valid", dt.timedelta(minutes=5))

        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["config", "remembered_device", "cleanup"])

        self.assertEqual(0, res.exit_code, res.output)
        self.assertIn("2 entries deleted.", res.output)
        self.assertEqual({"valid"}, self._remaining())

    def test_04_cleanup_in_chunks(self):
        # Three expired devices in chunks of two take one full and one partial DELETE. The primary key of the table
        # is not named id.
        for number in range(3):
            self._insert(f"expired{number}", -dt.timedelta(days=1))
        self._insert("valid", dt.timedelta(days=1))

        runner = self.app.test_cli_runner()
        with _deleted_row_counts("remembered_devices") as deleted_row_counts:
            res = runner.invoke(pi_manage, ["config", "remembered_device", "cleanup", "--chunksize", "2"])

        self.assertEqual(0, res.exit_code, res.output)
        self.assertIn("3 entries deleted.", res.output)
        self.assertEqual([2, 1], deleted_row_counts)
        self.assertEqual({"valid"}, self._remaining())

    def test_05_chunksize_below_one_is_rejected(self):
        self._insert("expired", -dt.timedelta(days=1))

        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["config", "remembered_device", "cleanup", "--chunksize", "0"])

        self.assertNotEqual(0, res.exit_code, res.output)
        self.assertIn("--chunksize", res.output)
        self.assertEqual({"expired"}, self._remaining())


class PIManageConfigCRUDTestCase(CliTestCase):
    """CLI coverage for the config sub-commands that manage resolvers,
    policies, events, the authentication cache and realm defaults."""

    def test_01_resolver_create_and_list(self):
        runner = self.app.test_cli_runner()
        # 'resolver create' reads the parameters from a file holding a python dict
        with tempfile.NamedTemporaryFile("w", suffix=".conf", delete=False) as conf_file:
            conf_file.write("{'fileName': 'tests/testdata/passwords'}")
            conf_path = conf_file.name
        try:
            result = runner.invoke(pi_manage, ["config", "resolver", "create",
                                               "cliresolver", "passwdresolver", conf_path])
            self.assertEqual(result.exit_code, 0, result.output)
            result = runner.invoke(pi_manage, ["config", "resolver", "list"])
            self.assertIn("cliresolver", result.output)
            self.assertIn("passwdresolver", result.output)
            # verbose listing must not break (it censors bindpw/password)
            result = runner.invoke(pi_manage, ["config", "resolver", "list", "-v"])
            self.assertEqual(result.exit_code, 0, result.output)
        finally:
            delete_resolver("cliresolver")
            os.unlink(conf_path)

    def test_02_policy_crud(self):
        runner = self.app.test_cli_runner()
        result = runner.invoke(pi_manage, ["config", "policy", "create", "clipol", "admin", "enable"])
        self.assertEqual(result.exit_code, 0, result.output)
        result = runner.invoke(pi_manage, ["config", "policy", "list"])
        self.assertIn("clipol", result.output)
        result = runner.invoke(pi_manage, ["config", "policy", "disable", "clipol"])
        self.assertIn("disabled", result.output.lower(), result.output)
        result = runner.invoke(pi_manage, ["config", "policy", "enable", "clipol"])
        self.assertIn("enabled", result.output.lower(), result.output)
        result = runner.invoke(pi_manage, ["config", "policy", "delete", "clipol"])
        self.assertIn("deleted", result.output.lower(), result.output)

    def test_03_policy_enable_unknown(self):
        runner = self.app.test_cli_runner()
        result = runner.invoke(pi_manage, ["config", "policy", "enable", "nosuchpolicy"])
        self.assertIn("Could not enable policy", result.output, result.output)

    def test_03b_unknown_names_exit_with_status_1(self) -> None:
        # The commands report an unknown realm, policy or event and exit with status 1
        runner = self.app.test_cli_runner()
        commands = [["config", "realm", "set_default", "nosuchrealm"]]
        for command_name in ("enable", "disable", "delete"):
            commands.append(["config", "policy", command_name, "nosuchpolicy"])
            commands.append(["config", "event", command_name, "987654"])
        for command in commands:
            with self.subTest(command=command):
                result = runner.invoke(pi_manage, command)
                self.assertEqual(1, result.exit_code, result.output)
                self.assertIsInstance(result.exception, SystemExit, result.exception)
                self.assertIn("Could not", result.output, result.output)

    def test_04_event_list(self):
        runner = self.app.test_cli_runner()
        result = runner.invoke(pi_manage, ["config", "event", "list"])
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("Active", result.output)

    def test_05_authcache_cleanup(self):
        runner = self.app.test_cli_runner()
        result = runner.invoke(pi_manage, ["config", "authcache", "cleanup"])
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("entries deleted from authcache", result.output)

    def test_06_realm_set_and_clear_default(self):
        save_resolver({"resolver": "defresolver", "type": "passwdresolver", "fileName": PWFILE})
        runner = self.app.test_cli_runner()
        runner.invoke(pi_manage, ["config", "realm", "create", "defrealm", "defresolver"])
        result = runner.invoke(pi_manage, ["config", "realm", "set_default", "defrealm"])
        self.assertIn("set as default", result.output.lower(), result.output)
        result = runner.invoke(pi_manage, ["config", "realm", "clear_default"])
        self.assertIn("cleared default realm", result.output.lower(), result.output)
        runner.invoke(pi_manage, ["config", "realm", "delete", "defrealm"])
        delete_resolver("defresolver")

    def test_07_deprecated_aliases_warn(self):
        runner = self.app.test_cli_runner()
        for alias in ("importer", "exporter"):
            result = runner.invoke(pi_manage, ["config", alias, "-h"])
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("deprecated", result.output.lower(), result.output)

    def test_08_policy_create_from_file(self):
        # 'policy create' with -f reads a python dict; the file values take
        # precedence over the (still required) positional CLI arguments.
        runner = self.app.test_cli_runner()
        with tempfile.NamedTemporaryFile("w", suffix=".pol", delete=False) as pol_file:
            pol_file.write("{'name': 'clifilepol', 'scope': 'admin', 'action': 'enable'}")
            pol_path = pol_file.name
        try:
            result = runner.invoke(pi_manage, ["config", "policy", "create",
                                               "ignored", "admin", "enable", "-f", pol_path])
            self.assertEqual(result.exit_code, 0, result.output)
            result = runner.invoke(pi_manage, ["config", "policy", "list"])
            self.assertIn("clifilepol", result.output)
            self.assertNotIn("ignored", result.output)
        finally:
            from privacyidea.lib.policy import delete_policy
            delete_policy("clifilepol")
            os.unlink(pol_path)

    def test_09_policy_create_from_file_failure_exits_nonzero(self):
        """
        A policy from a file that cannot be created - here because its action
        does not exist in its scope - is reported on stderr, the command exits
        with a non-zero status and no policy is written.
        """
        runner = self.app.test_cli_runner()
        with tempfile.NamedTemporaryFile("w", suffix=".pol", delete=False) as pol_file:
            pol_file.write("{'name': 'clibadpol', 'scope': 'admin', 'action': 'nosuchaction'}")
            pol_path = pol_file.name
        try:
            result = runner.invoke(pi_manage, ["config", "policy", "create",
                                               "clibadpol", "admin", "enable", "-f", pol_path])
            self.assertEqual(1, result.exit_code, result.output)
            self.assertIn("Could not create the policy from the file", result.stderr, result.output)
            self.assertIn("nosuchaction", result.stderr, result.output)
            result = runner.invoke(pi_manage, ["config", "policy", "list"])
            self.assertNotIn("clibadpol", result.output)
        finally:
            os.unlink(pol_path)

    def test_20_resolver_list_verbose_censors_secrets(self):
        # Every secret of a resolver is censored, not only "bindpw"/"password"
        save_resolver({"resolver": "cliscimres", "type": "scimresolver",
                       "Authserver": "https://auth.example", "Resourceserver": "https://res.example",
                       "Client": "cliclient", "Secret": "scimsupersecret"})
        runner = self.app.test_cli_runner()
        try:
            result = runner.invoke(pi_manage, ["config", "resolver", "list", "-v"])
            self.assertEqual(0, result.exit_code, result.output)
            self.assertIn("cliscimres", result.output)
            self.assertIn("cliclient", result.output)
            self.assertNotIn("scimsupersecret", result.output)
        finally:
            delete_resolver("cliscimres")

    def test_21_ca_list_verbose_censors_secrets(self):
        from privacyidea.lib.caconnector import save_caconnector, delete_caconnector
        save_caconnector({"caconnector": "climsca", "type": "microsoft",
                          "hostname": "ca.example", "port": "50061",
                          "ssl_client_key_password": "mscakeypassword"})
        runner = self.app.test_cli_runner()
        try:
            result = runner.invoke(pi_manage, ["config", "ca", "list", "-v"])
            self.assertEqual(0, result.exit_code, result.output)
            self.assertIn("ca.example", result.output)
            self.assertNotIn("mscakeypassword", result.output)
        finally:
            delete_caconnector("climsca")

    def test_22_ca_unknown_and_existing_name(self):
        from privacyidea.lib.caconnector import save_caconnector, delete_caconnector
        runner = self.app.test_cli_runner()
        result = runner.invoke(pi_manage, ["config", "ca", "create_crl", "nosuchca"])
        self.assertEqual(1, result.exit_code, result.output)
        self.assertIsInstance(result.exception, SystemExit, result.exception)
        self.assertIn("nosuchca", result.output, result.output)

        save_caconnector({"caconnector": "cliexistingca", "type": "microsoft",
                          "hostname": "ca.example", "port": "50061"})
        try:
            result = runner.invoke(pi_manage, ["config", "ca", "create", "cliexistingca"])
            self.assertEqual(1, result.exit_code, result.output)
            self.assertIn("already exists", result.output, result.output)
        finally:
            delete_caconnector("cliexistingca")

    def test_23_policy_create_invalid_without_file(self):
        runner = self.app.test_cli_runner()
        result = runner.invoke(pi_manage, ["config", "policy", "create", "clibadpol", "admin", "nosuchaction"])
        self.assertEqual(1, result.exit_code, result.output)
        self.assertIsInstance(result.exception, SystemExit, result.exception)
        self.assertIn("Could not create the policy", result.stderr, result.output)
        self.assertIn("nosuchaction", result.stderr, result.output)
        result = runner.invoke(pi_manage, ["config", "policy", "create", "clibadpol", "nosuchscope", "enable"])
        self.assertEqual(1, result.exit_code, result.output)
        self.assertIsInstance(result.exception, SystemExit, result.exception)
        result = runner.invoke(pi_manage, ["config", "policy", "list"])
        self.assertNotIn("clibadpol", result.output)

    def test_24_unknown_policy_and_event_are_reported(self):
        runner = self.app.test_cli_runner()
        for cmd in ("enable", "disable", "delete"):
            result = runner.invoke(pi_manage, ["config", "policy", cmd, "nosuchpolicy"])
            self.assertIn("Could not", result.output, result.output)
            result = runner.invoke(pi_manage, ["config", "event", cmd, "987654"])
            self.assertIn("Could not", result.output, result.output)

    def test_25_policy_create_from_file_same_values_message(self):
        # Values in the file that equal the CLI arguments are not reported as missing
        runner = self.app.test_cli_runner()
        with tempfile.NamedTemporaryFile("w", suffix=".pol", delete=False) as pol_file:
            pol_file.write("{'name': 'clisamepol', 'scope': 'admin', 'action': 'enable'}")
            pol_path = pol_file.name
        try:
            result = runner.invoke(pi_manage, ["config", "policy", "create",
                                               "clisamepol", "admin", "enable", "-f", pol_path])
            self.assertEqual(0, result.exit_code, result.output)
            self.assertNotIn("not defined in file", result.output)
        finally:
            os.unlink(pol_path)
        with tempfile.NamedTemporaryFile("w", suffix=".pol", delete=False) as pol_file:
            pol_file.write("{'scope': 'admin', 'action': 'enable'}")
            pol_path = pol_file.name
        try:
            result = runner.invoke(pi_manage, ["config", "policy", "create",
                                               "clisamepol", "admin", "enable", "-f", pol_path])
            self.assertEqual(0, result.exit_code, result.output)
            self.assertIn("name not defined in file", result.output)
            self.assertNotIn("scope not defined in file", result.output)
        finally:
            delete_policy("clisamepol")
            os.unlink(pol_path)

    def test_26_policy_create_keeps_the_values_of_an_existing_policy(self):
        # 'policy create' for an existing policy keeps every value that the arguments or the file leave out
        runner = self.app.test_cli_runner()
        set_policy("clikeeppol", scope=SCOPE.ADMIN, action=PolicyAction.DISABLE, active=False,
                   check_all_resolvers=True, description="keep me")
        kept_values = {"active": False, "check_all_resolvers": True, "description": "keep me"}

        def create_from_file(content: str) -> Result:
            with tempfile.NamedTemporaryFile("w", suffix=".pol", delete=False) as pol_file:
                pol_file.write(content)
                pol_path = pol_file.name
            try:
                return runner.invoke(pi_manage, ["config", "policy", "create",
                                                 "clikeeppol", "admin", "enable", "-f", pol_path])
            finally:
                os.unlink(pol_path)

        try:
            result = runner.invoke(pi_manage, ["config", "policy", "create", "clikeeppol", "admin", "enable"])
            self.assertEqual(0, result.exit_code, result.output)
            policy = get_policies(name="clikeeppol")[0]
            self.assertIn(PolicyAction.ENABLE, policy["action"])
            self.assertEqual(kept_values, {key: policy.get(key) for key in kept_values})

            result = create_from_file("{'name': 'clikeeppol', 'scope': 'admin', 'action': 'tokenlist'}")
            self.assertEqual(0, result.exit_code, result.output)
            policy = get_policies(name="clikeeppol")[0]
            self.assertIn(PolicyAction.TOKENLIST, policy["action"])
            self.assertEqual(kept_values, {key: policy.get(key) for key in kept_values})

            # The values in the file are set
            result = create_from_file("{'name': 'clikeeppol', 'scope': 'admin', 'action': 'tokenlist', "
                                      "'active': True, 'check_all_resolvers': False}")
            self.assertEqual(0, result.exit_code, result.output)
            policy = get_policies(name="clikeeppol")[0]
            self.assertTrue(policy["active"])
            self.assertFalse(policy["check_all_resolvers"])
            self.assertEqual("keep me", policy["description"])
        finally:
            delete_policy("clikeeppol")

        # A new policy from a file without these values is active and does not check all resolvers
        try:
            result = create_from_file("{'name': 'clikeeppol', 'scope': 'admin', 'action': 'enable'}")
            self.assertEqual(0, result.exit_code, result.output)
            policy = get_policies(name="clikeeppol")[0]
            self.assertTrue(policy["active"])
            self.assertFalse(policy["check_all_resolvers"])
        finally:
            delete_policy("clikeeppol")


class PIManageAuthLogTestCase(CliTestCase):
    """
    Tests for ``pi-manage authlog cleanup``.
    """

    def _insert(self, age_days, outcomes=0):
        # Insert an authentication-log entry aged age_days days, with outcomes conditional-access outcomes attached.
        entry = AuthenticationLog(event_type=AuthEventType.LOGIN_SUCCESS, resolver="r", uid="u", realm="rlm",
                                  timestamp=utc_now() - dt.timedelta(days=age_days))
        entry.save()
        for _ in range(outcomes):
            db.session.add(ConditionalAccessOutcome(auth_log_id=entry.id, action_type="LOCK_USER",
                                                    policy_name="p", threshold=3, event_count=3))
        db.session.commit()

    def tearDown(self):
        # Children first: nothing cascades on SQLite.
        ConditionalAccessOutcome.query.delete()
        AuthenticationLog.query.delete()
        db.session.commit()
        super().tearDown()

    def test_01_help(self):
        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["authlog", "cleanup", "-h"])
        self.assertEqual(res.exit_code, 0, res.output)
        self.assertIn("Clean up old authentication log entries.", res.output, res)

    def test_02_dryrun(self):
        self._insert(age_days=10)
        self._insert(age_days=0)
        before = AuthenticationLog.query.count()

        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["authlog", "cleanup", "--age", "7", "--dryrun"])

        self.assertEqual(res.exit_code, 0, res.output)
        self.assertIn("Would delete 1 authentication log entries", res.output, res)
        self.assertEqual(AuthenticationLog.query.count(), before, "rows were deleted during --dryrun")

    def test_03_cleanup_age(self):
        self._insert(age_days=10)
        self._insert(age_days=0)

        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["authlog", "cleanup", "--age", "7"])

        self.assertEqual(res.exit_code, 0, res.output)
        self.assertEqual(AuthenticationLog.query.count(), 1, "only the recent entry must remain")
        self.assertIn("Deleted 1 authentication log entries", res.output, res)

    def test_04_cleanup_chunked(self):
        for _ in range(3):
            self._insert(age_days=10)

        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["authlog", "cleanup", "--age", "1", "--chunksize", "1"])

        self.assertEqual(res.exit_code, 0, res.output)
        self.assertEqual(AuthenticationLog.query.count(), 0, "table should be empty after chunked cleanup")
        self.assertIn("Deleted 3 authentication log entries", res.output, res)

    def test_05_age_required(self):
        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["authlog", "cleanup"])
        self.assertNotEqual(res.exit_code, 0, res.output)
        self.assertIn("--age", res.output, res)

    def test_06_cleanup_removes_the_conditional_access_outcomes_too(self):
        # Retention is one story for the whole authentication history: an entry's conditional-access outcomes go with
        # it, including on SQLite, where the foreign key does not cascade and the lib deletes them explicitly.
        self._insert(age_days=10, outcomes=2)
        self._insert(age_days=0, outcomes=1)

        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["authlog", "cleanup", "--age", "7"])

        self.assertEqual(0, res.exit_code, res.output)
        self.assertEqual(1, AuthenticationLog.query.count(), "only the recent entry must remain")
        self.assertEqual(1, ConditionalAccessOutcome.query.count(), "only the recent entry's outcome must remain")

    def test_07_dryrun_keeps_the_outcomes(self):
        self._insert(age_days=10, outcomes=2)

        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["authlog", "cleanup", "--age", "7", "--dryrun"])

        self.assertEqual(0, res.exit_code, res.output)
        self.assertEqual(2, ConditionalAccessOutcome.query.count(), "--dryrun must not delete anything")

    def test_08_chunksize_below_one_is_rejected(self):
        self._insert(age_days=10)
        runner = self.app.test_cli_runner()

        for chunksize in ["0", "-1"]:
            res = runner.invoke(pi_manage, ["authlog", "cleanup", "--age", "7", "--chunksize", chunksize])
            self.assertEqual(2, res.exit_code, res.output)
            self.assertIn("--chunksize", res.output)
            self.assertEqual(1, AuthenticationLog.query.count())


class PIManageConditionalAccessTestCase(CliTestCase):
    """
    Tests for ``pi-manage conditionalaccess`` — the escape hatch for clearing
    locked users and blocked IPs from the command line.
    """

    def tearDown(self):
        BlockList.query.delete()
        UserLockState.query.delete()
        db.session.commit()
        super().tearDown()

    def test_01_help_lists_subcommands(self):
        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["conditionalaccess"])
        self.assertIn("list-blocked-ips", res.output, res)
        self.assertIn("unblock-ip", res.output, res)
        self.assertIn("list-locked-users", res.output, res)
        self.assertIn("unlock-user", res.output, res)

    def test_02_list_and_unblock_ip(self):
        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["conditionalaccess", "list-blocked-ips"])
        self.assertIn("No blocked IPs.", res.output, res)

        db.session.add(BlockList(ip="203.0.113.7", block_expires_at=utc_now() + dt.timedelta(seconds=600)))
        db.session.commit()

        res = runner.invoke(pi_manage, ["conditionalaccess", "list-blocked-ips"])
        self.assertIn("203.0.113.7", res.output, res)

        res = runner.invoke(pi_manage, ["conditionalaccess", "unblock-ip", "203.0.113.7"])
        self.assertIn("Removed the block for IP 203.0.113.7.", res.output, res)
        self.assertIsNone(BlockList.query.filter_by(ip="203.0.113.7").first())

    def test_03_unblock_missing_ip(self):
        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["conditionalaccess", "unblock-ip", "203.0.113.9"])
        self.assertEqual(res.exit_code, 0, res.output)
        self.assertIn("No block found for IP 203.0.113.9.", res.output, res)

    def test_04_list_and_unlock_by_id(self):
        runner = self.app.test_cli_runner()
        db.session.add(UserLockState(resolver="reso1", uid="42", realm="realm1",
                                        lock_expires_at=utc_now() + dt.timedelta(seconds=600)))
        db.session.commit()

        res = runner.invoke(pi_manage, ["conditionalaccess", "list-locked-users"])
        self.assertIn("uid=42", res.output, res)
        self.assertIn("realm=realm1", res.output, res)

        res = runner.invoke(pi_manage, ["conditionalaccess", "unlock-by-id",
                                        "--resolver", "reso1", "--uid", "42", "--realm", "realm1"])
        self.assertIn("Unlocked", res.output, res)
        self.assertIsNone(UserLockState.query.filter_by(resolver="reso1", uid="42",
                                                           realm="realm1").first())

    def test_04b_unlock_by_id_without_resolver(self):
        # --resolver is optional (disambiguator only); unlock-by-id must work on (uid, realm) alone.
        runner = self.app.test_cli_runner()
        db.session.add(UserLockState(resolver="reso1", uid="42", realm="realm1",
                                        lock_expires_at=utc_now() + dt.timedelta(seconds=600)))
        db.session.commit()
        res = runner.invoke(pi_manage, ["conditionalaccess", "unlock-by-id", "--uid", "42", "--realm", "realm1"])
        self.assertEqual(0, res.exit_code, res.output)
        self.assertIn("Unlocked", res.output, res)
        self.assertIsNone(UserLockState.query.filter_by(uid="42", realm="realm1").first())

    def test_05_clear_blocks(self):
        runner = self.app.test_cli_runner()
        for ip in ("203.0.113.7", "203.0.113.8"):
            db.session.add(BlockList(ip=ip, block_expires_at=utc_now() + dt.timedelta(seconds=600)))
        db.session.commit()

        res = runner.invoke(pi_manage, ["conditionalaccess", "clear-blocks", "--yes"])
        self.assertIn("Removed 2 IP block(s).", res.output, res)
        self.assertEqual(0, BlockList.query.count())

    def test_06_unlock_non_existing_user_works(self):
        db.session.add(UserLockState(resolver="test", realm="nope", username="ghost", uid="1234"))
        db.session.commit()
        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage,
                            ["conditionalaccess", "unlock-user", "ghost", "--realm", "nope", "--resolver", "test"])
        self.assertEqual(0, res.exit_code, res.output)
        self.assertEqual(0, UserLockState.query.count())
        self.assertIn("Unlocked user ghost@nope (resolver=test)", res.output, res)

    def test_06_unlock_user_without_resolver(self):
        # Regression guard: --resolver only disambiguates, so unlock-user must still unlock without it;
        # filtering on resolver IS NULL would silently match nothing.
        db.session.add(UserLockState(resolver="test", realm="nope", username="ghost", uid="1234"))
        db.session.commit()
        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["conditionalaccess", "unlock-user", "ghost", "--realm", "nope"])
        self.assertEqual(0, res.exit_code, res.output)
        self.assertEqual(0, UserLockState.query.count())
        self.assertIn("Unlocked user ghost@nope", res.output, res)

    def test_06_unlock_user_without_entry(self):
        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage,
                            ["conditionalaccess", "unlock-user", "user", "--realm", "nope", "--resolver", "test"])
        self.assertEqual(0, res.exit_code, res.output)
        self.assertIn("No lock found for user user@nope", res.output, res)

    def test_06_lock_and_unlock_a_local_admin(self):
        # The only way to lock a local database admin by hand, and the way back in for one a policy locked out:
        # they have no realm to name them by and no user page to do it from.
        create_db_admin("cliadmin", password="secret")
        runner = self.app.test_cli_runner()
        try:
            res = runner.invoke(pi_manage,
                                ["conditionalaccess", "lock-user", "cliadmin", "--admin", "--duration", "600"])
            self.assertEqual(0, res.exit_code, res.output)
            self.assertIn("Locked local admin cliadmin", res.output, res)
            row = UserLockState.query.one()
            self.assertEqual(("", "cliadmin", ""), (row.resolver, row.uid, row.realm))

            res = runner.invoke(pi_manage, ["conditionalaccess", "unlock-user", "cliadmin", "--admin"])
            self.assertEqual(0, res.exit_code, res.output)
            self.assertIn("Unlocked local admin cliadmin", res.output, res)
            self.assertEqual(0, UserLockState.query.count())

            res = runner.invoke(pi_manage, ["conditionalaccess", "unlock-user", "cliadmin", "--admin"])
            self.assertIn("No lock found for local admin cliadmin", res.output, res)
        finally:
            delete_db_admin("cliadmin")

    def test_06_lock_a_local_admin_that_does_not_exist(self):
        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["conditionalaccess", "lock-user", "ghostadmin", "--admin"])
        self.assertNotEqual(0, res.exit_code, res.output)
        self.assertEqual(0, UserLockState.query.count())

    def test_06_lock_needs_exactly_one_kind_of_target(self):
        # --realm and --admin name the principal in two incompatible ways; neither one leaves nothing to act on.
        runner = self.app.test_cli_runner()
        for args in (["lock-user", "someone"],
                     ["lock-user", "someone", "--admin", "--realm", "realm1"],
                     ["unlock-user", "someone"],
                     ["unlock-user", "someone", "--admin", "--realm", "realm1"]):
            res = runner.invoke(pi_manage, ["conditionalaccess"] + args)
            self.assertEqual(2, res.exit_code, res.output)
            self.assertIn("--admin", res.output, res)

    def test_07_list_locks_empty(self):
        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["conditionalaccess", "list-locked-users"])
        self.assertIn("No locked users.", res.output, res)

    def test_08_unlock_by_id_missing(self):
        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["conditionalaccess", "unlock-by-id",
                                        "--resolver", "reso1", "--uid", "999", "--realm", "realm1"])
        self.assertEqual(res.exit_code, 0, res.output)
        self.assertIn("No lock found", res.output, res)

    def test_09_clear_locks(self):
        runner = self.app.test_cli_runner()
        for uid in ("1", "2", "3"):
            db.session.add(UserLockState(resolver="reso1", uid=uid, realm="realm1",
                                            lock_expires_at=utc_now() + dt.timedelta(seconds=600)))
        db.session.commit()
        res = runner.invoke(pi_manage, ["conditionalaccess", "clear-locks", "--yes"])
        self.assertIn("Removed 3 user lock(s).", res.output, res)
        self.assertEqual(0, UserLockState.query.count())

    def test_09b_clear_locks_by_realm(self):
        runner = self.app.test_cli_runner()
        db.session.add(UserLockState(resolver="reso1", uid="1", realm="realm1",
                                        lock_expires_at=utc_now() + dt.timedelta(seconds=600)))
        db.session.add(UserLockState(resolver="reso2", uid="2", realm="realm2",
                                        lock_expires_at=utc_now() + dt.timedelta(seconds=600)))
        db.session.commit()
        res = runner.invoke(pi_manage, ["conditionalaccess", "clear-locks", "--realm", "realm1", "--yes"])
        self.assertIn("Removed 1 user lock(s) in realm 'realm1'.", res.output, res)
        # Only the realm1 lock was removed; realm2 is untouched.
        self.assertEqual(0, UserLockState.query.filter_by(realm="realm1").count())
        self.assertEqual(1, UserLockState.query.filter_by(realm="realm2").count())

    def test_09c_purge_expired_blocks(self):
        runner = self.app.test_cli_runner()
        db.session.add(BlockList(ip="203.0.113.7", block_expires_at=utc_now() - dt.timedelta(seconds=60)))  # expired
        db.session.add(BlockList(ip="203.0.113.8", block_expires_at=utc_now() + dt.timedelta(seconds=600)))  # active
        db.session.commit()
        res = runner.invoke(pi_manage, ["conditionalaccess", "purge-expired-blocks"])
        self.assertIn("Removed 1 stale IP block(s).", res.output, res)
        # The active block is untouched.
        self.assertIsNone(BlockList.query.filter_by(ip="203.0.113.7").first())
        self.assertIsNotNone(BlockList.query.filter_by(ip="203.0.113.8").first())

    def test_09d_purge_expired_locks(self):
        runner = self.app.test_cli_runner()
        db.session.add(UserLockState(resolver="reso1", uid="1", realm="realm1",
                                        lock_expires_at=utc_now() - dt.timedelta(seconds=60)))  # expired
        db.session.add(UserLockState(resolver="reso1", uid="2", realm="realm1",
                                        lock_expires_at=utc_now() + dt.timedelta(seconds=600)))  # active
        db.session.commit()
        res = runner.invoke(pi_manage, ["conditionalaccess", "purge-expired-locks"])
        self.assertIn("Removed 1 stale user lock(s).", res.output, res)
        self.assertEqual(1, UserLockState.query.count())


class PIManageConditionalAccessPolicyTestCase(CliTestCase):
    """
    Tests for the ``pi-manage conditionalaccess`` policy commands — the escape hatch for
    switching off a policy that is refusing everybody, without the WebUI.
    """

    def tearDown(self):
        # Deleted through the ORM, so the stage/action/counter-type children go with the policy: a bulk
        # delete would leave them behind (SQLite does not enforce the FK cascade) and the next test's
        # policy would collide with them.
        for policy in ConditionalAccessPolicy.query.all():
            db.session.delete(policy)
        db.session.commit()
        super().tearDown()

    @staticmethod
    def _create_policy(name="lockdown", priority=1, enabled=True, dry_run=False,
                       threshold=0, action=ConditionalAccessAction.DENY) -> int:
        return create_conditional_access_policy(
            name=name, time_window_seconds=3600,
            counter_types_to_track=[str(AuthEventType.PASSWORD_FAIL)],
            stages=[{"failure_threshold": threshold,
                     "actions": [{"action_type": str(action), "action_value": None}]}],
            target=ConditionalAccessTarget.USER, priority=priority,
            enabled=enabled, dry_run=dry_run)

    def test_01_help_lists_policy_subcommands(self):
        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["conditionalaccess"])
        for command in ("list-policies", "enable-policy", "disable-policy",
                        "enable-dry-run", "disable-dry-run", "delete-policy"):
            self.assertIn(command, res.output, res)

    def test_02_list_policies(self):
        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["conditionalaccess", "list-policies"])
        self.assertIn("No conditional-access policies.", res.output, res)

        policy_id = self._create_policy(priority=7)
        res = runner.invoke(pi_manage, ["conditionalaccess", "list-policies"])
        self.assertEqual(0, res.exit_code, res.output)
        self.assertIn("Name", res.output, res)
        rows = [line for line in res.output.splitlines() if line.startswith("lockdown")]
        self.assertEqual(1, len(rows), res.output)
        self.assertListEqual(["lockdown", str(policy_id), "yes", "no", "7", "user"], rows[0].split())

    def test_03_list_policies_in_evaluation_order(self):
        runner = self.app.test_cli_runner()
        self._create_policy(name="second", priority=20)
        self._create_policy(name="first", priority=10)
        res = runner.invoke(pi_manage, ["conditionalaccess", "list-policies"])
        self.assertLess(res.output.index("first"), res.output.index("second"), res.output)

    def test_04_disable_and_enable_policy_by_name(self):
        runner = self.app.test_cli_runner()
        policy_id = self._create_policy()

        res = runner.invoke(pi_manage, ["conditionalaccess", "disable-policy", "lockdown"])
        self.assertEqual(0, res.exit_code, res.output)
        self.assertIn(f"Disabled conditional-access policy 'lockdown' (id {policy_id}).", res.output, res)
        self.assertFalse(db.session.get(ConditionalAccessPolicy, policy_id).enabled)

        res = runner.invoke(pi_manage, ["conditionalaccess", "disable-policy", "lockdown"])
        self.assertIn("is already disabled", res.output, res)

        res = runner.invoke(pi_manage, ["conditionalaccess", "enable-policy", "lockdown"])
        self.assertIn(f"Enabled conditional-access policy 'lockdown' (id {policy_id}).", res.output, res)
        self.assertTrue(db.session.get(ConditionalAccessPolicy, policy_id).enabled)

        res = runner.invoke(pi_manage, ["conditionalaccess", "enable-policy", "lockdown"])
        self.assertIn("is already enabled", res.output, res)

    def test_05_disable_policy_by_id(self):
        runner = self.app.test_cli_runner()
        policy_id = self._create_policy()
        res = runner.invoke(pi_manage, ["conditionalaccess", "disable-policy", "--id", str(policy_id)])
        self.assertEqual(0, res.exit_code, res.output)
        self.assertFalse(db.session.get(ConditionalAccessPolicy, policy_id).enabled)

    def test_06_numeric_name_is_never_taken_for_an_id(self):
        # A policy may legitimately be named "1" while another policy has the id 1. The argument is always a
        # name and --id is always an id, so neither spelling can address the other's policy.
        runner = self.app.test_cli_runner()
        by_id = self._create_policy(name="by-id", priority=1)
        by_name = self._create_policy(name=str(by_id), priority=2)

        res = runner.invoke(pi_manage, ["conditionalaccess", "disable-policy", str(by_id)])
        self.assertEqual(0, res.exit_code, res.output)
        self.assertFalse(db.session.get(ConditionalAccessPolicy, by_name).enabled)
        self.assertTrue(db.session.get(ConditionalAccessPolicy, by_id).enabled)

        res = runner.invoke(pi_manage, ["conditionalaccess", "disable-policy", "--id", str(by_id)])
        self.assertEqual(0, res.exit_code, res.output)
        self.assertFalse(db.session.get(ConditionalAccessPolicy, by_id).enabled)

    def test_07_unknown_policy_fails(self):
        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["conditionalaccess", "disable-policy", "ghost"])
        self.assertEqual(1, res.exit_code, res.output)
        self.assertIn("No conditional-access policy with the name 'ghost'.", res.output, res)

        res = runner.invoke(pi_manage, ["conditionalaccess", "disable-policy", "--id", "4711"])
        self.assertEqual(1, res.exit_code, res.output)
        self.assertIn("No conditional-access policy with the id 4711.", res.output, res)

    def test_08_missing_name_points_at_the_id_option(self):
        # A numeric argument is a name, not an id; the error says how to ask for the id instead.
        runner = self.app.test_cli_runner()
        res = runner.invoke(pi_manage, ["conditionalaccess", "disable-policy", "4711"])
        self.assertEqual(1, res.exit_code, res.output)
        self.assertIn("No conditional-access policy with the name '4711'.", res.output, res)
        self.assertIn("If you meant the id, use '--id 4711'.", res.output, res)

    def test_09_selector_must_be_unambiguous(self):
        runner = self.app.test_cli_runner()
        policy_id = self._create_policy()
        for args in (["conditionalaccess", "disable-policy"],
                     ["conditionalaccess", "disable-policy", "lockdown", "--id", str(policy_id)]):
            res = runner.invoke(pi_manage, args)
            self.assertEqual(2, res.exit_code, res.output)
            self.assertIn("Give either the policy NAME or --id, not both.", res.output, res)
        self.assertTrue(db.session.get(ConditionalAccessPolicy, policy_id).enabled)

    def test_10_toggle_dry_run(self):
        runner = self.app.test_cli_runner()
        policy_id = self._create_policy()

        res = runner.invoke(pi_manage, ["conditionalaccess", "enable-dry-run", "lockdown"])
        self.assertEqual(0, res.exit_code, res.output)
        self.assertIn("is now in dry run", res.output, res)
        self.assertTrue(db.session.get(ConditionalAccessPolicy, policy_id).dry_run)
        # Dry run leaves the policy enabled: it is still evaluated and logged, just not enforced.
        self.assertTrue(db.session.get(ConditionalAccessPolicy, policy_id).enabled)

        res = runner.invoke(pi_manage, ["conditionalaccess", "enable-dry-run", "lockdown"])
        self.assertIn("is already in dry run", res.output, res)

        res = runner.invoke(pi_manage, ["conditionalaccess", "disable-dry-run", "lockdown"])
        self.assertIn("is no longer in dry run", res.output, res)
        self.assertFalse(db.session.get(ConditionalAccessPolicy, policy_id).dry_run)

        res = runner.invoke(pi_manage, ["conditionalaccess", "disable-dry-run", "lockdown"])
        self.assertIn("is not in dry run", res.output, res)

    def test_11_delete_policy(self):
        runner = self.app.test_cli_runner()
        policy_id = self._create_policy()

        # Without --yes the confirmation aborts, and the policy survives.
        res = runner.invoke(pi_manage, ["conditionalaccess", "delete-policy", "lockdown"], input="n\n")
        self.assertEqual(1, res.exit_code, res.output)
        self.assertIsNotNone(db.session.get(ConditionalAccessPolicy, policy_id))

        res = runner.invoke(pi_manage, ["conditionalaccess", "delete-policy", "lockdown", "--yes"])
        self.assertEqual(0, res.exit_code, res.output)
        self.assertIn(f"Deleted conditional-access policy 'lockdown' (id {policy_id}).", res.output, res)
        self.assertIsNone(db.session.get(ConditionalAccessPolicy, policy_id))

    def test_12_delete_policy_removes_stages_and_actions(self):
        runner = self.app.test_cli_runner()
        policy_id = self._create_policy()
        stage_ids = [stage.id for stage in db.session.get(ConditionalAccessPolicy, policy_id).stages]
        res = runner.invoke(pi_manage, ["conditionalaccess", "delete-policy", "--id", str(policy_id), "--yes"])
        self.assertEqual(0, res.exit_code, res.output)
        self.assertEqual(0, ConditionalAccessPolicyStage.query.filter(
            ConditionalAccessPolicyStage.id.in_(stage_ids)).count())
