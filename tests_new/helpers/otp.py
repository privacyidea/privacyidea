# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
OTP values computed independently of privacyIDEA, so a test does not check the code with itself.

``hotp`` and ``totp`` follow RFC 4226 and RFC 6238 with the standard library only. The RFC test vectors below check
them in ``tests_new/test_helpers.py``.
"""
import hashlib
import hmac
import struct
from datetime import datetime

# The secret of the RFC 4226 test vectors: "12345678901234567890", hex encoded as privacyIDEA stores it
OTPKEY = "3132333435363738393031323334353637383930"
# A second key, so the OTP values of two tokens differ
OTPKEY2 = "31323334353637383930313233343536373839AA"
# Where SMS and email tokens send their OTP values
PHONE = "+49 123 456"
EMAIL = "cornelius@example.com"
# PIN for tokens in tests that need one
PIN = "pin"
# Password of the user passthru in testdata/passwords, which has no token of its own
USERSTORE_PASSWORD = "pthru"
# PIN of a simple pass token, which authenticates alone
SPASS_PIN = "spass"

# RFC 4226 appendix D: HOTP values for counter 0 to 9 with OTPKEY, 6 digits
RFC4226_HOTP = ["755224", "287082", "359152", "969429", "338314",
                "254676", "287922", "162583", "399871", "520489"]

# RFC 6238 appendix B: TOTP values with SHA-1, OTPKEY, 30 second steps, 8 digits
RFC6238_TOTP_SHA1 = {
    59: "94287082",
    1111111109: "07081804",
    1111111111: "14050471",
    1234567890: "89005924",
    2000000000: "69279037",
    20000000000: "65353130",
}


def hotp(counter: int, key: str = OTPKEY, digits: int = 6) -> str:
    """The HOTP value of ``counter`` (RFC 4226), SHA-1."""
    digest = hmac.new(bytes.fromhex(key), struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(code % 10 ** digits).zfill(digits)


def totp(at: datetime | float, key: str = OTPKEY, digits: int = 6, step: int = 30) -> str:
    """The TOTP value at the time ``at`` (RFC 6238), SHA-1. ``at`` is a datetime or a Unix timestamp."""
    timestamp = at.timestamp() if isinstance(at, datetime) else at
    return hotp(int(timestamp) // step, key, digits)
