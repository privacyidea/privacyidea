# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Clients for the API and the realms and users the API tests log in with.

``api`` sends requests without authorization, ``admin_api`` as an administrator, ``user_api`` as a user of
``realm1``. The admin and the user log in through ``/auth`` like a real client.
"""
from pathlib import Path

import pytest
from flask import Flask
from flask.testing import FlaskClient

from privacyidea.lib.auth import create_db_admin
from privacyidea.lib.realm import set_default_realm, set_realm
from privacyidea.lib.resolver import save_resolver
from privacyidea.lib.user import User

ADMIN = "testadmin"
ADMIN_PASSWORD = "testpw"
SELFSERVICE_USER = "selfservice"
SELFSERVICE_PASSWORD = "test"


def _log_in(client: FlaskClient, username: str, password: str) -> None:
    """Log in through /auth and send the JWT with every further request of this client."""
    response = client.post("/auth", data={"username": username, "password": password})
    if response.status_code != 200:
        # Setup failure, not a test failure: the test never ran
        raise RuntimeError(f"Login of {username} failed: {response.status_code} {response.get_data(as_text=True)}")
    client.environ_base["HTTP_PI_AUTHORIZATION"] = response.json["result"]["value"]["token"]


@pytest.fixture
def api(app: Flask, clean_db: None) -> FlaskClient:
    """A client without authorization, like the plugins that call /validate."""
    return app.test_client()


@pytest.fixture
def admin_api(app: Flask, clean_db: None) -> FlaskClient:
    """A client logged in as the internal administrator ``testadmin``."""
    create_db_admin(ADMIN, password=ADMIN_PASSWORD)
    client = app.test_client()
    _log_in(client, ADMIN, ADMIN_PASSWORD)
    return client


@pytest.fixture
def user_api(app: Flask, realm1: str) -> FlaskClient:
    """A client logged in as the user ``selfservice`` of ``realm1``."""
    client = app.test_client()
    _log_in(client, f"{SELFSERVICE_USER}@{realm1}", SELFSERVICE_PASSWORD)
    return client


@pytest.fixture
def resolver1(clean_db: None, testdata: Path) -> str:
    """A passwd resolver on ``testdata/passwords``: cornelius, selfservice, passthru, usernotoken and others."""
    save_resolver({"resolver": "resolver1", "type": "passwdresolver", "fileName": str(testdata / "passwords")})
    return "resolver1"


@pytest.fixture
def realm1(resolver1: str) -> str:
    """The default realm, with ``resolver1``."""
    set_realm("realm1", [{"name": resolver1}])
    set_default_realm("realm1")
    return "realm1"


@pytest.fixture
def realm2(resolver1: str) -> str:
    """A second realm with the same resolver, so every user of ``realm1`` is also in ``realm2``."""
    set_realm("realm2", [{"name": resolver1}])
    return "realm2"


@pytest.fixture
def cornelius(realm1: str) -> User:
    """The user cornelius (uid 1000) in the default realm."""
    return User("cornelius", realm1)
