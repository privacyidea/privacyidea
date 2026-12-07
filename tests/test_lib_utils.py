"""
This tests the package lib.utils
"""
import binascii
from dataclasses import dataclass, field
from datetime import timedelta, datetime

import segno
from dateutil.tz import tzlocal, tzoffset, gettz
from netaddr import IPAddress, IPNetwork, AddrFormatError
from unittest import mock
from werkzeug.user_agent import UserAgent

from privacyidea.config import TestingConfig
from privacyidea.lib.crypto import generate_password
from privacyidea.lib.error import PolicyError, ParameterError
from privacyidea.lib.utils import (parse_timelimit,
                                   check_time_in_range, parse_proxy,
                                   check_proxy, get_client_ip_info, MAX_IP_CHAIN_HOPS, MAX_IP_CHAIN_HOP_LENGTH,
                                   resolve_remote_user_from_header, get_remote_user_header_proxies,
                                   reduce_realms, is_true,
                                   parse_date, get_data_from_params, parse_legacy_time,
                                   int_to_hex, parse_time_offset_from_now, censor_connect_string,
                                   parse_timedelta, to_unicode,
                                   parse_int, convert_column_to_unicode,
                                   truncate_comma_list, check_pin_contents, CHARLIST_CONTENTPOLICY,
                                   get_module_class, decode_base32check,
                                   get_client_ip, sanity_name_check, to_utf8,
                                   to_byte_string, hexlify_and_unicode,
                                   b32encode_and_unicode, to_bytes,
                                   b64encode_and_unicode, create_img,
                                   convert_timestamp_to_utc, modhex_encode,
                                   modhex_decode, checksum, urlsafe_b64encode_and_unicode,
                                   check_ip_in_policy, split_pin_pass, create_tag_dict,
                                   check_serial_valid, determine_logged_in_userparams,
                                   to_list, parse_string_to_dict,
                                   get_plugin_info_from_useragent, get_computer_name_from_user_agent,
                                   get_useragent_name,
                                   redacted_email, redacted_phone_number,
                                   convert_wildcard_to_sql_like, SQL_LIKE_ESCAPE, reload_db,
                                   get_version, get_version_number, validate_path_identifier,
                                   check_stored_secret_settings)
from privacyidea.lib.params import require_in
from privacyidea.lib import utils as privacyidea_utils
from privacyidea.lib.utils import check_module_allowed, check_template, format_template, safe_format
from privacyidea.lib.tokenclass import AUTH_DATE_FORMAT
from privacyidea.models import Config
from privacyidea.models.config import PRIVACYIDEA_TIMESTAMP
from .base import MyTestCase, OverrideConfigTestCase


@dataclass
class ClientIpRequestMock:
    """The request attributes that get_client_ip_info reads."""
    remote_addr: str | None = "10.0.0.1"
    access_route: list[str] = field(default_factory=list)
    blueprint: str | None = "token_blueprint"
    all_data: dict = field(default_factory=dict)


@dataclass
class RemoteUserRequestMock(ClientIpRequestMock):
    """The request attributes that resolve_remote_user_from_header reads, in addition to the client IP ones."""
    remote_user: str | None = None
    headers: dict = field(default_factory=lambda: {"X-Forwarded-User": "cornelius"})


class UtilsTestCase(MyTestCase):

    def test_01_timelimit(self):
        c, tdelta = parse_timelimit("1/5s")
        self.assertEqual(c, 1)
        self.assertEqual(tdelta, timedelta(seconds=5))

        c, tdelta = parse_timelimit("5/10M")
        self.assertEqual(c, 5)
        self.assertEqual(tdelta, timedelta(minutes=10))

        c, tdelta = parse_timelimit(" 5 / 10M ")
        self.assertEqual(c, 5)
        self.assertEqual(tdelta, timedelta(minutes=10))

        c, tdelta = parse_timelimit("7/120h")
        self.assertEqual(c, 7)
        self.assertEqual(tdelta, timedelta(hours=120))
        self.assertEqual(tdelta, timedelta(days=5))

        # A missing time specifier raises an Exception
        self.assertRaises(Exception, parse_timelimit, "7/12")

        # A non number raises an Exception
        self.assertRaises(Exception, parse_timelimit, "seven/12m")

    def test_02_timedelta(self):
        tdelta = parse_timedelta("123d")
        self.assertEqual(tdelta, timedelta(days=123))

        tdelta = parse_timedelta("31h")
        self.assertEqual(tdelta, timedelta(hours=31))

        tdelta = parse_timedelta(" 2y")
        self.assertEqual(tdelta, timedelta(days=2 * 365))

        tdelta = parse_timedelta("30 m ")
        self.assertEqual(tdelta, timedelta(minutes=30))

        # A missing time specifier raises an Exception
        self.assertRaises(Exception, parse_timedelta, "7")

        # A non number raises an Exception
        self.assertRaises(Exception, parse_timedelta, "sevenm")

    def test_03_check_time_in_range(self):
        # April 5th, 2016 is a Tuesday
        t = datetime(2016, 4, 5, hour=9, minute=12)
        self.assertTrue(check_time_in_range("Mon-Fri: 09:00-17:30", t))
        self.assertTrue(check_time_in_range("Mon - Fri : 09:00- 17:30", t))
        self.assertTrue(check_time_in_range("Sat-Sun:10:00-15:00, Mon - Fri : 09:00- 17:30", t))

        # Short time description
        self.assertTrue(check_time_in_range("Tue: 9-15", t))
        self.assertTrue(check_time_in_range("Tue: 9-15:1", t))

        # day out of range
        self.assertFalse(check_time_in_range("Wed - Fri: 09:00-17:30", t))

        # time out of range
        self.assertFalse(check_time_in_range("Mon-Fri: 09:30-17:30", t))

        # A time with a missing leading 0 matches anyway
        self.assertTrue(check_time_in_range("Mon-Fri: 9:12-17:30", t))

        # Nonsense will not match
        self.assertRaises(ParameterError, check_time_in_range, "Mon-Wrong: asd-17:30", t)

    def test_03b_check_time_in_range_wrap_around(self):
        # Week of April 4th, 2016: Mon 4th, Fri 8th, Sat 9th, Sun 10th, Mon 11th
        def at(day, hour, minute=0):
            return datetime(2016, 4, day, hour=hour, minute=minute)

        # A day range over the end of the week
        self.assertTrue(check_time_in_range("Sat-Mon: 8-18", at(9, 12)))
        self.assertTrue(check_time_in_range("Sat-Mon: 8-18", at(10, 12)))
        self.assertTrue(check_time_in_range("Sat-Mon: 8-18", at(11, 12)))
        self.assertFalse(check_time_in_range("Sat-Mon: 8-18", at(5, 12)))
        self.assertFalse(check_time_in_range("Sat-Mon: 8-18", at(8, 12)))
        self.assertFalse(check_time_in_range("Sat-Mon: 8-18", at(11, 19)))
        # The other ranges of a policy still match
        self.assertTrue(check_time_in_range("Sun-Tue: 0-6, Wed-Fri: 9-17", at(8, 10)))

        # A time range over midnight belongs to the day on which it starts
        self.assertTrue(check_time_in_range("Fri: 22-6", at(8, 22)))
        self.assertTrue(check_time_in_range("Fri: 22-6", at(8, 23, 59)))
        self.assertTrue(check_time_in_range("Fri: 22-6", at(9, 0)))
        self.assertTrue(check_time_in_range("Fri: 22-06:00", at(9, 6)))
        self.assertFalse(check_time_in_range("Fri: 22-6", at(9, 6, 1)))
        self.assertFalse(check_time_in_range("Fri: 22-6", at(8, 5)))
        self.assertFalse(check_time_in_range("Fri: 22-6", at(8, 21, 59)))
        self.assertFalse(check_time_in_range("Fri: 22-6", at(9, 22)))
        # Both at once: the night from Sunday to Monday follows the week wrap
        self.assertTrue(check_time_in_range("Sat-Sun: 22-6", at(11, 3)))
        self.assertFalse(check_time_in_range("Sat-Sun: 22-6", at(9, 3)))
        self.assertTrue(check_time_in_range("Sun-Sat: 22-6", at(4, 3)))

    def test_04a_parse_proxy(self):
        self.assertEqual(parse_proxy(""), set())
        # 127.0.0.1 may rewrite to any IP of either family
        self.assertEqual({(IPNetwork("127.0.0.1/32"), IPNetwork("0.0.0.0/0")),
                          (IPNetwork("127.0.0.1/32"), IPNetwork("::/0"))},
                         parse_proxy("127.0.0.1"))
        # A bare IPv6 entry expands the same way, whatever the entry's own family
        self.assertEqual(
            {(IPNetwork("2001:db8::1/128"), IPNetwork("0.0.0.0/0")), (IPNetwork("2001:db8::1/128"), IPNetwork("::/0"))},
            parse_proxy("2001:db8::1"),
        )
        # An entry in the mapped form is kept as written; _ip_in_network matches both spellings
        self.assertEqual(
            {(IPNetwork("::ffff:10.0.0.0/120"), IPNetwork("192.0.2.0/24"))},
            parse_proxy("::ffff:10.0.0.0/120 > 192.0.2.0/24"),
        )
        # 127.0.0.x may rewrite to 10.0.x.x
        self.assertEqual(parse_proxy("127.0.0.1/24 >  10.0.0.0/16"),
                         {(IPNetwork("127.0.0.1/24"), IPNetwork("10.0.0.0/16"))})
        # 127.0.0.x may rewrite to 10.0.x.x or 10.1.x.x which may rewrite to 10.2.0.x
        self.assertEqual(parse_proxy("127.0.0.1/24>10.0.0.0/16, 127.0.0.1/24>10.1.0.0/16>10.2.0.0/24"),
                         {
                             (IPNetwork("127.0.0.1/24"), IPNetwork("10.0.0.0/16")),
                             (IPNetwork("127.0.0.1/24"), IPNetwork("10.1.0.0/16"), IPNetwork("10.2.0.0/24"))
                         })

    def test_04b_check_overrideclient(self):
        proxy_def = " 10.0.0.12, 1.2.3.4/16> 192.168.1.0/24, 172.16.0.1 " \
                    ">10.0.0.0/8   "
        r = parse_proxy(proxy_def)

        self.assertEqual(4, len(r))
        self.assertIn((IPNetwork("1.2.3.4/16"), IPNetwork("192.168.1.0/24")), r)
        self.assertIn((IPNetwork("10.0.0.12/32"), IPNetwork("0.0.0.0/0")), r)
        self.assertIn((IPNetwork("10.0.0.12/32"), IPNetwork("::/0")), r)
        self.assertIn((IPNetwork("172.16.0.1/32"), IPNetwork("10.0.0.0/8")), r)

        # check paths with only a single hop
        self.assertEqual(check_proxy(list(map(IPAddress, ["10.0.0.12", "1.2.3.4"])), proxy_def),
                         IPAddress("1.2.3.4"))  # 10.0.0.12 may map to 1.2.3.4
        self.assertEqual(check_proxy(list(map(IPAddress, ["10.0.0.11", "1.2.3.4"])), proxy_def),
                         IPAddress("10.0.0.11"))  # 10.0.0.11 may not map to 1.2.3.4
        self.assertEqual(check_proxy(list(map(IPAddress, ["1.2.3.10", "192.168.1.12"])), proxy_def),
                         IPAddress("192.168.1.12"))  # 1.2.3.10 may map to 192.168.1.12
        self.assertEqual(check_proxy(list(map(IPAddress, ["172.16.0.1", "1.2.3.4"])), proxy_def),
                         IPAddress("172.16.0.1"))  # 172.16.0.1 may not map to 1.2.3.4
        self.assertEqual(check_proxy(list(map(IPAddress, ["172.16.0.1", "10.1.2.3"])), proxy_def),
                         IPAddress("10.1.2.3"))  # 172.16.0.1 may map to 10.1.2.3

        # Wrong proxy setting. No commas (issue 526)
        proxy_def = " 10.0.0.12 1.2.3.4/16> 192.168.1.0/24 172.16.0.1 " \
                    ">10.0.0.0/8   "
        self.assertRaises(AddrFormatError, parse_proxy, proxy_def)
        # 10.0.0.12 is not allowed to map because the proxy settings are invalid
        self.assertEqual(check_proxy(list(map(IPAddress, ["10.0.0.12", "1.2.3.4"])), proxy_def),
                         IPAddress("10.0.0.12"))

        # check paths with several hops
        # 1.2.3.4 -------> 10.0.0.1 -------> 192.168.1.1 --------> privacyIDEA
        #  client           proxy1              proxy2
        path_to_client = list(map(IPAddress, ["192.168.1.1", "10.0.0.1", "1.2.3.4"]))
        # no proxy setting: client IP is proxy2
        self.assertEqual(check_proxy(path_to_client, ""),
                         IPAddress("192.168.1.1"))
        # proxy2 may map to 10.0.1.x: client IP is proxy2
        self.assertEqual(check_proxy(path_to_client, "192.168.1.1>10.0.1.0/24"),
                         IPAddress("192.168.1.1"))
        # proxy2 may map to 10.0.0.x: client IP is proxy1
        self.assertEqual(check_proxy(path_to_client, "192.168.1.1>10.0.0.0/24"),
                         IPAddress("10.0.0.1"))
        # proxy2 may map to 10.0.0.x, which may map to 2.3.4.x but not 1.2.3.4, so
        # the proxy definition does not match and the client IP is proxy2
        self.assertEqual(check_proxy(path_to_client, "192.168.1.1>10.0.0.0/24>2.3.4.0/24"),
                         IPAddress("192.168.1.1"))
        # 10.0.0.x may map to 2.3.4.x, but it doesn't matter because there is proxy2 inbetween
        self.assertEqual(check_proxy(path_to_client, "10.0.0.0/24>2.3.4.0/24"),
                         IPAddress("192.168.1.1"))
        # proxy2 may map to 10.0.0.x, which may map to 1.2.x.x or 2.3.4.x, so client IP is 1.2.3.4
        self.assertEqual(check_proxy(path_to_client,
                                     "192.168.1.1>10.0.0.0/24>2.3.4.0/24, 192.168.1.1>10.0.0.0/24>1.2.0.0/16"),
                         IPAddress("1.2.3.4"))
        # the order of proxy definitions is irrelevant
        self.assertEqual(check_proxy(path_to_client,
                                     "192.168.1.1>10.0.0.0/24>1.2.0.0/16, 192.168.1.1>10.0.0.0/24>2.3.4.0/24"),
                         IPAddress("1.2.3.4"))
        # proxy2 may map anywhere, and the next proxy may also map anywhere,
        # so we end up with 1.2.3.4
        self.assertEqual(check_proxy(path_to_client,
                                     "192.168.1.1>0.0.0.0/0>0.0.0.0/0"),
                         IPAddress("1.2.3.4"))
        # but if the next proxy may only map to 2.x.x.x, the proxy path does not match and we end up with proxy2.
        self.assertEqual(check_proxy(path_to_client,
                                     "192.168.1.1>0.0.0.0/0>2.0.0.0/8"),
                         IPAddress("192.168.1.1"))

        # another example
        path_to_client = list(map(IPAddress, ["10.1.1.1", "10.2.3.4", "192.168.1.1"]))
        self.assertEqual(check_proxy(path_to_client,
                                     "10.1.1.1/32>10.2.3.0/24>192.168.0.0/16"),
                         IPAddress("192.168.1.1"))
        self.assertEqual(check_proxy(path_to_client,
                                     "10.1.1.1/32>192.168.0.0/16"),
                         IPAddress("10.1.1.1"))
        self.assertEqual(check_proxy(path_to_client,
                                     "10.1.1.1/32>10.2.3.0/24>192.168.3.0/24"),
                         IPAddress("10.1.1.1"))

    def test_05_reduce_realms(self):
        realms = {'defrealm': {'default': False,
                               'option': '',
                               'resolver': [
                                   {'priority': None,
                                    'type': 'passwdresolver',
                                    'name': 'deflocal'}]},
                  'localsql': {'default': True,
                               'option': '',
                               'resolver': [
                                   {'priority': None,
                                    'type': 'sqlresolver',
                                    'name': 'localusers2'}]}}
        # The policy dictionary contains much more entries, but for us only
        # the realm is relevant
        policies = [{'realm': []}]
        r = reduce_realms(realms, policies)
        self.assertTrue("defrealm" in r)
        self.assertTrue("localsql" in r)

        policies = [{'realm': []},
                    {'realm': ["defrealm"]}]
        r = reduce_realms(realms, policies)
        self.assertTrue("defrealm" in r)
        self.assertTrue("localsql" in r)

        policies = [{'realm': ["defrealm"]},
                    {'realm': []}]
        r = reduce_realms(realms, policies)
        self.assertTrue("defrealm" in r)
        self.assertTrue("localsql" in r)

        policies = [{'realm': ["localsql"]},
                    {'realm': ["defrealm"]}]
        r = reduce_realms(realms, policies)
        self.assertTrue("defrealm" in r, r)
        self.assertTrue("localsql" in r, r)

        policies = [{'realm': ["localsql"]},
                    {'realm': ["localsql", "defrealm"]}]
        r = reduce_realms(realms, policies)
        self.assertTrue("defrealm" in r)
        self.assertTrue("localsql" in r)

        policies = [{'realm': ["realm1", "localsql", "realm2"]},
                    {'realm': ["localsql", "realm1"]}]
        r = reduce_realms(realms, policies)
        self.assertTrue("defrealm" not in r)
        self.assertTrue("localsql" in r)

        r = reduce_realms(realms, None)
        self.assertTrue("defrealm" in r)
        self.assertTrue("localsql" in r)

    def test_06_is_true(self):
        self.assertFalse(is_true(None))
        self.assertFalse(is_true(0))
        self.assertFalse(is_true("0"))
        self.assertFalse(is_true(False))
        self.assertFalse(is_true("false"))

        self.assertTrue(is_true(1))
        self.assertTrue(is_true("1"))
        self.assertTrue(is_true("True"))
        self.assertTrue(is_true("TRUE"))
        self.assertTrue(is_true(True))

    def test_07_parse_date(self):
        d = parse_date("+12m")
        self.assertTrue(datetime.now(tzlocal()) < d)

        d = parse_date(" +12m ")
        self.assertTrue(datetime.now(tzlocal()) < d)

        d = parse_date(" +12H ")
        self.assertTrue(datetime.now(tzlocal()) + timedelta(hours=11) < d)

        d = parse_date(" +12d ")
        self.assertTrue(datetime.now(tzlocal()) + timedelta(days=11) < d)

        d = parse_date("+5")
        self.assertTrue(datetime.now(tzlocal()) >= d)

        d = parse_date("")
        self.assertTrue(datetime.now(tzlocal()) >= d)

        self.assertIsNone(parse_date("-2g"))

        d = parse_date("2016/12/23")
        self.assertEqual(d, datetime(2016, 12, 23))

        d = parse_date("23.12.2016")
        self.assertEqual(d, datetime(2016, 12, 23))

        d = parse_date("2016/12/23 9:30pm")
        self.assertEqual(d, datetime(2016, 12, 23, hour=21, minute=30))

        d = parse_date("2016/12/23 10:30am")
        self.assertEqual(d, datetime(2016, 12, 23, hour=10, minute=30))

        d = parse_date("23.12.2016 21:30")
        self.assertEqual(d, datetime(2016, 12, 23, hour=21, minute=30))

        d = parse_date("23.12.2016 6:30")
        self.assertEqual(d, datetime(2016, 12, 23, hour=6, minute=30))

        d = parse_date("23.12.16")
        self.assertEqual(d, datetime(2016, 12, 23, 0, 0))

        d = parse_date("2017-04-27T12:00+0200")
        self.assertEqual(d, datetime(2017, 4, 27, 12, 0,
                                     tzinfo=tzoffset(None, 7200)))

        d = parse_date("2016/04/03")
        # April 3rd
        self.assertEqual(d, datetime(2016, 4, 3, 0, 0))

        d = parse_date("03.04.2016")
        # April 3rd
        self.assertEqual(d, datetime(2016, 4, 3, 0, 0))
        self.assertEqual(parse_date('03/04/2016'), datetime(2016, 4, 3, 0, 0))
        self.assertEqual(parse_date('01/01/20'), datetime(2020, 1, 1, 0, 0))
        self.assertEqual(parse_date('01/15/20'), datetime(2020, 1, 15, 0, 0))
        self.assertEqual(parse_date('15/01/20'), datetime(2020, 1, 15, 0, 0))

        # Non matching date returns None
        self.assertEqual(parse_date("7 Januar 17"), None)
        self.assertIsNone(parse_date('15/15'))

    def test_09_get_data_from_params(self):
        config_description = {
            "local": {
                'cakey': 'string',
                'cacert': 'string',
                'openssl.cnf': 'string',
                'WorkingDir': 'string',
                'CSRDir': 'sting',
                'CertificateDir': 'string',
                'CRLDir': 'string',
                'CRL_Validity_Period': 'int',
                'CRL_Overlap_Period': 'int'}}
        params = {"type": "local", "cakey": "key", "cacert": "cert",
                  "bindpw": "secret", "type.bindpw": "password"}
        data, types, desc = get_data_from_params(params,
                                                 ["caconnector", "type"],
                                                 config_description,
                                                 "CA connector",
                                                 "local")
        self.assertEqual(data.get("cakey"), "key")
        self.assertEqual(data.get("bindpw"), "secret")
        self.assertEqual(types.get("bindpw"), "password")

    def test_10_parse_legacy_time(self):
        s = parse_legacy_time("01/04/17 10:00")
        self.assertTrue(s.startswith("2017-04-01T10:00"))

        s = parse_legacy_time("30/04/17 10:00")
        self.assertTrue(s.startswith("2017-04-30T10:00"))

        s = parse_legacy_time("2017-04-01T10:00+0200")
        self.assertEqual(s, "2017-04-01T10:00+0200")

    def test_11_int_to_hex(self):
        h = int_to_hex(32)
        self.assertEqual(h, "20")

        h = int_to_hex(1)
        self.assertEqual(h, "01")

        h = int_to_hex(10)
        self.assertEqual(h, "0A")

        h = int_to_hex(256)
        self.assertEqual(h, "0100")

        h = int_to_hex(4096)
        self.assertEqual(h, "1000")

        h = int_to_hex(65536)
        self.assertEqual(h, "010000")

    def test_13_parse_time_offset_from_now(self):
        td = parse_timedelta("+5s")
        self.assertEqual(td, timedelta(seconds=5))
        td = parse_timedelta("-12m")
        self.assertEqual(td, timedelta(minutes=-12))
        td = parse_timedelta("+123h")
        self.assertEqual(td, timedelta(hours=123))
        td = parse_timedelta("+2d")
        self.assertEqual(td, timedelta(days=2))

        # It is allowed to start without a +/- which would mean a +
        td = parse_timedelta("12d")
        self.assertEqual(td, timedelta(days=12))

        # Does not contains numbers
        self.assertRaises(Exception, parse_timedelta, "+twod")

        s, td = parse_time_offset_from_now("Hello {now}+5d with 5 days.")
        self.assertEqual(s, "Hello {now} with 5 days.")
        self.assertEqual(td, timedelta(days=5))

        s, td = parse_time_offset_from_now("Hello {current_time}+5m!")
        self.assertEqual(s, "Hello {current_time}!")
        self.assertEqual(td, timedelta(minutes=5))

        s, td = parse_time_offset_from_now("Hello {current_time}-3habc")
        self.assertEqual(s, "Hello {current_time}abc")
        self.assertEqual(td, timedelta(hours=-3))

    def test_14_convert_timestamp_to_utc(self):
        d = datetime.now(tz=gettz('America/New York'))
        d_utc = convert_timestamp_to_utc(d)
        self.assertGreater(d_utc, d.replace(tzinfo=None))

    def test_15_convert_wildcard_to_sql_like(self):
        # the user wildcard '*' becomes the SQL wildcard '%'
        self.assertEqual("PUSH%", convert_wildcard_to_sql_like("PUSH*"))
        self.assertEqual("%", convert_wildcard_to_sql_like("*"))
        # SQL LIKE metacharacters in the input are escaped so they match literally
        self.assertEqual(f"OATH{SQL_LIKE_ESCAPE}_01", convert_wildcard_to_sql_like("OATH_01"))
        self.assertEqual(f"a{SQL_LIKE_ESCAPE}%b", convert_wildcard_to_sql_like("a%b"))
        # the escape character itself is escaped
        self.assertEqual(f"a{SQL_LIKE_ESCAPE}{SQL_LIKE_ESCAPE}b", convert_wildcard_to_sql_like("a/b"))
        # combination: literals stay literal, only '*' expands
        self.assertEqual(f"a{SQL_LIKE_ESCAPE}_b%c", convert_wildcard_to_sql_like("a_b*c"))
        # a custom wildcard character can be used
        self.assertEqual("a%b", convert_wildcard_to_sql_like("a?b", wildcard="?"))
        # a custom wildcard that is itself a LIKE metacharacter or the escape
        # character is still handled correctly: only the wildcard expands, any
        # remaining metacharacters are escaped to match literally
        self.assertEqual("a%b%x", convert_wildcard_to_sql_like("a_b_x", wildcard="_"))
        self.assertEqual(f"a{SQL_LIKE_ESCAPE}%b%c", convert_wildcard_to_sql_like("a%b_c", wildcard="_"))
        self.assertEqual(f"a%b{SQL_LIKE_ESCAPE}_c", convert_wildcard_to_sql_like("a%b_c", wildcard="%"))
        self.assertEqual(f"a%b{SQL_LIKE_ESCAPE}_c", convert_wildcard_to_sql_like("a/b_c", wildcard="/"))

    def test_16_parse_int(self):
        r = parse_int("xxx", 12)
        self.assertEqual(r, 12)
        r = parse_int("ABC", 11)
        self.assertEqual(r, 2748)
        r = parse_int("ABCX", 11)
        self.assertEqual(r, 11)
        r = parse_int(123)
        self.assertEqual(r, 123)
        r = parse_int(0x12)
        self.assertEqual(r, 18)
        r = parse_int("0x12")
        self.assertEqual(r, 18)
        r = parse_int("123")
        self.assertEqual(r, 123)

    def test_17_convert_column_to_unicode(self):
        self.assertEqual(convert_column_to_unicode(None), None)
        self.assertEqual(convert_column_to_unicode(True), "True")
        self.assertEqual(convert_column_to_unicode(False), "False")
        self.assertEqual(convert_column_to_unicode(b"yes"), "yes")
        self.assertEqual(convert_column_to_unicode("yes"), "yes")

    def test_18_censor_connect_string(self):
        self.assertEqual(censor_connect_string("sqlite:////home/foo/privacyidea/privacyidea/data.sqlite"),
                         "sqlite:////home/foo/privacyidea/privacyidea/data.sqlite")
        self.assertEqual(censor_connect_string("mysql://pi@localhost/pi"),
                         "mysql://pi@localhost/pi")
        self.assertEqual(censor_connect_string("mysql://pi:kW44sqqWtGYX@localhost/pi"),
                         "mysql://pi:***@localhost/pi")
        self.assertEqual(censor_connect_string("psql+odbc://pi@localhost/pi"),
                         "psql+odbc://pi@localhost/pi")
        self.assertEqual(censor_connect_string("psql+odbc://pi:MySecretPassword123466$@localhost/pi"),
                         "psql+odbc://pi:***@localhost/pi")
        self.assertEqual(censor_connect_string("mysql://pi:kW44s%40%40qqWtGYX@localhost/pi"),
                         "mysql://pi:***@localhost/pi")
        # Percentage-encoded special characters
        self.assertEqual("mysql://kn%C3%B6bel:***@localhost/pi", censor_connect_string("mysql://knöbel:föö@localhost/pi"))
        self.assertEqual(censor_connect_string(
            "oracle+cx_oracle://pi:MySecretPassword1234@localhost:1521/?service_name=my_database"),
            "oracle+cx_oracle://pi:***@localhost:1521/?service_name=my_database")

    def test_19_truncate_comma_list(self):
        r = truncate_comma_list("123456,234567,345678", 19)
        self.assertEqual(len(r), 19)
        self.assertEqual(r, "1234+,234567,345678")

        r = truncate_comma_list("123456,234567,345678", 18)
        self.assertEqual(len(r), 18)
        self.assertEqual(r, "1234+,2345+,345678")

        r = truncate_comma_list("123456,234567,345678", 16)
        self.assertEqual(len(r), 16)
        self.assertEqual(r, "123+,2345+,3456+")

        # There are more entries than the max_len. We will not be able
        # to shorten all entries, so we simply take the beginning of the string.
        r = truncate_comma_list("12,234567,3456,989,123,234,234", 4)
        self.assertEqual(len(r), 4)
        self.assertEqual(r, "12,+")

        # More entries than fit even when every entry is shortened to its marker. The
        # entries can not get any shorter, so the list is cut and the beginning of it is
        # kept, which says more than a row of markers.
        for count in [22, 30, 101, 150, 199]:
            for max_length in [40, 200]:
                serials = ",".join(f"OATH{index:04d}" for index in range(count))
                r = truncate_comma_list(serials, max_length)
                self.assertLessEqual(len(r), max_length, (count, max_length))
                if len(serials) > max_length:
                    self.assertTrue(r.endswith("+"), r)
                else:
                    self.assertEqual(serials, r)

    def test_20_pin_policy(self):
        # Unspecified character specifier
        self.assertRaises(PolicyError, check_pin_contents, "1234", "+o")

        r, c = check_pin_contents("1234", "n")
        self.assertTrue(r)

        r, c = check_pin_contents(r"[[[", "n")
        self.assertFalse(r)

        r, c = check_pin_contents(r"[[[", "c")
        self.assertFalse(r)

        r, c = check_pin_contents(r"[[[", "s")
        self.assertTrue(r)

        # check the validation of a generated password with square brackets
        password = generate_password(size=3, requirements=['[', '[', '['])
        r, c = check_pin_contents(password, "s")
        self.assertTrue(r)

        r, c = check_pin_contents("abc", "nc")
        self.assertFalse(r)
        self.assertEqual("Missing character in PIN: {}".format(CHARLIST_CONTENTPOLICY['n']), c)

        r, c = check_pin_contents("123", "nc")
        self.assertFalse(r)
        self.assertEqual(r"Missing character in PIN: {}".format(CHARLIST_CONTENTPOLICY['c']), c)

        r, c = check_pin_contents("123", "ncs")
        self.assertFalse(r)
        self.assertTrue(r"Missing character in PIN: {}".format(CHARLIST_CONTENTPOLICY['c'] in c), c)
        self.assertTrue(r"Missing character in PIN: {}".format(CHARLIST_CONTENTPOLICY['s'] in c), c)

        r, c = check_pin_contents("1234", "")
        self.assertFalse(r)
        self.assertEqual(c, "No policy given.")

        # check for either number or character
        r, c = check_pin_contents("1234", "+cn")
        self.assertTrue(r)

        r, c = check_pin_contents("1234xxxx", "+cn")
        self.assertTrue(r)

        r, c = check_pin_contents("xxxx", "+cn")
        self.assertTrue(r)
        self.assertTrue(check_pin_contents("test1234", "+cn")[0])
        self.assertTrue(check_pin_contents("test12$$", "+cn")[0])
        self.assertTrue(check_pin_contents("test12", "+cn")[0])
        self.assertTrue(check_pin_contents("1234", "+cn")[0])

        r, c = check_pin_contents("@@@@", "+cn")
        self.assertFalse(r)
        self.assertEqual(c, "Missing character in PIN: {}{}".format(CHARLIST_CONTENTPOLICY['c'],
                                                                    CHARLIST_CONTENTPOLICY['n']))

        # check for exclusion
        # No special character
        r, c = check_pin_contents("1234", "-s")
        self.assertTrue(r)
        r, c = check_pin_contents("1234aaaa", "-s")
        self.assertTrue(r)
        r, c = check_pin_contents("1234aaaa//", "-s")
        self.assertFalse(r)

        # A pin that falsely contains a number
        r, c = check_pin_contents("1234aaa", "-sn")
        self.assertFalse(r)
        self.assertEqual(c, "Not allowed character in PIN!")
        r, c = check_pin_contents("///aaa", "-sn")
        self.assertFalse(r)
        # A pin without a number and without a special
        r, c = check_pin_contents("xxxx", "-sn")
        self.assertTrue(r)

        r, c = check_pin_contents("1234@@@@", "-c")
        self.assertTrue(r)

        # A pin with only digits allowed
        r, c = check_pin_contents("1234", "-cs")
        self.assertTrue(r)
        r, c = check_pin_contents("a1234", "-cs")
        self.assertFalse(r)

        # A pin with only a specified list of chars
        r, c = check_pin_contents("1234111", "[1234]")
        self.assertTrue(r)
        r, c = check_pin_contents("12345", "[1234]")
        self.assertFalse(r)

    def test_21_get_module_class(self):
        r = get_module_class("privacyidea.lib.auditmodules.sqlaudit", "Audit", "log")
        from privacyidea.lib.auditmodules.sqlaudit import Audit
        self.assertEqual(r, Audit)

        # Fails to return the class, if the method does not exist
        self.assertRaises(NameError, get_module_class, "privacyidea.lib.auditmodules.sqlaudit", "Audit",
                          "this_method_does_not_exist")

        # Fails if the class does not exist
        with self.assertRaises(ImportError):
            get_module_class("privacyidea.lib.auditmodules.sqlaudit", "DoesNotExist")

        # Fails if the package does not exist
        with self.assertRaises(ImportError):
            get_module_class("privacyidea.lib.auditmodules.doesnotexist", "Aduit")

    def test_22_decodebase32check(self):
        real_client_componet = "TIXQW4ydvn2aos4cj6ta"
        real_payload = "03ab74074b824fa6"

        payload1 = decode_base32check(real_client_componet)
        self.assertEqual(payload1, real_payload)

        # change the client component in the last character!
        client_component = "TIXQW4ydvn2aos4cj6tb"
        payload2 = decode_base32check(client_component)
        # Although the last character of the client component was changed,
        # the payload is still the same.
        self.assertEqual(payload2, real_payload)

        # change the client component in between
        client_component = "TIXQW4ydvn2aos4cj6ba"
        self.assertRaises(Exception, decode_base32check, client_component)

    def test_23_get_client_ip(self):
        # The real client
        direct_client = "10.0.0.1"
        # The client parameter
        client_parameter = "192.168.2.1"
        # The X-Forwarded-For
        client_proxy = "172.16.1.2"
        r = ClientIpRequestMock(remote_addr=direct_client, access_route=[client_proxy],
                                all_data={"client": client_parameter})

        # Setup:
        # 192.168.2.1 ---------> 172.16.1.2 -------> 10.0.0.1 --------> privacyIDEA
        # client_parameter       client_proxy        direct_client

        ip = get_client_ip(r, "")
        self.assertEqual(ip, direct_client)

        # If there is a proxy_setting, the X-Forwarded-For will
        # work, but not the client_parameter
        ip = get_client_ip(r, "10.0.0.1")
        self.assertEqual(ip, client_proxy)

        # If the request is a validate request:
        r.blueprint = "validate_blueprint"
        # ... the direct client may map anywhere, but as we also have a X-Forwarded-For header,
        # the header takes precedence!
        ip = get_client_ip(r, "10.0.0.1")
        self.assertEqual(ip, client_proxy)
        # ... if we now also allow the client_proxy to rewrite IPs, the client parameter is respected
        ip = get_client_ip(r, "10.0.0.1>172.16.1.2>0.0.0.0/0")
        self.assertEqual(ip, client_parameter)
        # ... even if we have multiple proxy settings
        ip = get_client_ip(r, "10.0.0.1>198.168.1.3, 10.0.0.1>172.16.1.2>1.2.3.4,   10.0.0.1>172.16.1.2>0.0.0.0/0")
        self.assertEqual(ip, client_parameter)
        # Check situation if there is no X-Forwarded-For header, but a client parameter:
        r.access_route = [direct_client]
        ip = get_client_ip(r, "10.0.0.1")
        self.assertEqual(ip, client_parameter)
        # The client parameter is not respected for the token endpoints
        r.blueprint = "token_blueprint"
        ip = get_client_ip(r, "10.0.0.1")
        self.assertEqual(ip, direct_client)

    def test_23b_get_client_ip_info_records_the_derivation(self):
        # Same selection as test_23, plus the record of how it was reached.
        direct_client, client_proxy, client_parameter = "10.0.0.1", "172.16.1.2", "192.168.2.1"
        r = ClientIpRequestMock(remote_addr=direct_client, access_route=[client_proxy],
                                blueprint="validate_blueprint", all_data={"client": client_parameter})

        # No override configured: the peer is the client, but the header and the client parameter it claimed
        # are still recorded - recording is not honouring.
        info = get_client_ip_info(r, "")
        self.assertEqual(direct_client, info.ip)
        self.assertEqual(direct_client, info.peer_ip)
        self.assertEqual("REMOTE_ADDR", info.source)
        self.assertEqual([direct_client, client_proxy, client_parameter], [hop.ip for hop in info.chain])
        self.assertEqual(["REMOTE_ADDR", "X_FORWARDED_FOR", "CLIENT_PARAM"],
                         [hop.source for hop in info.chain])
        self.assertEqual(0, info.effective_index)

        # The override admits the header hop.
        info = get_client_ip_info(r, "10.0.0.1")
        self.assertEqual(client_proxy, info.ip)
        self.assertEqual("X_FORWARDED_FOR", info.source)
        self.assertEqual(1, info.effective_index)

        # ... and, with the proxy also allowed to map, the client parameter.
        info = get_client_ip_info(r, "10.0.0.1>172.16.1.2>0.0.0.0/0")
        self.assertEqual(client_parameter, info.ip)
        self.assertEqual("CLIENT_PARAM", info.source)

        # An override is configured but this peer may not map any further: that is a different fact from
        # "no override configured", and must not read as a direct connection.
        info = get_client_ip_info(r, "203.0.113.1")
        self.assertEqual(direct_client, info.ip)
        self.assertEqual("REMOTE_ADDR_UNMAPPED", info.source)

        # No route at all with an override configured: get_client_ip has always returned None here.
        r.access_route = []
        info = get_client_ip_info(r, "10.0.0.1")
        self.assertIsNone(info.ip)
        self.assertIsNone(info.source)
        self.assertEqual(direct_client, info.peer_ip)

    def test_23c_get_client_ip_info_caps_a_long_claimed_chain(self):
        # X-Forwarded-For is attacker-controlled, so the recorded chain is capped rather than stored whole.
        r = ClientIpRequestMock(access_route=[f"172.16.0.{index}" for index in range(1, 40)])
        info = get_client_ip_info(r, "")
        self.assertEqual(MAX_IP_CHAIN_HOPS, len(info.chain))
        self.assertEqual(40 - MAX_IP_CHAIN_HOPS, info.dropped_hops)
        # The effective hop survives the cap.
        self.assertEqual("10.0.0.1", info.chain[info.effective_index].ip)

    def test_23d_get_client_ip_info_marks_the_actual_hop_when_the_chain_repeats_an_address(self):
        # The same address can legitimately appear twice in a chain (a client behind two proxies that both
        # add the same X-Forwarded-For value, say). effective_index must still point at the hop that was
        # actually walked to, not just the first hop whose (ip, source) happens to match it.
        r = ClientIpRequestMock(remote_addr="9.9.9.9", access_route=["1.2.3.4", "1.2.3.4", "1.2.3.4"])
        # Trust the peer and all three (duplicated) X-Forwarded-For hops.
        info = get_client_ip_info(r, "9.9.9.9>1.2.3.4>1.2.3.4>0.0.0.0/0")
        self.assertEqual("1.2.3.4", info.ip)
        # hops: [peer 9.9.9.9, 1.2.3.4, 1.2.3.4, 1.2.3.4] - the deepest one was chosen, not the first duplicate.
        self.assertEqual(3, info.effective_index)
        self.assertEqual("1.2.3.4", info.chain[info.effective_index].ip)

    def test_23e_get_client_ip_info_caps_the_chain_even_without_a_route(self):
        # An override is configured but the request has no X-Forwarded-For route at all: the ``client``
        # parameter is still attacker-controlled and must be capped like every other return path.
        r = ClientIpRequestMock(blueprint="validate_blueprint", all_data={"client": "1" * 999})
        info = get_client_ip_info(r, "10.0.0.1>0.0.0.0/0")
        self.assertIsNone(info.ip)
        for hop in info.chain:
            self.assertLessEqual(len(hop.ip), MAX_IP_CHAIN_HOP_LENGTH)

    def test_23f_get_client_ip_info_cuts_the_chain_at_a_malformed_hop_instead_of_raising(self):
        # A garbled X-Forwarded-For entry must not turn the request into a 500. It ends the chain, and the hops
        # between it and privacyIDEA are still mapped.
        r = ClientIpRequestMock(access_route=["not-an-ip", "172.16.0.5"])
        info = get_client_ip_info(r, "10.0.0.1>0.0.0.0/0")
        self.assertEqual("172.16.0.5", info.ip)
        # The malformed hop is still recorded for the forensic chain, just excluded from the mapping.
        self.assertIn("not-an-ip", [hop.ip for hop in info.chain])

    def test_23g_get_client_ip_info_returns_none_when_every_hop_is_unusable(self):
        # No peer and every claimed hop unparseable: nothing is left to map, which must behave like having
        # no route at all rather than raising out of check_proxy_index() on an empty list.
        r = ClientIpRequestMock(remote_addr="", access_route=["garbage", "also-garbage"])
        info = get_client_ip_info(r, "10.0.0.1>0.0.0.0/0")
        self.assertIsNone(info.ip)
        self.assertIsNone(info.effective_index)

        # An empty REMOTE_ADDR (e.g. a Unix socket) without X-Forwarded-For: werkzeug's access_route is [""],
        # so there is a route but not a single hop.
        r = ClientIpRequestMock(remote_addr="", access_route=[""])
        info = get_client_ip_info(r, "10.0.0.1")
        self.assertIsNone(info.ip)
        self.assertIsNone(info.effective_index)
        self.assertListEqual([], info.chain)

    def test_23h_get_client_ip_info_cap_is_never_exceeded_even_for_the_effective_hop(self):
        # A permissive override can make the effective hop land deep in an attacker-padded chain; the stored
        # chain must still never exceed MAX_IP_CHAIN_HOPS, even at the cost of the effective hop falling
        # outside the recorded (truncated) chain.
        depth = MAX_IP_CHAIN_HOPS + 5
        peer = "172.16.0.1"
        # peer first, then the claimed origin deepest last - matches _path_to_client's hop order.
        claimed = [f"172.16.0.{i}" for i in range(2, depth + 2)]
        path_to_client = [peer] + claimed

        r = ClientIpRequestMock(remote_addr=peer, access_route=list(reversed(claimed)))
        # Trust the whole chain, so the deepest hop is the effective one.
        info = get_client_ip_info(r, ">".join(path_to_client))
        self.assertEqual(claimed[-1], info.ip)
        self.assertEqual(len(path_to_client) - 1, info.effective_index)
        self.assertLessEqual(len(info.chain), MAX_IP_CHAIN_HOPS)
        self.assertEqual(len(path_to_client) - MAX_IP_CHAIN_HOPS, info.dropped_hops)

    def test_23i_get_client_ip_cuts_the_chain_at_a_malformed_hop_like_get_client_ip_info(self):
        # get_client_ip is get_client_ip_info reduced to .ip, so a malformed client parameter or
        # X-Forwarded-For hop ends the chain the same way rather than raising or being trusted.
        r = ClientIpRequestMock(access_route=["172.16.1.2"], blueprint="validate_blueprint",
                                all_data={"client": "not-an-ip-address"})
        self.assertEqual("172.16.1.2", get_client_ip(r, "10.0.0.1"))

        r.access_route = ["not-an-ip-address"]
        r.all_data = {}
        self.assertEqual("10.0.0.1", get_client_ip(r, "10.0.0.1"))

        # If not a single hop is an address, there is nothing to map: same as no route at all.
        r.remote_addr = "not-an-ip-address"
        r.access_route = ["not-an-ip-address"]
        self.assertIsNone(get_client_ip(r, "10.0.0.1"))

    def test_23j_client_ip_hops_with_ports_and_brackets_are_parsed(self):
        # Some reverse proxies write X-Forwarded-For hops as "IP:port" or bracketed IPv6
        # addresses. None of those spellings may make the real client IP get lost.
        v6_client = "2001:638:822:2f33:f87d:c326:6404:e3d9"
        proxy_settings = "10.199.1.18 > 0.0.0.0/0, 10.199.1.18 > ::/0"
        for xff, expected in (
            (v6_client, v6_client),
            ("[" + v6_client + "]", v6_client),
            ("[" + v6_client + "]:51234", v6_client),
            ("192.0.2.43:51234", "192.0.2.43"),
            ("192.0.2.43:65535", "192.0.2.43"),
            ("192.0.2.43:00080", "192.0.2.43"),
            ("[::ffff:192.0.2.43]", "192.0.2.43"),
            ("[" + v6_client + "]:65535", v6_client),
            ("fe80::1%eth0", "fe80::1"),
            ("[fe80::1%eth0]:51234", "fe80::1"),
        ):
            with self.subTest(xff=xff):
                r = ClientIpRequestMock(remote_addr="10.199.1.18", access_route=[xff])
                info = get_client_ip_info(r, proxy_settings)
                self.assertEqual(expected, info.ip)
                self.assertEqual("X_FORWARDED_FOR", info.source)

        # The bare-IPv6 spelling keeps working: a bare IPv6 address must not be mistaken for
        # "address:port" and cut at its first zero run.
        r = ClientIpRequestMock(remote_addr="10.199.1.18", access_route=[v6_client])
        self.assertEqual(v6_client, get_client_ip(r, proxy_settings))

        # The operating system reports a link-local peer with its zone. The peer is read without it, so it
        # matches its network and maps the client.
        r = ClientIpRequestMock(remote_addr="fe80::1%eth0", access_route=["192.0.2.43"])
        info = get_client_ip_info(r, "fe80::/10")
        self.assertEqual("192.0.2.43", info.ip)
        self.assertEqual("X_FORWARDED_FOR", info.source)
        self.assertEqual("fe80::1%eth0", info.peer_ip)

        # A suffix that is not a valid port is not stripped, in the unbracketed branch
        # exactly as in the bracket branch, and a bracketed IPv4 address is rejected: the
        # hop stays unparsed and cuts the chain (see test_23m). A zone is only dropped
        # from a non-empty zone of an IPv6 address.
        for bad in ("10.0.0.1:junk", "10.0.0.1:", "10.0.0.1:99999999", "10.0.0.1:65536", "10.0.0.1:99999",
                    "10.0.0.1:\u00b2", "10.0.0.1:000080", "10.0.0.1:" + "9" * 4301, "[" + v6_client + "]:junk",
                    "[" + v6_client + "]:99999", "[" + v6_client + "]:" + "9" * 4301, "[10.0.0.1]",
                    "[10.0.0.1]:80", "fe80::1%", "10.0.0.1%eth0", "%eth0"):
            with self.subTest(xff=bad[:30]):
                r = ClientIpRequestMock(remote_addr="10.199.1.18", access_route=[bad])
                info = get_client_ip_info(r, proxy_settings)
                self.assertEqual("10.199.1.18", info.ip)
                self.assertEqual("REMOTE_ADDR_UNMAPPED", info.source)

    def test_23k_bare_proxy_entry_maps_ipv6_clients(self):
        # "172.16.0.1" is documented as "the proxy may mask as any arbitrary client IP" -
        # which includes IPv6 clients. A bare IPv4 entry therefore expands to both address
        # families, otherwise an IPv6 client behind it is reported as the proxy itself.
        r = ClientIpRequestMock(remote_addr="172.16.0.1", access_route=["2001:db8::1"])
        self.assertEqual("2001:db8::1", get_client_ip(r, "172.16.0.1"))
        # ... and an IPv4 client keeps being mapped by the same entry.
        r = ClientIpRequestMock(remote_addr="172.16.0.1", access_route=["192.0.2.7"])
        self.assertEqual("192.0.2.7", get_client_ip(r, "172.16.0.1"))
        # A bare IPv6 entry maps clients of either family.
        r = ClientIpRequestMock(remote_addr="2001:db8::1", access_route=["2001:db8:ffff::1"])
        self.assertEqual("2001:db8:ffff::1", get_client_ip(r, "2001:db8::1"))
        # ... including IPv4 clients: the entry's own family does not restrict the mapped family.
        r = ClientIpRequestMock(remote_addr="2001:db8::1", access_route=["192.0.2.7"])
        self.assertEqual("192.0.2.7", get_client_ip(r, "2001:db8::1"))

    def test_23l_mapped_ipv6_peer_matches_an_ipv4_proxy_entry(self):
        # On a dual-stack socket an IPv4 connection is reported with an IPv4-mapped IPv6
        # peer address ("::ffff:10.0.0.1"). Both spellings match the same proxy entries. The
        # peer IP keeps the reported spelling, the client IP is the IPv4 address.
        mapped_peer = ClientIpRequestMock(remote_addr="::ffff:10.0.0.1", access_route=["192.0.2.43"])
        info = get_client_ip_info(mapped_peer, "10.0.0.1")
        self.assertEqual("192.0.2.43", info.ip)
        self.assertEqual("X_FORWARDED_FOR", info.source)
        self.assertEqual("::ffff:10.0.0.1", info.peer_ip)
        # A mapped hop is the IPv4 address as the effective address
        r = ClientIpRequestMock(remote_addr="::ffff:10.0.0.1", access_route=["::ffff:192.0.2.9"])
        info = get_client_ip_info(r, "10.0.0.1 > 0.0.0.0/0")
        self.assertEqual("192.0.2.9", info.ip)
        self.assertEqual("X_FORWARDED_FOR", info.source)
        # ... and IPv4 policy entries match it, included and excluded
        self.assertTupleEqual((True, True), check_ip_in_policy(info.ip, ["192.0.2.0/24", "!192.0.2.9"]))
        # Entries in the mapped form match mapped and IPv4 peers alike
        for remote_addr, proxy_settings in (
            ("::ffff:10.0.0.1", "::ffff:10.0.0.1"),
            ("::ffff:10.0.0.1", "::ffff:10.0.0.0/120"),
            ("10.0.0.1", "::ffff:10.0.0.1"),
            ("10.0.0.1", "::ffff:10.0.0.0/120"),
        ):
            with self.subTest(remote_addr=remote_addr, proxy_settings=proxy_settings):
                r = ClientIpRequestMock(remote_addr=remote_addr, access_route=["192.0.2.43"])
                info = get_client_ip_info(r, proxy_settings)
                self.assertEqual("192.0.2.43", info.ip)
                self.assertEqual("X_FORWARDED_FOR", info.source)
        # Other IPv6 networks match literally: they contain a mapped address, but not its IPv4 spelling
        for proxy_settings in ("::/0 > 0.0.0.0/0", "::/64 > 0.0.0.0/0", "::ffff:10.0.0.1/64 > 0.0.0.0/0"):
            with self.subTest(proxy_settings=proxy_settings):
                info = get_client_ip_info(mapped_peer, proxy_settings)
                self.assertEqual("192.0.2.43", info.ip)
                self.assertEqual("X_FORWARDED_FOR", info.source)
                r = ClientIpRequestMock(access_route=["192.0.2.43"])
                info = get_client_ip_info(r, proxy_settings)
                self.assertEqual("10.0.0.1", info.ip)
                self.assertEqual("REMOTE_ADDR_UNMAPPED", info.source)
        # An IPv4 peer is no proxy of an IPv6 entry
        r = ClientIpRequestMock(remote_addr="203.0.113.5", access_route=["2001:db8::5"])
        info = get_client_ip_info(r, "::/0 > 2001:db8::/32")
        self.assertEqual("203.0.113.5", info.ip)
        self.assertEqual("REMOTE_ADDR_UNMAPPED", info.source)
        # An IPv4 hop is no client of an IPv6 target, its mapped spelling is. The client IP is
        # then the IPv4 address.
        r = ClientIpRequestMock(access_route=["198.51.100.7"])
        info = get_client_ip_info(r, "10.0.0.1 > ::/0")
        self.assertEqual("10.0.0.1", info.ip)
        self.assertEqual("REMOTE_ADDR_UNMAPPED", info.source)
        r = ClientIpRequestMock(access_route=["::ffff:198.51.100.7"])
        info = get_client_ip_info(r, "10.0.0.1 > ::/0")
        self.assertEqual("198.51.100.7", info.ip)
        self.assertEqual("X_FORWARDED_FOR", info.source)

    def test_23o_a_mapped_peer_is_its_ipv4_address_with_and_without_an_override(self):
        r = ClientIpRequestMock(remote_addr="::ffff:10.0.0.1", access_route=["192.0.2.43"])
        for proxy_settings, source in (("", "REMOTE_ADDR"), ("172.16.0.1", "REMOTE_ADDR_UNMAPPED")):
            with self.subTest(proxy_settings=proxy_settings):
                info = get_client_ip_info(r, proxy_settings)
                self.assertEqual("10.0.0.1", info.ip)
                self.assertEqual(source, info.source)
                self.assertEqual("::ffff:10.0.0.1", info.peer_ip)
                self.assertEqual("::ffff:10.0.0.1", info.chain[0].ip)

    def test_23p_a_scoped_peer_gets_the_same_client_ip_with_and_without_an_override(self):
        # The client IP of a link-local peer is read without its zone, so client-restricted policies can match it.
        # The peer IP keeps the address as the operating system reported it.
        r = ClientIpRequestMock(remote_addr="fe80::1%eth0", access_route=["192.0.2.43"])
        for proxy_settings, source in (("", "REMOTE_ADDR"), ("172.16.0.1", "REMOTE_ADDR_UNMAPPED")):
            with self.subTest(proxy_settings=proxy_settings):
                info = get_client_ip_info(r, proxy_settings)
                self.assertEqual("fe80::1", info.ip)
                self.assertEqual(source, info.source)
                self.assertEqual("fe80::1%eth0", info.peer_ip)
                self.assertTupleEqual((True, False), check_ip_in_policy(info.ip, ["fe80::/10"]))
        # Without an override, a peer that is not an address and an empty peer are kept as they are.
        for remote_addr in ("not-an-ip", ""):
            with self.subTest(remote_addr=remote_addr):
                info = get_client_ip_info(ClientIpRequestMock(remote_addr=remote_addr, access_route=[remote_addr]), "")
                self.assertEqual(remote_addr, info.ip)
                self.assertEqual(remote_addr, info.peer_ip)

    def test_23q_an_undetermined_client_ip_is_logged_as_a_warning(self):
        # With an override, a path that does not start with an address gives no client IP, which is logged as a
        # warning naming the connection address and the first address of the path.
        for remote_addr, access_route, first_hop in (("", ["192.0.2.43", "unknown"], "'unknown'"),
                                                     ("", [""], "None"),
                                                     ("not-an-ip", ["192.0.2.43"], "'not-an-ip'")):
            with self.subTest(remote_addr=remote_addr, access_route=access_route):
                r = ClientIpRequestMock(remote_addr=remote_addr, access_route=access_route)
                with self.assertLogs("privacyidea.lib.utils", level="WARNING") as logs:
                    info = get_client_ip_info(r, "10.0.0.1")
                self.assertIsNone(info.ip)
                self.assertEqual(1, len(logs.output))
                self.assertIn("Could not determine the client IP", logs.output[0])
                self.assertIn(f"the first address of the path is {first_hop}", logs.output[0])
        # A hop that cannot be read further along the path, or a request without an override, logs no warning.
        for remote_addr, access_route, proxy_settings in (("10.0.0.1", ["192.0.2.43", "unknown"], "10.0.0.1"),
                                                          ("", ["unknown"], "")):
            with self.subTest(remote_addr=remote_addr, proxy_settings=proxy_settings):
                r = ClientIpRequestMock(remote_addr=remote_addr, access_route=access_route)
                with self.assertNoLogs("privacyidea.lib.utils", level="WARNING"):
                    get_client_ip_info(r, proxy_settings)

    def test_23m_unparseable_hop_cuts_the_chain_instead_of_shifting_it(self):
        # An unparseable hop ends the chain at its position. The hops behind it keep their
        # positions, so none of them is compared with the network configured for the
        # unparseable hop's position. They stay recorded, but unmapped.
        # Origin-first, as in the header: the origin "8.8.8.8" claims it passed a proxy
        # whose XFF hop is unparseable, which in turn sits in front of our trusted proxy.
        r = ClientIpRequestMock(access_route=["8.8.8.8", "not-an-ip", "172.16.0.5"])
        # The third network of the path below, 8.0.0.0/8, is the one for the position of
        # "not-an-ip", and it contains 8.8.8.8. The chain ends at "not-an-ip", so the request
        # did not pass the third hop and the peer itself is the client.
        with self.assertLogs("privacyidea.lib.utils", level="DEBUG") as logs:
            info = get_client_ip_info(r, "10.0.0.1 > 0.0.0.0/0 > 8.0.0.0/8")
        self.assertEqual("10.0.0.1", info.ip)
        self.assertEqual("REMOTE_ADDR_UNMAPPED", info.source)
        # The cut is logged at debug level, as the hop is client-controlled. The logged hop
        # is capped at MAX_IP_CHAIN_HOP_LENGTH and must not be echoed into the log in full.
        cut_logs = [line for line in logs.output if "Cutting the client IP chain" in line]
        self.assertEqual(1, len(cut_logs))
        self.assertIn("'not-an-ip'", cut_logs[0])
        long_hop = "A" * (MAX_IP_CHAIN_HOP_LENGTH + 30)
        with self.assertLogs("privacyidea.lib.utils", level="DEBUG") as logs:
            get_client_ip_info(ClientIpRequestMock(access_route=[long_hop]), "10.0.0.1 > 0.0.0.0/0")
        cut_logs = [line for line in logs.output if "Cutting the client IP chain" in line]
        self.assertEqual(1, len(cut_logs))
        self.assertIn(repr("A" * MAX_IP_CHAIN_HOP_LENGTH), cut_logs[0])
        self.assertNotIn(repr(long_hop), cut_logs[0])
        # The whole chain, including the unparseable hop, stays in the forensic record.
        self.assertEqual(["10.0.0.1", "172.16.0.5", "not-an-ip", "8.8.8.8"], [hop.ip for hop in info.chain])
        # A path that ends within the cut prefix still admits the hops before the cut.
        info = get_client_ip_info(r, "10.0.0.1 > 0.0.0.0/0")
        self.assertEqual("172.16.0.5", info.ip)
        self.assertEqual("X_FORWARDED_FOR", info.source)
        # ... and get_client_ip, which reduces get_client_ip_info, cuts the same way.
        self.assertEqual("10.0.0.1", get_client_ip(r, "10.0.0.1 > 0.0.0.0/0 > 8.0.0.0/8"))

    def test_23n_a_non_string_client_parameter_is_not_an_ip_hop(self):
        # The ``client`` parameter is untyped request data: a JSON body can carry it as a number or a
        # boolean. Neither is an address spelling any proxy writes, so neither is a hop: the parameter is
        # skipped, both with and without an override configured, and the request is served as if it had
        # not been sent.
        for client_param in (123, 2130706433, True, 1.5, None, ["10.0.0.1"], {"client": "10.0.0.1"}, ""):
            with self.subTest(client_param=client_param):
                r = ClientIpRequestMock(access_route=["10.0.0.1"], blueprint="ttype_blueprint",
                                        all_data={"client": client_param})
                # Without an override, the request must not raise, and the peer is the client.
                info = get_client_ip_info(r, "")
                self.assertEqual("10.0.0.1", info.ip)
                self.assertEqual("REMOTE_ADDR", info.source)
                self.assertNotIn("CLIENT_PARAM", [hop.source for hop in info.chain])
                # With an override that the peer satisfies but no XFF header to map, the peer is
                # the client, this time explicitly "we do not map" rather than unconfigured.
                info = get_client_ip_info(r, "10.0.0.1 > 0.0.0.0/0")
                self.assertEqual("10.0.0.1", info.ip)
                self.assertEqual("REMOTE_ADDR_UNMAPPED", info.source)
                self.assertNotIn("CLIENT_PARAM", [hop.source for hop in info.chain])

    def test_23r_remote_user_header_trusted_only_from_a_listed_proxy(self):
        # The header is honoured only from a peer in PI_REMOTE_USER_HEADER_PROXIES. The setting is a list of
        # addresses and networks, or a string with the entries separated by commas.
        request = RemoteUserRequestMock(remote_addr="10.0.0.1")
        for proxies in ("10.0.0.1", "192.0.2.7, 10.0.0.0/24", ["10.0.0.1"], ("192.0.2.7", "10.0.0.0/8")):
            with self.subTest(proxies=proxies):
                self.assertEqual("cornelius", resolve_remote_user_from_header(request, "X-Forwarded-User", proxies))
        # A peer that is not in the list cannot pass a user. Any client can send the header, so the ignored header
        # is only logged at debug level.
        request = RemoteUserRequestMock(remote_addr="203.0.113.9")
        for proxies in ("10.0.0.1", ["10.0.0.0/24", "192.0.2.0/24"]):
            with self.subTest(proxies=proxies):
                with self.assertLogs("privacyidea.lib.utils", level="DEBUG") as logs:
                    self.assertIsNone(resolve_remote_user_from_header(request, "X-Forwarded-User", proxies))
                header_records = [record for record in logs.records if "remote user header" in record.getMessage()]
                self.assertEqual(["DEBUG"], [record.levelname for record in header_records])

    def test_23s_remote_user_header_never_overrides_the_web_server(self):
        # An upstream web server (Apache mod_wsgi, nginx with uWSGI) authenticated the request and
        # set REMOTE_USER: a request header does not override it.
        request = RemoteUserRequestMock(remote_user="admin")
        self.assertIsNone(resolve_remote_user_from_header(request, "X-Forwarded-User", "10.0.0.1"))
        # Without a header name or without proxies, the header is off.
        request = RemoteUserRequestMock()
        for header_name, proxies in (("", "10.0.0.1"), (None, "10.0.0.1"), ("X-Forwarded-User", ""),
                                     ("X-Forwarded-User", None), ("X-Forwarded-User", [])):
            with self.subTest(header_name=header_name, proxies=proxies):
                self.assertIsNone(resolve_remote_user_from_header(request, header_name, proxies))

    def test_23t_remote_user_header_edge_cases(self):
        # No header or an empty header value is no user name.
        for headers in ({}, {"X-Forwarded-User": ""}):
            with self.subTest(headers=headers):
                request = RemoteUserRequestMock(headers=headers)
                self.assertIsNone(resolve_remote_user_from_header(request, "X-Forwarded-User", "10.0.0.1"))
        # A request without a peer address, for example from a Unix socket, cannot be checked against the list.
        # The warning names the reason.
        for remote_addr in ("", None):
            with self.subTest(remote_addr=remote_addr):
                request = RemoteUserRequestMock(remote_addr=remote_addr)
                with self.assertLogs("privacyidea.lib.utils", level="WARNING") as logs:
                    self.assertIsNone(resolve_remote_user_from_header(request, "X-Forwarded-User", "10.0.0.1"))
                self.assertEqual(1, len(logs.output))
                self.assertIn("the request has no peer address", logs.output[0])
        # A peer address that is not an IP address does not raise.
        request = RemoteUserRequestMock(remote_addr="not-an-ip-address")
        with self.assertLogs("privacyidea.lib.utils", level="WARNING") as logs:
            self.assertIsNone(resolve_remote_user_from_header(request, "X-Forwarded-User", "10.0.0.1"))
        self.assertIn("is not an IP address", logs.output[0])
        # A malformed proxy setting does not raise, and the header is ignored.
        request = RemoteUserRequestMock(remote_addr="10.0.0.1")
        with self.assertLogs("privacyidea.lib.utils", level="ERROR"):
            self.assertIsNone(resolve_remote_user_from_header(request, "X-Forwarded-User", "10.0.0.1, no-ip"))
        # An IPv6 proxy list matches an IPv6 peer, and an IPv4 list does not.
        request = RemoteUserRequestMock(remote_addr="2001:db8::1")
        self.assertEqual("cornelius", resolve_remote_user_from_header(request, "X-Forwarded-User", "2001:db8::/32"))
        self.assertIsNone(resolve_remote_user_from_header(request, "X-Forwarded-User", "10.0.0.0/8"))

    def test_23u_remote_user_header_reads_the_peer_as_the_client_ip_check_does(self):
        # The peer is read and matched as for X-Forwarded-For: an IPv4 address and its IPv4-mapped IPv6
        # form are the same proxy, in the peer and in the entry, and a link-local peer matches without its zone.
        for peer, proxies, trusted in (
                ("::ffff:10.0.0.1", "::ffff:10.0.0.1", True),
                ("10.0.0.1", "::ffff:10.0.0.1", True),
                ("::ffff:10.0.0.1", "10.0.0.1", True),
                ("::ffff:10.0.0.1", "::/0", True),
                ("fe80::1%eth0", "fe80::/10", True),
                ("10.0.0.1", "::/0", False),
                ("fe80::1%eth0", "10.0.0.0/8", False),
        ):
            with self.subTest(peer=peer, proxies=proxies):
                request = RemoteUserRequestMock(remote_addr=peer, access_route=["192.0.2.43"])
                # The same entry as the first network of an OverrideAuthorizationClient path gives the same result.
                client_ip_source = get_client_ip_info(request, f"{proxies} > 0.0.0.0/0").source
                self.assertEqual(trusted, client_ip_source == "X_FORWARDED_FOR")
                self.assertEqual("cornelius" if trusted else None,
                                 resolve_remote_user_from_header(request, "X-Forwarded-User", proxies))

    def test_23v_remote_user_header_proxies_setting(self):
        privacyidea_utils._parse_remote_user_header_proxies.cache_clear()
        # The setting is a list, or a string with the entries separated by commas or whitespace. Empty
        # entries are ignored.
        for proxies in (" 10.0.0.1 , 192.0.2.0/24, ", "10.0.0.1 192.0.2.0/24", "10.0.0.1,\n192.0.2.0/24"):
            with self.subTest(proxies=proxies):
                self.assertEqual((IPNetwork("10.0.0.1/32"), IPNetwork("192.0.2.0/24")),
                                 get_remote_user_header_proxies(proxies))
        self.assertEqual((IPNetwork("10.0.0.1/32"), IPNetwork("2001:db8::/32")),
                         get_remote_user_header_proxies(["10.0.0.1", "2001:db8::/32"]))
        for empty in (None, "", [], ()):
            with self.subTest(empty=empty):
                self.assertEqual((), get_remote_user_header_proxies(empty))
        # If an entry is not an IP address or network, the whole setting is not used. The error is logged
        # once for each value of the setting and not again for each request.
        for malformed in ("10.0.0.1, not-a-network", ["10.0.0.1", "fe80::1%eth0"], 10):
            with self.subTest(malformed=malformed):
                with self.assertLogs("privacyidea.lib.utils", level="ERROR") as logs:
                    self.assertEqual((), get_remote_user_header_proxies(malformed))
                    self.assertEqual((), get_remote_user_header_proxies(malformed))
                self.assertEqual(1, len(logs.output))
                self.assertIn("is not an IP address or network", logs.output[0])

    def test_24_sanity_name_check(self):
        self.assertTrue(sanity_name_check('Hello_World'))
        with self.assertRaisesRegex(Exception, "non conformant characters in the name"):
            sanity_name_check('Hello World!')
        self.assertTrue(sanity_name_check('Hello World', name_exp='^[A-Za-z\\ ]+$'))
        with self.assertRaisesRegex(Exception, "non conformant characters in the name"):
            sanity_name_check('Hello_World', name_exp='^[A-Za-z]+$')

    def test_25_encodings(self):
        u = 'Hello Wörld'
        b = b'Hello World'
        self.assertEqual(to_utf8(None), None)
        self.assertEqual(to_utf8(u), u.encode('utf8'))
        self.assertEqual(to_utf8(b), b)

        self.assertEqual(to_unicode(u), u)
        self.assertEqual(to_unicode(b), b.decode('utf8'))
        self.assertEqual(to_unicode(None), None)
        self.assertEqual(to_unicode(10), 10)

        self.assertEqual(to_bytes(u), u.encode('utf8'))
        self.assertEqual(to_bytes(b), b)
        self.assertEqual(to_bytes(10), 10)

        self.assertEqual(to_byte_string(u), u.encode('utf8'))
        self.assertEqual(to_byte_string(b), b)
        self.assertEqual(to_byte_string(10), b'10')

    def test_26_conversions(self):
        self.assertEqual(hexlify_and_unicode('Hallo'), '48616c6c6f')
        self.assertEqual(hexlify_and_unicode(b'Hallo'), '48616c6c6f')
        self.assertEqual(hexlify_and_unicode(b'\x00\x01\x02\xab'), '000102ab')

        self.assertEqual(b32encode_and_unicode('Hallo'), 'JBQWY3DP')
        self.assertEqual(b32encode_and_unicode(b'Hallo'), 'JBQWY3DP')
        self.assertEqual(b32encode_and_unicode(b'\x00\x01\x02\xab'), 'AAAQFKY=')

        self.assertEqual(b64encode_and_unicode('Hallo'), 'SGFsbG8=')
        self.assertEqual(b64encode_and_unicode(b'Hallo'), 'SGFsbG8=')
        self.assertEqual(b64encode_and_unicode(b'\x00\x01\x02\xab'), 'AAECqw==')

        self.assertEqual(urlsafe_b64encode_and_unicode('Hallo'), 'SGFsbG8=')
        self.assertEqual(urlsafe_b64encode_and_unicode(b'Hallo'), 'SGFsbG8=')
        self.assertEqual(urlsafe_b64encode_and_unicode(b'\x00\x01\x02\xab'), 'AAECqw==')
        self.assertEqual(urlsafe_b64encode_and_unicode(b'\xfa\xfb\xfc\xfd\xfe\xff'),
                         '-vv8_f7_')

    def test_27_images(self):
        # Probably more of a dummy test now but the pre-generated image comparison kept on failing
        hallo_qr_png = segno.make_qr('Hallo').png_data_uri(scale=10)
        self.assertEqual(create_img('Hallo'), hallo_qr_png)

    def test_28_yubikey_utils(self):
        self.assertEqual(modhex_encode(b'\x47'), 'fi')
        self.assertEqual(modhex_encode(b'\xba\xad\xf0\x0d'), 'nlltvcct')
        self.assertEqual(modhex_encode(binascii.unhexlify('0123456789abcdef')),
                         'cbdefghijklnrtuv')
        self.assertEqual(modhex_encode('Hallo'), 'fjhbhrhrhv')
        # and the other way around
        self.assertEqual(modhex_decode('fi'), b'\x47')
        self.assertEqual(modhex_decode('nlltvcct'), b'\xba\xad\xf0\x0d')
        self.assertEqual(modhex_decode('cbdefghijklnrtuv'),
                         binascii.unhexlify('0123456789abcdef'))
        self.assertEqual(modhex_decode('fjhbhrhrhv'), b'Hallo')
        # fail with invalid modhex
        self.assertRaises((binascii.Error, TypeError), modhex_decode, 'nlltvcc')

        # now test the crc function
        self.assertEqual(checksum(b'\x01\x02\x03\x04'), 0xc66e)
        self.assertEqual(checksum(b'\x01\x02\x03\x04\x919'), 0xf0b8)

    def test_29_check_ip(self):
        found, excluded = check_ip_in_policy("10.0.1.2", ["10.0.1.0/24", "1.1.1.1"])
        self.assertTrue(found)
        self.assertFalse(excluded)

        found, excluded = check_ip_in_policy("10.0.1.2", ["10.0.1.0/24", "!10.0.1.2"])
        self.assertTrue(excluded)
        self.assertTrue(found)

        # run a test for empty condition
        found, excluded = check_ip_in_policy("10.0.1.2", ["10.0.1.0/24", "!10.0.1.2", '', None])
        self.assertTrue(excluded)
        self.assertTrue(found)

        # An IPv4 address and its IPv4-mapped form match the same entries, included and excluded
        self.assertTupleEqual((True, False), check_ip_in_policy("::ffff:192.0.2.12", ["192.0.2.0/24"]))
        self.assertTupleEqual((True, True), check_ip_in_policy("::ffff:192.0.2.12", ["192.0.2.0/24", "!192.0.2.12"]))
        self.assertTupleEqual((True, True), check_ip_in_policy("::ffff:192.0.2.12", ["::/0", "-192.0.2.12"]))
        self.assertTupleEqual((True, True),
                              check_ip_in_policy("192.0.2.12", ["::ffff:192.0.2.0/120", "!::ffff:192.0.2.12"]))
        self.assertTupleEqual((False, False), check_ip_in_policy("::ffff:198.51.100.1", ["192.0.2.0/24"]))
        self.assertTupleEqual((False, False), check_ip_in_policy("2001:db8::1", ["192.0.2.0/24", "!0.0.0.0/0"]))
        # Other IPv6 networks match literally: ::/0 contains the mapped spelling only
        self.assertTupleEqual((False, False), check_ip_in_policy("192.0.2.12", ["::/0"]))
        self.assertTupleEqual((True, False), check_ip_in_policy("::ffff:192.0.2.12", ["::/0"]))

        # Without entries the client IP is not parsed, so a peer netaddr rejects does not fail a policy
        # without a client restriction
        self.assertTupleEqual((False, False), check_ip_in_policy("fe80::1%eth0", []))
        self.assertTupleEqual((False, False), check_ip_in_policy("fe80::1%eth0", ["", None]))
        with self.assertRaises(AddrFormatError):
            check_ip_in_policy("fe80::1%eth0", ["10.0.0.0/8"])

    def test_30_split_pin_pass(self):
        pin, otp = split_pin_pass("test1234", 4, True)
        self.assertEqual(pin, "test")
        self.assertEqual(otp, "1234")
        pin, otp = split_pin_pass("12345678hallo", 8, False)
        self.assertEqual(pin, "hallo")
        self.assertEqual(otp, "12345678")

    def test_31_create_tag_dict(self):
        class UserAgentMock:
            string = "<b>hello world</b>"
            browser = "browser"

        class RequestMock:
            user_agent = UserAgentMock()
            path = "/validate/check"
            # A spoofed Host header must never end up in the {url} tag (CWE-640).
            url_root = "http://attacker.example/"

        class PluginUserAgentMock:
            string = "privacyidea-keycloak/1.2.3"
            browser = None

        class PluginRequestMock:
            user_agent = PluginUserAgentMock()
            path = "/validate/check"
            url_root = "http://pi.example.com/"

        recipient = {"givenname": "<b>Sömeone</b>"}
        dict1 = create_tag_dict(request=RequestMock(), recipient=recipient)
        self.assertEqual(dict1["ua_string"], "<b>hello world</b>")
        self.assertEqual(dict1["action"], "/validate/check")
        self.assertEqual(dict1["recipient_givenname"], "<b>Sömeone</b>")
        dict2 = create_tag_dict(request=RequestMock(), recipient=recipient, escape_html=True)
        self.assertEqual(dict2["ua_string"], "&lt;b&gt;hello world&lt;/b&gt;")
        self.assertEqual(dict2["action"], "/validate/check")
        self.assertEqual(dict2["recipient_givenname"], "&lt;b&gt;Sömeone&lt;/b&gt;")

        # The {url} tag is built only from the trusted PI_BASE_URL, never the request
        # Host header. Unconfigured -> empty (not the spoofed request host).
        self.app.config.pop("PI_BASE_URL", None)
        self.assertEqual(create_tag_dict(request=RequestMock())["url"], "")
        self.app.config["PI_BASE_URL"] = "https://pi.example.com"
        try:
            self.assertEqual(create_tag_dict(request=RequestMock())["url"], "https://pi.example.com")
        finally:
            self.app.config.pop("PI_BASE_URL", None)

        # The name of the client application is taken from the user agent
        plugin_tags = create_tag_dict(request=PluginRequestMock())
        self.assertEqual(plugin_tags["ua_browser"], "privacyidea-keycloak")
        self.assertEqual(plugin_tags["ua_string"], "privacyidea-keycloak/1.2.3")
        # Without a request there is no client application
        self.assertEqual(create_tag_dict()["ua_browser"], "")

        # {now} and {current_time} render the current timestamp and honor an offset
        tags_now = create_tag_dict()
        self.assertIn("now", tags_now)
        self.assertIn("current_time", tags_now)
        self.assertEqual(tags_now["now"], tags_now["current_time"])
        self.assertIn(str(datetime.now().year), tags_now["now"])
        # A one hour offset must move the rendered timestamp roughly one hour ahead
        base = datetime.strptime(create_tag_dict()["now"], AUTH_DATE_FORMAT)
        offset = datetime.strptime(
            create_tag_dict(time_offset=timedelta(hours=1))["now"], AUTH_DATE_FORMAT)
        self.assertAlmostEqual((offset - base).total_seconds(), 3600, delta=5)

    def test_31a_get_useragent_name(self):
        class RequestMock:
            def __init__(self, useragent):
                self.user_agent = UserAgent(useragent)

        # A plugin, the app and a script send their own name
        self.assertEqual("privacyidea-keycloak", get_useragent_name(RequestMock("privacyidea-keycloak/1.2.3")))
        self.assertEqual("privacyIDEA-Authenticator", get_useragent_name(RequestMock("privacyIDEA-Authenticator/4.5")))
        self.assertEqual("PAM", get_useragent_name(RequestMock("PAM/1.1.0")))
        # Browsers all report Mozilla, the complete user agent is available as {ua_string}
        chrome = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/120.0.0.0 Safari/537.36")
        self.assertEqual("Mozilla", get_useragent_name(RequestMock(chrome)))
        self.assertEqual("Mozilla", get_useragent_name(RequestMock("Mozilla/5.0 (Windows NT 10.0; rv:121.0) "
                                                                  "Gecko/20100101 Firefox/121.0")))
        # No user agent and no request at all
        self.assertEqual("", get_useragent_name(RequestMock("")))
        self.assertEqual("", get_useragent_name(None))

    def test_32_allowed_serial_numbers(self):
        self.assertTrue(check_serial_valid("TOTP12345"))
        # Blank is not allowed
        self.assertRaises(Exception, check_serial_valid, "TOTP 12345")

        # Minus and underscore is allowed
        self.assertTrue(check_serial_valid("spass-123"))
        self.assertTrue(check_serial_valid("spass_123"))
        # Slash and backslash is not allowed
        self.assertRaises(Exception, check_serial_valid, "spass/123")
        self.assertRaises(Exception, check_serial_valid, "spass\\123")

        # an empty serial is not allowed
        self.assertRaises(Exception, check_serial_valid, "")

    def test_33_determine_logged_in_user(self):
        (role, user, realm, adminuser, adminrealm) = determine_logged_in_userparams({"role": "user",
                                                                                     "username": "hans",
                                                                                     "realm": "realm1"}, {})

        self.assertEqual(role, "user")
        self.assertEqual(user, "hans")
        self.assertEqual(realm, "realm1")
        self.assertEqual(adminuser, None)
        self.assertEqual(adminrealm, None)

        (role, user, realm, adminuser, adminrealm) = determine_logged_in_userparams({"role": "admin",
                                                                                     "username": "hans",
                                                                                     "realm": "realm1"},
                                                                                    {"user": "peter",
                                                                                     "realm": "domain"})

        self.assertEqual(role, "admin")
        self.assertEqual(user, "peter")
        self.assertEqual(realm, "domain")
        self.assertEqual(adminuser, "hans")
        self.assertEqual(adminrealm, "realm1")

        self.assertRaises(PolicyError, determine_logged_in_userparams,
                          {"role": "marshal",
                           "username": "Wyatt Earp",
                           "realm": "Wild West"},
                          {"user": "Dave Rudabaugh",
                           "realm": "Dodge City"})

    def test_34_to_list(self):
        # Simple string
        self.assertEqual(["Hallo"], to_list("Hallo"))
        # check for a list
        r = to_list(["Hallo", "Du", "da"])
        self.assertIsInstance(r, list)
        self.assertEqual(3, len(r))
        # Check for a set
        r = to_list({"Hallo", "Du", "da"})
        self.assertIsInstance(r, list)
        self.assertEqual(3, len(r))

    def test_35_parse_string_to_dict(self):
        # We can have as many whitespaces
        d = parse_string_to_dict(" :key1: v1 v2  v3:key2: v4 v5 ")
        self.assertIn("key1", d)
        self.assertIn("key2", d)
        self.assertEqual(d.get("key1"), ["v1", "v2", "v3"])
        self.assertEqual(d.get("key2"), ["v4", "v5"])

        d = parse_string_to_dict(" :key1: v1 v2  *:*: v4 v5 ")
        self.assertIn("key1", d)
        self.assertIn("*", d)
        self.assertEqual(d.get("key1"), ["v1", "v2", "*"])
        self.assertEqual(d.get("*"), ["v4", "v5"])

        # we can have no whitespaces
        d = parse_string_to_dict(":key1:v1 v2 v3 :key2:v4 v5")
        self.assertIn("key1", d)
        self.assertIn("key2", d)
        self.assertEqual(d.get("key1"), ["v1", "v2", "v3"])
        self.assertEqual(d.get("key2"), ["v4", "v5"])

        # side effect: we can skip the leading colon
        d = parse_string_to_dict("key1:v1 v2 v3 :key2:v4 v5")
        self.assertIn("key1", d)
        self.assertIn("key2", d)
        self.assertEqual(d.get("key1"), ["v1", "v2", "v3"])
        self.assertEqual(d.get("key2"), ["v4", "v5"])

        # errors
        d = parse_string_to_dict("key1:v1 v2 v3 :key2::v4 v5")
        self.assertIn("key1", d)
        self.assertIn("key2", d)
        self.assertEqual(d.get("key1"), ["v1", "v2", "v3"])
        self.assertEqual(d.get("key2"), ["v4", "v5"])

        d = parse_string_to_dict(":key1:v1 v2 v3 :key2: ::key3: v5")
        self.assertIn("key1", d)
        self.assertIn("key2", d)
        self.assertIn("key3", d)
        self.assertEqual(d.get("key1"), ["v1", "v2", "v3"])
        self.assertEqual(d.get("key2"), [])
        self.assertEqual(d.get("key3"), ["v5"])

    def test_37_useragent_split(self):
        user_agents = [
            ("privacyidea-cp", "privacyidea-cp", None, None),
            ("privacyidea-cp/2.0", "privacyidea-cp", "2.0", None),
            ("Mozilla/5.0 (Windows NT 6.1; Win64; x64; rv:47.0) Gecko/20100101 "
             "Firefox/47.0", "Mozilla", "5.0",
             "(Windows NT 6.1; Win64; x64; rv:47.0) Gecko/20100101 Firefox/47.0"),
            ("privacyIDEA-Keycloak", "privacyIDEA-Keycloak", None, None),
            ("privacyIDEA-Keycloak/20 java/8", "privacyIDEA-Keycloak", "20", "java/8"),
            ("PrivacyIDEA-ADFS", "PrivacyIDEA-ADFS", None, None),
            ("simpleSAMLphp", "simpleSAMLphp", None, None),
            ("simpleSAMLphp/1.2.3", "simpleSAMLphp", "1.2.3", None),
            ("ownCloud", "ownCloud", None, None),
            ("privacyIDEA-PAM", "privacyIDEA-PAM", None, None),
            ("privacyIDEA-Shibboleth", "privacyIDEA-Shibboleth", None, None),
            ("privacyIDEA-LDAP-Proxy", "privacyIDEA-LDAP-Proxy", None, None),
            ("privacyIDEA-LDAP-Proxy/10", "privacyIDEA-LDAP-Proxy", "10", None),
            # matching fails completely
            ("#test", "", None, None),
            # matching fails after first dot
            ("1.2.3", "1", None, None),
            # matching stops after missing version
            ("SomePlugin/ Some Comment", "SomePlugin", None, None),
            # no user-agent string given
            ("", "", None, None),
            (None, "", None, None)
        ]

        for val in user_agents:
            res = get_plugin_info_from_useragent(val[0])
            self.assertEqual(res, val[1:], res)

    def test_38_redacted_email(self):
        self.assertEqual("ex********@t****.com", redacted_email("example.mail@test.com"))
        self.assertEqual("ex********@t****.com", redacted_email("example.mail@test.sub.com"))
        self.assertEqual("sh********@t****.co", redacted_email("short@t.co"))
        self.assertEqual("a*********@b****.c", redacted_email("a@b.c"))
        self.assertEqual("**********@b****.c", redacted_email("@b.c"))
        self.assertEqual("ex********@*****.***", redacted_email("example@test"))
        self.assertEqual("**********@*****.***", redacted_email("invalid-email"))

    def test_39_redacted_phone_number(self):
        self.assertEqual("****-******78", redacted_phone_number("012345678"))
        self.assertEqual("****-******89", redacted_phone_number("01234567890123456789"))
        self.assertEqual("****-******01", redacted_phone_number("01"))
        self.assertEqual("****-********", redacted_phone_number(""))

    def test_40_reload_db(self):
        loaded = "1791456789.123456"
        # Nothing loaded yet, or no timestamp in the database
        self.assertTrue(reload_db(None, Config(PRIVACYIDEA_TIMESTAMP, loaded)))
        self.assertTrue(reload_db(loaded, None))
        # The database timestamp is the one read with the loaded configuration
        self.assertFalse(reload_db(loaded, Config(PRIVACYIDEA_TIMESTAMP, loaded)))
        # A later change, also within the same second
        self.assertTrue(reload_db(loaded, Config(PRIVACYIDEA_TIMESTAMP, "1791456789.523456")))
        # A change written by a node whose clock is behind
        self.assertTrue(reload_db(loaded, Config(PRIVACYIDEA_TIMESTAMP, "1791456779.000001")))

    def test_41_version_number_is_looked_up_once(self):
        # The process keeps the version of its first lookup, also when the installed package changes later.
        privacyidea_utils._get_installed_version.cache_clear()
        try:
            with mock.patch.object(privacyidea_utils.metadata, "version", return_value="3.14.1") as version_lookup:
                self.assertEqual("3.14.1", get_version_number())
                version_lookup.return_value = "3.14.2"
                self.assertEqual("3.14.1", get_version_number())
                self.assertEqual("privacyIDEA 3.14.1", get_version())
            version_lookup.assert_called_once_with("privacyidea")
        finally:
            privacyidea_utils._get_installed_version.cache_clear()

    def test_42_failed_version_lookup_is_not_kept(self):
        # A failed lookup gives "unknown", and the next call looks up the version again.
        privacyidea_utils._get_installed_version.cache_clear()
        try:
            with mock.patch.object(privacyidea_utils.metadata, "version",
                                   side_effect=[privacyidea_utils.metadata.PackageNotFoundError("privacyidea"),
                                                "3.14.1"]) as version_lookup:
                self.assertEqual("unknown", get_version_number())
                self.assertEqual("3.14.1", get_version_number())
                self.assertEqual("3.14.1", get_version_number())
            self.assertEqual(2, version_lookup.call_count)
        finally:
            privacyidea_utils._get_installed_version.cache_clear()


class ModuleAllowlistTestCase(MyTestCase):
    """
    A class named by API-written configuration is checked against the classes that ship with
    privacyIDEA plus the ones an installation declares in pi.cfg.
    """

    SHIPPED = ["privacyidea.lib.pinhandling.base.PinHandler"]
    CUSTOM = "mycompany.pinhandler.LetterPinHandler"

    def setUp(self):
        privacyidea_utils._module_allowlist_warned.clear()

    def tearDown(self):
        privacyidea_utils._module_allowlist_warned.clear()
        self.app.config.pop("PI_MODULE_ALLOWLIST_MODE", None)
        self.app.config.pop("PI_PIN_HANDLER_MODULES", None)

    def test_01_a_shipped_class_is_allowed(self):
        for mode in ("warn", "enforce"):
            self.app.config["PI_MODULE_ALLOWLIST_MODE"] = mode
            check_module_allowed(self.SHIPPED[0], self.SHIPPED, "PI_PIN_HANDLER_MODULES", "pin handler class")

    def test_02_an_undeclared_class_is_used_but_logged_by_default(self):
        # The default mode keeps an installation that upgrades into this check working
        self.assertIsNone(self.app.config.get("PI_MODULE_ALLOWLIST_MODE"))
        with mock.patch("privacyidea.lib.utils.log") as mock_log:
            check_module_allowed(self.CUSTOM, self.SHIPPED, "PI_PIN_HANDLER_MODULES", "pin handler class")
        self.assertTrue(mock_log.warning.called)
        logged = mock_log.warning.call_args[0][0]
        self.assertIn(self.CUSTOM, logged)
        self.assertIn("PI_PIN_HANDLER_MODULES", logged)

    def test_03_an_undeclared_class_is_refused_when_enforced(self):
        self.app.config["PI_MODULE_ALLOWLIST_MODE"] = "enforce"
        with self.assertRaises(ParameterError) as context:
            check_module_allowed(self.CUSTOM, self.SHIPPED, "PI_PIN_HANDLER_MODULES", "pin handler class")
        self.assertIn(self.CUSTOM, f"{context.exception}")
        self.assertIn("PI_PIN_HANDLER_MODULES", f"{context.exception}")

    def test_04_a_declared_class_is_allowed_when_enforced(self):
        self.app.config["PI_MODULE_ALLOWLIST_MODE"] = "enforce"
        self.app.config["PI_PIN_HANDLER_MODULES"] = [self.CUSTOM]
        check_module_allowed(self.CUSTOM, self.SHIPPED, "PI_PIN_HANDLER_MODULES", "pin handler class")

    def test_04a_a_single_class_may_be_declared_as_a_plain_string(self):
        # The key name is plural, which invites writing one class without the list around it.
        self.app.config["PI_MODULE_ALLOWLIST_MODE"] = "enforce"
        self.app.config["PI_PIN_HANDLER_MODULES"] = self.CUSTOM
        check_module_allowed(self.CUSTOM, self.SHIPPED, "PI_PIN_HANDLER_MODULES", "pin handler class")

    def test_04b_an_undeclared_class_is_logged_once_per_process(self):
        # The check runs on every use of the class - for a pin handler that is every enrollment -
        # so the line must not repeat per request.
        with mock.patch("privacyidea.lib.utils.log") as mock_log:
            for _ in range(3):
                check_module_allowed(self.CUSTOM, self.SHIPPED, "PI_PIN_HANDLER_MODULES", "pin handler class")
        warnings = [call for call in mock_log.warning.call_args_list if self.CUSTOM in call[0][0]]
        self.assertEqual(1, len(warnings), warnings)

    def test_05_require_in_names_what_is_allowed(self):
        self.assertEqual("post", require_in("post", ["pre", "post"], "position"))
        with self.assertRaises(ParameterError) as context:
            require_in("during", ["pre", "post"], "position")
        message = f"{context.exception}"
        self.assertIn("during", message)
        # The allowed values are sorted, so the message does not depend on dict or list order
        self.assertIn("post, pre", message)
        # A dict is checked against its keys, which is the shape a handler's actions have
        self.assertEqual("a", require_in("a", {"a": 1, "b": 2}, "action"))


class UtilsTestCaseOverrideConfig(OverrideConfigTestCase):
    class Config(TestingConfig):
        OFFLINE_MACHINE_KEYS = ["Hostname", "myMachineIdentifier", "otherMachineIdentifier"]

    def test_01_get_computer_name(self):
        data = {
            "privacyidea-cp/1.1.1 Windows/Laptop-1": "Laptop-1",
            "privacyidea-cp/1.1.1 ComputerName/Laptop-2": "Laptop-2",
            "privacyidea-pam/2.2.2 Linux/Server-3": "Server-3",
            "privacyidea-pam/2.2.2 Hostname/Server-4": "Server-4",
            "privacyidea-mac/3.3.3 Mac/Server-5": "Server-5",
            "": None,
            None: None,
            "privacyidea-mac/3.3.3": None,
            "privacyidea-mac/3.3.3 myMachineIdentifier/Toaster": "Toaster",
            # This is also "Toaster" because the order of the keys is fixed, therefore "myMachineIdentifier" is checked
            # first and found
            "otherMachineIdentifier/Dishwasher myMachineIdentifier/Toaster": "Toaster"
        }

        for k, v in data.items():
            res = get_computer_name_from_user_agent(k)
            self.assertEqual(v, res)


class ValidatePathIdentifierTestCase(MyTestCase):

    def test_valid_identifiers(self):
        for identifier in ["server1", "My Mailserver", "mail.example.com", "a#b?c", "Mailserver-Köln", "..."]:
            validate_path_identifier(identifier, "SMTP server")

    def test_invalid_identifiers(self):
        for identifier in ["team/mail", "/", "team\\mail", "tab\tname", "new\nline", "del\x7f", ".", ".."]:
            with self.assertRaises(ParameterError, msg=repr(identifier)) as cm:
                validate_path_identifier(identifier, "SMTP server")
            self.assertIn("SMTP server", cm.exception.message)

    def test_reserved_identifiers(self):
        with self.assertRaises(ParameterError) as cm:
            validate_path_identifier("send_test_email", "SMTP server", reserved=("send_test_email",))
        self.assertIn("the API uses this name for a route of its own", cm.exception.message)
        # Only the exact name is reserved, and only if it is passed
        validate_path_identifier("send_test_email2", "SMTP server", reserved=("send_test_email",))
        validate_path_identifier("Send_Test_Email", "SMTP server", reserved=("send_test_email",))
        validate_path_identifier("send_test_email", "RADIUS server", reserved=("test_request",))


class CheckStoredSecretSettingsTestCase(MyTestCase):
    saved_settings = {"server": "1.2.3.4", "port": 1812}

    def test_unchanged_settings(self):
        check_stored_secret_settings("RADIUS server", "radius1", self.saved_settings,
                                     {"server": "1.2.3.4", "port": 1812}, "secret", "save")
        # None means that the setting is not changed
        check_stored_secret_settings("RADIUS server", "radius1", self.saved_settings,
                                     {"server": None, "port": None}, "secret", "save")

    def test_changed_settings(self):
        with self.assertRaises(ParameterError) as cm:
            check_stored_secret_settings("RADIUS server", "radius1", self.saved_settings,
                                         {"server": "5.6.7.8", "port": 1645}, "secret", "test")
        self.assertEqual("These settings differ from the saved RADIUS server 'radius1': server, port. "
                         "Enter the secret to test the changed settings.", cm.exception.message)
        with self.assertRaises(ParameterError) as cm:
            check_stored_secret_settings("SMTP server", "mail1", {"server": "mail.example.com", "port": 25},
                                         {"server": "mail.example.com", "port": 587}, "password", "save")
        self.assertEqual("These settings differ from the saved SMTP server 'mail1': port. "
                         "Enter the password to save the changed settings.", cm.exception.message)


class ImportEntriesTestCase(MyTestCase):

    def test_01_all_entries_imported(self):
        from privacyidea.lib.utils.export import import_entries
        imported = import_entries([("a", {"id": 1}), ("b", {"id": 2})], lambda name, data: data["id"], "things")
        self.assertEqual(["a", "b"], imported)

    def test_02_failed_entry_does_not_stop_the_others(self):
        from privacyidea.lib.error import ConfigAdminError
        from privacyidea.lib.utils.export import import_entries

        def import_entry(name, data):
            if name == "bad":
                raise ParameterError("not valid")
            return 1

        with mock.patch("privacyidea.lib.utils.export.db.session.rollback") as rollback:
            with self.assertRaises(ConfigAdminError) as cm:
                import_entries([("bad", {}), ("good", {})], import_entry, "things")
        rollback.assert_called_once()
        self.assertIn('Could not import the following things: "bad" (', cm.exception.message)
        self.assertIn("not valid", cm.exception.message)
        self.assertIn("Successfully imported: ['good'].", cm.exception.message)

        # The caller can choose the exception
        with self.assertRaises(PolicyError):
            import_entries([("bad", {})], import_entry, "policies", error_class=PolicyError)


class SafeFormatTestCase(MyTestCase):

    def test_an_unknown_placeholder_is_kept_as_written(self):
        tags = {"username": "alice", "count": 3}
        for template, expected in (("{username} {unknown}", "alice {unknown}"),
                                   ("{unknown[0]}", "{unknown[0]}"),
                                   ("{unknown.name}", "{unknown.name}"),
                                   ("{unknown:>5}", "{unknown:>5}"),
                                   ("{unknown!r}", "{unknown!r}"),
                                   ("{unknown!a}", "{unknown!a}"),
                                   ("{unknown!r:>14}|", "{unknown!r:>14}|"),
                                   ("{count:03d}", "003"),
                                   ("{{literal}}", "{literal}")):
            with self.subTest(template=template):
                self.assertEqual(expected, safe_format(template, tags))

    def test_a_malformed_template_is_returned_as_it_is(self):
        self.assertEqual("user={username}&x={", safe_format("user={username}&x={", {"username": "alice"}))

    def test_a_field_that_is_no_placeholder_stays_as_written_in_safe_format(self):
        # The text of an email: one field that is no name must not cost the other placeholders
        tags = {"username": "alice"}
        for template, expected in (("Hi {username}, typo {user-name}", "Hi alice, typo {user-name}"),
                                   ("Hi { username } {username}", "Hi { username } alice"),
                                   ("p { color: red } {username}", "p { color: red } alice"),
                                   ("{username.__class__} {username}", "{username.__class__} alice")):
            with self.subTest(template=template):
                self.assertEqual(expected, safe_format(template, tags))
        # A positional field fails the template, which then stays as it is
        self.assertEqual("{} {username}", safe_format("{} {username}", tags))

    def test_a_placeholder_in_a_format_specification_is_refused(self):
        # A value must not become a format specification: "{count:{username}}" with the value ">999999999"
        check_template("{count:03d} {now:%Y-%m-%d}")
        for template in ("{count:{width}}", "count={count:{threshold:{stage_id}}}"):
            with self.subTest(template=template):
                self.assertRaisesRegex(ValueError, "placeholder in its format specification", check_template,
                                       template)
                self.assertRaisesRegex(ValueError, "placeholder in its format specification", format_template,
                                       template, {"count": 1, "width": ">999999999", "threshold": 1, "stage_id": 1})
        self.assertEqual("{count:{username}} {username}",
                         safe_format("{count:{username}} {username}", {"count": 1, "username": "alice"}))

    def test_a_field_that_is_no_placeholder_fails_the_strict_template(self):
        # The braces of a JSON document read as a field: in a webhook payload, the value must not reach the text
        # through the format spec of that field. The lenient safe_format() keeps such a field as written.
        tags = {"client_ip": '192.0.2.1", "admin": "1'}
        for template in ('{"ip": "{client_ip}", "n": 1}', "{}", "{0}", "{client_ip.__class__}"):
            with self.subTest(template=template):
                self.assertRaises(ValueError, format_template, template, tags)
        self.assertEqual("{} {0} {client_ip.__class__}", safe_format("{} {0} {client_ip.__class__}", tags))

    def test_the_encoding_applies_after_the_conversion(self):
        def escape(value: str) -> str:
            return value.replace('"', '\\"')

        self.assertEqual('[3, "\'o\\"x\'"]',
                         format_template('[{count}, "{username!r}"]', {"count": 3, "username": 'o"x'}, encode=escape))

    def test_check_template_refuses_conversions_if_asked(self):
        check_template("{username!r} {count:03d}")
        for template in ("{username!r}", "{count!a:>3}"):
            with self.subTest(template=template):
                self.assertRaisesRegex(ValueError, "conversion", check_template, template, conversions=False)
        self.assertRaises(ValueError, check_template, "a { b")
