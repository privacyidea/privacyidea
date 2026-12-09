"""
Migration fd2fbbb98b6f adds ``authentication_log_token``, the tokens an authentication-log row names with their type.
The upgrade can run again after a partial run, and the downgrade removes the table.
"""
import os

import pytest
import sqlalchemy as sa

from tests.migration_test_utils import MigrationTestBase

pytestmark = [
    pytest.mark.migration,
    pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL is not set"),
]


class TestMigrationFd2fbbb98b6f(MigrationTestBase):
    REVISION = "fd2fbbb98b6f"
    PARENT_REVISION = "e1f2a3b4c5d6"

    @staticmethod
    def _tables(engine) -> set[str]:
        return {name.lower() for name in sa.inspect(engine).get_table_names()}

    def test_upgrade_adds_the_table_and_downgrade_removes_it(self, flask_app):
        engine = self._engine()
        try:
            self._load_seed_and_upgrade_to_parent(engine)
            assert "authentication_log_token" not in self._tables(engine)
            self._upgrade()
            assert "authentication_log_token" in self._tables(engine)
            indexes = {index["name"].lower() for index in sa.inspect(engine).get_indexes("authentication_log_token")}
            assert {"ix_authlog_token_authlog", "ix_authlog_token_type"} <= indexes
            self._downgrade()
            assert "authentication_log_token" not in self._tables(engine)
        finally:
            engine.dispose()

    def test_upgrade_completes_after_a_partial_run(self, flask_app):
        engine = self._engine()
        try:
            self._load_seed_and_upgrade_to_parent(engine)
            self._upgrade_failing_after("CREATE INDEX ix_authlog_token_authlog")
            self._upgrade()
            indexes = {index["name"].lower() for index in sa.inspect(engine).get_indexes("authentication_log_token")}
            assert {"ix_authlog_token_authlog", "ix_authlog_token_type"} <= indexes
        finally:
            engine.dispose()
