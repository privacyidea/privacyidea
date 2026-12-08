"""Stateless filters cannot be represented before this revision; counter policies must survive a downgrade."""
import os

import pytest

from tests.migration_test_utils import MigrationTestBase

pytestmark = [
    pytest.mark.migration,
    pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL is not set"),
]


class TestMigration2bb714c53f09(MigrationTestBase):
    REVISION = "2bb714c53f09"
    PARENT_REVISION = "e1f2a3b4c5d6"

    def test_existing_policy_survives_and_only_filter_is_removed(self, flask_app):
        engine = self._engine()
        try:
            self._load_seed_and_upgrade_to_parent(engine)
            policy = {"id": 9101, "name": "migration counter", "priority": 9101, "enabled": True,
                      "dry_run": False, "time_window_seconds": 60, "reset_on_success": False,
                      "count_mode": "PER_REQUEST", "target": "user"}
            self._insert_rows(engine, "conditional_access_policies", [policy])
            self._upgrade()
            assert self._fetch_scalar(engine, "SELECT COUNT(*) FROM conditional_access_policies "
                                              "WHERE id=9101 AND token_filter IS NULL") == 1
            self._insert_rows(engine, "conditional_access_policies", [
                {**policy, "id": 9102, "name": "migration filter", "priority": 9102,
                 "target": "token_filter", "time_window_seconds": 0,
                 "token_filter": '{"mode":"allow","token_types":["passkey"]}'}])
            self._insert_rows(engine, "conditional_access_policy_conditions", [
                {"id": 9102, "policy_id": 9102, "condition_type": "USER_ROLE", "operator": "IN", "value": '["user"]'}])
            self._downgrade()
            assert self._fetch_scalar(engine, "SELECT COUNT(*) FROM conditional_access_policies WHERE id=9101") == 1
            assert self._fetch_scalar(engine, "SELECT COUNT(*) FROM conditional_access_policies WHERE id=9102") == 0
            assert self._fetch_scalar(engine, "SELECT COUNT(*) FROM conditional_access_policy_conditions "
                                              "WHERE policy_id=9102") == 0
        finally:
            engine.dispose()
