# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The helpers in helpers/ do what they promise."""
import pytest

from .helpers.otp import RFC4226_HOTP, RFC6238_TOTP_SHA1, hotp, totp


@pytest.mark.parametrize(("counter", "expected"), enumerate(RFC4226_HOTP))
def test_hotp_matches_rfc4226(counter, expected):
    assert hotp(counter) == expected


@pytest.mark.parametrize(("timestamp", "expected"), RFC6238_TOTP_SHA1.items())
def test_totp_matches_rfc6238(timestamp, expected):
    assert totp(timestamp, digits=8) == expected
