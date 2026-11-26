# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read what a request recorded: audit entries and the authentication log."""
from sqlalchemy import select

from privacyidea.models import Audit, AuthenticationLog, db


def last_audit_entry() -> Audit:
    """The newest audit entry. Raises if there is none."""
    return db.session.execute(select(Audit).order_by(Audit.id.desc()).limit(1)).scalar_one()


def authentication_log() -> list[AuthenticationLog]:
    """All entries of the authentication log, oldest first."""
    return list(db.session.execute(select(AuthenticationLog).order_by(AuthenticationLog.id)).scalars())
