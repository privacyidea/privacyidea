# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fixtures for the /validate tests."""
import pytest
from time_machine import TimeMachineFixture

from privacyidea.lib.tokenclass import TokenClass

from ...helpers.clock import NOW
from ...helpers.otp import PIN


@pytest.fixture
def controlled_clock(time_machine: TimeMachineFixture) -> None:
    """
    The clock starts at ``helpers.clock.NOW`` and runs. A test moves it forward with ``time_machine.move_to``.

    A file requests it with ``pytestmark = pytest.mark.usefixtures("controlled_clock")``, so pytest sets the clock
    before the other fixtures run. The configuration cache needs this: it does not reload while the clock is before
    its last check, so a clock set later must not jump back. A stopped clock does not work either, as every change
    would then have the time of the last check.
    """
    time_machine.move_to(NOW)


@pytest.fixture
def hotp_token(make_token, cornelius) -> TokenClass:
    """HOTP token HOTP1 of cornelius at counter 0, with PIN."""
    return make_token(serial="HOTP1", pin=PIN, user=cornelius)
