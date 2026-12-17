# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
A real SMTP server on localhost that keeps the mails it receives.

privacyIDEA talks SMTP to it like to any mail server, so the whole sending path runs.
"""
from collections.abc import Iterator
from dataclasses import dataclass, field
from email import message_from_bytes, policy
from email.message import EmailMessage

import pytest
from aiosmtpd.controller import Controller
from aiosmtpd.smtp import SMTP, Envelope, Session

HOST = "127.0.0.1"


@dataclass(frozen=True)
class Mail:
    """A received mail: the addresses of the SMTP envelope and the parsed message."""
    sender: str
    recipients: list[str]
    message: EmailMessage

    @property
    def body(self) -> str:
        return self.message.get_content().strip()


@dataclass
class MailServer:
    host: str
    port: int
    mails: list[Mail] = field(default_factory=list)

    async def handle_DATA(self, server: SMTP, session: Session, envelope: Envelope) -> str:  # noqa: N802
        """Called by aiosmtpd for every mail."""
        message = message_from_bytes(envelope.content, policy=policy.default)
        self.mails.append(Mail(envelope.mail_from, list(envelope.rcpt_tos), message))
        return "250 OK"


class _AnyPortController(Controller):
    """Listens on a free port. The port is known once the server is bound, before the controller connects to it."""

    def _trigger_server(self) -> None:
        self.port = self.server.sockets[0].getsockname()[1]
        self.handler.port = self.port
        super()._trigger_server()


@pytest.fixture
def smtp_server() -> Iterator[MailServer]:
    """An SMTP server on a free port of localhost. ``smtp_server.mails`` lists what it received, in order."""
    mail_server = MailServer(HOST, 0)
    controller = _AnyPortController(mail_server, hostname=HOST, port=0)
    controller.start()
    yield mail_server
    controller.stop()
