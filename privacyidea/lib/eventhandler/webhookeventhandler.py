# License:  AGPLv3
# (c)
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
__doc__ = """This is the event handler module for posting webhooks.
You can send a webhook to trigger an event on another system or use it to replace
api requests and reduce your traffic this way.

"""

from privacyidea.lib.eventhandler.base import BaseEventHandler
from privacyidea.lib import _
from privacyidea.lib.utils import create_tag_dict, format_template, is_true
import json
import logging
import requests
from privacyidea.lib.user import User
from privacyidea.lib.error import UserError, ResourceNotFoundError
from privacyidea.lib.log import get_url_origin
from privacyidea.lib.webhook import (GuardMode, check_unique_json_keys, effective_content_type, fire_webhook,
                                     get_webhook,
                                     get_webhook_identifiers, guard_target,
                                     outbound_guard_check, redact_url, value_encoder)

log = logging.getLogger(__name__)
TIMEOUT = 10

_INLINE_DEPRECATION_REPORTED = set()


def _warn_inline_shape_is_deprecated(handler_def):
    """
    Report a handler definition that still posts to an inline URL, once per process.

    The inline shape keeps working for now, so this changes nothing about the delivery. It is the
    only notice an administrator gets who never opens the handler in the WebUI, which is the
    normal state of a definition that was set up once and has fired ever since.

    :param handler_def: the event handler definition being run
    """
    key = handler_def.get("id") or handler_def.get("name")
    if key in _INLINE_DEPRECATION_REPORTED:
        return
    _INLINE_DEPRECATION_REPORTED.add(key)
    log.warning(
        f"WebHook handler {handler_def.get('name')!r} posts to an inline URL. The URL and "
        f"content_type options are deprecated since privacyIDEA 3.15 and will be removed in "
        f"3.16; the handler then sends nothing until it is repaired. Configure a webhook under "
        f"External Services -> Webhooks and select it in the handler's 'webhook' option. Unlike the inline "
        f"URL, a webhook can carry authentication, headers, TLS, proxy and timeout settings, and "
        f"keeps its URL out of the audit log."
    )


class ContentType:
    """
    Allowed content types sent as the HTTP Content-Type header.
    """
    JSON = "application/json"
    URLENCODED = "application/x-www-form-urlencoded"


# Maps legacy values stored in the database to the proper HTTP Content-Type header values.
# Older entries may have stored "json" or "urlencoded" as shortcuts before the correct
# MIME types were introduced. Both old and new values are accepted.
DB_CONTENT_TYPE_MAP = {
    "json": ContentType.JSON,
    "urlencoded": ContentType.URLENCODED,
    ContentType.JSON: ContentType.JSON,
    ContentType.URLENCODED: ContentType.URLENCODED,
}


class ActionType:
    """
    Allowed actions
    """
    POST_WEBHOOK = "post_webhook"


class WebHookHandler(BaseEventHandler):
    """
    With the WebHook Handler, a webhook can be sent at a particular event
    """

    identifier = "WebHook"
    description = "This eventhandler can post webhooks"

    @property
    def allowed_positions(self):
        """
        This returns the allowed positions of the event handler definition.

        :return: list of allowed positions
        """
        return ["post", "pre"]

    @property
    def actions(self):
        """
        This method returns a dictionary of allowed actions and possible
        options in this handler module.

        :return: dict with actions
        """
        actions = {ActionType.POST_WEBHOOK: {
            "webhook": {
                "order": 1,
                "type": "str",
                "required": True,
                "description": _("Select a webhook to post to. This will automatically set the URL and content type."),
                "value": get_webhook_identifiers()
            },
            # Shown so that an administrator can see where a handler posts, but not editable.
            "URL": {
                "order": 2,
                "type": "str",
                "required": False,
                "readonly": True,
                "fromWebhook": "url",
                "description": _("Shows the URL from the webhook configured.")
            },
            "content_type": {
                "order": 3,
                "type": "str",
                "required": False,
                "readonly": True,
                "fromWebhook": "content_type",
                "description": _("Shows the content type from the webhook configured.")
            },
            "data": {
                "order": 4,
                "type": "text",
                "required": False,
                "description": _("The body posted to the WebHook. Leave it empty to send the "
                                 "selected webhook's own default payload.")
            },
            "replace": {
                "order": 5,
                "type": "bool",
                "required": False,
                "description": _("You can use the following placeholders: "
                                 "{admin}, {realm}, {action}, {serial}, {url}, {user}, {surname}, "
                                 "{givenname}, {username}, {userrealm}, {tokentype}, {tokendescription}, "
                                 "{time}, {date}, {client_ip}, {ua_browser}, {ua_string}, {challenge}. "
                                 "For backward compatibility the following aliases also work: "
                                 "{logged_in_user}, {token_serial} (= {serial}), "
                                 "{token_owner} (= {givenname}), {user_realm} (= {userrealm}). "
                                 "Tag availability depends on the endpoint."),
            }
        }}
        return actions

    def _replace_tags(self, webhook_text, content_type, g, request, response=None, encode_values=False):
        """
        Substitute the placeholders in the payload.

        A payload that parses as a JSON object or array is substituted key by key and value by
        value, with any content type, so that a tag containing a quote cannot break the document.
        Any other payload is substituted as plain text. Its values are encoded for the content
        type if the webhook says so, see :func:`~privacyidea.lib.webhook.value_encoder`.

        Substitution is :func:`~privacyidea.lib.utils.format_template` throughout, the same
        treatment a Conditional Access WEBHOOK payload gets: an unknown placeholder is left as
        written rather than costing the substitution of every other one. A template that can not
        be parsed, in plain text or in one string of a JSON document, fails the substitution: the
        data is sent as it is configured, and the audit entry names the problem.

        :param webhook_text: the configured payload
        :param content_type: the MIME type the payload will be sent as
        :param g: the flask g object
        :param request: the request that triggered the event
        :param response: the response of the request, for a post handler
        :param encode_values: the setting ``encode_values`` of the webhook. The inline URL of an old handler
            has no such setting, and its values stay unencoded, as before.
        :return: the payload with the placeholders replaced, and None. If the placeholders can not be replaced, the
            payload as it is configured and the reason for the audit entry.
        """
        user = request.User if hasattr(request, 'User') else None
        if not user:
            try:
                user = User(login=g.logged_in_user.get('username'),
                            realm=g.logged_in_user.get('realm'))
            except (UserError, AttributeError) as e:  # pragma: no cover
                log.info(f'Could not determine user: {e}')

        # Gather information about the user and token. The serial is the token of the event, if the event names
        # one. The tokens of the owner are no substitute for it, a receiver takes the serial as the token the event
        # is about.
        content = self._get_response_content(response)
        token_serial = (self._get_token_serials(request, content, g) or "") if request else ""
        tokenowner = self._get_tokenowner(request) if request else None
        logged_in_user = g.logged_in_user if hasattr(g, 'logged_in_user') else {}
        try:
            tokentype = tokendescription = None
            if token_serial:
                token_serial, tokentype, tokendescription = self._get_token_data(token_serial, tokenowner)

            tags = create_tag_dict(logged_in_user=logged_in_user,
                                   request=request,
                                   client_ip=g.client_ip if hasattr(g, 'client_ip') else None,
                                   tokenowner=tokenowner,
                                   serial=token_serial,
                                   tokentype=tokentype,
                                   tokendescription=tokendescription)
            # Backward-compatible aliases so existing webhook configs keep working.
            tags["realm"] = user.realm if user else ""
            tags["logged_in_user"] = user.login if user else ""
            tags["token_serial"] = tags.get("serial", "")
            tags["token_owner"] = tags.get("givenname", "")
            tags["user_realm"] = tags.get("userrealm", "")

            # Replace None values with empty strings so .format() doesn't insert 'None'
            tags = {k: (v if v is not None else "") for k, v in tags.items()}
        except (KeyError, AttributeError, IndexError) as err:
            log.warning(f"Unable to replace placeholder: ({err})! Please check the webhooks data option.")
            # The data is still sent as it is configured
            return webhook_text, "Unable to replace the placeholders in the data."
        except (ValueError, TypeError) as err:
            log.warning(f"Unable to substitute the payload: {err}")
            return webhook_text, "Unable to replace the placeholders in the data."

        def replace_recursive(val):
            if isinstance(val, dict):
                result = {}
                for key, item in val.items():
                    new_key = format_template(key, tags)
                    if new_key in result:
                        # A value of the client must not replace another key of the document
                        raise ValueError(f"the key {key!r} gives the key {new_key!r}, which the document has "
                                         f"already")
                    result[new_key] = replace_recursive(item)
                return result
            elif isinstance(val, list):
                return [replace_recursive(item) for item in val]
            elif isinstance(val, str):
                return format_template(val, tags)
            else:
                # numbers, booleans, None – pass through unchanged
                return val

        try:
            try:
                document = json.loads(webhook_text)
            except (ValueError, TypeError):
                # A text payload
                document = None

            if isinstance(document, (dict, list)):
                return json.dumps(replace_recursive(document)), None
            # A template error raises here, and the audit entry then names the problem. The data is still sent as it
            # is configured.
            text = format_template(webhook_text, tags, encode=value_encoder(content_type, encode_values))
            # A value of the client must not give a key that a JSON object of the text has already
            check_unique_json_keys(text)
            return text, None
        except Exception as err:
            # Any error of the template, for example a JSON document that is nested too deeply or a width in a format
            # specification that is too large for the memory
            log.warning(f"Unable to substitute the payload: {err!r}")
        # The data is still sent as it is configured
        return webhook_text, "Unable to replace the placeholders in the data."

    def do(self, action, options=None):
        """
        This method executes the defined action in the given event.

        :param action: The action to perform
        :type action: str
        :param options: Contains the flask parameters g, URL, data, parameter and the fire and forget
        :type options: dict
        :return:
        """
        g = options.get("g")
        request = options.get("request")
        handler_def = options.get("handler_def")
        handler_options = handler_def.get("options")
        webhook_text = handler_options.get("data")
        replace = is_true(handler_options.get("replace"))

        if action.lower() != ActionType.POST_WEBHOOK:
            log.warning(f'Unknown action value: {action}')
            return False

        response = options.get("response")
        webhook_identifier = handler_options.get("webhook")
        if webhook_identifier:
            return self._post_to_webhook_object(webhook_identifier, webhook_text, replace, g, request, response)

        _warn_inline_shape_is_deprecated(handler_def)
        return self._post_inline(handler_options, webhook_text, replace, g, request, response)

    def _post_to_webhook_object(self, identifier, webhook_text, replace, g, request, response=None):
        """
        Post to a configured webhook definition.

        :param identifier: the name of the webhook definition
        :param webhook_text: the configured payload
        :param replace: whether the placeholders in the payload are substituted
        :param g: the flask g object
        :param request: the request that triggered the event
        :param response: the response of the request, for a post handler
        :return: True if the endpoint answered with a 2xx status and the placeholders could be replaced
        """
        try:
            config = get_webhook(identifier)
            # A configured Content-Type header decides over the setting, as it does for the request
            content_type = effective_content_type(config)
        except ResourceNotFoundError:
            log.warning(f"The webhook {identifier!r} configured in this event handler does not exist.")
            self.run_details = f"webhook {identifier!r} is not configured"
            return False

        replace_problem = None
        if replace and webhook_text:
            webhook_text, replace_problem = self._replace_tags(webhook_text, content_type, g, request, response,
                                                               encode_values=config["encode_values"])

        log.info(f"Posting to the webhook {identifier!r}")
        result = fire_webhook(identifier, payload=webhook_text or None, config=config)

        if not result["success"]:
            self.run_details = f"webhook {identifier!r} failed: {result['error']}"
            if replace_problem:
                self.run_details += f". {replace_problem}"
            return False
        if replace_problem:
            self.run_details = f"webhook {identifier!r}: {replace_problem}"
            return False
        self.run_details = f"webhook {identifier!r}: HTTP {result['status_code']}"
        return True

    def _post_inline(self, handler_options, webhook_text, replace, g, request, response=None):
        """
        Post to the URL configured inline in the event handler definition.

        This is the pre-3.15 shape, from before a webhook was a configuration
        object of its own. It is read permanently, not for a deprecation
        period: privacyIDEA installations may skip releases, and a definition
        that the data migration did not convert -- or that a config import
        re-created in the old shape -- must keep firing rather than silently
        stop.

        :param handler_options: the options of the event handler definition
        :param webhook_text: the configured payload
        :param replace: whether the placeholders in the payload are substituted
        :param g: the flask g object
        :param request: the request that triggered the event
        :param response: the response of the request, for a post handler
        :return: True if the endpoint answered with a 2xx status and the placeholders could be replaced
        """
        webhook_url = handler_options.get("URL")
        # Map the database entries, which might contain the older values, to the actual content type value
        content_type = DB_CONTENT_TYPE_MAP.get(handler_options.get("content_type"))

        if content_type not in (ContentType.JSON, ContentType.URLENCODED):
            log.warning(f'Unknown content type value: {handler_options.get("content_type")}')
            self.run_details = f'unknown content type {handler_options.get("content_type")!r}'
            return False

        replace_problem = None
        if replace:
            webhook_text, replace_problem = self._replace_tags(webhook_text, content_type, g, request, response)

        # The outbound request guard applies here too. This path does not go through
        # fire_webhook(), so without this an inline definition would be the one way to reach an
        # address the guard refuses - and it is the older, more widely used shape, configured by
        # whoever holds eventhandling_write rather than webhook_write. A control that covers only
        # the new shape protects the installation that has not migrated yet least of all.
        try:
            # guard_target(), not the URL itself: requests runs with trust_env=True, so an
            # http_proxy/https_proxy in the server's environment is used for the post below even
            # though this shape cannot configure one. The connection then goes to the proxy, and
            # checking the destination would approve an address nothing connects to - and refuse a
            # destination that is only ever reached through a proxy the allowlist permits.
            mode, rejection = outbound_guard_check(guard_target(webhook_url))
        except Exception as ex:
            # Reading the config or parsing the URL must not break the handler; the request below
            # is what this method is for, and a guard that cannot judge is a guard that does not.
            log.warning(f"Could not apply the outbound request guard: {ex!r}")
            mode, rejection = GuardMode.OFF, None
        if rejection:
            # A target the guard cannot parse is quoted in full, path and token included.
            log.warning(f"Inline webhook: outbound request guard ({mode}) rejected the target: "
                        f"{redact_url(rejection, webhook_url)}")
            if mode == GuardMode.ENFORCE:
                self.run_details = f"blocked by the outbound request guard ({mode})"
                if replace_problem:
                    self.run_details += f". {replace_problem}"
                return False

        # Only ENFORCE withholds a redirect, matching fire_webhook(): a redirect target was never
        # checked, so following one would defeat the guard. OFF and WARN keep the previous
        # default, so an installation that has not opted in sees no change and a trial run does
        # not alter delivery.
        follow_redirects = mode != GuardMode.ENFORCE
        # The URL of a webhook is the credential of the receiving service, and the data can hold the details of a
        # user, so the log and the audit entry name only the server
        webhook_origin = get_url_origin(webhook_url)
        try:
            log.info(f"A webhook is called at {webhook_origin}")
            webhook_response = requests.post(webhook_url, data=webhook_text,
                                             headers={'Content-Type': content_type}, timeout=TIMEOUT,
                                             allow_redirects=follow_redirects)
            # Responses will be logged when running debug. The HTTP response code is shown in the audit too
            log.info(webhook_response.status_code)
            log.debug(webhook_response)
        except Exception as err:
            # Not only the errors of requests: a redirect to a URL that can not be parsed raises a ValueError. The
            # message of the error names the URL.
            log.warning(f"The webhook at {webhook_origin} could not be called: {type(err).__name__}")
            self.run_details = f"{webhook_origin} could not be called ({type(err).__name__})"
            if replace_problem:
                self.run_details += f". {replace_problem}"
            return False

        if not follow_redirects and 300 <= webhook_response.status_code < 400:
            log.warning(f"The webhook at {webhook_origin} answered with HTTP "
                        f"{webhook_response.status_code} and the outbound request guard ({mode}) does not "
                        f"follow redirects, so nothing was delivered. Configure the handler with "
                        f"the final URL.")
            self.run_details = (f"{webhook_origin}: HTTP {webhook_response.status_code} not followed by the "
                                f"outbound request guard ({mode}), nothing was delivered")
            if replace_problem:
                self.run_details += f". {replace_problem}"
            return False

        self.run_details = f"{webhook_origin}: HTTP {webhook_response.status_code}"
        if not webhook_response.ok:
            # A receiver that answers with an error did not take the data
            if replace_problem:
                self.run_details += f". {replace_problem}"
            return False
        if replace_problem:
            self.run_details = f"{webhook_origin}: {replace_problem}"
            return False
        return True
