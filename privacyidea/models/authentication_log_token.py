# (c) NetKnights GmbH 2026,  https://netknights.it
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
# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later

from sqlalchemy import ForeignKey, Identity, Index
from sqlalchemy.orm import Mapped, mapped_column

from privacyidea.models import db
from privacyidea.models.utils import BigIntegerType, case_sensitive_unicode

authentication_log_token_column_length = {
    # Sized like the token table's own serial and tokentype columns.
    "serial": 40,
    "token_type": 30,
}


class AuthenticationLogToken(db.Model):
    """
    A token an authentication-log row names: one row per serial of the parent's ``serial`` list, with the type the
    token had when the row was written.

    The type is recorded rather than looked up later because a count must not change when a token is deleted, and
    some are deleted by the very authentication that names them (a registration token). Kept in a table of its own
    for the reason :class:`~privacyidea.models.authentication_log_reason.AuthenticationLogReason` is: a
    conditional-access policy scoped to a token type counts with an indexed ``EXISTS`` on this table, which neither a
    separator-joined string nor a JSON array offers on every backend.

    A row can name several tokens - a challenge sent to several tokens, or a PIN that several tokens share - because
    the authentication cannot tell which of them failed. Each of them is recorded.

    Like the reasons, a row belongs to its ``authentication_log`` row (``auth_log_id``, a real foreign key that
    cascades), is written on the conditional-access session and carries no
    :class:`~privacyidea.models.utils.MethodsMixin`.
    """
    __tablename__ = "authentication_log_token"
    __table_args__ = (
        # The lookup that loads an entry's tokens and the one the delete paths use to remove them with it.
        Index("ix_authlog_token_authlog", "auth_log_id"),
        # The token-type condition of a counting query: token_type first, so the EXISTS seeks rather than scans.
        Index("ix_authlog_token_type", "token_type", "auth_log_id"),
    )
    id: Mapped[int] = mapped_column(BigIntegerType, Identity(always=False), primary_key=True)
    auth_log_id: Mapped[int] = mapped_column(BigIntegerType,
                                             ForeignKey("authentication_log.id", ondelete="CASCADE"),
                                             nullable=False)
    serial: Mapped[str] = mapped_column(
        case_sensitive_unicode(authentication_log_token_column_length["serial"]), nullable=False)
    # The token type in lower case, as the token table stores it.
    token_type: Mapped[str] = mapped_column(
        case_sensitive_unicode(authentication_log_token_column_length["token_type"]), nullable=False)
