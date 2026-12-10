# (c) NetKnights GmbH 2024,  https://netknights.it
#
# This code is free software; you can redistribute it and/or
# modify it under the terms of the GNU AFFERO GENERAL PUBLIC LICENSE
# as published by the Free Software Foundation; either
# version 3 of the License, or any later version.
#
# This code is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU AFFERO GENERAL PUBLIC LICENSE for more details.
#
# You should have received a copy of the GNU Affero General Public
# License along with this program.  If not, see <http://www.gnu.org/licenses/>.
#
# SPDX-License-Identifier: AGPL-3.0-or-later

from privacyidea.lib.error import ParameterError
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.realm import get_realms
from privacyidea.lib.remembered_device import parse_device_duration
from privacyidea.lib.tokens.push_types import PushAction, PushKeyAlgorithm

"""
This defines functions to evaluate the value for each action.
"""

def check_realm_list(realms: str):
    """
    Evaluates if the realms in a space separated list exist. If at least one realm not exist a Parameter error is
    raised containing a list of all invalid realms.

    :param realms: Space separated list of realms
    """
    if not realms:
        raise ParameterError("No realms specified!")
    realms = realms.split(" ")
    valid_realms = list(get_realms().keys())
    valid_realms.append("-") # allow to define no realm option
    invalid_realms = list(set(realms) - set(valid_realms))
    if invalid_realms:
        raise ParameterError(f"The following realms do not exist: {invalid_realms}!")

def check_device_duration(value: str) -> None:
    """
    Evaluates if the value is a duration of a remember-device policy action, like 30d, 8h or 90m. A number without a
    unit counts as days.

    :param value: The value of the action
    """
    if parse_device_duration(value) is None:
        raise ParameterError(f"{value!r} is not a positive duration like 30d, 8h or 90m (units s, m, h, d and y)!")

def check_push_key_algorithms(value: str) -> None:
    """
    Evaluates if the value of the enrollment action push_key_algorithms is a space separated list of known push key
    algorithms, like "secp256r1 rsa_4096". The enrollment reads the value in the same way, see
    privacyidea.api.lib.policyhelper._get_push_key_algorithms.

    :param value: The value of the action. An action without a value is given as True.
    """
    known_algorithms = [algorithm.value for algorithm in PushKeyAlgorithm]
    allowed_text = f"Give one or more of {', '.join(known_algorithms)}, separated by spaces."
    algorithms = value.split() if isinstance(value, str) else []
    if not algorithms:
        raise ParameterError(f"No key algorithm given. {allowed_text}")
    unknown_algorithms = [algorithm for algorithm in dict.fromkeys(algorithms) if algorithm not in known_algorithms]
    if unknown_algorithms:
        raise ParameterError(f"Unknown key algorithms: {', '.join(unknown_algorithms)}. {allowed_text}")

EVALUATOR_FUNCTIONS = {
    PolicyAction.REALMDROPDOWN: check_realm_list,
    PolicyAction.REMEMBER_DEVICE_VALIDITY: check_device_duration,
    PolicyAction.REMEMBER_DEVICE_IDLE_TIMEOUT: check_device_duration,
    PushAction.KEY_ALGORITHMS: check_push_key_algorithms,
}
