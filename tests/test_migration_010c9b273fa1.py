"""
Data transformation test for migration 010c9b273fa1
v3.15: Store the key algorithm rsa_4096 for enrolled push tokens with an RSA key of 4096 bits

upgrade()   — inserts the token info key_algorithm = rsa_4096 for every push token that is not in the rollout state
              clientwait, has no key_algorithm and whose public_key_smartphone is an RSA key of exactly 4096 bits.
              Other keys, keys that cannot be read and other token types get no entry.
downgrade() — deletes the rows the upgrade inserted that still say rsa_4096
"""
import importlib
import os

import pytest
from sqlalchemy import Engine, text

from tests.migration_test_utils import MigrationTestBase, insert_rows, push_public_key, quote_identifier

pytestmark = [
    pytest.mark.migration,
    pytest.mark.skipif(
        not os.environ.get("TEST_DATABASE_URL"),
        reason="TEST_DATABASE_URL environment variable is not set",
    ),
]

MIGRATION = importlib.import_module("privacyidea.migrations.versions.010c9b273fa1_push_token_key_algorithm")

TOKEN_COLUMNS = {"active": True, "revoked": False, "locked": False, "otplen": 6, "maxfail": 10, "failcount": 0,
                 "count": 0, "count_window": 10, "sync_window": 1000}


def _standard_base64(key: str) -> str:
    """The key in the standard base64 alphabet, as a client sends it that does not use the URL-safe one."""
    return key.replace("-", "+").replace("_", "/")


class TestMigration010c9b273fa1(MigrationTestBase):
    REVISION = "010c9b273fa1"
    PARENT_REVISION = "e1f2a3b4c5d6"

    def _insert_push_tokens(self, engine: Engine, tokens: dict[str, tuple[str, str, dict[str, str]]]) -> None:
        """
        Insert a token for each ``{serial: (tokentype, rollout_state, {tokeninfo key: value})}``. The ids come from the
        sequences, as privacyIDEA takes them, also in a database of the v3.9 seed. The migration takes the ids of its
        rows from the sequence, too.
        """
        insert_rows(engine, "token", [dict(TOKEN_COLUMNS, serial=serial, tokentype=tokentype,
                                           rollout_state=rollout_state)
                                      for serial, (tokentype, rollout_state, _) in tokens.items()],
                    ids_from_sequence=True)
        rows = []
        for serial, (_, _, info) in tokens.items():
            token_id = self._fetch_scalar(engine, "SELECT id FROM token WHERE serial = :serial", {"serial": serial})
            rows.extend({"token_id": token_id, "Key": key, "Value": value, "Type": "", "Description": ""}
                        for key, value in info.items())
        insert_rows(engine, "tokeninfo", rows, ids_from_sequence=True)

    def _key_algorithms(self, engine: Engine, serials) -> dict[str, tuple[str, str | None]]:
        """The key_algorithm (value and description) of the tokens with the given serials that have one."""
        with engine.connect() as conn:
            rows = conn.execute(text(
                f"SELECT t.serial, i.{quote_identifier('Value')}, i.{quote_identifier('Description')} "
                f"FROM tokeninfo i JOIN token t ON t.id = i.token_id "
                f"WHERE i.{quote_identifier('Key')} = 'key_algorithm'")).fetchall()
        return {serial: (str(value), description) for serial, value, description in rows if serial in serials}

    def _tokens(self) -> dict[str, tuple[str, str, dict[str, str]]]:
        rsa_4096 = push_public_key("rsa_4096")
        return {
            "KEYALG01": ("push", "enrolled", {"public_key_smartphone": rsa_4096}),
            "KEYALG02": ("push", "enrolled", {"public_key_smartphone": _standard_base64(push_public_key("rsa_4096",
                                                                                                       index=1))}),
            "KEYALG03": ("push", "enrolled", {"public_key_smartphone": push_public_key("rsa_2048")}),
            "KEYALG04": ("push", "enrolled", {"public_key_smartphone": push_public_key("rsa_4104")}),
            "KEYALG05": ("push", "enrolled", {"public_key_smartphone": push_public_key("secp256r1")}),
            "KEYALG06": ("push", "enrolled", {"public_key_smartphone": "fakePublicKey=="}),
            # A rollover in progress: the key of the old smartphone is still stored
            "KEYALG07": ("push", "clientwait", {"public_key_smartphone": rsa_4096}),
            "KEYALG08": ("push", "enrolled", {"public_key_smartphone": rsa_4096, "key_algorithm": "secp256r1"}),
            "KEYALG09": ("push", "enrolled", {}),
            "KEYALG10": ("hotp", "enrolled", {"public_key_smartphone": rsa_4096}),
        }

    def test_upgrade_stores_rsa_4096_only_for_rsa_keys_of_4096_bits(self, flask_app):
        tokens = self._tokens()
        engine = self._engine()
        self._load_seed_and_upgrade_to_parent(engine)
        self._insert_push_tokens(engine, tokens)
        engine.dispose()

        self._upgrade()

        engine = self._engine()
        assert self._key_algorithms(engine, tokens) == {
            "KEYALG01": ("rsa_4096", MIGRATION.MIGRATION_MARKER),
            "KEYALG02": ("rsa_4096", MIGRATION.MIGRATION_MARKER),
            # Untouched, also the description
            "KEYALG08": ("secp256r1", ""),
        }
        # The push token of the v3.9 seed has a key that cannot be read, the release seeds have no push token with a key
        marked_rows = self._fetch_scalar(engine, f"SELECT COUNT(*) FROM tokeninfo WHERE {quote_identifier('Key')} = "
                                                 f"'key_algorithm' AND {quote_identifier('Description')} = :marker",
                                         {"marker": MIGRATION.MIGRATION_MARKER})
        assert marked_rows == 2
        engine.dispose()
        self._assert_every_table_accepts_a_row_at_head()

    def test_upgrade_runs_again(self, flask_app):
        tokens = self._tokens()
        engine = self._engine()
        self._load_seed_and_upgrade_to_parent(engine)
        self._insert_push_tokens(engine, tokens)
        engine.dispose()

        self._upgrade_failing_after(r"INSERT INTO tokeninfo")
        self._upgrade()
        self._set_stamp_back_to_parent()
        self._upgrade()

        engine = self._engine()
        assert self._key_algorithms(engine, tokens) == {
            "KEYALG01": ("rsa_4096", MIGRATION.MIGRATION_MARKER),
            "KEYALG02": ("rsa_4096", MIGRATION.MIGRATION_MARKER),
            "KEYALG08": ("secp256r1", ""),
        }
        engine.dispose()

    def test_downgrade_deletes_only_the_rows_of_the_upgrade(self, flask_app):
        tokens = self._tokens()
        engine = self._engine()
        self._load_seed_and_upgrade_to_parent(engine)
        self._insert_push_tokens(engine, tokens)
        engine.dispose()

        self._upgrade()
        engine = self._engine()
        # KEYALG02 was rolled over to an ECDSA key: privacyIDEA overwrites the value and keeps the description
        token_id = self._fetch_scalar(engine, "SELECT id FROM token WHERE serial = 'KEYALG02'")
        with engine.connect() as conn:
            conn.execute(text(f"UPDATE tokeninfo SET {quote_identifier('Value')} = 'secp256r1' "
                              f"WHERE token_id = :token_id AND {quote_identifier('Key')} = 'key_algorithm'"),
                         {"token_id": token_id})
            conn.commit()
        # KEYALG09 was enrolled by privacyIDEA 3.15
        token_id = self._fetch_scalar(engine, "SELECT id FROM token WHERE serial = 'KEYALG09'")
        insert_rows(engine, "tokeninfo", [{"token_id": token_id, "Key": "key_algorithm", "Value": "rsa_4096",
                                           "Type": "", "Description": ""}], ids_from_sequence=True)
        engine.dispose()

        self._downgrade()

        engine = self._engine()
        assert self._key_algorithms(engine, tokens) == {
            "KEYALG02": ("secp256r1", MIGRATION.MIGRATION_MARKER),
            "KEYALG08": ("secp256r1", ""),
            "KEYALG09": ("rsa_4096", ""),
        }
        engine.dispose()


@pytest.mark.parametrize("algorithm, expected", [("rsa_4096", True), ("rsa_2048", False), ("rsa_4104", False),
                                                 ("secp256r1", False)])
def test_is_rsa_4096_key(algorithm, expected):
    key = push_public_key(algorithm)
    assert MIGRATION.is_rsa_4096_key(key) is expected
    assert MIGRATION.is_rsa_4096_key(_standard_base64(key)) is expected
    # A form-encoded request turns the plus signs into spaces
    assert MIGRATION.is_rsa_4096_key(_standard_base64(key).replace("+", " ")) is expected


@pytest.mark.parametrize("value", [None, "", "  ", "fakePublicKey==", "not base64 !", "-----BEGIN PUBLIC KEY-----"])
def test_is_rsa_4096_key_for_values_that_are_no_key(value):
    assert MIGRATION.is_rsa_4096_key(value) is False
