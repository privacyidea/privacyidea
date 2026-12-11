# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read what a request recorded: audit entries and the authentication log."""
from sqlalchemy import select

from privacyidea.models import Audit, AuthenticationLog, AuthenticationLogReason, db


def last_audit_entry() -> Audit:
    """The newest audit entry. Raises if there is none."""
    return db.session.execute(select(Audit).order_by(Audit.id.desc()).limit(1)).scalar_one()


def last_authentication_log_entry(endpoint: str = "/validate/check") -> AuthenticationLog:
    """
    The newest entry of the authentication log for this endpoint. Raises if there is none.

    The endpoint keeps out the entry of the login of ``admin_api`` or ``user_api``.
    """
    return db.session.execute(select(AuthenticationLog).filter_by(endpoint=endpoint)
                              .order_by(AuthenticationLog.id.desc()).limit(1)).scalar_one()


def authentication_log_reasons(entry: AuthenticationLog) -> set[str]:
    """The reasons of an entry, such as ``TOKEN_DISABLED``. The model does not load them with the entry."""
    return set(db.session.execute(select(AuthenticationLogReason.reason).filter_by(auth_log_id=entry.id)).scalars())


def authentication_log_entries(**columns: str) -> list[AuthenticationLog]:
    """The entries of the authentication log with these column values, oldest first: ``transaction_id="..."``."""
    return list(db.session.execute(select(AuthenticationLog).filter_by(**columns)
                                   .order_by(AuthenticationLog.id)).scalars())
