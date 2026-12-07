# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
/validate/check and the subscription check: above the free tier, a metered client such as the Windows Credential
Provider can be refused. FreeRADIUS has only a soft limit and is never refused.

The subscription check itself is tested in the work area of the subscriptions.
"""
import pytest

from privacyidea.lib import subscriptions
from privacyidea.lib.error import Error
from privacyidea.lib.user import User

from ...helpers.asserts import assert_accepted, assert_error
from ...helpers.otp import PIN, hotp

pytestmark = pytest.mark.usefixtures("controlled_clock")


def largest_value(start: int, stop: int | None = None, step: int = 1) -> int:
    """``random.randrange`` that always gives its largest value."""
    values = range(start) if stop is None else range(start, stop, step)
    return values[-1]


@pytest.fixture
def free_tier_exceeded(app, make_token, cornelius, realm1, monkeypatch):
    """
    Two users have tokens, one more than the free tier of the Windows Credential Provider allows. The check refuses
    every request above the limit.
    """
    make_token(serial="HOTP1", pin=PIN, user=cornelius)
    make_token(serial="OTHER", pin="other", user=User("selfservice", realm1))
    monkeypatch.setitem(subscriptions.APPLICATIONS, "privacyidea-cp", 1)
    # Count the users on every check
    monkeypatch.setitem(app.config, "PI_SUBSCRIPTION_COUNT_INTERVAL", 0)
    # Above the limit the check refuses at random. The largest value always refuses.
    monkeypatch.setattr("random.randrange", largest_value)


def check(api, user_agent: str, otp: str):
    return api.post("/validate/check", data={"user": "cornelius", "pass": PIN + otp},
                    headers={"User-Agent": user_agent})


def test_metered_client_above_the_free_tier_is_refused(api, free_tier_exceeded):
    response = check(api, "privacyidea-cp/1.0", hotp(0))

    assert_error(response, 400, Error.SUBSCRIPTION)


def test_freeradius_above_the_free_tier_is_never_refused(api, free_tier_exceeded):
    response = check(api, "FreeRADIUS/3.2.1", hotp(0))

    assert_accepted(response)
