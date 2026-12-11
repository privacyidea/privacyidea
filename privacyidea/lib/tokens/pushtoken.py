# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
#
#  contact:  http://www.privacyidea.org
#
#  2019-02-08   Cornelius Kölbel <cornelius.koelbel@netknights.it>
#               Start the pushtoken class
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
"""
The pushtoken sends a notification through a push-capable gateway to the registered smartphone.
The token is a challenge response token. The smartphone will sign the challenge
and send it back to the authentication endpoint.

This code is tested in tests/test_lib_tokens_push
"""

import json
import logging
import random
import secrets
import string
import time
import traceback
from base64 import b32decode
from binascii import Error as BinasciiError
from dataclasses import dataclass
from datetime import datetime, timedelta, UTC
from typing import Any, TYPE_CHECKING
from urllib.parse import quote

import rfc8785
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from dateutil.parser import isoparse
from flask import request as flask_request
from sqlalchemy.orm.exc import StaleDataError

from privacyidea.api.lib.policyhelper import get_pushtoken_add_config, get_init_tokenlabel_parameters
from privacyidea.lib import _, lazy_gettext
from privacyidea.lib.apps import _construct_extra_parameters
from privacyidea.lib.challenge import get_challenges, delete_challenges, consume_challenge
from privacyidea.lib.conditional_access.authentication_event_types import (AuthEventType, AuthEventReason,
                                                                           AUTH_EVENT_REASON_KEY,
                                                                           AUTH_EVENT_TYPE_KEY,
                                                                           SUPPRESS_TERMINAL_EVENT_KEY,
                                                                           LOG_TRANSACTION_ID_KEY)
from privacyidea.lib.conditional_access.request_context import filter_authentication_tokens
from privacyidea.lib.config import get_from_config
from privacyidea.lib.crypto import (geturandom, generate_keypair, generate_keypair_ecc, ecc_key_pair_to_b64url_str,
                                    safe_compare)
from privacyidea.lib.decorators import check_token_locked
from privacyidea.lib.error import ParameterError
from privacyidea.lib.error import (ResourceNotFoundError, ValidateError,
                                   PrivacyIDEAError, ConfigAdminError, PolicyError)
from privacyidea.lib.log import log_with
from privacyidea.lib.metrics import inc, observe
from privacyidea.lib.params import get_optional, get_required
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policy import (SCOPE, GROUP, Match,
                                    get_action_values_from_options,
                                    comma_escape_text)
from privacyidea.lib.smsprovider.SMSProvider import (get_smsgateway, create_sms_instance,
                                                     get_sms_provider_class)
from privacyidea.lib.token import get_one_token, init_token, create_challenge
from privacyidea.lib.tokenclass import (TokenClass, AuthenticationMode, ClientMode,
                                        ChallengeSession, CHALLENGE_REFUSAL_STATUS)
from privacyidea.lib.tokenrolloutstate import RolloutState
from privacyidea.lib.tokens.push_types import (PushMode, PushPresenceOptions,
                                               PushAction, PushAllowPolling,
                                               PushDeclineReason, PushCapability, PushKeyAlgorithm,
                                               CODE_TO_PHONE_DISPLAY_CODE_LENGTH)
from privacyidea.lib.user import User
from privacyidea.lib.utils import create_img, b32encode_and_unicode
from privacyidea.lib.utils import prepare_result, to_bytes, is_true, create_tag_dict
from privacyidea.models import Token, db
from privacyidea.models.utils import utc_now

if TYPE_CHECKING:
    from privacyidea.lib.cache import ChallengeDTO
    from privacyidea.models import Challenge

log = logging.getLogger(__name__)

DEFAULT_CHALLENGE_TEXT = lazy_gettext("Please confirm the authentication on your mobile device!")
ERROR_CHALLENGE_TEXT = lazy_gettext("Use the polling feature of your privacyIDEA Authenticator App"
                                    " to check for a new Login request.")
NOT_SENT_CHALLENGE_TEXT = lazy_gettext("The PIN was correct, but the push notification was not sent.")
DEFAULT_MOBILE_TEXT = lazy_gettext("Do you want to confirm the login?")
DEFAULT_MOBILE_TEXT_CODE_TO_PHONE = lazy_gettext("Enter the code to log in")
PRIVATE_KEY_SERVER = "private_key_server"
PUBLIC_KEY_SERVER = "public_key_server"
PUBLIC_KEY_SMARTPHONE = "public_key_smartphone"
# The key algorithms the smartphone may use, stored in enrollment step 1 (space separated)
KEY_ALGORITHMS = "key_algorithms"
# The key algorithm of the smartphone and the server key pair, stored in enrollment step 2
KEY_ALGORITHM = "key_algorithm"
POLLING_ALLOWED = "polling_allowed"
POLL_INTERVAL = 1.0

# Timedelta in minutes
POLL_TIME_WINDOW = 1
UPDATE_FB_TOKEN_WINDOW = 5
POLL_ONLY = "poll only"
# Key carrying the classified push response from the token class to the api layer
PUSH_AUTH_EVENT = "push_auth_event"
# Why that event (an AuthEventReason value), carried to the api layer beside it.
PUSH_AUTH_REASON = "push_auth_reason"
# Key carrying the transaction_id of the answered challenge from the token class to the api layer
PUSH_AUTH_TRANSACTION_ID = "push_auth_transaction_id"
AVAILABLE_PRESENCE_OPTIONS_ALPHABETIC = list(string.ascii_uppercase)
AVAILABLE_PRESENCE_OPTIONS_NUMERIC = [f'{x:02}' for x in range(100)]
ALLOWED_NUMBER_OF_OPTIONS = list(range(2, 11))
DEFAULT_NUMBER_OF_PRESENCE_OPTIONS = 3
# Caps bound each field's raw character count, but json.dumps(ensure_ascii=True), the encoding
# Challenge.set_data encrypts, blows up non-ASCII chars to \uXXXX and hexlify then roughly
# doubles that. So these alone don't bound the stored size; _fit_notification_to_storage_budget
# enforces the actual encoded size as a safety net.
MAX_CLIENT_TAG_LENGTH = 256
MAX_STORED_QUESTION_LENGTH = 512
MAX_STORED_TITLE_LENGTH = 128
# Budget for len(json.dumps(data)), the challenge data that holds the notification. The same
# notification is sent in the push message, so the budget bounds the size of the push message too.
MAX_NOTIFICATION_JSON_LENGTH = 900
# The decline reasons this server version understands. A signed but unrecognized
# reason still declines, but is logged as app/server vocabulary drift.
KNOWN_DECLINE_REASONS = frozenset(r.value for r in PushDeclineReason)

# How a signed decline reason classifies the answer for the authentication log, so a conditional-access
# policy can count "I did not trigger this" apart from "I changed my mind" - the first is the user
# reporting someone else's attempt, the second is abandonment. Keyed by the wire value, since that is
# what the request carries.
#
# Anything not listed - a legacy app that sends no reason, or a reason a newer app invented - falls back
# to the unspecified CHALLENGE_DECLINED. A future reason could be anything, so it must never be counted
# as the repudiation, which is the same conservative mapping the challenge session takes.
DECLINE_REASON_AUTH_EVENTS = {
    PushDeclineReason.UNKNOWN_TRIGGER.value: AuthEventType.CHALLENGE_DECLINED_UNKNOWN_TRIGGER,
    PushDeclineReason.CANCELLED.value: AuthEventType.CHALLENGE_CANCELLED,
}

# How a challenge the phone already refused classifies the *later* request that runs into it - the
# /validate/check a client sends to finalize after polling. Keyed by the refusal status, because that
# is what survives on the challenge; the decline reason itself does not, so a repudiation reads here
# as the plain decline it also is. Its own event stays on the /ttype/push row where the phone made it,
# which is what keeps the repudiation counted once rather than once per request that reports it.
REFUSAL_STATUS_AUTH_EVENTS = {
    CHALLENGE_REFUSAL_STATUS[ChallengeSession.CANCELLED]: AuthEventType.CHALLENGE_CANCELLED,
    CHALLENGE_REFUSAL_STATUS[ChallengeSession.DECLINED]: AuthEventType.CHALLENGE_DECLINED,
}


def _get_push_gateways(identifier=None):
    push_gateways = []
    for gateway in get_smsgateway(identifier=identifier):
        try:
            package_name, class_name = gateway.providermodule.rsplit(".", 1)
            provider_class = get_sms_provider_class(package_name, class_name)
            if provider_class.allows_push_messages(gateway):
                push_gateways.append(gateway)
        except Exception as ex:
            log.warning(f"Failed to load SMS provider {gateway.providermodule!r}: {ex!r}")
    return push_gateways


def _submit_push_message(gateway, identifier, device_token, payload):
    labels = {"gateway": identifier}
    start = time.monotonic()
    result_label = "error"
    try:
        result = gateway.submit_message(device_token, payload)
        result_label = "ok" if result else "failed"
        return result
    finally:
        duration = time.monotonic() - start
        observe("push_delivery_duration_seconds", duration, labels)
        inc("push_delivery_total", {**labels, "result": result_label})
        observe("sms_send_duration_seconds", duration, labels)
        inc("sms_send_total", {**labels, "result": "ok" if result_label == "ok" else "failed"})


# The optional push features this server advertises to the smartphone in every
# challenge (see _build_smartphone_data). A newer app intersects these with its
# own to decide which fields it may add to its signed answer; an app that does
# not find a capability falls back to legacy behaviour.
# This is a one-way, additive advertisement: the fields are appended to the
# challenge and older apps ignore what they do not know, so it needs no payload
# version bump. It is deliberately a detached second signature to keep the main
# signature byte-identical for those apps. In enrollment step 2 a newer app reports
# its own capabilities, but the server only reads them to name the app's key algorithms
# in an error message and does not store them, so it cannot tailor the payload per
# token. Folding this into a single signed payload with two-way negotiation is future work.
SERVER_PUSH_CAPABILITIES = {PushCapability.DECLINE_REASON: True}
# The advertised set is invariant, so serialise it once for the wire field.
SERVER_PUSH_CAPABILITIES_JSON = json.dumps(SERVER_PUSH_CAPABILITIES)

# What this server can do when a push token is enrolled, sent in every enrollment URL
# (parameter "capabilities") as canonical JSON (RFC 8785). It says what the server can,
# not what the policy wants: the policy goes into the parameter "key_algorithm". The
# order of the values carries no preference. Only enrollment capabilities belong here,
# everything after the enrollment is advertised in the signed challenge (above).
SERVER_ENROLLMENT_CAPABILITIES = {PushCapability.KEY_ALGORITHM: {"values": [algorithm.value
                                                                            for algorithm in PushKeyAlgorithm]}}
SERVER_ENROLLMENT_CAPABILITIES_JSON = rfc8785.dumps(SERVER_ENROLLMENT_CAPABILITIES).decode()

# Seconds an answered challenge stays redeemable after the smartphone answered.
# The challenge validity is the window the smartphone has to answer; the
# authenticating client then still has to poll /validate/check to finalize,
# which happens after the answer. This bounded finalize window lets that poll
# read the recorded answer while preventing an answered challenge from being
# redeemed indefinitely later. Overridable via 'PushChallengeFinalizeGrace'.
DEFAULT_CHALLENGE_FINALIZE_GRACE = 300


def extend_finalize_window(challenge: "Challenge | ChallengeDTO") -> None:
    """
    Extend an answered challenge's expiration so the client's finalize/poll
    call can still read the recorded answer.

    The smartphone must answer within the original challenge validity (the
    answer window; the answering endpoint still gates on ``is_open()``). Once
    answered, the expiration is pushed out by the finalize grace so the answer
    stays readable in both backends - the DB janitor keys on ``expiration`` and
    the Redis cache key TTL follows ``expiration`` - and becomes inert once the
    grace elapses. The expiration is only ever moved forward (never shortened),
    mirroring the Redis ``expire(gt=True)`` semantics so both backends agree
    regardless of how the grace compares to the remaining validity.
    """
    grace = int(get_from_config("PushChallengeFinalizeGrace", DEFAULT_CHALLENGE_FINALIZE_GRACE))
    challenge.expiration = max(challenge.expiration, utc_now() + timedelta(seconds=grace))


def strip_pem_headers(key: str) -> str:
    """
    strip the headers and footers like
    -----BEGIN PUBLIC RSA KEY-----
    -----END PUBLIC KEY-----
    -----BEGIN PRIVATE RSA KEY-----
    as well as whitespace

    :param key: key as a string
    :return: stripped key
    """
    if key.startswith("-----BEGIN"):
        return "\n".join(key.strip().splitlines()[1:-1]).strip()
    else:
        return key.strip()


@log_with(log)
def create_push_token_url(url: str | None = None, ttl: int | str = 10, issuer: str = "privacyIDEA",
                          serial: str = "mylabel", tokenlabel: str = "<s>", user_obj: User | None = None,
                          extra_data: dict | None = None, user: str | None = None, realm: str | None = None,
                          pia_scheme: bool = False) -> str:
    """
    :param url:
    :param ttl:
    :param issuer:
    :param serial:
    :param tokenlabel:
    :param user_obj:
    :param extra_data:
    :param user:
    :param realm:
    :param pia_scheme: Use the privacyIDEA App URL scheme "pia"
    :return:
    """
    extra_data = extra_data or {}

    # policy depends on some lib.util

    user_obj = user_obj or User()

    # We need realm und user to be a string
    realm = realm or ""
    user = user or ""

    # Deprecated
    label = tokenlabel.replace("<s>",
                               serial).replace("<u>",
                                               user).replace("<r>", realm)
    user_info = user_obj.get_specific_info(["givenname", "surname"])
    label = label.format(serial=serial, user=user, realm=realm,
                         givenname=user_info.get("givenname", ""),
                         surname=user_info.get("surname", ""))

    issuer = issuer.format(serial=serial, user=user, realm=realm,
                           givenname=user_info.get("givenname", ""),
                           surname=user_info.get("surname", ""))

    url_label = quote(label.encode("utf-8"))
    url_issuer = quote(issuer.encode("utf-8"))
    url_url = quote(url.encode("utf-8"))

    scheme = "pia" if pia_scheme else "otpauth"

    token_url = (f"{scheme}://pipush/{url_label}?url={url_url}&ttl={ttl}&issuer={url_issuer}"
                 f"{_construct_extra_parameters(extra_data)}")

    return token_url


def _get_presence_options(options) -> list:
    """
    Get the available presence options for the user to confirm the login based on the push policy configurations.

    :param options: the request context parameters / data
    :type options: dict
    :return: The list of available presence characters/numbers
    """
    try:
        push_presence_option = PushPresenceOptions(get_action_values_from_options(
            SCOPE.AUTH, PushAction.PRESENCE_OPTIONS, options))
    except ValueError:
        push_presence_option = PushPresenceOptions.ALPHABETIC

    if push_presence_option == PushPresenceOptions.NUMERIC:
        available_presence_options = list(AVAILABLE_PRESENCE_OPTIONS_NUMERIC)
    elif push_presence_option == PushPresenceOptions.CUSTOM:
        custom_presence_options = get_action_values_from_options(
            SCOPE.AUTH, PushAction.PRESENCE_CUSTOM_OPTIONS, options)
        available_presence_options = custom_presence_options.split(":")
    # Default push_presence_option is "ALPHABETIC":
    else:
        available_presence_options = list(AVAILABLE_PRESENCE_OPTIONS_ALPHABETIC)
    return available_presence_options


def _truncate_with_log(value: str, max_length: int, label: str) -> str:
    """
    Truncate ``value`` to ``max_length`` characters, logging a debug message naming
    ``label`` if it actually had to be cut.
    """
    if len(value) > max_length:
        log.debug(f"Truncating {label} from {len(value)} to {max_length} characters.")
        return value[:max_length]
    return value


def _fit_notification_to_storage_budget(data: dict) -> dict:
    """
    Make sure the JSON encoding of ``data``, the same encoding Challenge.set_data encrypts
    and stores, stays within MAX_NOTIFICATION_JSON_LENGTH. The per-field character caps
    applied before this point do not bound that encoded size, since json.dumps escapes every
    non-ASCII character to a \\uXXXX sequence. This is the safety net: it truncates the
    question, the largest variable-length field, as far as still necessary.

    :param data: the challenge data, with "notification" already set
    :return: the (possibly further truncated) data dict
    """
    notification = data.get("notification")
    if not notification:
        return data
    encoded_length = len(json.dumps(data))
    if encoded_length <= MAX_NOTIFICATION_JSON_LENGTH:
        return data
    overshoot = encoded_length - MAX_NOTIFICATION_JSON_LENGTH

    question = notification.get("question", "")
    question_cut = min(overshoot, len(question))
    if question_cut:
        new_length = len(question) - question_cut
        log.warning(f"Challenge notification still exceeds the storage budget after per-field "
                    f"truncation ({encoded_length} > {MAX_NOTIFICATION_JSON_LENGTH} encoded chars). "
                    f"Truncating the question from {len(question)} to {new_length} characters.")
        notification["question"] = question[:new_length]
    overshoot -= question_cut

    if overshoot:
        title = notification.get("title", "")
        new_length = max(0, len(title) - overshoot)
        log.warning(f"Challenge notification still exceeds the storage budget after truncating "
                    f"the question ({encoded_length} > {MAX_NOTIFICATION_JSON_LENGTH} encoded chars). "
                    f"Truncating the title from {len(title)} to {new_length} characters.")
        notification["title"] = title[:new_length]

    return data


def _build_mobile_notification(token: TokenClass, options: dict) -> dict:
    """
    Build the notification the user sees on the smartphone: the question from the
    push_text_on_mobile policy with its tags filled in, and the title. Needs the request
    of the authenticating client, so it only yields the client's tags while that request
    is being handled.

    :param token: The token object for which to build the notification
    :param options: the options dictionary
    :return: a dict with the keys "question" and "title"
    """
    default_message = str(DEFAULT_MOBILE_TEXT)

    message_on_mobile = get_action_values_from_options(SCOPE.AUTH,
                                                       PushAction.MOBILE_TEXT,
                                                       options) or default_message
    # Get the request object
    _g = options.get("g", {})
    req_headers = None
    request = None
    if hasattr(_g, "request_headers"):
        req_headers = _g.request_headers
    if req_headers:
        req_environment = req_headers.environ
        request = req_environment.get("werkzeug.request")
    # The blueprints that create challenges set request.User, also to None. The poll of the smartphone does not set
    # it, and its request is not the one of the authenticating client.
    if not hasattr(request, "User"):
        request = None
    if request:
        user = request.User
    else:
        # Get owner from token object
        try:
            user = token.user
        except Exception:
            user = None

    tags = create_tag_dict(serial=token.token.serial,
                           request=request,
                           client_ip=options.get("clientip"),
                           tokenowner=user,
                           tokentype="push",
                           recipient={"givenname": user.info.get("givenname") if user else "",
                                      "surname": user.info.get("surname") if user else ""},
                           challenge=options.get("challenge"))
    for tag in ("ua_string", "ua_browser", "action"):
        tags[tag] = _truncate_with_log(tags[tag], MAX_CLIENT_TAG_LENGTH, f"tag {tag!r}")
    try:
        message_on_mobile = message_on_mobile.format(**tags)
    except Exception as e:
        # A text that can not be formatted must not fail the authentication. Besides an unknown
        # tag, this also happens for a positional field, an unbalanced brace, attribute access
        # or an index into a tag that is not set, so every error falls back to the default.
        log.warning(f"Could not format the message: {e!r}. Using default message.")
        message_on_mobile = default_message
    log.debug(f"Sending to mobile: {message_on_mobile}")

    title = get_action_values_from_options(SCOPE.AUTH, PushAction.MOBILE_TITLE, options) or "privacyIDEA"
    return {"question": message_on_mobile, "title": title}


def _build_smartphone_data(token: TokenClass, challenge: str, registration_url: str, private_key_pem: str,
                           options: dict, presence_options: list = None,
                           notification: dict = None) -> dict:
    """
    Create the dictionary to be sent to the smartphone as challenge

    :param token: The token object for which to create the smartphone data
    :type token: A tokenclass object
    :param challenge: base32 encoded random data string
    :type challenge: str
    :param registration_url: The privacyIDEA URL, to which the Push token communicates
    :type registration_url: str
    :param options: the options dictionary
    :type options: dict
    :param presence_options: Require the user to confirm with the correct button from the list of options.
    :type presence_options: list
    :param notification: The question and title stored with the challenge. Without it they
        are built from the current request.
    :type notification: dict
    :return: the created smartphone_data dictionary
    :rtype: dict
    """
    sslverify = get_action_values_from_options(SCOPE.AUTH, PushAction.SSL_VERIFY,
                                               options) or "1"
    if sslverify not in ["0", "1"]:
        sslverify = "1"
    notification = notification or _build_mobile_notification(token, options)
    smartphone_data = {
        "nonce": challenge,
        "question": notification["question"],
        "serial": token.token.serial,
        "title": notification["title"],
        "sslverify": sslverify,
        "url": registration_url
    }

    # Create the signature.
    sign_string = "{nonce}|{url}|{serial}|{question}|{title}|{sslverify}"
    if presence_options is not None:
        smartphone_data["require_presence"] = ",".join(presence_options)
        smartphone_data["version"] = "2"
        sign_string += f"|{smartphone_data['require_presence']}"

    sign_string = sign_string.format(**smartphone_data)
    # Since the private key is generated by privacyIDEA and only stored
    # encrypted in the database, we can disable the costly key check here
    private_key = serialization.load_pem_private_key(to_bytes(private_key_pem),
                                                     None, default_backend(),
                                                     unsafe_skip_rsa_key_validation=True)

    signature = _sign(private_key, sign_string.encode("utf8"))
    smartphone_data["signature"] = b32encode_and_unicode(signature)

    # Advertise the optional features this server understands so a newer app knows which fields it may add to its
    # signed answer (e.g. decline_reason); older apps ignore these unknown fields. The detached signature keeps the
    # main signature above unchanged for older apps; it covers the nonce so it cannot be replayed onto another
    # challenge, over canonical JSON (RFC 8785 / JCS) that the app re-canonicalises from the parsed structure.
    smartphone_data["capabilities"] = SERVER_PUSH_CAPABILITIES_JSON
    capabilities_sign_input = rfc8785.dumps({"capabilities": SERVER_PUSH_CAPABILITIES, "nonce": challenge})
    capabilities_signature = _sign(private_key, capabilities_sign_input)
    smartphone_data["capabilities_signature"] = b32encode_and_unicode(capabilities_signature)
    return smartphone_data


def _load_public_key(pubkey_pem: str) -> Any:
    """
    Load the given stripped and urlsafe public key and return the verify object

    :param pubkey_pem:
    :return:
    """
    # The public key of the smartphone was probably sent as urlsafe:
    pubkey_pem = pubkey_pem.replace("-", "+").replace("_", "/")
    # The public key was sent without any header
    pubkey_pem = "-----BEGIN PUBLIC KEY-----\n" \
                 f"{pubkey_pem.strip().replace(' ', '+')}\n" \
                 "-----END PUBLIC KEY-----"

    return serialization.load_pem_public_key(to_bytes(pubkey_pem), default_backend())


def _sign(private_key: rsa.RSAPrivateKey | ec.EllipticCurvePrivateKey, data: bytes) -> bytes:
    """
    Sign the data with the server key of a push token.
    RSA keys sign with PKCS1 padding (not all Androids support PSS padding), EC keys with
    DER encoded ECDSA. Both use SHA-256.

    :param private_key: The private key of the server
    :param data: The data to sign
    :return: The signature
    """
    if isinstance(private_key, rsa.RSAPrivateKey):
        return private_key.sign(data, padding.PKCS1v15(), hashes.SHA256())
    if isinstance(private_key, ec.EllipticCurvePrivateKey):
        return private_key.sign(data, ec.ECDSA(hashes.SHA256()))
    raise TypeError(f"Unsupported private key type {type(private_key).__name__}")


def _verify(public_key: rsa.RSAPublicKey | ec.EllipticCurvePublicKey, signature: bytes, data: bytes) -> None:
    """
    Verify a signature of the smartphone: PKCS1v15 for RSA keys, DER encoded ECDSA for EC keys,
    SHA-256 for both.

    :param public_key: The public key of the smartphone
    :param signature: The signature to check
    :param data: The signed data
    :raises InvalidSignature: If the signature does not match the data or the key type is not supported
    """
    if isinstance(public_key, rsa.RSAPublicKey):
        public_key.verify(signature, data, padding.PKCS1v15(), hashes.SHA256())
    elif isinstance(public_key, ec.EllipticCurvePublicKey):
        public_key.verify(signature, data, ec.ECDSA(hashes.SHA256()))
    else:
        raise InvalidSignature(f"Unsupported public key type {type(public_key).__name__}")


def _get_key_algorithm(public_key: Any) -> PushKeyAlgorithm:
    """
    Determine the push key algorithm of a public key sent by the smartphone.
    RSA keys need exactly 4096 bits and are stored as rsa_4096.

    :param public_key: The loaded public key
    :return: The key algorithm
    :raises ParameterError: If the key is neither RSA nor EC on the curve secp256r1
        or an RSA key that does not have exactly 4096 bits
    """
    if isinstance(public_key, rsa.RSAPublicKey):
        if public_key.key_size != 4096:
            raise ParameterError("RSA keys must have exactly 4096 bits.")
        return PushKeyAlgorithm.RSA_4096
    if isinstance(public_key, ec.EllipticCurvePublicKey) and isinstance(public_key.curve, ec.SECP256R1):
        return PushKeyAlgorithm.SECP256R1
    raise ParameterError("Unsupported public key type. Only RSA and ECDSA keys on the curve secp256r1 are supported.")


def _get_allowed_key_algorithms(value: list | str | None) -> list[str]:
    """
    Return the allowed key algorithms from the policy parameter (list) or the tokeninfo
    (space separated string). Without a value only RSA 4096 is allowed, which also covers
    tokens enrolled before the policy existed.

    :param value: The allowed key algorithms as list or space separated string
    :return: The list of allowed key algorithms
    """
    if isinstance(value, str):
        value = value.split()
    return list(value) if value else [PushKeyAlgorithm.RSA_4096.value]


def _get_smartphone_key_algorithms(capabilities: Any) -> list[str] | None:
    """
    Read the key algorithms the smartphone reports in enrollment step 2. Only the object
    form ``{"key_algorithm": {"values": [...]}}`` (sent by apps that found "capabilities"
    in the enrollment URL) carries them. The value is read defensively: anything else, like
    the name array of older apps, unreadable JSON or unexpected types, gives None and never
    an error. Only known algorithm names are returned, each once, in the order of the app.

    :param capabilities: The parameter "capabilities" of enrollment step 2, a JSON string or already decoded
    :return: The key algorithms of the smartphone or None if it did not report any
    """
    if isinstance(capabilities, (str, bytes)):
        try:
            capabilities = json.loads(capabilities)
        except (ValueError, TypeError, RecursionError):
            return None
    if not isinstance(capabilities, dict):
        return None
    key_algorithm = capabilities.get(PushCapability.KEY_ALGORITHM)
    if not isinstance(key_algorithm, dict):
        return None
    values = key_algorithm.get("values")
    if not isinstance(values, list) or not values or not all(isinstance(value, str) for value in values):
        return None
    known = {algorithm.value for algorithm in PushKeyAlgorithm}
    return list(dict.fromkeys(value for value in values if value in known)) or None


def _log_challenge_answer(g: Any, transaction_id: str, status: str, reason: str | None = None) -> None:
    """
    Note the smartphone's answer to a push challenge - "accept", "confirmed" (code_to_phone,
    where the user still has to submit the display code), "declined" or "cancelled" - in the
    audit entry of the current request. It goes to ``action_detail`` because the authentication
    endpoints overwrite ``info`` with their result message when the request ends.
    """
    audit_object = getattr(g, "audit_object", None)
    if not audit_object:
        return
    detail = f"transaction_id: {transaction_id}, status: {status}"
    if reason:
        detail += f", reason: {reason}"
    audit_object.add_to_log({"action_detail": detail}, add_with_comma=True)


@dataclass
class _PushChallengeState:
    """
    Outcome of scanning a transaction's push challenges once
    (see PushTokenClass._scan_challenge_response).
    """
    otp_counter: int = -1
    refused_status: str | None = None  # "declined" | "cancelled" | None
    # The challenge that carried the answer, so check_challenge_response can claim it. The push_wait loop in
    # authenticate reads the scan directly and deletes afterwards; its transaction id never leaves the server.
    answered_challenge: "Challenge | ChallengeDTO | None" = None


class PushTokenClass(TokenClass):
    """
    The :ref:`push_token` uses a push-capable gateway to send challenges to the
    user's smartphone. The user confirms on the smartphone, signs the
    challenge and sends it back to privacyIDEA.

    The enrollment occurs in two enrollment steps:

    **Step 1**:
      The device is enrolled using a QR code, which encodes the following URI::

          otpauth://pipush/PIPU0006EF85?url=https://yourprivacyideaserver/enroll/this/token&ttl=120

    **Step 2**:
      In the QR code is a URL, where the smartphone sends the remaining data for the enrollment:

        .. sourcecode:: http

            POST /ttype/push HTTP/1.1
            Host: https://yourprivacyideaserver/

            enrollment_credential=<hex nonce>
            serial=<token serial>
            fbtoken=<Firebase token>
            pubkey=<public key>

    For more information see:

    - https://github.com/privacyidea/privacyidea/issues/1342
    - https://github.com/privacyidea/privacyidea/wiki/concept%3A-PushToken
    """
    mode = [AuthenticationMode.AUTHENTICATE, AuthenticationMode.CHALLENGE, AuthenticationMode.OUTOFBAND]
    client_mode = ClientMode.POLL

    # POLLING_ALLOWED is not declared: nothing in the server ever writes it, it is a switch an administrator
    # sets on a single token to deny it polling, so it stays free-form token info.
    owned_tokeninfo_keys = frozenset({"enrollment_credential", "firebase_token",
                                      PRIVATE_KEY_SERVER, PUBLIC_KEY_SERVER, PUBLIC_KEY_SMARTPHONE,
                                      KEY_ALGORITHMS, KEY_ALGORITHM, PushAction.FIREBASE_CONFIG})

    def __init__(self, db_token: Token):
        TokenClass.__init__(self, db_token)
        self.set_type("push")
        self.hKeyRequired = False

    @staticmethod
    def get_class_type() -> str:
        """
        return the generic token class identifier
        """
        return "push"

    @staticmethod
    def get_class_prefix() -> str:
        return "PIPU"

    @staticmethod
    def get_class_info(key: str = None, ret: str = 'all') -> Any:
        """
        returns all or a subtree of the token definition

        :param key: subsection identifier
        :type key: str
        :param ret: default return value, if nothing is found
        :type ret: user defined
        :return: subsection if key exists or user defined
        :rtype: dict
        """
        push_gateways = _get_push_gateways()
        res = {'type': 'push',
               'title': _('PUSH Token'),
               'description':
                   _('PUSH: Send a push notification to a smartphone.'),
               'user': ['enroll'],
               # This tokentype is enrollable in the UI for...
               'ui_enroll': ["admin", "user"],
               'policy':
                   {
                       SCOPE.ENROLL: {
                           PushAction.FIREBASE_CONFIG: {
                               'type': 'str',
                               'desc': _('The push gateway configuration.'),
                               'group': "PUSH",
                               'value': [POLL_ONLY] + [gateway.identifier for gateway in push_gateways]
                           },
                           PushAction.REGISTRATION_URL: {
                               "required": True,
                               'type': 'str',
                               'group': "PUSH",
                               'desc': _('The URL the Push App should contact in the second enrollment step.'
                                         ' Usually it is the endpoint /ttype/push of the privacyIDEA server.')
                           },
                           PushAction.TTL: {
                               'type': 'int',
                               'group': "PUSH",
                               'desc': _('The second enrollment step must be completed within this time (in minutes).')
                           },
                           PushAction.SSL_VERIFY: {
                               'type': 'str',
                               'desc': _('The smartphone needs to verify SSL during the enrollment. (default 1)'),
                               'group': "PUSH",
                               'value': ["0", "1"]
                           },
                           PolicyAction.MAXTOKENUSER: {
                               'type': 'int',
                               'desc': _("The user may only have this maximum number of Push tokens assigned."),
                               'group': GROUP.TOKEN
                           },
                           PolicyAction.MAXACTIVETOKENUSER: {
                               'type': 'int',
                               'desc': _("The user may only have this maximum number of active Push tokens assigned."),
                               'group': GROUP.TOKEN
                           },
                           'push_' + PolicyAction.FORCE_APP_PIN: {
                               'type': 'bool',
                               'group': "PUSH",
                               'desc': _('Require to unlock the Smartphone before Push requests can be accepted')
                           },
                           'push_' + PolicyAction.APP_FORCE_UNLOCK: {
                               'type': 'str',
                               'value': ["any",
                                         "biometric",
                                         "pin"],
                               'desc': _('Enforces the privacyIDEA Authenticator App that the token has to '
                                         'be unlocked with pin or biometric. This needs the privacyIDEA '
                                         'Authenticator app 4.6.1 or higher.')
                           },
                           PushAction.USE_PIA_SCHEME: {
                               'type': 'bool',
                               'desc': _("Use the privacyIDEA app URL scheme 'pia' in the enroll URL for push tokens "
                                         "to open the privacyIDEA app."),
                               'group': "PUSH",
                           },
                           PushAction.KEY_ALGORITHMS: {
                               'type': 'str',
                               'desc': _("Key algorithms the app may use for push tokens, preferred in the "
                                         "selected order. secp256r1 needs the privacyIDEA Authenticator app "
                                         "4.9.0 or higher."),
                               'group': "PUSH",
                               'multiple': True,
                               'ordered': True,
                               'value': [PushKeyAlgorithm.SECP256R1.value, PushKeyAlgorithm.RSA_4096.value]
                           }
                       },
                       SCOPE.AUTH: {
                           PushAction.MOBILE_TEXT: {
                               'type': 'str',
                               'desc': _(
                                   'The question the user sees on his mobile phone. Several tags like {serial} and '
                                   '{client_ip} can be used as parameters.'),
                               'group': 'PUSH'
                           },
                           PushAction.MOBILE_TITLE: {
                               'type': 'str',
                               'desc': _('The title of the notification, the user sees on his mobile phone.'),
                               'group': 'PUSH'
                           },
                           PushAction.SSL_VERIFY: {
                               'type': 'str',
                               'desc': _('The smartphone needs to verify SSL during authentication. (default 1)'),
                               'group': "PUSH",
                               'value': ["0", "1"]
                           },
                           PushAction.REQUIRE_PRESENCE: {
                               'type': 'bool',
                               'desc': _('Require the user to confirm the login with a presence check.'),
                               'group': 'PUSH'
                           },
                           PushAction.PUSH_CODE_TO_PHONE: {
                               'type': 'bool',
                               'desc': _('Require the user to confirm the login with an OTP that is received in the'
                                         ' smartphone app. push_require_presence has precedence over this. '
                                         'It is not compatible with push_wait.'),
                               'group': 'PUSH'
                           },
                           PushAction.PUSH_CODE_TO_PHONE_MESSAGE: {
                               'type': 'str',
                               'desc': _('The message that is shown above the code on the smartphone.'),
                               'group': 'PUSH'
                           },
                           PushAction.CHALLENGE_TEXT: {
                               'type': 'str',
                               'desc': _('Use an alternative challenge text for telling the '
                                         'user to confirm the authentication on his mobile device.')
                                       + " " + comma_escape_text,
                               'group': 'PUSH'
                           },
                           PushAction.PRESENCE_OPTIONS: {
                               'type': 'str',
                               'desc': _('The options that can be presented to the user to confirm the login. '
                                         '<code>ALPHABETIC</code>: A-Z, <code>NUMERIC</code>: 01-99, '
                                         '<code>CUSTOM</code>: user defined. '
                                         'Does only apply if <em>{0!s}</em> is set.').format(
                                   PushAction.REQUIRE_PRESENCE),
                               'group': 'PUSH',
                               'value': [x for x in PushPresenceOptions.__members__],
                           },
                           PushAction.PRESENCE_CUSTOM_OPTIONS: {
                               'type': 'str',
                               'desc': _('Custom options that can be presented to the user to confirm the login. '
                                         'The string must contain at least 2 options and should be unique. '
                                         'The options are separated by <code>:</code>. '
                                         'e.g.: <code>01:02:03:1A:1B:1C</code>. '
                                         'Does only apply if <em>{0!s}</em> is set '
                                         'to <code>CUSTOM</code>.').format(PushAction.PRESENCE_OPTIONS),
                               'group': 'PUSH'
                           },
                           PushAction.PRESENCE_NUM_OPTIONS: {
                               'type': 'int',
                               'desc': _('The number of options the user is presented with to confirm the login. '
                                         'Does only apply if <em>{0!s}</em> is set.').format(
                                   PushAction.REQUIRE_PRESENCE),
                               'group': 'PUSH',
                               'value': ALLOWED_NUMBER_OF_OPTIONS
                           },
                           PushAction.WAIT: {
                               'type': 'int',
                               'desc': _('Wait for number of seconds for the user to confirm the challenge in the '
                                         'first request.'),
                               'group': 'PUSH'
                           },
                           PushAction.ALLOW_POLLING: {
                               'type': 'str',
                               'desc': _('Configure whether to allow push tokens to poll for challenges'),
                               'group': 'PUSH',
                               'value': [PushAllowPolling.ALLOW,
                                         PushAllowPolling.DENY,
                                         PushAllowPolling.TOKEN],
                               'default': PushAllowPolling.ALLOW
                           }
                       }
                   },
               }

        if key:
            ret = res.get(key, {})
        else:
            if ret == 'all':
                ret = res

        return ret

    @log_with(log)
    def use_for_authentication(self, options: dict) -> bool:
        # A disabled PUSH token has to be removed from the list of checked tokens.
        return self.is_active()

    @log_with(log)
    def update(self, param: dict, reset_failcount: bool = True) -> None:
        """
        process the initialization parameters

        We need to distinguish the first authentication step
        and the second authentication step.

        1. step:
            ``param`` contains:

            - ``type``
            - ``genkey``

        2. step:
            ``param`` contains:

            - ``serial``
            - ``fbtoken``
            - ``pubkey``
            - ``enrollment_credential``
            - ``capabilities`` (optional, only read to name the key algorithms of the app in an
              error message, it is not stored)

            The key type of ``pubkey`` must be allowed by the enrollment policy ``push_key_algorithms``,
            otherwise a ``ParameterError`` is raised, which the API answers with the HTTP status 400.
            The token then stays in the state ``clientwait``.

        :param param: dict of initialization parameters
        :type param: dict

        :return: nothing
        """
        upd_param = {}
        for k, v in param.items():
            upd_param[k] = v

        if "serial" in upd_param and "fbtoken" in upd_param and "pubkey" in upd_param:
            # We are in step 2:
            if self.token.rollout_state != RolloutState.CLIENTWAIT:
                raise ParameterError("Invalid state! The token you want to enroll is not in the state 'clientwait'.")
            enrollment_credential = get_required(upd_param, "enrollment_credential")
            stored_credential = self.get_tokeninfo("enrollment_credential")
            if not (stored_credential and isinstance(enrollment_credential, str)
                    and safe_compare(stored_credential, enrollment_credential)):
                raise ParameterError("Invalid enrollment credential. You are not authorized to finalize this token.")
            # Check the key of the smartphone before the token leaves the state 'clientwait',
            # so an updated app can still finish the enrollment after a failure.
            pubkey = upd_param.get("pubkey")
            if not isinstance(pubkey, str):
                raise ParameterError("Invalid public key of the smartphone.")
            try:
                smartphone_public_key = _load_public_key(pubkey)
            except (ValueError, TypeError, UnsupportedAlgorithm) as e:
                log.debug(f"Could not load the public key of the smartphone: {e}")
                raise ParameterError("Invalid public key of the smartphone.")
            key_algorithm = _get_key_algorithm(smartphone_public_key)
            allowed_key_algorithms = _get_allowed_key_algorithms(self.get_tokeninfo(KEY_ALGORITHMS))
            # The capabilities of the app are only read for the log and the error message, not stored
            smartphone_key_algorithms = _get_smartphone_key_algorithms(upd_param.get("capabilities"))
            log.debug(f"The smartphone reports the key algorithms {smartphone_key_algorithms}.")
            if key_algorithm not in allowed_key_algorithms:
                if key_algorithm == PushKeyAlgorithm.RSA_4096:
                    message = f"This enrollment requires one of the key algorithms {', '.join(allowed_key_algorithms)}"
                    if smartphone_key_algorithms and any(algorithm in allowed_key_algorithms
                                                         for algorithm in smartphone_key_algorithms):
                        raise ParameterError(f"{message}, but the privacyIDEA Authenticator app sent a key of the "
                                             f"algorithm {key_algorithm}. Please scan the QR code again.")
                    if smartphone_key_algorithms:
                        message += (", but the privacyIDEA Authenticator app supports only "
                                    f"{', '.join(smartphone_key_algorithms)}")
                    raise ParameterError(f"{message}. Please update the privacyIDEA Authenticator app "
                                         "and scan the QR code again.")
                raise ParameterError(f"The key algorithm {key_algorithm} is not allowed for this enrollment.")
            self.remove_tokeninfo("enrollment_credential")
            self.token.rollout_state = "enrolled"
            self.token.active = True
            self.write_tokeninfo(PUBLIC_KEY_SMARTPHONE, upd_param.get("pubkey"))
            self.write_tokeninfo("firebase_token", upd_param.get("fbtoken"))
            # create a keypair for the server side of the same type as the smartphone key.
            if key_algorithm == PushKeyAlgorithm.SECP256R1:
                ecc_keys = generate_keypair_ecc(PushKeyAlgorithm.SECP256R1)
                pem_keys = ecc_key_pair_to_b64url_str(public_key=ecc_keys.public_key,
                                                      private_key=ecc_keys.private_key)
                pub_key, priv_key = pem_keys.public_key, pem_keys.private_key
            else:
                pub_key, priv_key = generate_keypair(4096)
            self.write_tokeninfo(PUBLIC_KEY_SERVER, pub_key)
            self.write_tokeninfo(PRIVATE_KEY_SERVER, priv_key, "password")
            self.write_tokeninfo(KEY_ALGORITHM, key_algorithm)

        elif "genkey" in upd_param:
            # We are in step 1:
            upd_param["2stepinit"] = 1
            self.write_tokeninfo("enrollment_credential", geturandom(20, hex=True))
            # We also store the Firebase config, that was used during the enrollment.
            self.write_tokeninfo(PushAction.FIREBASE_CONFIG, param.get(PushAction.FIREBASE_CONFIG))
            # and the key algorithms the enrollment policy allows for the smartphone
            self.write_tokeninfo(KEY_ALGORITHMS,
                                 " ".join(_get_allowed_key_algorithms(param.get(PushAction.KEY_ALGORITHMS))))
        else:
            raise ParameterError("Invalid Parameters. Either provide (genkey) or (serial, fbtoken, pubkey).")

        TokenClass.update(self, upd_param, reset_failcount)

    @log_with(log)
    def get_init_detail(self, params: dict = None, user: User = None) -> dict:
        """
        This returns the init details during enrollment.

        In the 1st step the QR Code is returned.
        """
        response_detail = TokenClass.get_init_detail(self, params, user)
        if "otpkey" in response_detail:
            del response_detail["otpkey"]
        params = params or {}
        policy_params = params.get("policies", {})
        user = user or User()
        tokenlabel = params.get("tokenlabel", "<s>")
        tokenissuer = params.get("tokenissuer", "privacyIDEA")
        sslverify = get_optional(policy_params, PushAction.SSL_VERIFY, default="1")
        if sslverify not in ["0", "1"]:
            sslverify = "1"
        # Add rollout state the response
        response_detail['rollout_state'] = self.token.rollout_state

        extra_data = {"enrollment_credential": self.get_tokeninfo("enrollment_credential")}
        imageurl = params.get("appimageurl")
        if imageurl:
            extra_data.update({"image": imageurl})
        if self.token.rollout_state == RolloutState.CLIENTWAIT:
            # Get enrollment values from the policy
            registration_url = get_required(policy_params, PushAction.REGISTRATION_URL)
            ttl = policy_params.get(PushAction.TTL, "10")
            # Get the values from the configured PUSH config
            push_gateway_identifier = policy_params.get(PushAction.FIREBASE_CONFIG)
            if push_gateway_identifier != POLL_ONLY:
                push_gateways = _get_push_gateways(identifier=push_gateway_identifier)
                if len(push_gateways) != 1:
                    raise ParameterError("Unknown or incompatible push gateway configuration!")
            # this allows to upgrade our crypto
            extra_data["v"] = 1
            extra_data["serial"] = self.get_serial()
            extra_data["sslverify"] = sslverify
            extra_data["poll_only"] = push_gateway_identifier == POLL_ONLY
            extra_data["capabilities"] = SERVER_ENROLLMENT_CAPABILITIES_JSON
            # The key algorithms the policy wants, in the order of preference. Only when the policy
            # wants anything else than only RSA 4096, an app without the parameter uses RSA 4096.
            key_algorithms = _get_allowed_key_algorithms(policy_params.get(PushAction.KEY_ALGORITHMS))
            if key_algorithms != [PushKeyAlgorithm.RSA_4096.value]:
                extra_data[KEY_ALGORITHM] = ",".join(key_algorithms)

            # enforce App pin
            if params.get(PolicyAction.FORCE_APP_PIN):
                extra_data.update({'pin': True})
            if params.get(PolicyAction.APP_FORCE_UNLOCK):
                extra_data.update({'app_force_unlock': params.get(PolicyAction.APP_FORCE_UNLOCK)})

            # Get scheme to use
            pia_scheme = policy_params.get(PushAction.USE_PIA_SCHEME, False)

            # We display this during the first enrollment step!
            qr_url = create_push_token_url(url=registration_url,
                                           user=user.login,
                                           realm=user.realm,
                                           serial=self.get_serial(),
                                           tokenlabel=tokenlabel,
                                           issuer=tokenissuer,
                                           user_obj=user,
                                           extra_data=extra_data,
                                           ttl=ttl,
                                           pia_scheme=pia_scheme)
            response_detail["pushurl"] = {"description": _("URL for privacyIDEA Push Token"),
                                          "value": qr_url,
                                          "img": create_img(qr_url)
                                          }

            response_detail["enrollment_credential"] = self.get_tokeninfo("enrollment_credential")

        elif self.token.rollout_state == RolloutState.ENROLLED:
            # in the second enrollment step we return the public key of the server to the smartphone.
            pubkey = strip_pem_headers(self.get_tokeninfo(PUBLIC_KEY_SERVER))
            if self.get_tokeninfo(KEY_ALGORITHM) == PushKeyAlgorithm.SECP256R1:
                # ECDSA is new in the app, so its key is sent without any whitespace
                pubkey = "".join(pubkey.split())
            response_detail["public_key"] = pubkey

        return response_detail

    @staticmethod
    def _check_timestamp_in_range(timestamp: str, window: int) -> None:
        """ Check if the timestamp is a valid timestamp and if it matches the time window.

        If the check fails a privacyIDEA error is thrown.

        :param timestamp: A timestamp in iso format, either with a timezone or UTC is assumed
        :type timestamp: str
        :param window: Time window in minutes. The timestamp must lie within the
                       range of -window to +window of the current time.
        :type window: int
        """
        try:
            ts = isoparse(timestamp)
        except (ValueError, TypeError) as _e:
            log.debug(f'{traceback.format_exc()}')
            raise PrivacyIDEAError(f'Could not parse timestamp {timestamp}. ISO-Format required.')
        td = timedelta(minutes=window)
        # We don't know if the passed timestamp is timezone aware. If no
        # timezone is passed, we assume UTC
        if ts.tzinfo:
            # We consider the timezone of the given timestamp
            now = datetime.now(ts.tzinfo)
        else:
            # If a timestamp without timezone is given, we assume it is UTC
            now = datetime.now(UTC)
            # We need to add the timezone UTC to the naive timestamp
            ts = ts.replace(tzinfo=UTC)
        if not (now - td <= ts <= now + td):
            raise PrivacyIDEAError(f'Timestamp {timestamp} not in valid range.')

    @classmethod
    def _handle_enrollment_step2(cls, serial: str, request_data: dict) -> tuple[bool, dict]:
        log.debug("Do the 2nd step of the enrollment.")
        try:
            token = get_one_token(serial=serial, tokentype="push", rollout_state=RolloutState.CLIENTWAIT)
            token.update(request_data)
            # in case of validate/check enrollment
            challenges = get_challenges(serial=serial)
            if (challenges and challenges[0].is_valid()
                    and challenges[0].get_session() == ChallengeSession.ENROLLMENT):
                challenges[0].set_otp_status(True)
                # The smartphone registered within the answer window; extend the
                # expiration so the pending /validate/check can finalize the
                # enrollment even though scanning and confirming took some time.
                extend_finalize_window(challenges[0])
                # Explicit save commits the DB-backed Challenge - the DTO
                # auto-saves itself, but Challenge.set_otp_status is just
                # an in-memory mutation. Without this commit, a later
                # exception in the same request would roll back the
                # answered state for DB-only deployments.
                challenges[0].save()
        except ResourceNotFoundError:
            raise ResourceNotFoundError("No token with this serial number in the rollout state 'clientwait'.")
        init_detail_dict = request_data

        details = token.get_init_detail(init_detail_dict)
        return True, details

    @staticmethod
    def _challenge_answerable(challenge: "Challenge | ChallengeDTO", challenge_data: dict | str) -> bool:
        """
        Whether the smartphone may still act on this challenge.

        It must be open in the generic sense (not expired, not already answered,
        not refused) and - for code_to_phone - the smartphone must not have already
        confirmed. code_to_phone keeps ``otp_valid`` False until the user submits the
        display_code, so ``is_open()`` alone cannot tell that the smartphone step is
        done; a replayed confirm would otherwise regenerate (and leak) a fresh
        display_code.
        """
        if not challenge.is_open():
            return False
        if (isinstance(challenge_data, dict) and challenge_data.get("mode") == PushMode.CODE_TO_PHONE
                and challenge_data.get("smartphone_confirmed")):
            return False
        return True

    @classmethod
    def _handle_auth_response(cls, g: Any, serial: str, request_data: dict) -> tuple[bool, dict]:
        log.debug("Handling the authentication response from the smartphone.")
        signature = get_optional(request_data, "signature")
        decline = is_true(get_optional(request_data, "decline", default=False))
        decline_reason = get_optional(request_data, "decline_reason")
        presence_answer = get_optional(request_data, "presence_answer")

        token = get_one_token(serial=serial, tokentype="push")
        if not filter_authentication_tokens([token]):
            return False, {PUSH_AUTH_EVENT: AuthEventType.NO_TOKEN}
        public_key = _load_public_key(token.get_tokeninfo(PUBLIC_KEY_SMARTPHONE))
        challenges = get_challenges(serial=serial)
        result = False
        details = {}
        answer_status = None
        answer_reason = None
        answer_transaction_id = None
        signature_verified = False
        matched_transaction_id = None

        if challenges:
            # There are valid challenges, so we check this signature
            for challenge in challenges:
                challenge_data = challenge.get_data()
                # Only act on a challenge the smartphone can still answer (valid, not declined, not answered)
                if not cls._challenge_answerable(challenge, challenge_data):
                    continue
                # Re-construct the signature data and then verify the signature
                sign_data = f"{challenge.challenge}|{serial}"
                if decline:
                    sign_data += "|decline"
                    # The reason is part of the signed payload only when present,
                    # so old apps (decline without a reason) still verify and a
                    # MITM cannot downgrade "unknown_trigger" into "cancelled".
                    if decline_reason:
                        sign_data += f"|{decline_reason}"
                if presence_answer:
                    sign_data += f"|{presence_answer}"
                try:
                    _verify(public_key, b32decode(signature), sign_data.encode("utf8"))
                    log.debug(f"Found matching challenge {challenge}.")
                    result = True
                    signature_verified = True
                    matched_transaction_id = challenge.transaction_id
                    if decline:
                        # A decline always takes effect. An absent reason (legacy apps) is a plain
                        # decline; a present-but-unrecognized reason is a signed value this
                        # server version does not know yet (app/server skew) - still a plain
                        # decline, but logged so the vocabulary drift is visible.
                        if decline_reason == PushDeclineReason.CANCELLED:
                            session = ChallengeSession.CANCELLED
                        else:
                            if decline_reason and decline_reason not in KNOWN_DECLINE_REASONS:
                                log.info(f"Unknown push decline_reason {decline_reason!r} for token {serial}; "
                                         "recording as a plain decline.")
                            session = ChallengeSession.DECLINED
                        challenge.set_session(session)
                        answer_status = CHALLENGE_REFUSAL_STATUS[session]
                        answer_reason = decline_reason
                        answer_transaction_id = challenge.transaction_id
                    else:
                        # Verify the presence_answer which is stored in the challenge data.
                        if (challenge_data.get("mode") == PushMode.REQUIRE_PRESENCE and presence_answer):
                            correct_answer = challenge_data.get("correct_answer")
                            if presence_answer != correct_answer:
                                log.debug(f"Challenge data ({challenge_data}) does not match "
                                          f"given presence answer ({presence_answer})!")
                                result = False
                            else:
                                # Presence answer matches, mark the challenge as answered
                                challenge.set_otp_status(True)
                        # Check if presence_answer is missing, but it is required
                        elif (challenge_data.get("mode") == PushMode.REQUIRE_PRESENCE
                              and not presence_answer):
                            log.warning("'push_require_presence' Policy is set but the presence answer "
                                        "is not present in the smartphone request!")
                            result = False
                        # Code to Phone: smartphone has confirmed, now generate a number to show and
                        # save it to the challenge.
                        elif challenge_data.get("mode") == PushMode.CODE_TO_PHONE:
                            display_code = "".join([str(secrets.randbelow(10))
                                                    for _ in range(CODE_TO_PHONE_DISPLAY_CODE_LENGTH)])
                            challenge_data["smartphone_confirmed"] = True
                            challenge_data["display_code"] = display_code
                            challenge.set_data(challenge_data)
                            # Do NOT mark otp_valid yet; the client still needs to send the display_code.
                            details["display_code"] = display_code
                            details["message"] = request_data.get(PushAction.PUSH_CODE_TO_PHONE_MESSAGE) or str(
                                DEFAULT_MOBILE_TEXT_CODE_TO_PHONE)
                        else:
                            challenge.set_otp_status(True)
                        if result:
                            answer_status = ("confirmed" if challenge_data.get("mode") == PushMode.CODE_TO_PHONE
                                             else "accept")
                            answer_transaction_id = challenge.transaction_id
                    if result:
                        # The smartphone answered (accepted, declined or - for
                        # code_to_phone - confirmed) within the answer window.
                        # Extend the expiration so the client can still finalize.
                        # A failed presence answer leaves result False, keeping
                        # the original validity so the user can retry.
                        extend_finalize_window(challenge)
                    # Explicit save commits the DB-backed Challenge - the
                    # DTO auto-saves itself, but Challenge.set_* mutators
                    # are in-memory only. Without this commit, the verify
                    # state would not persist on DB-only deployments.
                    challenge.save()
                except InvalidSignature as _e:
                    pass
                except StaleDataError:
                    # The challenge row was deleted concurrently while we were committing the
                    # answer (e.g. a push_wait timeout firing at the same instant). The answer
                    # is moot, so treat it as a non-match instead of failing the request. Clear
                    # any details already collected.
                    db.session.rollback()
                    result = False
                    details = {}
                    # rollback() expires every challenge object in the session, so re-reading a
                    # not-yet-checked sibling below would re-fetch it from the DB - raising an
                    # uncaught ObjectDeletedError if that row was deleted concurrently too. A unique
                    # nonce matches at most one challenge, so break: there is nothing left to check.
                    break

        if result and answer_status:
            _log_challenge_answer(g, answer_transaction_id, answer_status, answer_reason)

        # Classify the smartphone's response for the authentication log.
        details[PUSH_AUTH_EVENT] = AuthEventType.CHALLENGE_ANSWERED_FAIL
        if signature_verified:
            if decline:
                details[PUSH_AUTH_EVENT] = DECLINE_REASON_AUTH_EVENTS.get(decline_reason,
                                                                          AuthEventType.CHALLENGE_DECLINED)
                details[AUTH_EVENT_REASON_KEY] = str(AuthEventReason.CHALLENGE_DECLINED_ON_DEVICE)
            elif "display_code" in details:
                details[PUSH_AUTH_EVENT] = AuthEventType.CHALLENGE_CONTINUED
            elif result:
                details[PUSH_AUTH_EVENT] = AuthEventType.CHALLENGE_ANSWERED_OUT_OF_BAND

        # Carry the answered challenge's transaction_id up so the /ttype/push row correlates with the rest of the
        # attempt.
        if matched_transaction_id is None and len(challenges) == 1:
            matched_transaction_id = challenges[0].transaction_id
        details[PUSH_AUTH_TRANSACTION_ID] = matched_transaction_id

        return result, details

    @classmethod
    def _handle_firebase_update(cls, serial: str, request_data: dict) -> tuple[bool, dict]:
        log.debug("Updating the firebase token of the smartphone.")
        timestamp = get_required(request_data, 'timestamp')
        signature = get_required(request_data, 'signature')
        # First, check if the timestamp is in the required span
        cls._check_timestamp_in_range(timestamp, UPDATE_FB_TOKEN_WINDOW)
        try:
            token = get_one_token(serial=serial, tokentype=cls.get_class_type())
            public_key = _load_public_key(token.get_tokeninfo(PUBLIC_KEY_SMARTPHONE))
            sign_data = "{new_fb_token}|{serial}|{timestamp}".format(**request_data)
            _verify(public_key, b32decode(signature), sign_data.encode("utf8"))
            # If the timestamp and signature are valid, we update the token
            token.write_tokeninfo('firebase_token', request_data['new_fb_token'])
            return True, {}
        except (ResourceNotFoundError, ParameterError, TypeError,
                InvalidSignature, ConfigAdminError, BinasciiError) as e:
            # To avoid disclosing information, we always fail with an invalid
            # signature error, even if the token with the serial could not be found
            log.debug(f'{traceback.format_exc()}')
            log.info(f'The following error occurred during the signature check: "{e}"')
            raise PrivacyIDEAError('Could not verify signature!')

    @classmethod
    def _api_endpoint_post(cls, g, request_data: dict) -> tuple[bool, dict]:
        """ Handle all POST requests to the api endpoint

        :param request_data: Dictionary containing the parameters of the request
        :type request_data: dict
        :returns: The result of handling the request and a dictionary containing
                  the details of the request handling
        :rtype: (bool, dict)
        """
        serial = get_required(request_data, "serial")

        if all(k in request_data for k in ("fbtoken", "pubkey")):
            return cls._handle_enrollment_step2(serial, request_data)
        elif "signature" in request_data and "new_fb_token" not in request_data:
            # The conditional-access pre-check runs ONLY here, on the authentication path (the signed challenge
            # answer) - never on enrollment or firebase token updates. The smartphone sends only the serial, so
            # the owner is resolved from it, and the answer is refused before the signature is verified.
            #
            # PUSH_ANSWER_REJECTION describes how this endpoint answers a refusal - an ordinary failed answer here
            # carries no detail at all, unlike /validate/* - and the pre-check resolves the wording against it, so
            # rejection.message is already what to say and nothing here decides it again. The pre-check is the only
            # thing that reports a restriction, and only on the answers it refuses: a restriction *this* answer
            # trips speaks from the next one.
            from privacyidea.api.lib.conditional_access import (PUSH_ANSWER_REJECTION,
                                                                conditional_access_rejection)
            rejection = conditional_access_rejection(cls._resolve_token_owner(serial), PUSH_ANSWER_REJECTION)
            if rejection is not None:
                return False, ({"message": rejection.message} if rejection.message else {})
            return cls._handle_auth_response(g, serial, request_data)
        elif all(k in request_data for k in ('new_fb_token', 'timestamp', 'signature')):
            return cls._handle_firebase_update(serial, request_data)
        else:
            raise ParameterError("Missing parameters!")

    @staticmethod
    def _resolve_token_owner(serial: str) -> User:
        """
        Resolve the owner of the push token addressed by *serial* for the
        conditional-access pre-check. Returns an empty :class:`User` when the
        serial is missing or the token has no resolvable owner - deliberately: the
        answer is verified by its signature, so identity resolution must never be
        what refuses it (a directory outage would fail a valid answer, with no
        recovery path from the phone).

        That fallback bypasses nothing, because this gate is not what grants the
        login: the polling ``/validate/check`` carries the user and is gated on the
        resolved identity. Only ``push_wait`` has no second gate - its trigger leg
        is gated at request start, so a lock created during the wait is caught by
        neither.
        """
        if not serial:
            return User()
        try:
            return get_one_token(serial=serial).user or User()
        except Exception as ex:
            log.debug(f"Conditional-access pre-check could not resolve the owner of token {serial}: {ex!r}")
            return User()

    def _get_existing_challenge_data(self, transaction_id: str | None, push_mode: PushMode) -> dict | None:
        """
        Load challenge data for the given transaction and push mode.

        :param transaction_id: The transaction to read; without one there is no challenge to read from
        :param push_mode: The push mode the challenge must have
        :return: The data of a valid push challenge of the transaction with this mode, or None
        """
        if not transaction_id:
            return None
        challenges = get_challenges(transaction_id=transaction_id)
        for c in challenges:
            if not c.is_valid():
                continue
            c_data = c.get_data()
            if c_data.get("type", "") == "push" and c_data.get("mode") == push_mode:
                return c_data
        return None

    def _handle_presence_challenge(self, options: dict, transaction_id: str) -> tuple[dict, list, str]:
        current_presence_options = []
        correct_presence_option = ""

        if options.get("push_triggered"):
            c_data = self._get_existing_challenge_data(transaction_id, PushMode.REQUIRE_PRESENCE)
            if c_data:
                current_presence_options = c_data.get("options")
                correct_presence_option = c_data.get("correct_answer")

        if not current_presence_options:
            available_presence_options = _get_presence_options(options)
            num_option = int(get_action_values_from_options(
                SCOPE.AUTH, PushAction.PRESENCE_NUM_OPTIONS,
                options) or DEFAULT_NUMBER_OF_PRESENCE_OPTIONS)
            num_option = (num_option if num_option in ALLOWED_NUMBER_OF_OPTIONS
                          else DEFAULT_NUMBER_OF_PRESENCE_OPTIONS)
            if num_option > len(available_presence_options):
                log.warning(f"The required number of presence options exceeds "
                            f"the number of available presence options ({num_option} "
                            f"!= {len(available_presence_options)})")
                num_option = len(available_presence_options)
            current_presence_options = random.sample(available_presence_options,
                                                     num_option)
            correct_presence_option = secrets.choice(current_presence_options)

        data = {
            "type": "push",
            "mode": PushMode.REQUIRE_PRESENCE,
            "options": current_presence_options,
            "correct_answer": correct_presence_option
        }
        return data, current_presence_options, correct_presence_option

    @classmethod
    def _api_endpoint_get(cls, g: Any, request_data: dict) -> list:
        """
        Handle all GET requests to the api endpoint.

        Currently, this is only used for polling.
        :param g: The Flask context
        :param request_data: Dictionary containing the parameters of the request
        :type request_data: dict
        :returns: Result of the polling operation, 'True' if an unanswered and
                  matching challenge exists, 'False' otherwise.
        :rtype: bool
        """
        # By default, we allow polling if the policy is not set.
        allow_polling = get_action_values_from_options(
            SCOPE.AUTH, PushAction.ALLOW_POLLING,
            options={'g': g}) or PushAllowPolling.ALLOW
        if allow_polling == PushAllowPolling.DENY:
            raise PolicyError('Polling not allowed!')
        serial = get_required(request_data, "serial")
        timestamp = get_required(request_data, 'timestamp')
        signature = get_required(request_data, 'signature')
        # first check if the timestamp is in the required span
        cls._check_timestamp_in_range(timestamp, POLL_TIME_WINDOW)
        # now check the signature
        # first get the token
        try:
            token = get_one_token(serial=serial, tokentype=cls.get_class_type())
            # If the push_allow_polling policy is set to "token" we also
            # need to check the POLLING_ALLOWED tokeninfo. If it evaluated
            # to 'False', polling is not allowed for this token. If the
            # tokeninfo value evaluates to 'True' or is not set at all,
            # polling is allowed for this token.
            if allow_polling == PushAllowPolling.TOKEN:
                if not is_true(token.get_tokeninfo(POLLING_ALLOWED, default='True')):
                    log.debug(f'Polling not allowed for pushtoken {serial} due to tokeninfo.')
                    raise PolicyError('Polling not allowed!')
            public_key = _load_public_key(token.get_tokeninfo(PUBLIC_KEY_SMARTPHONE))
            sign_data = "{serial}|{timestamp}".format(**request_data)
            _verify(public_key, b32decode(signature), sign_data.encode("utf8"))
            # The signature was valid now check for an open challenge
            # we need the private server key to sign the smartphone data
            private_key = token.get_tokeninfo(PRIVATE_KEY_SERVER)
            # We need the registration URL for the challenge
            registration_url = get_action_values_from_options(SCOPE.ENROLL, PushAction.REGISTRATION_URL,
                                                              options={'g': g})
            if not registration_url:
                raise ResourceNotFoundError('There is no registration_url defined for the '
                                            f' pushtoken {serial}. You need to define a push_registration_url '
                                            'in an enrollment policy.')
            options = {"g": g}
            open_challenges = []
            db_challenges = get_challenges(serial=serial)
            for challenge in db_challenges:
                challenge_data = challenge.get_data()
                # Only offer challenges the smartphone can still answer - same invariant
                # the answer endpoint enforces (open, and for code_to_phone not already
                # confirmed). This skips expired, answered, declined and cancelled ones.
                if not cls._challenge_answerable(challenge, challenge_data):
                    continue
                # The mode determines what we return to the smartphone. code_to_phone step 1
                # is presented as a standard challenge (no display_code, no presence options).
                presence_options = None
                if challenge_data.get("mode") == PushMode.REQUIRE_PRESENCE:
                    presence_options = challenge_data.get("options")
                # then return the necessary smartphone data to answer the challenge
                smartphone_data = _build_smartphone_data(token, challenge.challenge, registration_url, private_key,
                                                         options, presence_options,
                                                         notification=challenge_data.get("notification"))
                open_challenges.append(smartphone_data)
            # return the challenges as a list in the result value
            result = open_challenges
        except (ResourceNotFoundError, ParameterError,
                InvalidSignature, ConfigAdminError, BinasciiError) as e:
            # to avoid disclosing information we always fail with an invalid
            # signature error even if the token with the serial could not be found
            log.debug(f'{traceback.format_exc()}')
            log.info(f'The following error occurred during the signature check: "{e}"')
            raise PrivacyIDEAError('Could not verify signature!')

        return result

    @classmethod
    def api_endpoint(cls, request: Any, g: Any) -> tuple[str, str]:
        """
        This provides a function which is called by the API endpoint
        ``/ttype/push`` which is defined in :doc:`../../api/ttype`

        The method returns a tuple ``("json", {})``

        This endpoint provides several functionalities:

        - It is used for the 2nd enrollment step of the smartphone.
          It accepts the following parameters:

            .. sourcecode:: http

              POST /ttype/push HTTP/1.1
              Host: https://yourprivacyideaserver

              serial=<token serial>
              enrollment_credential=<credential from the enrollment URL>
              fbtoken=<Firebase token>
              pubkey=<public key>
              capabilities=<capabilities of the app>   (optional)

          ``capabilities`` is the JSON object form of the capabilities of the app, for example
          ``{"decline_reason":true,"key_algorithm":{"values":["rsa_4096","secp256r1"]}}``, if the enrollment
          URL contained the parameter ``capabilities``. Older apps send the array of capability names
          (``["decline_reason"]``) or no ``capabilities`` at all. The server reads it only to name the key
          algorithms of the app in an error message and does not store it.

          If the key type of ``pubkey`` is not allowed by the enrollment policy ``push_key_algorithms``,
          the server answers with the HTTP status 400 and the token stays in the state ``clientwait``,
          so the user can scan the same QR code again with an updated app.

        - It is also used when the smartphone sends the signed response
          to the challenge during authentication. The following parameters are accepted:

            .. sourcecode:: http

              POST /ttype/push HTTP/1.1
              Host: https://yourprivacyideaserver

              serial=<token serial>
              signature=<signature over {challenge}|{serial}>

        - The smartphone can also decline the authentication request, by sending
          a response to the server:

            .. sourcecode:: http

              POST /ttype/push HTTP/1.1
              Host: https://yourprivacyideaserver

              serial=<token serial>
              decline=1
              decline_reason=<unknown_trigger|cancelled>   (optional)
              signature=<signature over {challenge}|{serial}|decline[|{decline_reason}]

          ``decline_reason`` distinguishes the two decline events for the
          authentication log: ``unknown_trigger`` (the user did not trigger this
          request) maps to the ``challenge_declined`` session, ``cancelled`` (the
          user triggered it but aborted) to the ``challenge_cancelled`` session.
          It is signed only when present, so declines from older apps (no
          reason) keep working and map to ``challenge_declined``.

        - In some cases the Firebase service changes the token of a device. This
          needs to be communicated to privacyIDEA through this endpoint
          (https://github.com/privacyidea/privacyidea/wiki/concept:-PushToken-update-Firebase-device-token):

            .. sourcecode:: http

              POST /ttype/push HTTP/1.1
              Host: https://yourprivacyideaserver

              new_fb_token=<new Firebase token>
              serial=<token serial>
              timestamp=<timestamp>
              signature=SIGNATURE(<new_fb_token>|<serial>|<timestamp>)

        - And it also acts as an endpoint for polling challenges:

            .. sourcecode:: http

              GET /ttype/push HTTP/1.1
              Host: https://yourprivacyideaserver

              serial=<tokenserial>
              timestamp=<timestamp>
              signature=SIGNATURE(<tokenserial>|<timestamp>)

          More on polling can be found here: https://github.com/privacyidea/privacyidea/wiki/concept%3A-pushtoken-poll

        :param request: The Flask request
        :param g: The Flask global object g
        :return: The json string representing the result dictionary
        :rtype: tuple("json", str)
        """
        details = {}
        if request.method == 'POST':
            result, details = cls._api_endpoint_post(g, request.all_data)
        elif request.method == 'GET':
            result = cls._api_endpoint_get(g, request.all_data)
        else:
            raise PrivacyIDEAError(f'Method {request.method} not allowed in \'api_endpoint\' for push token.')

        # Hand the classified auth response to the api layer for logging
        setattr(g, PUSH_AUTH_EVENT, details.pop(PUSH_AUTH_EVENT, None))
        push_reason = details.pop(AUTH_EVENT_REASON_KEY, None)
        # Handed on as the list the log records: this path classifies at most one reason.
        setattr(g, PUSH_AUTH_REASON, [str(push_reason)] if push_reason else [])
        setattr(g, PUSH_AUTH_TRANSACTION_ID, details.pop(PUSH_AUTH_TRANSACTION_ID, None))
        return "json", prepare_result(result, details=details)

    @log_with(log, hide_args=[1])
    def is_challenge_request(self, passw: str, user: User = None, options: dict = None) -> bool:
        """
        check, if the request would start a challenge

        We need to define the function again, to get rid of the
        is_challenge_request-decorator of the base class

        :param passw: password, which might be the pin or pin+otp
        :param user: the user object
        :param options: dictionary of additional request parameters
        :return: returns true or false
        """
        if options.get(PushAction.WAIT):
            # We have a push_wait in the parameters
            return False
        return self.check_pin(passw, user=user, options=options)

    def create_challenge(self, transactionid: str | None = None, options: dict | None = None) -> tuple[
        bool, str, str | None, dict]:
        """
        This method creates a challenge, which is submitted to the user.
        The submitted challenge will be preserved in the challenge
        database.

        If no transaction id is given, the system will create a transaction
        id and return it, so that the response can refer to this transaction.

        :param transactionid: the id of this challenge
        :param options: the request context parameters / data
        :return: tuple of (bool, message, transactionid, attributes)

        The return tuple builds up like this:
        ``bool`` whether a challenge was created in the challenge table. Without a push gateway configured for the
        token, or if the push gateway fails while polling is not allowed, there is none;
        ``message`` which is displayed in the JSON response;
        additional challenge ``reply_dict``, which is displayed in the JSON challenges response.
        :raises ConfigAdminError: if the push gateway of the token does not allow push messages
        :raises ValidateError: if no challenge could be sent and the option ``exception`` is set
        """
        options = options or {}
        # Depending on the mode we have different default messages
        default_message = str(DEFAULT_CHALLENGE_TEXT)

        # Determine if require presence is enabled
        g = options.get("g")
        require_presence = Match.user(g, scope=SCOPE.AUTH, action=PushAction.REQUIRE_PRESENCE,
                                      user_object=options.get("user")).any()
        code_to_phone_enabled = Match.user(g, scope=SCOPE.AUTH, action=PushAction.PUSH_CODE_TO_PHONE,
                                           user_object=options.get("user")).any()
        data = {"type": "push", "mode": PushMode.STANDARD}
        current_presence_options = None
        reply_dict = {}
        client_mode = self.client_mode

        # Handle require_presence or code_to_phone if enabled
        if is_true(require_presence) and not options.get(PushAction.WAIT):
            data, current_presence_options, correct_presence_option = self._handle_presence_challenge(options,
                                                                                                      transactionid)
            reply_dict.update({"presence_answer": correct_presence_option})
        elif is_true(require_presence) and options.get(PushAction.WAIT):
            log.warning("Unable to use 'require_presence' policy with 'push_wait'. "
                        "Disabling 'require_presence' policy!")
        elif is_true(code_to_phone_enabled) and not options.get(PushAction.WAIT):
            # Each token's smartphone confirms its own challenge, so nothing is taken over from another one
            data = {
                "type": "push",
                "mode": PushMode.CODE_TO_PHONE,
                "smartphone_confirmed": False,
            }

            # push_code_to_phone has a different default message
            default_message = _("Please enter the code displayed on your smartphone.")
            client_mode = ClientMode.INTERACTIVE

        # Now potentially get a different message from policies. The push-specific policy
        # takes precedence; fall back to the generic challenge_text policy for backwards
        # compatibility, then to the mode-dependent default.
        message = (get_action_values_from_options(SCOPE.AUTH, PushAction.CHALLENGE_TEXT, options)
                   or get_action_values_from_options(SCOPE.AUTH, PolicyAction.CHALLENGETEXT, options)
                   or default_message)
        message = message.replace(r'\,', ',')

        # Initially we assume there is no error from the push gateway
        res = True
        challenge_created = False
        push_gateway_identifier = self.get_tokeninfo(PushAction.FIREBASE_CONFIG)
        if push_gateway_identifier:
            challenge = b32encode_and_unicode(geturandom())
            if options.get("session") != ChallengeSession.ENROLLMENT:
                # Render and store it while the request of the authenticating client is still
                # at hand: a poll brings the request of the smartphone instead.
                data = data or {}
                notification = _build_mobile_notification(self, options)
                data["notification"] = {
                    "question": _truncate_with_log(notification["question"], MAX_STORED_QUESTION_LENGTH,
                                                   "notification question"),
                    "title": _truncate_with_log(notification["title"], MAX_STORED_TITLE_LENGTH,
                                                "notification title")}
                data = _fit_notification_to_storage_budget(data)
                if push_gateway_identifier != POLL_ONLY:
                    push_gateway = create_sms_instance(push_gateway_identifier)
                    if not push_gateway.allows_push_messages(push_gateway.smsgateway):
                        # The token names a gateway that cannot deliver push messages, which only an
                        # administrator can repair. The error reaches the authenticating user, so log
                        # it here as well - that is where the responsible administrator can find it.
                        log.warning(f"Token {self.token.serial} is configured for the SMS gateway "
                                    f"{push_gateway_identifier!r}, which does not allow push messages.")
                        raise ConfigAdminError(
                            f'SMS gateway "{push_gateway_identifier}" does not support push messages.')
                    registration_url = get_action_values_from_options(
                        SCOPE.ENROLL, PushAction.REGISTRATION_URL, options=options)
                    private_key_pem = self.get_tokeninfo(PRIVATE_KEY_SERVER)
                    push_payload = _build_smartphone_data(self,
                                                          challenge, registration_url,
                                                          private_key_pem, options, current_presence_options,
                                                          notification=data["notification"])
                    log.debug(f"Sending push payload: {push_payload}")
                    device_token = self.get_tokeninfo("firebase_token")
                    try:
                        res = _submit_push_message(push_gateway, push_gateway_identifier,
                                                   device_token, push_payload)
                    except Exception as ex:
                        log.warning(f"Push gateway {push_gateway_identifier!r} raised an exception: {ex!r}")
                        res = False

            # Create the challenge in the challenge table if either the message
            # was successfully submitted to the push gateway or if polling is
            # allowed in general or for this specific token.
            allow_polling = get_action_values_from_options(
                SCOPE.AUTH, PushAction.ALLOW_POLLING, options=options) or PushAllowPolling.ALLOW
            if ((allow_polling == PushAllowPolling.ALLOW or
                 (allow_polling == PushAllowPolling.TOKEN and
                  is_true(self.get_tokeninfo(POLLING_ALLOWED, default='True')))) or res):
                validity = int(get_from_config('DefaultChallengeValidityTime', 120))
                tokentype = self.get_tokentype().lower()
                # Maybe there is a PushChallengeValidityTime...
                lookup_for = tokentype.capitalize() + 'ChallengeValidityTime'
                validity = int(get_from_config(lookup_for, validity))

                # Create the challenge in the database
                db_challenge = create_challenge(self.token.serial,
                                                transaction_id=transactionid,
                                                challenge=challenge,
                                                data=data,
                                                session=options.get("session"),
                                                validitytime=validity)
                self.challenge_janitor()
                transactionid = db_challenge.transaction_id
                challenge_created = True

            # If sending the Push message failed, we log a warning
            if not res:
                log.warning(f"Failed to submit message to push gateway for token {self.token.serial}.")
                if challenge_created:
                    message += " " + ERROR_CHALLENGE_TEXT
                if is_true(options.get("exception")):
                    raise ValidateError("Failed to submit message to push gateway.")
        else:
            log.warning(f"The token {self.token.serial} has no tokeninfo {PushAction.FIREBASE_CONFIG}. "
                        f"The message could not be sent.")
            if is_true(options.get("exception")):
                raise ValidateError("The token has no tokeninfo. Can not send via push gateway.")

        reply_dict.update({"attributes": {"hideResponseInput": client_mode != ClientMode.INTERACTIVE},
                           "client_mode": client_mode})
        if not challenge_created:
            self.auth_details[AUTH_EVENT_REASON_KEY] = AuthEventReason.CHALLENGE_NOT_DELIVERED
            # Without a challenge, the smartphone has nothing to confirm and nothing to poll
            message = str(NOT_SENT_CHALLENGE_TEXT)
        return challenge_created, message, transactionid, reply_dict

    @check_token_locked
    def authenticate(self, passw: str, user: User = None, options: dict = None) -> tuple[bool, int, dict | None]:
        """
        High level interface which covers the check_pin and check_otp
        This is the method that verifies single shot authentication.
        The challenge is sent to the smartphone app and privacyIDEA
        waits for the response to arrive.

        :param passw: the password which could be pin+otp value
        :type passw: string
        :param user: The authenticating user
        :type user: User object
        :param options: dictionary of additional request parameters
        :type options: dict

        :return: returns tuple of

          1. true or false for the pin match,
          2. the otpcounter (int) and the
          3. reply (dict) that will be added as additional information in the
             JSON response of ``/validate/check``.

        :rtype: tuple
        """
        otp_counter = -1
        reply = None
        pin_match = self.check_pin(passw, user=user, options=options)

        # Check policies
        g = options.get("g")
        require_presence = Match.user(g, scope=SCOPE.AUTH, action=PushAction.REQUIRE_PRESENCE,
                                      user_object=user).any()
        code_to_phone = Match.user(g, scope=SCOPE.AUTH, action=PushAction.PUSH_CODE_TO_PHONE,
                                   user_object=user).any()

        code_to_phone_enabled = (is_true(code_to_phone) and not is_true(require_presence)
                                 and not options.get(PushAction.WAIT, False))

        if pin_match:
            if not options.get("valid_token_num"):
                # We should only do push_wait, if we do not already have successfully authenticated tokens!
                waiting = int(options.get(PushAction.WAIT, 20))
                # Trigger the challenge
                challenge_created, message, transaction_id, _attr = self.create_challenge(options=options)
                if not challenge_created:
                    # There is nothing to wait for. create_challenge recorded why, and check_token_list handles the
                    # request like a challenge request that created no challenge.
                    self.auth_details[AUTH_EVENT_TYPE_KEY] = AuthEventType.CHALLENGE_TRIGGER_FAIL
                    return True, -1, {"message": message}

                if code_to_phone_enabled:
                    # code_to_phone: return challenge immediately, no waiting.
                    # The client_mode is INTERACTIVE so the client shows an input field.
                    # The user will enter the display_code after the smartphone confirms.
                    return True, -1, {"transaction_id": transaction_id, "message": message}

                # push_wait writes the CHALLENGE_TRIGGERED row immediately, not at teardown, because the smartphone's
                # answer can arrive mid-wait as a separate /ttype/push request; since attempt rows are read in id
                # order, a later commit would otherwise make the answer appear to precede its own trigger.
                from privacyidea.api.lib.utils import log_authentication
                log_authentication(AuthEventType.CHALLENGE_TRIGGERED, flask_request, user=user or self.user,
                                   serial=self.token.serial, transaction_id=transaction_id, immediate=True)

                # Standard / require_presence: wait for the challenge to be answered
                start_time = time.monotonic()
                challenge_status = None
                while True:
                    db.session.commit()
                    # One scan yields both the answer state and, if the smartphone refused, the reason -
                    # so we do not re-query the challenges just to detect a decline/cancel.
                    state = self._scan_challenge_response(transaction_id)
                    otp_counter = state.otp_counter
                    if state.refused_status:
                        # A refused challenge is terminal - the user will not answer it, so stop
                        # waiting instead of blocking until the timeout, and carry the reason out.
                        challenge_status = state.refused_status
                        break
                    elapsed_time = time.monotonic() - start_time
                    if otp_counter >= 0 or elapsed_time > waiting:
                        break
                    time.sleep(POLL_INTERVAL - (elapsed_time % POLL_INTERVAL))

                if otp_counter < 0:
                    # Timed out: suppress the default MFA_FAIL, since a non-response is not a wrong second factor
                    # (CHALLENGE_TRIGGERED above stays the only row).
                    self.auth_details[SUPPRESS_TERMINAL_EVENT_KEY] = True
                else:
                    # Success: the challenge's transaction_id correlates the terminal LOGIN_SUCCESS row with the
                    # trigger and the out-of-band answer.
                    reply = {LOG_TRANSACTION_ID_KEY: transaction_id}

                # The push_wait transaction_id is never returned to the client, so nothing can
                # poll or redeem this challenge after the loop. Delete it (whether answered,
                # declined or timed out).
                if transaction_id:
                    delete_challenges(serial=self.token.serial, transaction_id=transaction_id)

                # Surface a refusal so the coarse outcome becomes DECLINED (both reasons) with
                # challenge_status carrying the fine distinction, mirroring the polling flow.
                if challenge_status:
                    reply = {"challenge_status": challenge_status}
                    _log_challenge_answer(g, transaction_id, challenge_status)

        elif code_to_phone_enabled and options.get("transaction_id"):
            # Step 2 of code_to_phone: the user submits the display_code shown after
            # the smartphone confirmed. Delegate entirely to check_challenge_response,
            # which enforces transaction_id binding and increments the failcount on
            # wrong codes - avoiding both the unbounded-challenge-scan and the missing
            # failcount increment that a hand-rolled loop here would have.
            otp_counter = self.check_challenge_response(passw=passw, options=options)
            if otp_counter >= 0:
                return True, otp_counter, {}

        return pin_match, otp_counter, reply

    def _scan_challenge_response(self, transaction_id: str | None, passw: str = None) -> _PushChallengeState:
        """
        Scan a transaction's challenges once and return the otp_counter together with the refusal
        status (declined / cancelled) if the smartphone refused. check_challenge_response wraps this
        for the generic ``int`` contract; the push_wait loop reads the refusal directly so it can
        break early without a second query.

        For the code_to_phone mode this is a 2-step process:
        1. Wait for the smartphone to confirm (smartphone_confirmed becomes True in the challenge data).
        2. After confirmation, a display_code is stored in the challenge data. The client must send this
           display_code via /validate/check. The display_code is only used for synchronization, the
           security lies in the smartphone confirmation.

        Without a transaction id there is no challenge to scan: the challenges of other transactions of the token
        must not answer this one.
        """
        state = _PushChallengeState()
        if not transaction_id:
            return state
        challenges = get_challenges(serial=self.token.serial, transaction_id=transaction_id)
        for challenge in challenges:
            # Nothing is finalized on an expired challenge. The smartphone answers within the
            # original validity (the answer window); answering pushes the expiration out by the
            # finalize grace (extend_finalize_window), so a still-answerable or freshly-answered
            # challenge - enrollment included - is valid here. Once the grace elapses the challenge
            # is inert in both backends (Redis evicts the key; the DB row may linger but is_valid()
            # rejects it), closing the window in which a stale answer could be redeemed.
            if not challenge.is_valid():
                continue
            session = challenge.get_session()
            # An enrollment challenge already answered by the smartphone (otp_valid was set during
            # the rollout in _handle_enrollment_step2) finalizes the authentication.
            if session == ChallengeSession.ENROLLMENT:
                _, status = challenge.get_otp_status()
                if status is True:
                    state.otp_counter = 1
                    state.answered_challenge = challenge
                    return state
                continue

            # A refused challenge is terminal; record the reason for the push_wait early break.
            refused_status = CHALLENGE_REFUSAL_STATUS.get(session)
            if refused_status:
                state.refused_status = refused_status
                continue

            data = challenge.get_data()
            if data.get("mode") == PushMode.CODE_TO_PHONE:
                if not data.get("smartphone_confirmed"):
                    # Step 1 not completed yet; smartphone has not confirmed.
                    log.debug("code_to_phone: waiting for smartphone confirmation.")
                    return state
                # Step 2: smartphone has confirmed, check the display_code
                display_code = data.get("display_code", "")
                if display_code and isinstance(passw, str) and safe_compare(display_code, passw):
                    state.otp_counter = 1
                    state.answered_challenge = challenge
                    return state
                elif passw is not None:
                    log.debug("Received the wrong display code for push code_to_phone!")
                    self.inc_failcount()
                    return state
                else:
                    # No passw provided yet (e.g. during polling)
                    return state
            else:
                _, status = challenge.get_otp_status()
                if status is True:
                    # create a positive response
                    state.otp_counter = 1
                    state.answered_challenge = challenge
                    break
        return state

    @check_token_locked
    def check_challenge_response(self, user: User = None, passw: str = None, options: dict = None) -> int:
        """
        This function checks if the challenge for the given transaction_id was marked as answered correctly, if the mode
        is standard or require_presence. In this case, the passw parameter does not matter because the challenge
        has been answered by the smartphone, and we just check if that has happened correctly.

        The actual scan lives in :meth:`_scan_challenge_response` (which also handles the code_to_phone
        2-step process); this wrapper keeps the generic ``int`` contract used by the auth flow.

        :param user: the requesting user
        :param passw: the password (pin+otp)
        :param options: additional arguments from the request, which could
                        be token specific. Usually "transaction_id"
        :return: return otp_counter. If -1, challenge does not match
        """
        options = options or {}
        transaction_id = options.get('transaction_id') or options.get('state')
        if transaction_id is None:
            return -1
        state = self._scan_challenge_response(transaction_id, passw)
        if state.refused_status:
            _log_challenge_answer(options.get("g"), transaction_id, state.refused_status)
            # This request failed because the phone refused the challenge, not because anything was
            # answered wrongly - nothing was answered here at all, since a refused challenge never
            # reaches the response check. Classify it as the refusal so the log says why, and so the
            # failed-attempt rate limits keep leaving a user's own cancellation uncounted: otherwise
            # finalizing after a cancel would put back the CHALLENGE_ANSWERED_FAIL that excluding
            # CHALLENGE_CANCELLED from those templates exists to avoid.
            self.auth_details[AUTH_EVENT_TYPE_KEY] = REFUSAL_STATUS_AUTH_EVENTS[state.refused_status]
            self.auth_details[AUTH_EVENT_REASON_KEY] = AuthEventReason.CHALLENGE_DECLINED_ON_DEVICE
        if state.otp_counter >= 0 and not consume_challenge(state.answered_challenge):
            # Another request already redeemed this approval, so only that one is accepted.
            log.info(f"The challenge {transaction_id} of token {self.token.serial} was used by another request.")
            return -1
        return state.otp_counter

    @classmethod
    def enroll_via_validate(cls, g: Any, content: dict, user_obj: User, message: str = None) -> None:
        """
        This class method is used in the policy ENROLL_VIA_MULTICHALLENGE.
        It enrolls a new token of this type and returns the necessary information
        to the client by modifying the content.

        :param g: context object
        :param content: The content of a response
        :param user_obj: A user object
        :param message: An alternative message displayed to the user during enrollment
        :return: None, the content is modified
        """
        # Get the push gateway configuration from the policies.
        push_params = get_pushtoken_add_config(g, user_obj=user_obj)
        token = init_token({"type": cls.get_class_type(), "genkey": 1, "2stepinit": 1}, user=user_obj)
        # We are in step 1:
        token.write_tokeninfo("enrollment_credential", geturandom(20, hex=True))
        # We also store the Firebase config, that was used during the enrollment.
        token.write_tokeninfo(PushAction.FIREBASE_CONFIG, push_params.get(PushAction.FIREBASE_CONFIG))
        token.write_tokeninfo(KEY_ALGORITHMS,
                              " ".join(_get_allowed_key_algorithms(push_params.get(PushAction.KEY_ALGORITHMS))))
        content.get("result")["value"] = False
        content.get("result")["authentication"] = "CHALLENGE"

        detail = content.setdefault("detail", {})
        # Create a challenge!
        challenge = token.create_challenge(options={"g": g, "user": user_obj, "session": ChallengeSession.ENROLLMENT})
        # get details of token
        params = get_init_tokenlabel_parameters(g, user_object=user_obj, token_type=cls.get_class_type())
        params["policies"] = push_params
        init_details = token.get_init_detail(params=params, user=user_obj)

        detail["transaction_ids"] = [challenge[2]]
        challenge_dict = {"transaction_id": challenge[2],
                          "image": init_details.get("pushurl", {}).get("img"),
                          "link": init_details.get("pushurl", {}).get("value"),
                          "client_mode": ClientMode.POLL,
                          "serial": token.token.serial,
                          "type": token.type,
                          "message": message or _("Please scan the QR code!")}
        detail["multi_challenge"] = [challenge_dict]
        detail.update(challenge_dict)

    @classmethod
    def is_multichallenge_enrollable(cls) -> bool:
        return True

    def get_enroll_url(self, user: User, params: dict) -> str:
        """
        Return the URL to enroll this token. It is not supported by all token types.

        :param user: The user object
        :param params: Further parameters
        :return: The URL containing all required information to enroll the token
        """
        init_details = self.get_init_detail(params, user)
        enroll_url = init_details.get("pushurl").get("value")
        return enroll_url
