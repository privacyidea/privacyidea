#  2017-08-24 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Remote privacyIDEA server
#
# This code is free software; you can redistribute it and/or
# modify it under the terms of the GNU AFFERO GENERAL PUBLIC LICENSE
# License as published by the Free Software Foundation; either
# version 3 of the License, or any later version.
#
# This code is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU AFFERO GENERAL PUBLIC LICENSE for more details.
#
# You should have received a copy of the GNU Affero General Public
# License along with this program.  If not, see <http://www.gnu.org/licenses/>.
#
#
from urllib.parse import quote

from sqlalchemy import select

from privacyidea.models import PrivacyIDEAServer as PrivacyIDEAServerDB, db
import logging
from privacyidea.lib.log import log_with
from privacyidea.lib.utils import fetch_one_resource, is_utf8_encodable, to_unicode
from privacyidea.lib.error import ConfigAdminError, ParameterError
from privacyidea.lib.utils.export import (register_import, register_export, get_import_names)
import json
import requests

__doc__ = """
This is the library for creating, listing and deleting remote privacyIDEA
server objects in the Database.

It depends on the PrivacyIDEAServver in the database model models.py. This
module can be tested standalone without any webservices.
This module is tested in tests/test_lib_privacyideaserver.py
"""

log = logging.getLogger(__name__)


class PrivacyIDEAServer:
    """
    privacyIDEA Server object with configuration. The privacyIDEA Server object
    contains a test functionality so that the configuration can be tested.
    """

    def __init__(self, db_privacyideaserver_object):
        """
        Create a new PrivacyIDEA Server instance from a DB privacyIDEA object

        :param db_privacyideaserver_object: The database object
        :return: A privacyIDEA Server object
        """
        self.config = db_privacyideaserver_object

    def validate_check(self, user, password, serial=None, realm=None,
                       transaction_id=None, resolver=None):
        """
        Perform an HTTP validate/check request to the remote privacyIDEA
        Server.

        :param serial: The serial number of a token
        :param user: The username
        :param password: The password
        :param realm: an optional realm, if it is not contained in the username
        :param transaction_id:  an optional transaction_id.
        :return: Tuple (HTTP response object, JSON response content)
        """
        data = {"pass": quote(password)}
        if user:
            data["user"] = quote(user)
        if serial:
            data["serial"] = serial
        if realm:
            data["realm"] = realm
        if transaction_id:
            data["transaction_id"] = transaction_id
        if resolver:
            data["resolver"] = resolver
        response = requests.post(self.config.url + "/validate/check",
                                 data=data,
                                 verify=self.config.tls,
                                 timeout=60)

        return response

    @staticmethod
    def request(config, user, password):
        """
        Perform an HTTP test request to the privacyIDEA server.
        The privacyIDEA configuration contains the URL and the TLS verify.

        * config.url
        * config.tls

        :param config: The privacyIDEA configuration
        :type config: PrivacyIDEAServer Database Model
        :param user: the username to test
        :param password: the password/OTP to test
        :return: True or False. If any error occurs, an exception is raised.
        :raises ParameterError: if UTF-8 cannot encode the user name or the password. No request is sent.
        """
        for name, value in (("user name", user), ("password", password)):
            if not is_utf8_encodable(value):
                raise ParameterError(f"The {name} contains characters that are not valid Unicode.")
        response = requests.post(config.url + "/validate/check",
                                 data={"user": quote(user), "pass": quote(password)},
                                 verify=config.tls,
                                 timeout=60
                          )
        log.debug("Sent request to privacyIDEA server. status code returned: "
                  f"{response.status_code!s}")
        if response.status_code != 200:
            log.warning(f"The request to the remote privacyIDEA server {config.url!s} "
                        f"returned a status code: {response.status_code!s}")
            return False

        j_response = json.loads(to_unicode(response.content))
        result = j_response.get("result")
        return result.get("status") and result.get("value")


@log_with(log)
def list_privacyideaservers(identifier=None, id=None):
    res = {}
    server_list = get_privacyideaservers(identifier=identifier, id=id)
    for server in server_list:
        res[server.config.identifier] = {"id": server.config.id,
                                         "url": server.config.url,
                                         "tls": server.config.tls,
                                         "description": server.config.description}
    return res


@log_with(log)
def get_privacyideaserver(identifier=None, id=None):
    """
    This returns the privacyIDEA Server object of the privacyIDEA Server definition
    "identifier".
    In case the identifier does not exist, an exception is raised.

    :param identifier: The name of the privacyIDEA Server definition
    :param id: The database ID of the privacyIDEA Server definition
    :return: A privacyIDEAServer Object
    """
    server_list = get_privacyideaservers(identifier=identifier, id=id)
    if not server_list:
        raise ConfigAdminError("The specified privacyIDEA Server configuration "
                               "does not exist.")
    return server_list[0]


@log_with(log)
def get_privacyideaservers(identifier=None, url=None, id=None):
    """
    This returns a list of all privacyIDEA Servers matching the criterion.
    If no identifier or url is provided, it will return a list of all
    privacyIDEA server definitions.

    :param identifier: The identifier or the name of the privacyIDEA Server
        definition.
        As the identifier is unique, providing an identifier will return a
        list with either one or no privacyIDEA Server
    :type identifier: basestring
    :param url: The FQDN or IP address of the privacyIDEA Server
    :type url: basestring
    :param id: The database id of the server
    :type id: integer
    :return: list of privacyIDEA Server Objects.
    """
    res = []
    stmt = select(PrivacyIDEAServerDB)
    if id is not None:
        stmt = stmt.filter(PrivacyIDEAServerDB.id == id)
    elif identifier:
        stmt = stmt.filter(PrivacyIDEAServerDB.identifier == identifier)
    elif url:
        stmt = stmt.filter(PrivacyIDEAServerDB.server == url)

    for row in db.session.scalars(stmt).all():
        res.append(PrivacyIDEAServer(row))

    return res


@log_with(log)
def add_privacyideaserver(identifier: str, url: str = None, tls: bool = True, description: str = "") -> int:
    """
    This adds a privacyIDEA server to the privacyideaserver database table.

    If the "identifier" already exists, the database entry is updated.

    :param identifier: The identifier or the name of the privacyIDEA Server
        definition.
        As the identifier is unique, providing an identifier will return a
        list with either one or no radius server
    :param url: The url of the privacyIDEA server
    :param tls: whether the certificate of the server should be checked
    :param description: Human readable description of the RADIUS server
        definition
    :return: The Id of the database object
    """
    stmt = select(PrivacyIDEAServerDB).where(PrivacyIDEAServerDB.identifier == identifier)
    existing_server = db.session.execute(stmt).scalar_one_or_none()

    if existing_server:
        if url:
            existing_server.url = url
        if tls:
            existing_server.tls = tls
        if description:
            existing_server.description = description
        pi_id = existing_server.id
    else:
        new_server = PrivacyIDEAServerDB(identifier=identifier, url=url, tls=tls, description=description)
        db.session.add(new_server)
        db.session.flush()
        pi_id = new_server.id
    db.session.commit()
    return pi_id


@log_with(log)
def delete_privacyideaserver(identifier):
    """
    Delete the given server from the database.
    Raise ResourceNotFoundError if it couldn't be found.
    :param identifier: The identifier/name of the server
    :return: The ID of the database entry, that was deleted
    """
    return fetch_one_resource(PrivacyIDEAServerDB, identifier=identifier).delete()


@register_export('privacyideaserver')
def export_privacyideaservers(name=None):
    """ Export given or all privacyideaservers configuration """
    # remove the id from the resulting objects
    pids_list = list_privacyideaservers(identifier=name)
    for _, pids in pids_list.items():
        pids.pop('id')
    return pids_list


@register_import('privacyideaserver')
def import_privacyideaservers(data, name=None):
    """Import privacyideaservers configuration"""
    log.debug(f'Import privacyideaservers config: {get_import_names(data)}')
    for res_name, res_data in data.items():
        if name and name != res_name:
            continue
        rid = add_privacyideaserver(res_name, **res_data)
        log.info(f'Import of privacyideaservers "{res_name!s}" finished,'
                 f' id: {rid!s}')
