#  2017-11-24 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Use HSM to generate Salt for PasswordHash
#  2017-07-18 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add time offset parsing
#  2015-04-05 Cornelius Kölbel <cornelius@privacyidea.org>
#             Added time test function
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
"""
This is the library with base functions for privacyIDEA.

This module is tested in tests/test_lib_utils.py
"""

import _string
import base64
import binascii
import functools
import hashlib
import html
import logging
import re
import string
import threading
import time
import traceback
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import time as dt_time
from datetime import timedelta, datetime, UTC
from enum import StrEnum
from importlib import import_module
from importlib import metadata
from string import Formatter
from typing import TYPE_CHECKING, Any

import segno
import sqlalchemy
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql import operators
from sqlalchemy.sql.elements import Grouping
from sqlalchemy.sql.operators import OperatorType
from sqlalchemy.sql.visitors import InternalTraversal
from sqlalchemy.types import TypeDecorator
from dateutil.parser import parse as parse_date_string
from dateutil.tz import tzlocal, tzutc
from netaddr import IPAddress, IPNetwork, AddrFormatError

from privacyidea.config import ConfigKey
from privacyidea.lib.error import ParameterError, ResourceNotFoundError, PolicyError
from privacyidea.lib.conditional_access.authentication_event_types import strip_internal_classification
from privacyidea.lib.framework import get_app_config_value, get_base_url

if TYPE_CHECKING:
    from privacyidea.models import Config

log = logging.getLogger(__name__)

BASE58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"

ALLOWED_SERIAL = r"^[0-9a-zA-Z\-_]+$"

# character lists for the identifiers in the pin content policy
CHARLIST_CONTENTPOLICY = {"c": string.ascii_letters,  # characters
                          "n": string.digits,  # numbers
                          "s": string.punctuation}  # special


class AUTH_RESPONSE:
    __doc__ = """The return value in "result->authentication".
    CHALLENGE indicates the start of a challenge and
    DECLINED indicates a declined challenge, which e.g. happens with PUSH tokens, if the user declines the
    authentication request.
    """
    ACCEPT = "ACCEPT"
    REJECT = "REJECT"
    CHALLENGE = "CHALLENGE"
    DECLINED = "DECLINED"


def check_time_in_range(time_range, check_time=None):
    """
    Check if the given time is contained in the time_range string.
    The time_range can be something like

     <DOW>-<DOW>: <hh:mm>-<hh:mm>,  <DOW>-<DOW>: <hh:mm>-<hh:mm>
     <DOW>-<DOW>: <h:mm>-<hh:mm>,  <DOW>: <h:mm>-<hh:mm>
     <DOW>: <h>-<hh>

    DOW being the day of the week: Mon, Tue, Wed, Thu, Fri, Sat, Sun
    hh: 00-23
    mm: 00-59

    A day range can wrap around the end of the week: "Sat-Mon" means Saturday, Sunday and Monday.
    A time range can cross midnight: "Fri: 22-6" means Friday 22:00 to Saturday 06:00. The hours after
    midnight belong to the day on which the range starts.

    If time is omitted the current time is used: time.localtime()

    :param time_range: The timerange
    :type time_range: basestring
    :param check_time: The time to check
    :type check_time: datetime.datetime
    :return: True, if time is within time_range.
    """
    time_match = False
    dow_index = {"mon": 1,
                 "tue": 2,
                 "wed": 3,
                 "thu": 4,
                 "fri": 5,
                 "sat": 6,
                 "sun": 7}

    check_time = check_time or datetime.now()
    check_day = check_time.isoweekday()
    check_hour = dt_time(check_time.hour, check_time.minute)
    # remove whitespaces
    time_range = ''.join(time_range.split())
    # split into list of time ranges
    time_ranges = time_range.split(",")

    for tr in time_ranges:
        # tr is something like: Mon-Tue:09:30-17:30
        dow, t = [x.lower() for x in tr.split(":", 1)]
        if "-" in dow:
            dow_start, dow_end = dow.split("-")
        else:
            dow_start = dow_end = dow
        # check for valid day of the week
        if dow_start not in dow_index or dow_end not in dow_index:
            log.error(f"Invalid day of the week '{dow}'. Allowed values are: {dow_index.keys()}")
            raise ParameterError("Invalid time format!")

        t_start, t_end = t.split("-")
        # determine if we have times like 9:00-15:00 or 9-15
        ts = [int(x) for x in t_start.split(":")]
        te = [int(x) for x in t_end.split(":")]
        if len(ts) == 2:
            time_start = dt_time(ts[0], ts[1])
        else:
            time_start = dt_time(ts[0])
        if len(te) == 2:
            time_end = dt_time(te[0], te[1])
        else:
            time_end = dt_time(te[0])

        start_day = dow_index[dow_start]
        end_day = dow_index[dow_end]

        def day_in_range(day: int) -> bool:
            # A day range like Sat-Mon wraps around the end of the week
            if start_day <= end_day:
                return start_day <= day <= end_day
            return day >= start_day or day <= end_day

        if time_start <= time_end:
            if day_in_range(check_day) and time_start <= check_hour <= time_end:
                time_match = True
        else:
            # A time range like 22-6 crosses midnight. The hours after midnight belong to the day on which the
            # range starts, so "Fri: 22-6" is the night from Friday 22:00 to Saturday 06:00.
            previous_day = 7 if check_day == 1 else check_day - 1
            if ((day_in_range(check_day) and check_hour >= time_start)
                    or (day_in_range(previous_day) and check_hour <= time_end)):
                time_match = True

    return time_match


def to_utf8(password):
    """
    Convert a password to utf8

    :param password: A password that should be converted to utf8
    :type password: str or bytes
    :return: a utf8 encoded password
    :rtype: bytes
    """
    if password:
        try:
            # If the password exists in unicode we encode it to utf-8
            password = password.encode('utf8')
        except (UnicodeDecodeError, AttributeError) as _exx:
            # In case the password is already an encoded string, we fail to
            # encode it again...
            log.debug(f"Failed to convert password: {type(password)!s}")
    return password


def to_unicode(s, encoding="utf-8"):
    """
    Converts the string s to unicode if it is of type bytes.

    :param s: the string to convert
    :type s: bytes or str
    :param encoding: the encoding to use (default utf8)
    :type encoding: str
    :return: unicode string
    :rtype: str
    """
    if isinstance(s, str):
        return s
    elif isinstance(s, bytes):
        return s.decode(encoding)
    # TODO: warning? Exception?
    return s


def to_bytes(s):
    """
    Converts the string s to a unicode encoded byte string

    :param s: string to convert
    :type s: str or bytes
    :return: the converted byte string
    :rtype: bytes
    """
    if isinstance(s, bytes):
        return s
    elif isinstance(s, str):
        return s.encode('utf8')
    # TODO: warning? Exception?
    return s


def to_byte_string(value):
    """
    Convert the given value to a byte string. If it is not a string type,
    convert it to a string first.

    :param value: the value to convert
    :type value: str or bytes or int
    :return: byte string representing the value
    :rtype: bytes
    """
    if not isinstance(value, (bytes, str)):
        value = str(value)
    value = to_bytes(value)
    return value


def hexlify_and_unicode(s):
    """

    :param s: string to hexlify
    :type s: bytes or str
    :return: hexlified string converted to unicode
    :rtype: str
    """

    res = binascii.hexlify(to_bytes(s)).decode('utf-8')
    return res


def b32encode_and_unicode(s):
    """
    Base32-encode a str (which is first encoded to UTF-8)
    or a byte string and return the result as a str.

    :param s: str or bytes to base32-encode
    :type s: str or bytes
    :return: base32-encoded string converted to unicode
    :rtype: str
    """
    res = base64.b32encode(to_bytes(s)).decode('utf-8')
    return res


def b64encode_and_unicode(s):
    """
    Base64-encode a str (which is first encoded to UTF-8)
    or a byte string and return the result as a str.

    :param s: str or bytes to base32-encode
    :type s: str or bytes
    :return: base64-encoded string converted to unicode
    :rtype: str
    """
    res = base64.b64encode(to_bytes(s)).decode('utf-8')
    return res


def urlsafe_b64encode_and_unicode(s):
    """
    Base64-urlsafe-encode a str (which is first encoded to UTF-8)
    or a byte string and return the result as a str.

    :param s: str or bytes to base32-encode
    :type s: str or bytes
    :return: base64-encoded string converted to unicode
    :rtype: str
    """
    res = base64.urlsafe_b64encode(to_bytes(s)).decode('utf-8')
    return res


def create_img(data, scale=10):
    """
    create the qr PNG image data URI

    :param data: input data that will be munched into the qrcode
    :type data: str
    :param scale: Scaling of the final PNG image
    :type scale: int
    :return: PNG data URI to be used in an <img> tag
    :rtype: str
    """
    return segno.make_qr(data).png_data_uri(scale=scale)


#
# Modhex calculations for Yubikey
#
hexHexChars = '0123456789abcdef'
modHexChars = 'cbdefghijklnrtuv'

hex2ModDict = dict(zip(hexHexChars, modHexChars))
mod2HexDict = dict(zip(modHexChars, hexHexChars))


def modhex_encode(s):
    """

    :param s: string to encode
    :type s: bytes or str
    :return: the encoded string
    :rtype: str
    """
    return ''.join([hex2ModDict[c] for c in hexlify_and_unicode(s)])


def modhex_decode(m):
    """

    :param m: string to decode
    :type m: str
    :return: decoded data
    :rtype: bytes
    """
    return binascii.unhexlify(''.join([mod2HexDict[c] for c in m]))


def checksum(msg):
    """
    Calculate CRC-16 (16-bit ISO 13239 1st complement) checksum.
    (see Yubikey-Manual - Chapter 6: Implementation details)

    :param msg: input byte string for crc calculation
    :type msg: bytes
    :return: crc16 checksum of msg
    :rtype: int
    """
    crc = 0xffff
    for b in msg:
        crc = crc ^ (b & 0xff)
        for _j in range(0, 8):
            n = crc & 1
            crc = crc >> 1
            if n != 0:
                crc = crc ^ 0x8408
    return crc


def decode_base32check(encoded_data, always_upper=True):
    """
    Decode arbitrary data which is given in the following format::

        strip_padding(base32(sha1(payload)[:4] + payload))

    Raise a ParameterError if the encoded payload is malformed.

    :param encoded_data: The base32 encoded data.
    :type encoded_data: str
    :param always_upper: If we should convert lowercase to uppercase
    :type always_upper: bool
    :return: hex-encoded payload
    :rtype: str
    """
    # First, add the padding to have a multiple of 8 bytes
    if always_upper:
        encoded_data = encoded_data.upper()
    encoded_length = len(encoded_data)
    if encoded_length % 8 != 0:
        encoded_data += "=" * (8 - (encoded_length % 8))
    # Decode as base32
    try:
        decoded_data = base64.b32decode(encoded_data)
    except (TypeError, binascii.Error):
        # b32decode throws a binascii.Error when the padding is wrong
        raise ParameterError("Malformed base32check data: Invalid base32")
    # Extract checksum and payload
    if len(decoded_data) < 4:
        raise ParameterError("Malformed base32check data: Too short")
    checksum, payload = decoded_data[:4], decoded_data[4:]
    payload_hash = hashlib.sha1(payload).digest()  # nosec B324 # used as checksum for 2step enrollment
    if payload_hash[:4] != checksum:
        raise ParameterError("Malformed base32check data: Incorrect checksum")
    return hexlify_and_unicode(payload)


def sanity_name_check(name, name_exp=r"^[A-Za-z0-9_\-\.]+$"):
    """
    This function can be used to check the sanity of a name like a resolver,
    ca connector or realm.

    :param name: THe name of the resolver or ca connector
    :return: True, otherwise raises an exception
    """
    if re.match(name_exp, name) is None:
        raise Exception("non conformant characters in the name"
                        f": {name!r} (not in {name_exp})")
    return True


def get_data_from_params(params, exclude_params, config_description, module,
                         type):
    """
    This is a helper function that parses the parameters when creating
    resolvers or CA connectors.
    It takes the parameters and checks, if the parameters correspond to the
    Class definition.

    :param params: The input parameters like passed from the REST API
    :type params: dict
    :param exclude_params: The parameters to be excluded like "resolver",
        "type" or "caconnector"
    :type exclude_params: list of strings
    :param config_description: The description of the allowed configuration
    :type config_description: dict
    :param module: An identifier like "resolver", "CA connector". This is
        only used for error output.
    :type module: basestring
    :param type: The type of the resolver or ca connector. Only used for
        error output.
    :type type: basestring
    :return: tuple of (data, types, description)
    """
    types = {}
    desc = {}
    data = {}
    for k in params:
        if k not in exclude_params:
            if k.startswith('type.') is True:
                key = k[len('type.'):]
                types[key] = params.get(k)
            elif k.startswith('desc.') is True:
                key = k[len('desc.'):]
                desc[key] = params.get(k)
            else:
                data[k] = params.get(k)
                if k in config_description:
                    types[k] = config_description.get(k)
                else:
                    log.warning(f"the passed key '{k!s}' is not a parameter for "
                                f"the {module!s} type '{type!s}'")

    # Check that there is no type or desc without the data itself.
    # i.e. if there is a type.BindPW=password, then there must be a
    # BindPW=....
    _missing = False
    for t in types:
        if t not in data:
            _missing = True
    for t in desc:
        if t not in data:
            _missing = True
    if _missing:
        raise Exception("type or description without necessary data!"
                        f" {params!s}")

    return data, types, desc


def parse_timelimit(limit):
    """
    This parses a string that contains a timelimit in the format
    2/5m or 1/3h, which means
    two in five minutes and
    one in three hours.

    It returns a tuple the number and the timedelta.

    :param limit: a timelimit
    :type limit: basestring
    :return: tuple of number and timedelta
    """
    # Strip and replace blanks
    limit = limit.strip().replace(" ", "")
    time_specifier = limit[-1].lower()
    if time_specifier not in ["m", "s", "h"]:
        raise Exception("Invalid time specifier")
    time_limit = limit[:-1].split("/")
    count = int(time_limit[0])
    time_delta = int(time_limit[1])
    td = timedelta(minutes=time_delta)
    if time_specifier == "s":
        td = timedelta(seconds=time_delta)
    if time_specifier == "h":
        td = timedelta(hours=time_delta)

    return count, td


def parse_date(date_string):
    """
    Parses a string like

      +30d
      +12h
      +10m

    and returns a datetime object that is 30 days, 12 hours or 10 minutes
    in the future.

    It can also parse fixed date_strings like

      23.12.2016 23:30
      23.12.2016
      2016/12/23 11:30pm
      2016/12/23
      2017-04-27T20:00+0200

    :param date_string: a string containing a date or an offset
    :return: datetime object
    """
    date_string = date_string.strip()
    if date_string == "":
        return datetime.now(tzlocal())
    if date_string.startswith("+"):
        # We are using an offset
        delta_specifier = date_string[-1].lower()
        if delta_specifier not in 'mhd':
            return datetime.now(tzlocal()) + timedelta()
        delta_amount = int(date_string[1:-1])
        if delta_specifier == "m":
            td = timedelta(minutes=delta_amount)
        elif delta_specifier == "h":
            td = timedelta(hours=delta_amount)
        else:
            # delta_specifier must be "d"
            td = timedelta(days=delta_amount)
        return datetime.now(tzlocal()) + td

    # check 2016/12/23, 23.12.2016 and including hour and minutes.
    d = None
    try:
        # We only do dayfirst, if the datestring really starts with a 01/
        # If it stars with a year 2017/... we do NOT dayfirst.
        # See https://github.com/dateutil/dateutil/issues/457
        d = parse_date_string(date_string,
                              dayfirst=re.match(r"^\d\d[/.]", date_string))
    except ValueError:
        log.debug(f"Dateformat {date_string!s} could not be parsed")

    return d


def _is_port(port: str) -> bool:
    """
    Whether *port* is a TCP port number as a proxy writes it after a hop's address.

    :param port: the text after the address's port colon
    :return: True for up to five ASCII digits up to 65535
    """
    return port.isascii() and port.isdigit() and len(port) <= 5 and int(port) <= 65535


def _parse_hop_address(hop_ip: str) -> IPAddress | None:
    """
    Parse one claimed client-IP hop into an :class:`IPAddress`, tolerating the spellings
    that reverse proxies actually write into ``X-Forwarded-For`` and that a bare
    :class:`netaddr.IPAddress` call rejects:

    * ``a.b.c.d:port`` -- some proxies append the client's source port to an IPv4 hop.
      Only this unambiguous form is stripped, and only for a valid port: a suffix such
      as ``:junk`` leaves the hop unparsed, so a malformed hop cuts the chain. A bare
      IPv6 address (which contains colons itself) is never mistaken for this form.
    * ``[2001:db8::1]`` and ``[2001:db8::1]:4711`` -- bracketed IPv6 addresses, with
      or without a port. A bracketed IPv4 address is not a spelling any proxy writes
      and is rejected.
    * ``fe80::1%eth0`` -- a scoped IPv6 address, as the operating system reports a
      link-local peer. The zone names an interface of this host, not a part of the
      address, so it is dropped.

    An IPv4-mapped IPv6 address (``::ffff:10.0.0.1``) keeps its spelling here:
    :func:`_ip_in_network` matches it against IPv4 networks as well, and
    :func:`canonical_client_ip` converts it once it is the client IP.

    Anything that still does not parse is reported as ``None`` rather than raising:
    the caller decides how far the chain is still trustworthy.

    :param hop_ip: one hop as claimed by the request, verbatim
    :return: the parsed address, or None if it is not a recognizable IP address
    """
    if not hop_ip:
        return None
    candidate = hop_ip.strip()
    bracketed = candidate.startswith("[") and "]" in candidate
    if bracketed:
        # "[...]" or "[...]:port"; a malformed suffix is left for IPAddress to reject.
        address, _, suffix = candidate[1:].partition("]")
        if not suffix or (suffix.startswith(":") and _is_port(suffix[1:])):
            candidate = address
    elif candidate.count(":") == 1 and not candidate.startswith(":"):
        # "a.b.c.d:port": a bare IPv6 address has no colon or more than one.
        host, _, port = candidate.rpartition(":")
        if _is_port(port):
            candidate = host
    address_part, _, zone = candidate.partition("%")
    if zone and ":" in address_part:
        candidate = address_part
    try:
        address = IPAddress(candidate)
    except AddrFormatError:
        return None
    if bracketed and address.version == 4:
        return None
    return address


IPV4_MAPPED_NETWORK = IPNetwork("::ffff:0:0/96")


def _ip_in_network(address: IPAddress, network: IPNetwork) -> bool:
    """
    Whether *network* contains *address* in either of its spellings: an IPv4 address and
    its IPv4-mapped IPv6 form (``10.0.0.1`` and ``::ffff:10.0.0.1``) are the same host, as
    a dual-stack listener reports an IPv4 peer in the mapped form.

    The spellings are only translated within the IPv4 address space, i.e. for an IPv4
    network or a network in the mapped form. Any other IPv6 network is matched literally:
    ``::/0`` contains ``::ffff:10.0.0.1`` but not ``10.0.0.1``, so it does not admit IPv4
    peers or clients that were not reported in the mapped form.

    :param address: a hop of the path to client or a client IP
    :param network: a network of a proxy path or a policy
    :return: True if the network contains the address in either spelling
    """
    if address in network:
        return True
    if address.is_ipv4_mapped():
        return address.ipv4() in network
    if address.version == 4 and network in IPV4_MAPPED_NETWORK:
        return address.ipv6(ipv4_compatible=False) in network
    return False


def canonical_client_ip(address: IPAddress) -> str:
    """
    The spelling of *address* as a client IP. An IPv4-mapped IPv6 address (``::ffff:10.0.0.1``) is the IPv4
    address it stands for (``10.0.0.1``): a dual-stack listener reports an IPv4 peer in the mapped form, but
    the connection is IPv4. Every other address is rendered by ``netaddr``.

    :param address: the address of a client
    :return: the client IP as a string
    """
    return str(address.ipv4() if address.is_ipv4_mapped() else address)


def parse_proxy(proxy_settings: str) -> set[tuple[IPNetwork, ...]]:
    """
    This parses the string of the system settings OverrideAuthorizationClient into a set of "proxy paths",
    which are tuples of IPNetwork objects.

    The setting defines, which client IP may act as a proxy and rewrite the client
    IP to be used in policies and audit log.

    Valid strings are
    10.0.0.0/24 > 192.168.0.0/24
        Hosts in 10.0.0.x may specify clients as 192.168.0.x.
        This is parsed to a proxy path ``(IPNetwork("10.0.0.0/24"), IPNetwork("192.168.0.0/24"))``.
    10.0.0.1 > 192.168.0.0/24 > 192.168.1.0/24
        The proxy in 10.0.0.1 may forward requests from proxies in 192.168.0.x,
        which may in turn specify clients as 192.168.1.x.
        This is parsed to a proxy path
        ``(IPNetwork("10.0.0.0/24"), IPNetwork("192.168.0.0/24"), IPNetwork("192.168.1.0/24")``.
    10.0.0.12 > 192.168.0.0/24
        Only the one host may rewrite the client IP to 192.168.0.x.
        This is parsed to a proxy path ``(IPNetwork("10.0.0.12/32"), IPNetwork("192.168.0.0/24"))``.
    172.16.0.0/16
        Hosts in 172.16.x.x may rewrite to any client IP
        This is parsed to one proxy path per address family:
        ``(IPNetwork("172.16.0.0/16"), IPNetwork("0.0.0.0/0"))`` and
        ``(IPNetwork("172.16.0.0/16"), IPNetwork("::/0"))`` - whatever the entry's own
        family, a bare entry may mask as any client IP of either family.

    Multiple such settings may be separated by comma.

    :param proxy_settings: The OverrideAuthorizationClient config string
    :return: A set of tuples of IPNetwork objects. Each tuple has at least two elements.
    :raises AddrFormatError: if an entry is not a valid address or network
    """
    proxy_set = set()
    if proxy_settings.strip():
        proxies_list = [s.strip() for s in proxy_settings.split(",")]
        for proxy in proxies_list:
            p_list = proxy.split(">")
            if len(p_list) > 1:
                proxypath = tuple(IPNetwork(proxynet.strip()) for proxynet in p_list)
                proxy_set.add(proxypath)
            else:
                # No mapping client, so we take the whole network. A bare entry is
                # documented as "may mask as any arbitrary client IP", which covers
                # IPv6 clients as well: an IPv6 address is not contained in an IPv4
                # network, so the entry expands to one proxy path per address family,
                # whatever the entry's own family.
                proxynet = IPNetwork(p_list[0])
                proxy_set.add((proxynet, IPNetwork("0.0.0.0/0")))
                proxy_set.add((proxynet, IPNetwork("::/0")))

    return proxy_set


def check_proxy_index(path_to_client: "list[IPAddress]", proxy_settings: str) -> int:
    """
    This function takes a list of IPAddress objects, the so-called "path to client",
    along with the proxy settings from OverrideAuthorizationClient, and determines
    the IP from ``path_to_client`` which should be considered the effective client
    IP according to the proxy settings.

    :param path_to_client: A list of IPAddress objects containing all proxy hops, starting with the current HTTP
                           client IP and going to the client IP as given by the X-Forwarded-For header.
                           For example, a value of ``[IPAddress("192.168.1.3")]`` means that the HTTP client at
                           192.168.1.3 has not sent any X-Forwarded-For headers.
                           A value of ``[IPAddress("192.168.1.3"), IPAddress("10.1.2.3"), IPAddress("10.0.0.1")]``
                           means that the request passed two proxies: According to the X-Forwarded-For header,
                           it originated at 10.0.0.1, then passed a proxy at 10.1.2.3, then passed a proxy at
                           192.168.1.3 before finally reaching privacyIDEA.
    :param proxy_settings: The proxy settings from OverrideAuthorizationClient
    :return: the index into ``path_to_client`` of the effective client IP
    """
    try:
        proxy_dict = parse_proxy(proxy_settings)
    except AddrFormatError:
        log.error("Error parsing the OverrideAuthorizationClient setting: "
                  f"{proxy_settings!s}! The IP addresses need to be comma separated. Fix "
                  "this. The client IP will not be mapped!")
        log.debug(f"{traceback.format_exc()!s}")
        return 0

    # We extract the IP from ``path_to_client`` that should be considered the "real" client IP by privacyIDEA.
    # This client IP is an item of ``path_to_client``. The problem is that parts of ``path_to_client`` may
    # be user-controlled. In order to prevent users from spoofing their IP address, ``proxy_settings``
    # specifies what proxies are trusted.
    # For each proxy path (which is a tuple of IPNetwork objects) in ``proxy_settings``, we determine the item of
    # ``path_to_client`` that would be considered the client IP according to the proxy path.
    # Example: If ``path_to_client`` is [10.1.1.1, 10.2.3.4, 192.168.1.1]:
    # * the proxy path [10.1.1.1/32, 10.2.3.0/24, 192.168.0.0/16] determines 192.168.1.1 as the client address
    # * while the proxy path [10.1.1.1/32, 192.168.0.0/16] determines 10.1.1.1 as the client address (because the
    #   proxy at 10.1.1.1 is not allowed to map to 10.2.3.4).
    # * and the proxy path [10.1.1.1/32, 10.2.3.0/24, 192.168.3.0/24] determines 10.1.1.1 as the client address,
    #   as the proxy path does not match completely because 10.2.3.4 is not allowed to map to 192.168.1.1.
    # After having processed all paths in the proxy settings, we return the "deepest" IP from ``path_to_client`` that
    # is allowed according to any proxy path of the proxy settings.
    log.debug(f"Determining the mapped IP from {path_to_client!r} given the proxy settings {proxy_settings!r} ...")
    max_idx = 0
    for proxy_path in proxy_dict:
        log.debug(f"Proxy path: {proxy_path!r}")
        # If the proxy path contains more subnets than the path to the client, we already know that it cannot match.
        if len(proxy_path) > len(path_to_client):
            log.debug("... ignored because it is longer than the path to the client")
            continue
        # Hence, we can now be sure that len(path_to_client) >= len(proxy_path).
        current_max_idx = 0
        # If len(path_to_client) > len(proxy_path), ``zip`` cuts the lists to the same length.
        # Hence, we ignore any additional proxy hops that the client may send, which is what we want.
        for idx, (proxy_path_ip, client_path_ip) in enumerate(zip(proxy_path, path_to_client)):
            # We check if the network in the proxy path contains the IP from path_to_client.
            if not _ip_in_network(client_path_ip, proxy_path_ip):
                # If not, the current proxy path does not match and we do not have to keep checking it.
                log.debug(f"... ignored because {client_path_ip!r} is not in subnet {proxy_path_ip!r}")
                break
            else:
                current_max_idx = idx
        else:
            # This branch is only executed if we did *not* break out of the loop. This means that the proxy path
            # completely matches the path to client, so the mapped client IP is a viable candidate.
            if current_max_idx >= max_idx:
                log.debug(f"... setting new candidate for client IP: {path_to_client[current_max_idx]!r}")
            max_idx = max(max_idx, current_max_idx)

    log.debug(f"Determined mapped client IP: {path_to_client[max_idx]!r}")
    return max_idx


def check_proxy(path_to_client: "list[IPAddress]", proxy_settings: str) -> "IPAddress":
    """
    The mapped client IP for *path_to_client*, i.e. the item :func:`check_proxy_index` selected. See there for
    what is selected and why.

    :param path_to_client: a list of :class:`IPAddress` objects, the peer first and the claimed origin last
    :param proxy_settings: The proxy settings from OverrideAuthorizationClient
    :return: an item from ``path_to_client``
    """
    return path_to_client[check_proxy_index(path_to_client, proxy_settings)]


class ClientIpSource(StrEnum):
    """
    Where a request's effective client IP was taken from.

    :attr:`REMOTE_ADDR` is the TCP peer, used because no ``OverrideAuthorizationClient`` is configured.
    :attr:`REMOTE_ADDR_UNMAPPED` is the same address, but chosen *despite* an override being configured -
    this peer is not permitted to map the client any further, which is what distinguishes "we do not map" from
    "we tried and this peer may not". :attr:`X_FORWARDED_FOR` and :attr:`CLIENT_PARAM` are a hop the override
    admitted, from the header resp. the ``client`` request parameter.
    """
    REMOTE_ADDR = "REMOTE_ADDR"
    REMOTE_ADDR_UNMAPPED = "REMOTE_ADDR_UNMAPPED"
    X_FORWARDED_FOR = "X_FORWARDED_FOR"
    CLIENT_PARAM = "CLIENT_PARAM"


# X-Forwarded-For is attacker-controlled and unbounded, so the recorded chain is capped rather than trusted to
# be short. 50 matches authentication_log.source_ip, which is wide enough for an IPv4-mapped IPv6 address.
MAX_IP_CHAIN_HOPS = 16
MAX_IP_CHAIN_HOP_LENGTH = 50


@dataclass(frozen=True)
class ClientIpHop:
    """One hop of the path to the client: the address, and where that address was claimed."""
    ip: str
    source: str


@dataclass(frozen=True)
class ClientIpInfo:
    """
    How a request's client IP was derived: the effective address, the TCP peer it arrived from, which of the
    two (or which claimed hop) was chosen, and the whole path that was considered.

    ``chain`` is recorded even when no override is configured and the header is therefore ignored: the point is
    to keep the forensic record of what the request claimed, not to widen what is trusted. Everything past the
    peer is client-supplied and must never gate a decision.
    """
    ip: str | None
    peer_ip: str | None
    source: str | None
    chain: list["ClientIpHop"] = field(default_factory=list)
    # Which hop of ``chain`` ``ip`` came from; None when there is no effective hop.
    effective_index: int | None = None
    # Hops cut by MAX_IP_CHAIN_HOPS.
    dropped_hops: int = 0


def _path_to_client(request) -> "list[ClientIpHop]":
    """
    The path from privacyIDEA to the claimed client, peer first: the TCP peer, then the X-Forwarded-For hops in
    reverse (the header lists them origin-first), then the ``client`` request parameter where the endpoint
    accepts one. Each hop is tagged with where it was claimed.

    Built regardless of the override setting, so the chain is recorded even for a request whose header
    privacyIDEA does not honour.
    """
    peer = request.remote_addr
    hops = [ClientIpHop(peer, str(ClientIpSource.REMOTE_ADDR))] if peer else []
    access_route = list(request.access_route or [])
    if access_route and access_route != [peer]:
        hops += [ClientIpHop(ip, str(ClientIpSource.X_FORWARDED_FOR)) for ip in reversed(access_route)]
    if (not hasattr(request, "blueprint")
            or request.blueprint in ["validate_blueprint", "ttype_blueprint", "jwtauth"]):
        client_param = (request.all_data or {}).get("client")
        # Only a non-empty string is recorded as a hop. The parameter is untyped request data: a
        # non-string value (e.g. a JSON number or boolean) is not an address spelling that any proxy
        # writes, so it cannot be parsed - but it also must not reach _cap_chain, whose hop-length cap
        # would raise on a value without len(). A request must not 500 over a client-supplied parameter
        # just because it arrived as the wrong JSON type.
        if isinstance(client_param, str) and client_param:
            hops.append(ClientIpHop(client_param, str(ClientIpSource.CLIENT_PARAM)))
    return hops


def _undetermined_client_ip(peer: str | None, hops: "list[ClientIpHop]") -> "ClientIpInfo":
    """
    The :class:`ClientIpInfo` of a request whose client IP cannot be determined although an
    ``OverrideAuthorizationClient`` is configured: the path to the client does not start with an address.

    Logged as a warning, as it is a matter of the setup rather than of a single client: the first hop is the
    peer, or, without a peer (e.g. a Unix socket), the entry the nearest proxy added to ``X-Forwarded-For``.

    :param peer: the TCP peer of the request
    :param hops: the path to the client, peer first
    :return: a :class:`ClientIpInfo` without a client IP
    """
    first_hop = hops[0].ip[:MAX_IP_CHAIN_HOP_LENGTH] if hops else None
    log.warning(f"Could not determine the client IP although OverrideAuthorizationClient is set: the "
                f"connection address is {peer!r} and the first address of the path is {first_hop!r}. Check "
                "that the proxy in front of privacyIDEA adds the client address to X-Forwarded-For.")
    return _cap_chain(ClientIpInfo(ip=None, peer_ip=peer, source=None, chain=hops))


def get_client_ip_info(request, proxy_settings) -> "ClientIpInfo":
    """
    Determine the client IP of *request* **and how it was derived**.

    The selection is exactly :func:`get_client_ip`'s - which is expressed in terms of this function, so the
    address written to the authentication log and the address the engine counts and blocks on cannot drift
    apart. What is added is the record: the TCP peer, which hop was chosen, and the full path that was
    considered, including the hops an unconfigured or non-matching override caused to be ignored.

    :param request: the Flask request
    :param proxy_settings: the ``OverrideAuthorizationClient`` system setting
    :return: a :class:`ClientIpInfo`
    """
    peer = request.remote_addr
    hops = _path_to_client(request)
    if not proxy_settings:
        # No mapping is configured, so the peer is the client. The chain is still recorded. The peer is read like a
        # hop, so it gets the same client IP as through an override: a scoped link-local peer ("fe80::1%eth0")
        # loses its zone, which netaddr cannot parse, and an IPv4-mapped peer is its IPv4 address. A peer that
        # is not an address at all is kept as it is.
        peer_address = _parse_hop_address(peer)
        ip = canonical_client_ip(peer_address) if peer_address is not None else peer
        info = ClientIpInfo(ip=ip, peer_ip=peer, source=str(ClientIpSource.REMOTE_ADDR) if peer else None,
                            chain=hops, effective_index=0 if hops else None)
        return _cap_chain(info)
    if not request.access_route:
        # No route at all: get_client_ip has always returned None here, and there is nothing to derive from.
        return _undetermined_client_ip(peer, hops)
    # Kept as (hops-index, hop) pairs so the effective hop can be recovered by position: the same
    # (ip, source) can legitimately appear more than once in the chain, and a value-based lookup back into
    # ``hops`` would then return the first match rather than the hop actually chosen.
    addressable = []
    addresses = []
    for i, hop in enumerate(hops):
        # An unparseable hop cuts the chain instead of being skipped: skipping would shift the later hops
        # one position up, onto the networks configured for the skipped one. The hops after the cut stay
        # recorded in ``chain``, they are just not mapped.
        address = _parse_hop_address(hop.ip)
        if address is None:
            log.debug(
                f"Cutting the client IP chain at the unparseable hop "
                f"{hop.ip[:MAX_IP_CHAIN_HOP_LENGTH]!r}: the "
                "hops after it are recorded but no longer mapped."
            )
            break
        addresses.append(address)
        addressable.append((i, hop))
    if not addressable:
        # The first hop is unparseable, or there is no hop at all (an empty REMOTE_ADDR, e.g. a Unix socket,
        # gives an access_route of [""] but no peer hop): nothing to map from, and check_proxy_index() would
        # raise on an empty list.
        return _undetermined_client_ip(peer, hops)
    index = check_proxy_index(addresses, proxy_settings)
    effective_index, chosen = addressable[index]
    # Index 0 is the peer: an override is configured, but this peer may not map the client any further.
    source = str(ClientIpSource.REMOTE_ADDR_UNMAPPED) if index == 0 else chosen.source
    # The parsed address rather than the raw hop, so a non-canonical spelling is normalized.
    return _cap_chain(ClientIpInfo(ip=canonical_client_ip(addresses[index]), peer_ip=peer, source=source,
                                   chain=hops, effective_index=effective_index))


def _cap_chain(info: "ClientIpInfo") -> "ClientIpInfo":
    """
    Cap the recorded chain at :data:`MAX_IP_CHAIN_HOPS` and each hop at :data:`MAX_IP_CHAIN_HOP_LENGTH`. The
    cap is a hard bound - an attacker padding X-Forwarded-For to push the effective hop past it must not be
    able to grow what gets stored, so this never keeps more than :data:`MAX_IP_CHAIN_HOPS` hops even where
    that drops the effective one from the recorded chain (the effective address itself is still on the row
    via ``ip``/``source``, only its highlighting in the chain is lost in that edge case). An over-long chain
    is a client claiming one, so it is truncated rather than stored.
    """
    keep = min(MAX_IP_CHAIN_HOPS, len(info.chain))
    if len(info.chain) <= keep and all(len(hop.ip) <= MAX_IP_CHAIN_HOP_LENGTH for hop in info.chain):
        return info
    chain = [ClientIpHop(hop.ip[:MAX_IP_CHAIN_HOP_LENGTH], hop.source) for hop in info.chain[:keep]]
    return replace(info, chain=chain, dropped_hops=len(info.chain) - len(chain))


def get_client_ip(request, proxy_settings):
    """
    Take the request and the proxy_settings and determine the new client IP.

    This is :func:`get_client_ip_info` reduced to the address it selects. The two share one implementation on
    purpose: the IP written to the authentication log and the IP the conditional-access engine counts and
    blocks on must be the same address, and two implementations of "the client IP" would eventually disagree.

    :param request:
    :param proxy_settings: The proxy settings from OverrideAuthorizationClient
    :return: IP address as string
    """
    return get_client_ip_info(request, proxy_settings).ip


def get_remote_user_header_proxies(proxies: Any) -> tuple[IPNetwork, ...]:
    """
    The networks of the proxies that can pass the authenticated user in the header that
    ``PI_REMOTE_USER_HEADER`` names. They come from ``PI_REMOTE_USER_HEADER_PROXIES``: a list of IP addresses and
    networks, or a string with the entries separated by commas or whitespace, as for
    ``PI_CONDITIONAL_ACCESS_NEVER_BLOCK``. An environment variable gives a list in JSON, for example
    ``PRIVACYIDEA_PI_REMOTE_USER_HEADER_PROXIES=["192.168.255.242"]``.

    If an entry is not an IP address or network, the whole setting is not used and the result is empty, so
    privacyIDEA ignores the header. The error is logged once for each value of the setting.

    :param proxies: the value of ``PI_REMOTE_USER_HEADER_PROXIES``
    :return: the networks, or an empty tuple
    """
    if not proxies:
        return ()
    if isinstance(proxies, str):
        entries = tuple(re.split(r"[,\s]+", proxies.strip()))
    elif isinstance(proxies, (list, tuple)):
        entries = tuple(str(entry).strip() for entry in proxies)
    else:
        # For example a number from a JSON environment variable, which is no network spelling
        entries = (str(proxies),)
    return _parse_remote_user_header_proxies(entries)


@functools.lru_cache(maxsize=8)
def _parse_remote_user_header_proxies(entries: tuple[str, ...]) -> tuple[IPNetwork, ...]:
    """
    Parse the entries of ``PI_REMOTE_USER_HEADER_PROXIES``. The result is cached, so a malformed setting is logged
    once and not for every request.

    :param entries: the IP addresses and networks, as strings
    :return: the networks, or an empty tuple if an entry is not an IP address or network
    """
    networks = []
    for entry in entries:
        if not entry:
            continue
        try:
            networks.append(IPNetwork(entry))
        except (AddrFormatError, ValueError, TypeError):
            log.error(f"The entry {entry!r} of {ConfigKey.REMOTE_USER_HEADER_PROXIES} is not an IP address or "
                      f"network. privacyIDEA ignores the header from {ConfigKey.REMOTE_USER_HEADER} until the "
                      "setting is fixed.")
            return ()
    return tuple(networks)


def resolve_remote_user_from_header(request, header_name: str | None, proxies: Any) -> str | None:
    """
    Determine the REMOTE_USER for *request* from a configurable HTTP header,
    the way an authenticating reverse proxy in front of privacyIDEA passes it.

    gunicorn (and thus the Docker image, which runs Caddy in front of gunicorn)
    never populates the WSGI ``REMOTE_USER`` variable, so the ``remote_user``
    login has no effect behind an HTTP reverse proxy: only Apache ``mod_wsgi``
    and nginx with uWSGI (``uwsgi_param REMOTE_USER $remote_user;``) work. An
    authenticating proxy can instead pass the verified user name in a request
    header. This function turns such a header into the REMOTE_USER that the
    ``remote_user`` policy already evaluates.

    The header is only trusted from a proxy in ``PI_REMOTE_USER_HEADER_PROXIES``
    (see :func:`get_remote_user_header_proxies`). The ``OverrideAuthorizationClient``
    system setting is not used: it lists the hosts that can map the client IP, for
    example RADIUS servers, and such a host must not be able to log in as any user.
    The TCP peer is read and matched as :func:`get_client_ip_info` reads and matches
    it: an IPv4 address and its IPv4-mapped IPv6 form are the same host, and a
    link-local peer is matched without its zone.

    A request that arrives with its own ``REMOTE_USER`` (Apache, uWSGI) keeps
    that value: the header never overrides an upstream web server.

    :param request: the Flask request
    :param header_name: the name of the HTTP header with the authenticated user, from ``PI_REMOTE_USER_HEADER``
    :param proxies: the value of ``PI_REMOTE_USER_HEADER_PROXIES``
    :return: the user name from the header, or None if the request has no usable header value or the peer is not
        a listed proxy
    """
    if not header_name or not proxies:
        return None
    if request.remote_user:
        # An upstream web server (Apache mod_wsgi, nginx with uWSGI) already
        # authenticated this request. Its REMOTE_USER is authoritative, and a
        # request header must never override it.
        return None
    header_value = request.headers.get(header_name)
    if not header_value:
        return None
    networks = get_remote_user_header_proxies(proxies)
    if not networks:
        return None
    peer_ip = request.remote_addr
    if not peer_ip:
        log.warning(f"Ignoring the remote user header {header_name!r}: the request has no peer address, for "
                    "example because it arrived on a Unix socket. The header needs a TCP connection from a proxy "
                    f"in {ConfigKey.REMOTE_USER_HEADER_PROXIES}.")
        return None
    # A scoped link-local peer ("fe80::1%eth0") loses its zone, as in the X-Forwarded-For check.
    peer = _parse_hop_address(peer_ip)
    if peer is None:
        log.warning(f"Ignoring the remote user header {header_name!r}: the peer address {peer_ip!r} is not an IP "
                    "address.")
        return None
    # An IPv4 peer and its IPv4-mapped IPv6 form ("::ffff:10.1.2.3") are the
    # same host, in the network entry as in the peer address.
    if any(_ip_in_network(peer, network) for network in networks):
        return header_value
    # DEBUG and not INFO: any client can send the header, and a line for each request would flood the log.
    log.debug(f"Ignoring the remote user header {header_name!r}: the peer {peer_ip} is not in "
              f"{ConfigKey.REMOTE_USER_HEADER_PROXIES}.")
    return None


def check_ip_in_policy(client_ip: str, policy: list[str]) -> tuple[bool, bool]:
    """
    This checks, if the given client IP is contained in a list like

       ["10.0.0.2", "192.168.2.1/24", "!192.168.2.12", "-172.16.200.1"]

    An IPv4 address and its IPv4-mapped IPv6 form match the same entries, see :func:`_ip_in_network`.

    :param client_ip: The IP address in question
    :param policy: A list of single IP addresses, negated IP addresses and subnets.
    :return: tuple of (found, excluded)
    :raises AddrFormatError: if the client IP or an entry is not a valid address or network
    """
    client_found = False
    client_excluded = False
    # Remove empty strings from the list
    policy = list(filter(None, policy))
    if not policy:
        return client_found, client_excluded
    address = IPAddress(client_ip)
    for ipdef in policy:
        if ipdef[0] in ['-', '!']:
            # exclude the client?
            if _ip_in_network(address, IPNetwork(ipdef[1:])):
                log.debug(f"the client {client_ip!s} is excluded by {ipdef!s}")
                client_excluded = True
        elif _ip_in_network(address, IPNetwork(ipdef)):
            client_found = True
    return client_found, client_excluded


def reload_db(loaded_db_timestamp: str | None, db_ts: "Config | None") -> bool:
    """
    Check if the configuration has to be reloaded from the database.

    The database holds the time of the last configuration change, as written by
    the node that made the change. The configuration is reloaded if this value
    differs from the value that was read together with the currently loaded
    configuration. The value is not compared with the local clock, so a change is
    noticed whatever the clock difference between the nodes and however long the
    last reload took.

    :param loaded_db_timestamp: the database timestamp that was read with the
        currently loaded configuration, None if no configuration is loaded yet
    :param db_ts: the database timestamp, a Config object with the timestamp
        string in ``.Value``, or None if the database has no timestamp
    :return: True if the configuration has to be reloaded
    """
    if loaded_db_timestamp is None or db_ts is None:
        log.debug("Configuration or database timestamp not initialized. We need to reread the configuration "
                  "from the database.")
        return True
    if db_ts.Value != loaded_db_timestamp:
        log.debug("The configuration in the database has changed. We need to reread it.")
        return True
    return False


def reduce_realms(all_realms, policies):
    """
    This function reduces the realm list based on the policies
    If there is a policy, that acts for all realms, all realms are returned.
    Otherwise, only realms are returned, that are contained in the policies.
    """
    realms = {}
    if not policies:
        # if there are no policies at all, this works for all realms
        realms = all_realms
    else:
        for pol in policies:
            pol_realm = pol.get("realm")
            if not pol_realm:
                # If there is ANY empty realm, this means the policy acts for
                # ALL realms
                realms = all_realms
                break
            else:
                for r in pol_realm:
                    if r not in realms:
                        # Attach each realm in the policy
                        realms[r] = all_realms.get(r)
    return realms


def is_true(value):
    """
    Returns True if the value is 1, "1", True,"True", "true" or "TRUE"

    :param value: string or integer
    :return: Boolean
    """
    return value in [1, "1", True, "True", "true", "TRUE"]


def validate_path_identifier(identifier: str, kind: str, reserved: tuple[str, ...] = ()) -> None:
    """
    Reject an identifier that could be stored but never addressed by the API again.

    The REST API addresses most resources by their identifier in a single path segment
    (e.g. ``/smtpserver/<identifier>``). A WSGI server percent-decodes ``PATH_INFO`` before
    routing, so a ``/`` in the name can not be escaped on the way in and the route no longer
    matches. The same goes for ``.`` and ``..``, which path normalisation removes, and for
    control characters, which have no business in a URL at all.

    A name that equals a fixed route of the same resource (e.g. ``/smtpserver/send_test_email``)
    can not be addressed either, because the router prefers the fixed route over
    ``/smtpserver/<identifier>``. Pass these names as ``reserved``.

    The restriction is deliberately narrow: spaces, dots, ``#``, ``?`` and non-ASCII letters
    all survive the round trip once the client encodes them.

    :param identifier: the identifier to check
    :param kind: the kind of resource, used in the error message (e.g. "SMTP server")
    :param reserved: the names of fixed routes next to ``/<identifier>`` of this resource
    :raises ParameterError: if the identifier could not be addressed by the API
    """
    for character in ("/", "\\"):
        if character in identifier:
            raise ParameterError(f"The {kind} identifier must not contain {character!r}: the API addresses "
                                 f"it by its name in the URL path, where such a name can not be reached.")
    if any(ord(character) < 32 or ord(character) == 127 for character in identifier):
        raise ParameterError(f"The {kind} identifier must not contain control characters: the API "
                             f"addresses it by its name in the URL path.")
    if identifier in (".", ".."):
        raise ParameterError(f"{identifier!r} is not a usable {kind} identifier: the API addresses it by "
                             f"its name in the URL path, where it would be removed as a path segment.")
    if identifier in reserved:
        raise ParameterError(f"{identifier!r} is not a usable {kind} identifier: the API uses this name "
                             f"for a route of its own.")


def check_stored_secret_settings(kind: str, identifier: str, saved_settings: dict, requested_settings: dict,
                                 secret_name: str, action: str) -> None:
    """
    Make sure that a stored secret is used only with the connection settings it was saved with.

    A client that never received the secret sends the ``__CENSORED__`` placeholder instead, which means "use the
    stored secret". The stored secret is used only if the request keeps the settings that define where and as whom
    the secret is used. A requested value of ``None`` means that the setting is not changed.

    :param kind: the kind of definition, used in the error message (e.g. "RADIUS server")
    :param identifier: the identifier of the saved definition
    :param saved_settings: the saved values of the connection settings
    :param requested_settings: the requested values of the same settings
    :param secret_name: the name of the secret, used in the error message (e.g. "secret")
    :param action: what the secret is needed for, used in the error message (e.g. "save")
    :raises ParameterError: if a requested setting differs from the saved one
    """
    changed = [key for key, value in requested_settings.items()
               if value is not None and value != saved_settings.get(key)]
    if changed:
        raise ParameterError(f"These settings differ from the saved {kind} '{identifier}': {', '.join(changed)}. "
                             f"Enter the {secret_name} to {action} the changed settings.")


def int_to_hex(serial):
    """
    Converts a string with an integer to a hexstring.
    This is used to convert integer serial numbers of certificates to the hex
    representation

    :param serial: an integer string
    :return: a hex formatted string
    """
    serial_hex = hex(int(serial)).upper()
    serial_hex = serial_hex.split("X")[1]
    if len(serial_hex) % 2 != 0:
        serial_hex = "0" + serial_hex
    return serial_hex


def parse_legacy_time(ts, return_date=False):
    """
    The new timestrings are of the format YYYY-MM-DDThh:mm+oooo.
    They contain the timezone offset!

    Old legacy time strings are of format DD/MM/YY hh:mm without time zone
    offset.

    This function parses string and returns the new formatted time string
    including the timezone offset.

    :param ts:
    :param return_date: If set to True a date is returned instead of a string
    :return:
    """
    from privacyidea.lib.tokenclass import DATE_FORMAT
    d = parse_date_string(ts)
    if not d.tzinfo:
        # we need to reparse the string
        d = parse_date_string(ts,
                              dayfirst=re.match(r"^\d\d[/\.]", ts)).replace(
            tzinfo=tzlocal())
    if return_date:
        return d
    else:
        return d.strftime(DATE_FORMAT)


def parse_timedelta(s):
    """
    parses a string like +5d or -30m and returns a timedelta.
    Allowed identifiers are s, m, h, d, y.

    :param s: a string like +30m or -5d
    :return: timedelta
    """
    seconds = 0
    minutes = 0
    hours = 0
    days = 0
    m = re.match(r"\s*([+-]?)\s*(\d+)\s*([smhdy])\s*$", s)
    if not m:
        log.warning(f"Unsupported timedelta: {s!r}")
        raise TypeError(f"Unsupported timedelta {s!r}")
    count = int(m.group(2))
    if m.group(1) == "-":
        count = - count
    if m.group(3) == "s":
        seconds = count
    elif m.group(3) == "m":
        minutes = count
    elif m.group(3) == "h":
        hours = count
    elif m.group(3) == "d":
        days = count
    elif m.group(3) == "y":
        days = 365 * count

    td = timedelta(seconds=seconds, minutes=minutes, hours=hours, days=days)
    return td


def parse_time_sec_int(s):
    """
    parses a string like 5d or 24h into an int with gives the time in sec. You can use y, d, h, m and s.

    :param s: time string like 5d or 24h
    :type s: str or int
    :return: time in seconds as an integer value
    :rtype: int
    """
    try:
        td = parse_timedelta(s)
        ret = abs(td).total_seconds()
    except TypeError as _e:
        # parse_timedelta() does not accept int values
        ret = s
    return int(ret)


def parse_time_offset_from_now(s):
    """
    Parses a string as used in the token event handler
        "New date {now}+5d. Some {other} {tags}" or
        "New date {now}-30m! Some {other} {tags}".
    This returns the string "New date {now}. Some {other} {tags}" and the
    timedelta of 5 days.
    Allowed tags are {now} and {current_time}. {now} is the canonical tag,
    {current_time} is a deprecated alias for it. At most one offset expression
    is parsed; if both are present, {current_time} takes precedence.
    Allowed offsets are "s": seconds, "m": minutes, "h": hours, "d": days.

    :param s: The string to be parsed.
    :return: tuple of modified string and timedelta
    """
    td = timedelta()
    m1 = re.search(r"(^.*{current_time})([+-]\d+[smhd])(.*$)", s)
    m2 = re.search(r"(^.*{now})([+-]\d+[smhd])(.*$)", s)
    m = m1 or m2
    if m:
        s1 = m.group(1)
        s2 = m.group(2)
        s3 = m.group(3)
        s = s1 + s3
        td = parse_timedelta(s2)

    return s, td


def parse_int(s, default=0):
    """
    Returns an integer either to base10 or base16.
    :param s: A possible string given.
    :param default: If the value can not be parsed or is None, return this
        default value
    :return: An integer
    """
    i = default
    try:
        i = int(s)
        return i
    except (ValueError, TypeError):
        pass

    try:
        i = int(s, 16)
        return i
    except (ValueError, TypeError):
        pass

    return i


def convert_column_to_unicode(value):
    """
    Helper function for models. If ``value`` is None or a unicode object, do nothing.
    Otherwise, convert it to a unicode object.

    :param value: the string to convert
    :type value: str
    :return: a unicode object or None
    """
    if value is None or isinstance(value, str):
        return value
    elif isinstance(value, bytes):
        return value.decode('utf8')
    else:
        return str(value)


#: Escape character used for SQL ``LIKE``/``ILIKE`` patterns built from user input.
#: Matches the character SQLAlchemy uses for ``autoescape`` and is portable across
#: SQLite, MySQL, PostgreSQL and Oracle.
SQL_LIKE_ESCAPE = "/"


def escape_sql_like(value: str) -> str:
    """
    Escape the SQL ``LIKE``/``ILIKE`` metacharacters ``%`` and ``_`` (and the
    escape character itself) so that ``value`` matches literally. The result must
    be used with ``escape=SQL_LIKE_ESCAPE``, e.g. ``column.like(escape_sql_like(v),
    escape=SQL_LIKE_ESCAPE)``. Use this when the value carries no wildcard at all;
    use ``convert_wildcard_to_sql_like`` when a ``*`` wildcard should be honored.

    :param value: the value to escape
    :return: the escaped value
    """
    return (value.replace(SQL_LIKE_ESCAPE, SQL_LIKE_ESCAPE * 2)
            .replace("%", f"{SQL_LIKE_ESCAPE}%")
            .replace("_", f"{SQL_LIKE_ESCAPE}_"))


def convert_wildcard_to_sql_like(value: str, wildcard: str = "*") -> str:
    """
    Turn a user supplied search pattern into a SQL ``LIKE`` pattern.

    The user wildcard (``*`` by default) is converted to the SQL wildcard ``%``.
    Literal ``%`` and ``_`` in the input are escaped so they match literally
    instead of acting as SQL wildcards. The resulting pattern must be used with
    ``escape=SQL_LIKE_ESCAPE``, e.g. ``column.like(convert_wildcard_to_sql_like(v),
    escape=SQL_LIKE_ESCAPE)``.

    :param value: the user supplied search pattern
    :param wildcard: the character used as a wildcard in the user input
    :return: an escaped SQL LIKE pattern
    """
    # Escape each literal segment, then join with the SQL wildcard. Splitting on
    # the user wildcard first means it can never collide with the escaping, so any
    # wildcard character (including '%' or '_') is handled correctly.
    return "%".join(escape_sql_like(part) for part in value.split(wildcard))


class _OracleLikePattern(TypeDecorator):
    """
    The type of the value :func:`text_column_equals` compares a column with. On Oracle, where the comparison is a
    ``LIKE``, the metacharacters of the value are escaped. Every other database gets the value as it is.
    """
    impl = sqlalchemy.UnicodeText
    cache_ok = True

    def __init__(self, column_type: sqlalchemy.types.TypeEngine):
        super().__init__()
        self.column_type = column_type
        self.impl = column_type

    def process_bind_param(self, value: str | None, dialect: sqlalchemy.engine.Dialect) -> str | None:
        if dialect.name == "oracle" and value is not None:
            return escape_sql_like(value)
        return value


class _TextColumnEquals(sqlalchemy.ColumnElement):
    """The condition :func:`text_column_equals` returns, compiled for the database it runs on."""
    inherit_cache = True
    type = sqlalchemy.Boolean()
    # A condition already: without this, a database with no boolean type, such as Oracle, gets an appended "= 1"
    _is_implicitly_boolean = True
    _traverse_internals = [("column", InternalTraversal.dp_clauseelement),
                           ("value", InternalTraversal.dp_clauseelement)]

    def __init__(self, column: sqlalchemy.ColumnElement, value: str):
        self.column = column
        self.value = sqlalchemy.bindparam(None, value, type_=_OracleLikePattern(column.type), unique=True)

    @property
    def _from_objects(self) -> list[sqlalchemy.FromClause]:
        # The table of the column joins the FROM list, also when no other part of the statement names it
        return self.column._from_objects

    def self_group(self, against: OperatorType | None = None) -> sqlalchemy.ColumnElement:
        # Both forms are a comparison, like "a = b": inside an operator of the same or a higher precedence, for
        # example "== false()", the condition needs parentheses
        if operators.is_precedent(operators.eq, against):
            return Grouping(self)
        return self


@compiles(_TextColumnEquals)
def _compile_text_column_equals(element: _TextColumnEquals, compiler: sqlalchemy.sql.compiler.SQLCompiler,
                                **kw: Any) -> str:
    return f"{compiler.process(element.column, **kw)} = {compiler.process(element.value, **kw)}"


@compiles(_TextColumnEquals, "oracle")
def _compile_text_column_equals_on_oracle(element: _TextColumnEquals, compiler: sqlalchemy.sql.compiler.SQLCompiler,
                                          **kw: Any) -> str:
    return (f"{compiler.process(element.column, **kw)} LIKE {compiler.process(element.value, **kw)} "
            f"ESCAPE '{SQL_LIKE_ESCAPE}'")


def text_column_equals(column: sqlalchemy.ColumnElement, value: str) -> sqlalchemy.ColumnElement[bool]:
    """
    Compare a text column with *value*, also where the column is a CLOB.

    Every database compares with ``=``, except Oracle. Oracle stores long text, such as the token info value, as a
    CLOB, which it can neither compare with ``=`` (ORA-00932) nor convert to a string beyond 4000 bytes (ORA-22835).
    There the comparison is a ``LIKE`` with the metacharacters of *value* escaped, which matches the value exactly
    and with case, like ``=`` does on Oracle. SQLAlchemy chooses the form when it compiles the statement.

    :param column: the text column
    :param value: the value the column has to hold
    :return: the condition
    """
    return _TextColumnEquals(column, value)


def convert_timestamp_to_utc(timestamp: datetime) -> datetime:
    """
    Convert a datetime object to a naive UTC datetime.

    A naive value is taken as the local time of the server and converted from it. Use this function for a value
    that was read from the clock of the server. For a value that is already naive UTC, e.g. read from a timestamp
    column, use :func:`naive_utc`, which returns a naive value unchanged.

    :param timestamp: datetime object that should be converted, timezone-aware or naive local time of the server
    :return: timezone-naive datetime object in UTC
    """
    return timestamp.astimezone(tzutc()).replace(tzinfo=None)


def naive_utc(value: datetime) -> datetime:
    """
    Normalize a datetime to naive UTC, matching how timestamp columns are stored. A timezone-aware value is
    converted to UTC and stripped of its tzinfo. A naive value is assumed to already be in UTC and returned unchanged.
    This lets callers pass either form without risking a naive-vs-aware comparison against the column.

    Use this function for a value that is aware or already naive UTC, e.g. a parsed request parameter or a column
    value. For a naive value in the local time of the server, use :func:`convert_timestamp_to_utc`.

    :param value: timezone-aware datetime or naive UTC datetime
    :return: timezone-naive datetime object in UTC
    """
    if value.tzinfo is not None:
        return value.astimezone(UTC).replace(tzinfo=None)
    return value


def censor_connect_string(connect_string):
    """
    Take a SQLAlchemy connect string and return a sanitized version
    that can be written to the log without disclosing the password.
    The password is replaced with "***".
    In case any error occurs, return "<error when censoring connect string>"
    """
    try:
        parsed = sqlalchemy.engine.url.make_url(connect_string)
        return parsed.__repr__()
    except Exception:
        return "<error when censoring connect string>"


def fetch_one_resource(table, **query):
    """
    Given an SQLAlchemy table and query keywords, fetch exactly one result and return it.
    If no results is found, this raises a ``ResourceNotFoundError``.
    If more than one result is found, this raises SQLAlchemy's ``MultipleResultsFound``
    """
    try:
        return table.query.filter_by(**query).one()
    except sqlalchemy.orm.exc.NoResultFound:
        raise ResourceNotFoundError(f"The requested {table.__name__!s} could not be found.")


def truncate_comma_list(data, max_len):
    """
    This function takes a string with a comma separated list and
    shortens the longest entries this way, that the final string has a maximum
    length of max_len

    Shorted entries are marked with a "+" at the end.

    :param data: A comma separated list
    :type data: basestring
    :return: shortened string
    """
    data = data.split(",")
    original = ",".join(data)

    def cut_the_list():
        """Keep the beginning of the list and mark it as shortened."""
        return f"{original[:max_len][:-1]!s}+"

    # if there are more entries than the maximum length, we do an early exit
    if len(data) >= max_len:
        return cut_the_list()

    while len(",".join(data)) > max_len:
        longest = max(data, key=len)
        if len(longest) <= 1:
            # Every entry is shortened to its marker already, so the list has more entries
            # than the maximum length can hold. Shortening them further is not possible, so
            # the list is cut instead: whole entries at the beginning say more than a row of
            # markers, and without this the loop would not terminate.
            return cut_the_list()
        new_data = []
        for d in data:
            if d == longest:
                # Shorten the longest and mark with "+"
                d = f"{d[:-2]!s}+"
            new_data.append(d)
        data = new_data
    return ",".join(data)


def generate_charlists_from_pin_policy(policy):
    """
    This function uses the pin content policy string (e.g. "+cns", "[asdf]") to create the character lists
    for password generation.

    :param policy: The policy that describes the allowed contents of the PIN (see check_pin_contents)
    :return: Dictionary with keys "base" for the base set of allowed characters and "requirements"
     which denotes a list of characters from each of which at least one must be contained in the pin.
    """

    # regexp to check for pin content policy string validity
    VALID_POLICY_REGEXP = re.compile(r'^[+-]*[cns]+$|^\[.*\]+$')

    # default: full character list
    base_characters = "".join(CHARLIST_CONTENTPOLICY.values())
    # list of strings where a character of each string is required for the pin
    requirements = []

    if not re.match(VALID_POLICY_REGEXP, policy):
        raise PolicyError("Unknown character specifier in PIN policy.")

    if policy[0] == "+":
        # grouping
        for char in policy[1:]:
            requirements.append(CHARLIST_CONTENTPOLICY.get(char))
        requirements = ["".join(requirements)]

    elif policy[0] == "-":
        # exclusion
        base_charlist = []
        for key in CHARLIST_CONTENTPOLICY.keys():
            if key not in policy[1:]:
                base_charlist.append(CHARLIST_CONTENTPOLICY[key])
        base_characters = "".join(base_charlist)

    elif policy[0] == "[" and policy[-1] == "]":
        # only allowed characters
        base_characters = policy[1:-1]

    else:
        for c in policy:
            if c in CHARLIST_CONTENTPOLICY:
                requirements.append(CHARLIST_CONTENTPOLICY.get(c))

    return {"base": base_characters, "requirements": requirements}


def check_pin_contents(pin, policy):
    """
    The policy to check a PIN can contain of "c", "n" and "s".
    "cn" means, that the PIN should contain a character and a number.
    "+cn" means, that the PIN should contain elements from the group of characters and numbers
    "-ns" means, that the PIN must not contain numbers or special characters
    "[12345]" means, that the PIN may only consist of the characters 1,2,3,4 and 5.

    :param pin: The PIN to check
    :param policy: The policy that describes the allowed contents of the PIN.
    :return: Tuple of True or False and a description
    """

    ret = True
    comment = []

    if not policy:
        return False, "No policy given."

    charlists_dict = generate_charlists_from_pin_policy(policy)

    # check for not allowed characters
    for char in pin:
        if char not in charlists_dict["base"]:
            ret = False
    if not ret:
        comment.append("Not allowed character in PIN!")

    # check requirements
    for str in charlists_dict["requirements"]:
        if not re.search(re.compile('[' + re.escape(str) + ']'), pin):
            ret = False
            comment.append(f"Missing character in PIN: {str!s}")

    return ret, ",".join(comment)


# Classes whose absence from the allowlist has already been logged in this process.
_module_allowlist_warned = set()


def check_module_allowed(class_name: str, shipped: list[str], config_key: str, description: str) -> None:
    """
    Check that a python class privacyIDEA is about to import is one it is meant to import.

    The class is named by configuration that is written through the API - an SMS gateway
    definition, a policy action - rather than by ``pi.cfg``, so it is worth being explicit
    about which classes an installation actually uses. The name is checked before the import,
    because importing is what runs the module.

    Writing an own class is a supported thing to do, so the list is extensible: the classes
    that ship with privacyIDEA are allowed, plus everything named in ``config_key``.

    What happens to a class on neither list is decided by ``PI_MODULE_ALLOWLIST_MODE``:

    * ``warn`` (the default) logs it and imports it anyway. An installation that upgrades
      into this check keeps working, and the log says what to declare in ``pi.cfg``.
    * ``enforce`` rejects it.

    The default is deliberately the permissive one. This runs on configuration that already
    exists in the database of an installation being upgraded, and an upgrade must not stop a
    gateway or a pin handler from working because a class was never declared in a file that
    did not read it before.

    :param class_name: the dotted path of the class that is about to be imported
    :param shipped: the dotted paths of the classes that ship with privacyIDEA
    :param config_key: the ``pi.cfg`` key that names additional allowed classes
    :param description: what kind of class this is, for the message
    :raises ParameterError: in ``enforce`` mode, if the class is on neither list
    """
    # to_list, so that a single class written as a plain string rather than as a one-element
    # list is read as that class and not as its characters.
    declared = to_list(get_app_config_value(config_key) or [])
    if class_name in list(shipped) + declared:
        return

    message = (f"The {description} '{class_name}' is not one of the classes that ship with "
               f"privacyIDEA. Add it to {config_key} in pi.cfg to declare that this "
               f"installation uses it.")
    if (get_app_config_value(ConfigKey.MODULE_ALLOWLIST_MODE) or "warn").lower() == "enforce":
        raise ParameterError(message)
    # Warned once per class per process: this runs on every use of the class - for a pin handler
    # that is every enrollment - and the same line repeated per request buries the signal it
    # carries rather than carrying it.
    if class_name not in _module_allowlist_warned:
        _module_allowlist_warned.add(class_name)
        log.warning(f"{message} It is used anyway, because {ConfigKey.MODULE_ALLOWLIST_MODE} is "
                    f"not set to 'enforce'.")


def get_module_class(package_name, class_name, check_method=None):
    """
    helper method to load the Module class from a given
    package in literal.

    example::

        get_module_class("privacyidea.lib.auditmodules.sqlaudit", "Audit", "log")

        get_module_class("privacyidea.lib.monitoringmodules.sqlstats", "Monitoring")

    check:
        checks, if the method exists
        if not an error is thrown

    :param package_name: literal of the Module
    :param class_name: Name of the class in the module
    :param check_method: Name of the method to check, if this would be the right class
    """
    mod = import_module(package_name)
    if not hasattr(mod, class_name):
        raise ImportError(f"{package_name} has no attribute {class_name}")
    klass = getattr(mod, class_name)
    log.debug(f"klass: {klass!s}")
    if check_method and not hasattr(klass, check_method):
        raise NameError(f"Class AttributeError: {package_name}.{class_name} "
                        f"instance has no attribute '{check_method}'")
    return klass


@functools.cache
def _get_installed_version() -> str:
    return metadata.version("privacyidea")


def get_version_number():
    """
    returns the privacyidea version

    The lookup parses the package metadata, and every API response contains the version. The version of the running
    code does not change until the process restarts, so the lookup runs once per process. A failed lookup runs again on
    the next call.
    """
    version = "unknown"
    try:
        version = _get_installed_version()
    except metadata.PackageNotFoundError as e:
        log.info(f"We are not able to determine the privacyidea version number: {e}")
    return version


def get_version():
    """
    This returns the version, that is displayed in the WebUI and
    self-service portal.
    """
    version = get_version_number()
    return f"privacyIDEA {version!s}"


def prepare_result(obj, rid=1, details=None, **kwargs):
    """
    This is used to preformat the dictionary to be sent by the API response

    :param obj: simple result object like dict, string or list
    :type obj: dict or list or string/Unicode
    :param rid: id value, for future versions
    :type rid: int
    :param details: optional parameter, which allows to provide more detail
    :type  details: None or simple type like dict, list or string/Unicode
    :param kwargs: additional key-value pairs to be added to the root of the response

    :return: json rendered sting result
    :rtype: string
    """
    # TODO this function has to be reworked or removed. We do not need to calculate the value of authentication here
    # TODO when the caller already knows it. A function for formatting the response is fine.
    res = {"jsonrpc": "2.0",
           "result": {"status": True,
                      "value": obj},
           "version": get_version(),
           "versionnumber": get_version_number(),
           "id": rid,
           "time": time.time()}
    res.update(kwargs)
    if details is not None and len(details) > 0:
        # The lib layer hands its classification to the api layer in this very dict (see
        # INTERNAL_CLASSIFICATION_KEYS); a view reads it by popping, and whatever a view forgot is dropped here
        # rather than answered with.
        strip_internal_classification(details)
        details["threadid"] = threading.current_thread().ident
        res["detail"] = details

    if rid > 1:
        if obj and obj != AUTH_RESPONSE.CHALLENGE and not details.get("multi_challenge"):
            r_authentication = AUTH_RESPONSE.ACCEPT
        elif obj and obj == AUTH_RESPONSE.CHALLENGE:
            r_authentication = AUTH_RESPONSE.CHALLENGE
        elif details.get("multi_challenge") or details.get("passkey"):
            r_authentication = AUTH_RESPONSE.CHALLENGE
        elif not obj and (details.get("challenge_status") in ("declined", "cancelled")):
            r_authentication = AUTH_RESPONSE.DECLINED
        else:
            r_authentication = AUTH_RESPONSE.REJECT
        res["result"]["authentication"] = r_authentication

    return res


def split_pin_pass(passw, otplen, prependpin):
    """
    Split a given password based on the otp length and prepend pin

    :param passw: The password like test123456 or 123456test
    :type passw: str
    :param otplen: The length of the otp value
    :param prependpin: The password is either in front or after the otp value
    :return:
    """
    if prependpin:
        pin = passw[0:-otplen]
        otpval = passw[-otplen:]
        log.debug(f"PIN prepended. PIN length is {len(pin)}, OTP length is {len(otpval)}.")
    else:
        pin = passw[otplen:]
        otpval = passw[0:otplen]
        log.debug(f"PIN appended. PIN length is {len(pin)}, OTP length is {len(otpval)}.")
    return pin, otpval


#: The name that a placeholder of a template starts with
_PLACEHOLDER_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _check_field_name(field_name: str) -> list:
    """
    Make sure that a field of a template is a placeholder, and return its index and attribute parts.

    A placeholder starts with a name, for example ``{username}``, ``{username[0]}`` or ``{user.login}``. A brace of a
    JSON document that ``str.format()`` reads as a field, for example ``{"ip": "{client_ip}"}``, is no placeholder.
    Neither is a positional field such as ``{}`` or ``{0}``. An attribute that starts with ``_`` is refused: a template
    reads values, not the internals of Python objects.

    :param field_name: the field name as ``string.Formatter.parse()`` gives it
    :return: the ``(is_attribute, name)`` parts after the first name
    :raises ValueError: if the field is no placeholder
    """
    first, rest = _string.formatter_field_name_split(field_name)
    if not isinstance(first, str) or not _PLACEHOLDER_NAME.fullmatch(first):
        raise ValueError(f"{{{field_name}}} is no placeholder, a placeholder starts with a name")
    parts = list(rest)
    if any(is_attribute and str(name).startswith("_") for is_attribute, name in parts):
        raise ValueError(f"{{{field_name}}} reads an attribute that starts with '_'")
    return parts


def _has_placeholder(template: str) -> bool:
    """Tell whether a template has a field, for example the format specification ``{width}`` of ``{count:{width}}``."""
    return any(field_name is not None for _, field_name, _, _ in Formatter().parse(template))


class _UnknownPlaceholder:
    """A placeholder of a template that has no value. It renders as it is written."""

    def __init__(self, field_name: str) -> None:
        self.field_name = field_name
        self.conversion: str | None = None

    def render(self, format_spec: str) -> str:
        conversion = f"!{self.conversion}" if self.conversion else ""
        specification = f":{format_spec}" if format_spec else ""
        return "{" + self.field_name + conversion + specification + "}"


class _TemplateFormatter(Formatter):
    """
    The ``str.format()`` syntax for the templates of administrators, with these differences:

    * An unknown placeholder stays as it is written, also with an index, an attribute, a conversion or a format
      specification. One typo then does not cost the other placeholders.
    * In the strict mode, a field must be a placeholder (see :func:`_check_field_name`). So the braces of a JSON
      document make the substitution fail, instead of turning into a field whose format specification carries a
      value into the text. The webhook payloads use this mode.
    * In the lenient mode, a field that is not a placeholder stays as it is written, like an unknown placeholder, for
      example ``{user-name}`` or ``{ username }`` in the text of an email. The other placeholders are still
      replaced. A positional field such as ``{}`` or ``{0}`` still fails.
    * The text of each replaced placeholder goes through *encode*, after its conversion and its format specification.
    * A format specification can not have a placeholder, in both modes: a value would become a format specification.
    """

    def __init__(self, encode: Callable[[str], str] | None = None, strict: bool = True) -> None:
        super().__init__()
        self._encode = encode
        self._strict = strict

    def vformat(self, format_string: str, args: Sequence, kwargs: Mapping) -> str:
        # A placeholder in a format specification, for example {count:{username}}, would turn a value into a format
        # specification. A value of the client could then add characters or let Python build a very long string.
        for _literal, field_name, format_spec, _conversion in self.parse(format_string):
            if field_name is not None and format_spec and _has_placeholder(format_spec):
                raise ValueError(f"{{{field_name}:{format_spec}}} has a placeholder in its format specification")
        return super().vformat(format_string, args, kwargs)

    def get_field(self, field_name: str, args: Sequence, kwargs: Mapping) -> tuple:
        try:
            parts = _check_field_name(field_name)
        except ValueError:
            first = _string.formatter_field_name_split(field_name)[0]
            if self._strict or not isinstance(first, str):
                raise
            return _UnknownPlaceholder(field_name), first
        first = _string.formatter_field_name_split(field_name)[0]
        if first not in kwargs:
            return _UnknownPlaceholder(field_name), first
        value = kwargs[first]
        for is_attribute, name in parts:
            value = getattr(value, name) if is_attribute else value[name]
        return value, first

    def convert_field(self, value: object, conversion: str | None) -> object:
        if isinstance(value, _UnknownPlaceholder):
            value.conversion = conversion
            return value
        return super().convert_field(value, conversion)

    def format_field(self, value: object, format_spec: str) -> str:
        if isinstance(value, _UnknownPlaceholder):
            return value.render(format_spec)
        text = super().format_field(value, format_spec)
        return self._encode(text) if self._encode else text


def format_template(template: str, tags: Mapping, encode: Callable[[str], str] | None = None,
                    strict: bool = True) -> str:
    """
    Replace the ``{tag}`` placeholders of an administrator's template with the values of *tags*.

    An unknown placeholder stays as it is written. Write a brace that is not part of a placeholder twice: ``{{`` or
    ``}}``. See :class:`_TemplateFormatter` for the rules.

    :param template: the template
    :param tags: the values of the placeholders
    :param encode: a function that encodes the text of each replaced placeholder for the format of the result, for
        example URL encoding for a form body
    :param strict: if True, a field that is not a placeholder raises ValueError. If False, it stays as it is written.
    :return: the template with the placeholders replaced
    :raises ValueError: if the template can not be parsed or (strict) has a field that is no placeholder. An index
        or an attribute that a value does not have raises the error of Python, for example IndexError.
    """
    return _TemplateFormatter(encode, strict=strict).vformat(template, (), tags)


def check_template(template: str, conversions: bool = True) -> None:
    """
    Make sure that the strict :func:`format_template` can parse a template, without values.

    :param template: the template
    :param conversions: if False, a conversion such as ``{username!r}`` is refused. A conversion adds the quotes of
        Python to the value, which breaks a format such as JSON.
    :raises ValueError: if the template can not be parsed, has a field that is no placeholder, has a conversion that
        is refused, or has a placeholder in a format specification, for example ``{count:{width}}``
    """
    for _literal, field_name, format_spec, conversion in Formatter().parse(template):
        if field_name is None:
            continue
        _check_field_name(field_name)
        if conversion and not conversions:
            raise ValueError(f"{{{field_name}!{conversion}}} uses a conversion, which adds the quotes of Python to "
                             f"the value")
        if format_spec and _has_placeholder(format_spec):
            raise ValueError(f"{{{field_name}:{format_spec}}} has a placeholder in its format specification")


def safe_format(template: str, tags: dict) -> str:
    """
    Substitute ``{tag}`` placeholders in *template* from *tags* with :func:`format_template`.

    Unknown placeholders, and fields that are not placeholders such as ``{user-name}``, are left
    untouched (the lenient mode of :func:`format_template`), and a malformed template is returned
    verbatim: rendering an admin-supplied string must never raise. A caller that has to tell the
    admin about a malformed template calls the strict :func:`format_template` itself and handles
    the exception.
    The companion of :func:`create_tag_dict`, which builds the *tags* these templates are written
    against.

    The alternative - ``template.format(**tags)`` - fails the whole substitution on the first
    unknown name, which is the worse outcome wherever the result is a notification: one typo
    then means every other placeholder arrives unreplaced at the receiving system, and nothing
    about the delivery says so.

    :param template: the string to substitute into
    :param tags: the values available to it
    :return: the substituted string
    """
    try:
        return format_template(template, tags, strict=False)
    except Exception:
        return template


def create_tag_dict(logged_in_user=None,
                    request=None,
                    serial=None,
                    tokenowner=None,
                    tokentype=None,
                    tokendescription=None,
                    recipient=None,
                    registrationcode=None,
                    googleurl_value=None,
                    googleurl_img=None,
                    pushurl_value=None,
                    pushurl_img=None,
                    client_ip=None,
                    pin=None,
                    challenge=None,
                    escape_html=False,
                    container_serial=None,
                    container_url_value=None,
                    container_url_img=None,
                    time_offset=None):
    """
    This helper function creates a dictionary with tags to be used in sending emails
    either with email tokens or within the notification handler

    :param logged_in_user: The acting logged-in user (admin)
    :param request: The HTTP request object
    :param serial: The serial number of the token
    :param tokenowner: The owner of the token
    :type tokenowner: user object
    :param tokentype: The type of the token
    :param recipient: The recipient
    :type recipient: dictionary with "givenname" and "surname"
    :param registrationcode: The registration code of a token
    :param tokendescription: The description of the token
    :param googleurl_value: The URL for the QR code during token enrollemnt
    :param googleurl_img: The image data blob of the QR-code during token enrollment
    :param pushurl_value: The URL for the Push-Token enrollment
    :param pushurl_img: The image data blob of the Push-Token enrollment QR-code
    :param client_ip: The IP of the client
    :param pin: The PIN of a token
    :param challenge: The challenge data
    :param escape_html: Whether the values for the tags should be html escaped
    :param container_serial: The serial number of the container
    :param container_url_value: The URL for the container registration
    :param container_url_img: The URL as QR code for the container registration
    :param time_offset: An optional offset that is added to the current time before
        it is rendered into the ``now`` and ``current_time`` tags. This is used to
        support offsets like ``{now}+2h`` together with
        :func:`parse_time_offset_from_now`.
    :type time_offset: datetime.timedelta or None
    :return: The tag dictionary, with the keys admin, realm, action, serial, url, user,
        surname, givenname, username, userrealm, tokentype, tokendescription,
        registrationcode, recipient_givenname, recipient_surname, googleurl_value,
        googleurl_img, pushurl_value, pushurl_img, time, date, now, current_time,
        client_ip, pin, ua_browser, ua_string, challenge, container_serial,
        container_url_value and container_url_img.
        A tag whose value is not available is set to an empty string.
        The ``now`` and ``current_time`` tags are aliases for the same timestamp;
        ``now`` is the canonical tag, ``current_time`` is kept as a deprecated alias.
    """
    base_dt = datetime.now(tzlocal())
    time = base_dt.strftime("%H:%M:%S")
    date = base_dt.strftime("%Y-%m-%d")
    from privacyidea.lib.tokenclass import AUTH_DATE_FORMAT
    now = (base_dt + (time_offset or timedelta())).strftime(AUTH_DATE_FORMAT)
    recipient = recipient or {}
    user_info = {}
    if tokenowner:
        try:
            user_info = tokenowner.get_specific_info(["givenname", "surname"])
        except Exception as e:
            # The user store may be unavailable. A tag that can not be determined is
            # empty, it must not fail the request that the tags are created for.
            log.warning(f"Could not read the user information of {tokenowner!r}: {e!r}")
    tags = dict(admin=logged_in_user.get("username") if logged_in_user else "",
                realm=logged_in_user.get("realm") if logged_in_user else "",
                action=request.path if request else "",
                serial=serial,
                # Never derive an out-of-band link from the requests host header
                url=get_base_url(),
                user=user_info.get("givenname", ""),
                surname=user_info.get("surname", ""),
                givenname=user_info.get("givenname", ""),
                username=tokenowner.login if tokenowner else "",
                userrealm=tokenowner.realm if tokenowner else "",
                tokentype=tokentype,
                tokendescription=tokendescription,
                registrationcode=registrationcode,
                recipient_givenname=recipient.get("givenname"),
                recipient_surname=recipient.get("surname"),
                googleurl_value=googleurl_value,
                googleurl_img=googleurl_img,
                pushurl_value=pushurl_value,
                pushurl_img=pushurl_img,
                time=time,
                date=date,
                now=now,
                current_time=now,
                client_ip=client_ip,
                pin=pin,
                ua_browser=get_useragent_name(request),
                ua_string=request.user_agent.string if request else "",
                challenge=challenge if challenge else "",
                container_serial=container_serial,
                container_url_value=container_url_value,
                container_url_img=container_url_img)
    # A tag that is not available must not be displayed as the string "None" in a message
    tags = {key: "" if value is None else value for key, value in tags.items()}

    if escape_html:
        tags = {key: html.escape(value) for key, value in tags.items()}

    return tags


def check_serial_valid(serial):
    """
    This function checks the given serial number for allowed values.
    Raises an exception if the format of the serial number is not allowed

    :param serial:
    :return: True or Exception
    """
    if not re.match(ALLOWED_SERIAL, serial):
        raise ParameterError(f"Invalid serial number. Must comply to {ALLOWED_SERIAL!s}.")
    return True


def determine_logged_in_userparams(logged_in_user, params):
    """
    Determines the normal user and admin parameters from the logged_in user information and
    from the params.

    If an administrator is acting, the "adminuser" and "adminrealm" are set from the logged_in_user
    information and the user parameters are taken from the request parameters.
    Thus, an admin can act on a user.

    If a user is acting, the adminuser and adminrealm are None, the username and userrealm are taken from
    the logged_in_user information.

    :param logged_in_user: Logged-in user dictionary.
    :param params: Request parameters (all_data)
    :return: Tuple of (scope, username, realm, adminuser, adminrealm)
    """
    role = logged_in_user.get("role")
    username = logged_in_user.get("username")
    realm = logged_in_user.get("realm")
    admin_realm = None
    admin_user = None
    if role == "admin":
        admin_realm = realm
        admin_user = username
        username = params.get("user")
        realm = params.get("realm")
    elif role == "user":
        pass
    else:
        raise PolicyError(f"Unknown role: {role}")

    return role, username, realm, admin_user, admin_realm


def to_list(input):
    """
    Returns a list if either a list, a set or a single string is given.
    If a single string is given, then it returns a list with this one element.

    :param input: Can be a list a set or a string
    :return: list of elements
    """
    if isinstance(input, list):
        return input
    if isinstance(input, set):
        return list(input)
    return [input]


def parse_string_to_dict(s, split_char=":"):
    """
    This function can parse a string that is formatted like:

       :key1: valueA valueB valueC :key2: valueD valueE

    and return a dict:

       {"key1": ["valueA", "valueB", "valueC"],
        "key2": ["valueD", "valueE"]

    Note: a whitespace is in the string is separating the values.
    Thus values can not contain a whitespace.

    :param s: The string that should be parsed
    :param split_char: The character used for splitting the string
    :return: the dict
    """
    # create a list like ["key1", "valueA valueB valueC", "key2", "valueD valueE"]
    packed_list = [x.strip() for x in s.strip().split(split_char) if x]
    keys = packed_list[::2]
    # create a list of the values: [['valueA', 'valueB', 'valueC'], ['valueD', 'valueE']]
    values = [[x for x in y.split()] for y in packed_list[1::2]]
    d = {a: b for a, b in zip(keys, values)}
    return d


# The name of the client application at the start of a user agent string. The policy check on save uses the same
# pattern, so that a user agent in a policy can match the name that is read from a request.
USER_AGENT_NAME_PATTERN = r"[a-zA-Z0-9_-]+"
ua_re = re.compile(rf'^(?P<agent>{USER_AGENT_NAME_PATTERN})(/(?P<version>\d+[\d.]*))?(\s(?P<comment>.*))?')


def get_plugin_info_from_useragent(useragent):
    """
    This gives you the plugin name and version from an useragent string.
    See https://developer.mozilla.org/en-US/docs/Web/HTTP/Headers/User-Agent for
    more information on the user-agent string

    :param useragent: useragent string like 'NameOfPlugin/VersionOfPlugin NameOfApplication/VersionOfApplication'
    :type useragent: str
    :return: a tuple with (NameOfPlugin, VersionOfPlugin, Comment). For example: ('ExamplePlugin', 1.0, '')
    :rtype: tuple
    """
    if not useragent:
        log.info("No user-agent string given")
        return "", None, None
    ua_match = ua_re.match(useragent)
    if ua_match:
        return ua_match.group('agent'), ua_match.group('version'), ua_match.group('comment')
    else:
        log.info(f"Could not match user-agent string: {useragent}")
        return "", None, None


def get_useragent_name(request) -> str:
    """
    Return the name of the client application that sent the request.

    This is the name from the user agent string, the same value that is used for the policy
    condition on user agents and for the audit log. Clients like the privacyIDEA plugins send
    their own name, browsers report "Mozilla".

    :param request: The HTTP request object or None
    :return: The name of the client application, "" if there is no user agent
    """
    if not request or not request.user_agent.string:
        return ""
    return get_plugin_info_from_useragent(request.user_agent.string)[0]


def get_computer_name_from_user_agent(user_agent: str) -> str | None:
    """
    Searches for entries in the user agent that could identify the machine.
    Example: ComputerName/Laptop-3324231
    The following keys are by default searched for in the user agent:
    ["ComputerName", "Hostname", "MachineName", "Windows", "Linux", "Mac"]
    The list can be extended with custom keys in pi.cfg with the entry OFFLINE_MACHINE_KEYS = ["CustomKey1", ...]
    :param user_agent: The user agent string
    :type user_agent: str or None
    :return: The computer name or a generated computer name if no matching key was found in the user agent
    :rtype: str or None
    """
    if not user_agent:
        log.warning("No user agent provided to extract computer name from.")
        return None
    # TODO the input user_agent could be sanitized by removing all () and everything in between each of them
    # Do not convert to set as the order of the keys should be preserved and iteration should be deterministic
    keys: list = ["ComputerName", "Hostname", "MachineName", "Windows", "Linux", "Mac"]
    config_keys: list = get_app_config_value("OFFLINE_MACHINE_KEYS", [])
    keys.extend([key for key in config_keys if key not in keys])
    log.debug(f"Keys to search for machine name in user agent: {keys}")
    for key in keys:
        if key in user_agent:
            try:
                return user_agent.split(key + "/")[1].split(" ")[0]
            except Exception:
                # This exception is likely to happen, because words/parts like "Mac" are common
                # log.debug(f"Could not extract computer name from user agent: {ex} with key {key}")
                pass
    return None


def redacted_email(email: str) -> str:
    """
    Censors an email address from 'example.mail@test.com' to 'ex********@t****.com'
    """
    name, domain = email.split('@') if '@' in email else ("**", email)
    name_redacted = name[:2] + "*" * (10 - len(name[:2]))
    domain_parts = domain.split('.') if '.' in domain else ["**", "***"]
    return f'{name_redacted}@{domain_parts[0][0]}****.{domain_parts[-1]}'


def redacted_phone_number(number: str) -> str:
    """
    Censors a phone number from 01234567890 to ****-******90
    """
    return f'****-******{number[-2:] or "**"}'
