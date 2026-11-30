# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fixtures for the /validate tests."""
import pytest

from privacyidea.lib.tokenclass import TokenClass

from ...helpers.otp import PIN


@pytest.fixture
def hotp_token(make_token, cornelius) -> TokenClass:
    """HOTP token HOTP1 of cornelius at counter 0, with PIN."""
    return make_token(serial="HOTP1", pin=PIN, user=cornelius)
