# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fixtures for the /validate tests."""
import pytest
from responses import RequestsMock
from time_machine import TimeMachineFixture

from privacyidea.lib.config import set_privacyidea_config
from privacyidea.lib.smsprovider.SMSProvider import set_smsgateway
from privacyidea.lib.smtpserver import add_smtpserver
from privacyidea.lib.tokenclass import TokenClass

from ...doubles.smtp import MailServer
from ...helpers.clock import NOW
from ...helpers.otp import PIN, SPASS_PIN

SMS_GATEWAY_URL = "https://sms.example.com/send"


@pytest.fixture
def controlled_clock(time_machine: TimeMachineFixture) -> None:
    """
    The clock starts at ``helpers.clock.NOW`` and runs. A test moves it forward with ``time_machine.move_to``.

    A file requests it with ``pytestmark = pytest.mark.usefixtures("controlled_clock")``, so pytest sets the clock
    before the other fixtures run. The configuration cache needs this: it does not reload while the clock is before
    its last check, so a clock set later must not jump back. A stopped clock does not work either, as every change
    would then have the time of the last check.

    Such a file requests no other fixture with a ``usefixtures`` mark on a test: pytest runs the marks of the test
    before the marks of the module, so these fixtures would run before the clock is set.
    """
    time_machine.move_to(NOW)


@pytest.fixture
def hotp_token(make_token, cornelius) -> TokenClass:
    """HOTP token HOTP1 of cornelius at counter 0, with PIN."""
    return make_token(serial="HOTP1", pin=PIN, user=cornelius)


@pytest.fixture
def spass_token(make_token, cornelius) -> TokenClass:
    """Simple pass token SPASS1 of cornelius: the PIN ``SPASS_PIN`` alone authenticates."""
    return make_token("spass", serial="SPASS1", otpkey=None, pin=SPASS_PIN, user=cornelius)


@pytest.fixture
def mail_server(clean_db, smtp_server) -> MailServer:
    """privacyIDEA sends the mails of email tokens to ``smtp_server``, which keeps them in ``mails``."""
    add_smtpserver("mail", server=smtp_server.host, port=smtp_server.port, sender="privacyidea@example.com")
    set_privacyidea_config("email.identifier", "mail")
    return smtp_server


@pytest.fixture
def sms_gateway(clean_db, http_service) -> RequestsMock:
    """
    privacyIDEA sends the texts of SMS tokens to an HTTP gateway at ``SMS_GATEWAY_URL``, which accepts them.

    Each request in ``sms_gateway.calls`` has the form fields ``phone`` and ``text``.
    """
    set_smsgateway("sms", "privacyidea.lib.smsprovider.HttpSMSProvider.HttpSMSProvider",
                   options={"HTTP_METHOD": "POST", "URL": SMS_GATEWAY_URL, "RETURN_SUCCESS": "ID",
                            "phone": "{phone}", "text": "{otp}"})
    set_privacyidea_config("sms.identifier", "sms")
    http_service.post(SMS_GATEWAY_URL, body="ID 1")
    return http_service
