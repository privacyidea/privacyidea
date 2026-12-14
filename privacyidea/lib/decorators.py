#  (c) Cornelius Kölbel
#  License:  AGPLv3
#  contact:  http://www.privacyidea.org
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

import functools
import logging

from flask import Request

from privacyidea.lib.params import get_optional_one_of, get_optional, get_required
from privacyidea.lib import _
from privacyidea.lib.error import ParameterError
from privacyidea.lib.error import TokenAdminError, Error
from privacyidea.lib.utils import check_serial_valid, is_true

log = logging.getLogger(__name__)


def check_token_locked(func):
    """
    Decorator to check if a token is locked or not.
    The decorator is to be used in token class methods.
    It can be used to avoid performing an action on a locked token.

    If the token is locked, a TokenAdminError is raised.
    """
    @functools.wraps(func)
    def token_locked_wrapper(*args, **kwds):
        # The token object
        token = args[0]
        if token.is_locked():
            raise TokenAdminError(_("This action is not possible, since the token is locked"),
                                  id=Error.TOKEN_LOCKED)
        f_result = func(*args, **kwds)
        return f_result

    return token_locked_wrapper


def check_token_otp_length(func):
    """
    Decorator to check if a given otp value has the correct length.
    The decorator is to be used in token class method check_otp.

    If the given otp value has a wrong length it returns -1 and logs the info.
    """
    @functools.wraps(func)
    def token_otp_lenght_wrapper(*args, **kwds):
        token = args[0]
        if len(args[1]) != token.token.otplen:
            log.info(f"OTP value for token {token.token.serial} (type: {token.type}) "
                     f"has wrong length ({len(args[1])} != {token.token.otplen})")
            return -1
        f_result = func(*args, **kwds)
        return f_result
    return token_otp_lenght_wrapper


def check_user_or_serial(func):
    """
    Decorator to check user and serial at the beginning of a function
    The wrapper will check the parameters user and serial and verify that
    not both parameters are None. Otherwise, it will throw an exception
    ParameterError.
    """
    @functools.wraps(func)
    def user_or_serial_wrapper(*args, **kwds):
        # If there is no user and serial keyword parameter and if
        # there is no normal argument, we do not have enough information
        serial = kwds.get("serial")
        user = kwds.get("user")
        # We have no serial! The serial would be the first arg. An empty serial is no serial.
        if not serial and (len(args) == 0 or not args[0]) and (user is None or user.is_empty()):
            # We either have an empty User object or None
            raise ParameterError(_('You either need to provide user or serial'))

        if serial:
            check_serial_valid(serial)

        f_result = func(*args, **kwds)
        return f_result

    return user_or_serial_wrapper


class check_user_serial_or_cred_id_in_request:
    """
    Decorator to check user and serial in a request.
    If the request does not contain a serial number (serial) or a user
    (user) it will throw a ParameterError.
    # todo this is becoming pointless
    """
    def __init__(self, request: Request, allow_cancel_enrollment: bool = False) -> None:
        """
        :param request: The request object
        :param allow_cancel_enrollment: True for the endpoint that cancels an enrollment via multichallenge. Only
            there a cancellation needs no user, serial or credential id.
        """
        self.request = request
        self.allow_cancel_enrollment = allow_cancel_enrollment

    def __call__(self, func):
        @functools.wraps(func)
        def check_user_or_serial_in_request_wrapper(*args, **kwds):
            user = self.request.all_data.get("user", "").strip()
            serial = self.request.all_data.get("serial", "").strip()
            credential_id = get_optional_one_of(self.request.all_data, ["credential_id", "credentialid"])
            # The same check as the view: only a true value makes the request a cancellation
            cancel_enrollment = (self.allow_cancel_enrollment
                                 and is_true(get_optional(self.request.all_data, "cancel_enrollment")))
            if not serial and not user and not credential_id and not cancel_enrollment:
                raise ParameterError(_("You need to specify a serial, user or credential_id."))
            if "*" in serial:
                raise ParameterError(_("Invalid serial number."))
            if "%" in user:
                raise ParameterError(_("Invalid user."))
            if cancel_enrollment and serial:
                # A cancellation acts only on the token or container of its challenge. The check runs before the
                # event handlers, which read the serial from the request. A cancellation without a transaction id
                # gets the same error as from the view.
                # Deferred import: lib.challenge pulls in the ORM models and the challenge cache.
                from privacyidea.lib.challenge import get_challenges
                transaction_id = get_required(self.request.all_data, "transaction_id")
                challenge_serials = {challenge.serial for challenge in get_challenges(transaction_id=transaction_id)}
                if serial not in challenge_serials:
                    raise ParameterError(_("The serial does not match the enrollment."))

            f_result = func(*args, **kwds)
            return f_result

        return check_user_or_serial_in_request_wrapper


def check_copy_serials(func):
    """
    Decorator to check if the serial_from and serial_to exist.
    If the serials are not unique or do not exist, we raise an error
    """
    from privacyidea.lib.token import get_tokens
    @functools.wraps(func)
    def check_serial_wrapper(*args, **kwds):
        tokenobject_list_from = get_tokens(serial=args[0])
        tokenobject_list_to = get_tokens(serial=args[1])
        if len(tokenobject_list_from) != 1:
            log.error("not a unique token to copy from found")
            raise(TokenAdminError("No unique token to copy from found",
                                   id=1016))
        if len(tokenobject_list_to) != 1:
            log.error("not a unique token to copy to found")
            raise(TokenAdminError("No unique token to copy to found",
                                   id=1017))

        f_result = func(*args, **kwds)
        return f_result

    return check_serial_wrapper
