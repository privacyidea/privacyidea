"""v3.15: Store the key algorithm rsa_4096 for enrolled push tokens with an RSA key of 4096 bits

Since 3.15 a push token stores the algorithm of its smartphone key in the token info ``key_algorithm``. The tokens
enrolled before have no such entry. This migration reads the public key of the smartphone
(``public_key_smartphone``) of each enrolled push token without ``key_algorithm`` and stores ``key_algorithm`` =
``rsa_4096`` if it is an RSA key of exactly 4096 bits. The privacyIDEA Authenticator always generates such keys, and
the server key of a push token has 4096 bits since 3.0. Before 3.15 the second enrollment step stored the key of the
smartphone without a check, so a custom client may have sent an RSA key of another size or a key that cannot be read.
These tokens, tokens in the rollout state ``clientwait`` and tokens that already have ``key_algorithm`` get no entry.
An administrator finds the tokens with the entry with the token list filter ``key_algorithm`` = ``rsa_4096``.

Every row this migration writes carries :data:`MIGRATION_MARKER` in its ``Description``. The downgrade deletes the
rows with the marker that still say ``rsa_4096``. A push token without ``key_algorithm`` uses RSA, so the downgrade
changes nothing for any token.

Revision ID: 010c9b273fa1
Revises: e1f2a3b4c5d6
Create Date: 2026-12-08 00:00:00.000000

"""
import logging

import sqlalchemy as sa
from alembic import op
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

log = logging.getLogger("alembic.env")

# revision identifiers, used by Alembic.
revision = '010c9b273fa1'
down_revision = 'e1f2a3b4c5d6'
branch_labels = None
depends_on = None

#: Written into the ``Description`` of every token info row this migration creates, so the downgrade deletes only
#: these rows.
MIGRATION_MARKER = "pi-migration:010c9b273fa1"

PUBLIC_KEY_SMARTPHONE = "public_key_smartphone"
KEY_ALGORITHM = "key_algorithm"
RSA_4096 = "rsa_4096"
CLIENTWAIT = "clientwait"

#: The number of push tokens read at once
BATCH_SIZE = 1000

_token = sa.table(
    'token',
    sa.column('id', sa.Integer),
    sa.column('serial', sa.Unicode(40)),
    sa.column('tokentype', sa.Unicode(30)),
    sa.column('rollout_state', sa.Unicode(10)),
)

# A Table rather than a table() construct, so that an insert without an id takes it from the sequence on the databases
# that have sequences (MariaDB 10.3 and later, PostgreSQL, Oracle). MySQL and SQLite fill the id themselves.
_tokeninfo = sa.Table(
    'tokeninfo',
    sa.MetaData(),
    sa.Column('id', sa.Integer, sa.Sequence('tokeninfo_seq'), primary_key=True),
    sa.Column('token_id', sa.Integer),
    sa.Column('Key', sa.Unicode(255)),
    sa.Column('Value', sa.UnicodeText),
    sa.Column('Type', sa.Unicode(100)),
    sa.Column('Description', sa.Unicode(2000)),
)


def is_rsa_4096_key(public_key: str | None) -> bool:
    """
    Whether the stored public key of a smartphone is an RSA key of exactly 4096 bits.

    The key is read like ``_load_public_key`` in privacyidea/lib/tokens/pushtoken.py of 3.15 reads it: the base64 of the
    DER encoded key without the PEM header, possibly URL-safe, with spaces for the plus signs of a form-encoded request.

    :param public_key: The value of the token info ``public_key_smartphone``
    :return: True for an RSA key of 4096 bits, False for any other key and for a value that is not a public key
    """
    if not isinstance(public_key, str) or not public_key.strip():
        return False
    body = public_key.replace("-", "+").replace("_", "/").strip().replace(" ", "+")
    pem = f"-----BEGIN PUBLIC KEY-----\n{body}\n-----END PUBLIC KEY-----"
    try:
        key = serialization.load_pem_public_key(pem.encode("utf-8"))
    except (ValueError, TypeError, UnsupportedAlgorithm):
        return False
    return isinstance(key, rsa.RSAPublicKey) and key.key_size == 4096


def _push_tokens_without_key_algorithm(conn, after_token_id: int) -> list:
    """
    The next batch of push tokens after *after_token_id* that have a smartphone key, are not in the rollout state
    clientwait and have no ``key_algorithm``: (token id, serial, public key) ordered by the token id.
    """
    key_algorithm = _tokeninfo.alias("key_algorithm")
    statement = (
        sa.select(_token.c.id, _token.c.serial, _tokeninfo.c.Value)
        .select_from(_token.join(_tokeninfo, _tokeninfo.c.token_id == _token.c.id))
        .where(_token.c.tokentype == "push",
               _token.c.id > after_token_id,
               _tokeninfo.c.Key == PUBLIC_KEY_SMARTPHONE,
               sa.or_(_token.c.rollout_state.is_(None), _token.c.rollout_state != CLIENTWAIT),
               ~sa.exists().where(key_algorithm.c.token_id == _token.c.id,
                                  key_algorithm.c.Key == KEY_ALGORITHM))
        .order_by(_token.c.id)
        .limit(BATCH_SIZE))
    return conn.execute(statement).fetchall()


def store_rsa_4096_key_algorithm(conn) -> tuple[int, int]:
    """
    Store ``key_algorithm`` = ``rsa_4096`` for every enrolled push token without ``key_algorithm`` whose smartphone key
    is an RSA key of 4096 bits.

    :param conn: The connection of the migration
    :return: The number of tokens that got the entry and the number of tokens left without it
    """
    stored = 0
    skipped = 0
    last_token_id = -1
    while True:
        rows = _push_tokens_without_key_algorithm(conn, last_token_id)
        if not rows:
            break
        new_rows = []
        for token_id, serial, public_key in rows:
            if is_rsa_4096_key(public_key):
                new_rows.append({"token_id": token_id, "Key": KEY_ALGORITHM, "Value": RSA_4096, "Type": "",
                                 "Description": MIGRATION_MARKER})
            else:
                log.info(f"The smartphone key of the push token {serial} is not an RSA key of 4096 bits, "
                         f"it gets no key_algorithm.")
                skipped += 1
        if new_rows:
            conn.execute(_tokeninfo.insert(), new_rows)
            stored += len(new_rows)
        last_token_id = rows[-1][0]
    return stored, skipped


def upgrade():
    stored, skipped = store_rsa_4096_key_algorithm(op.get_bind())
    log.info(f"Stored the key algorithm {RSA_4096} for {stored} push tokens.")
    if skipped:
        log.warning(f"{skipped} enrolled push tokens have a smartphone key that is not an RSA key of 4096 bits and got "
                    "no key algorithm.")


def downgrade():
    op.get_bind().execute(
        _tokeninfo.delete().where(_tokeninfo.c.Key == KEY_ALGORITHM,
                                  # Value is a CLOB on Oracle, which rejects = with a string but accepts LIKE
                                  _tokeninfo.c.Value.like(RSA_4096.replace("_", "\\_"), escape="\\"),
                                  _tokeninfo.c.Description == MIGRATION_MARKER))
