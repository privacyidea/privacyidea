/**
 * (c) NetKnights GmbH 2026,  https://netknights.it
 *
 * This code is free software; you can redistribute it and/or
 * modify it under the terms of the GNU AFFERO GENERAL PUBLIC LICENSE
 * as published by the Free Software Foundation; either
 * version 3 of the License, or any later version.
 *
 * This code is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
 * GNU AFFERO GENERAL PUBLIC LICENSE for more details.
 *
 * You should have received a copy of the GNU Affero General Public
 * License along with this program.  If not, see <http://www.gnu.org/licenses/>.
 *
 * SPDX-License-Identifier: AGPL-3.0-or-later
 **/

import { ComparatorOptionKey, SectionOptionKey } from "@services/policies/policies.service";

/** Info text of the Section field while no section is selected. */
export const GENERAL_SECTION_INFO = $localize`:@@policy.conditionInfo.section:The kind of data that the condition reads. Not every request has this data. For example, a request that lists tokens has no single token. The documentation lists the data of each kind of request.`;

/** Info text of the Section field for the selected section. */
export const SECTION_INFO: Record<SectionOptionKey, string> = {
  userinfo: $localize`:@@policy.conditionInfo.sectionUserInfo:An attribute of the request's user, from the attribute mapping of the resolver or the additional user attributes. A multi-value attribute is a list: use Contains. Use keys that users can not set themselves.`,
  token: $localize`:@@policy.conditionInfo.sectionToken:A value of the token of the request, like active or failcount. For numbers and yes-or-no values, use Less than and Greater than.`,
  tokeninfo: $localize`:@@policy.conditionInfo.sectionTokenInfo:A token info value of the token of the request, like tokenkind. All values are text.`,
  "HTTP Request header": $localize`:@@policy.conditionInfo.sectionHttpRequestHeader:A header of the request. Upper and lower case in the name do not matter. Not every client sends every header, so also restrict the policy by Client.`,
  "HTTP Environment": $localize`:@@policy.conditionInfo.sectionHttpEnvironment:A value of the WSGI environment, like PATH_INFO or REQUEST_METHOD. The key is case-sensitive. REMOTE_ADDR is the direct peer, not the Client of the policy.`,
  container: $localize`:@@policy.conditionInfo.sectionContainer:A value of the container of the request, like type or states. container_create, container_list and the template actions have no single container.`,
  container_info: $localize`:@@policy.conditionInfo.sectionContainerInfo:A container info value of the container of the request. All values are text.`,
  "Request Data": $localize`:@@policy.conditionInfo.sectionRequestData:A parameter as the client sent it. Changes by privacyIDEA, like the realm of a set_realm policy, are not visible, except the lower-cased token type of an enrollment. A client can send any value, so never use this section to grant a right.`
};

/** Info text of the Comparator field while no comparator is selected. */
export const GENERAL_COMPARATOR_INFO = $localize`:@@policy.conditionInfo.comparator:How the condition compares the value of the request with the Value. The Value is always text.`;

const EQUALS_INFO = $localize`:@@policy.conditionInfo.comparatorEquals:True if the value is the same text. A number, a yes-or-no value or a list never equals the text. For these, Equals is always false, and Does not equal is always true.`;
const CONTAINS_INFO = $localize`:@@policy.conditionInfo.comparatorContains:True if the value is a list that contains the text. If the value is not a list, the request stops with an error.`;
const IN_INFO = $localize`:@@policy.conditionInfo.comparatorIn:True if the value is in the comma-separated list. Put a value with a comma in double quotes, like "Doe, John",alice. privacyIDEA removes the spaces after a comma, but not before it.`;
const MATCHES_INFO = $localize`:@@policy.conditionInfo.comparatorMatches:True if the regular expression matches the whole value. Group alternatives, like (a|b), because a|b without a group is not anchored as a whole. To ignore upper and lower case, start with (?i).`;
const STRING_CONTAINS_INFO = $localize`:@@policy.conditionInfo.comparatorStringContains:True if the value contains the text. Upper and lower case do not matter. All other comparators are case-sensitive. If the value is not text, the request stops with an error.`;
const WITHIN_LAST_INFO = $localize`:@@policy.conditionInfo.comparatorWithinLast:True if the date is in the time span before now, like 7d. The units are s, m, h, d and y. A date in the future does not match.`;
const DATE_INFO = $localize`:@@policy.conditionInfo.comparatorDate:Compares dates in ISO format, at least YYYY-MM-DD. Both dates have a time zone, or none of them. Otherwise the request stops with an error.`;
const NUMBER_INFO = $localize`:@@policy.conditionInfo.comparatorNumber:Compares whole numbers. A value without content counts as 0. Yes counts as 1, and no counts as 0. A value that is not a whole number stops the request with an error.`;

/** Info text of the Comparator field for the selected comparator. Each pair shares one text. */
export const COMPARATOR_INFO: Record<ComparatorOptionKey, string> = {
  equals: EQUALS_INFO,
  "!equals": EQUALS_INFO,
  contains: CONTAINS_INFO,
  "!contains": CONTAINS_INFO,
  in: IN_INFO,
  "!in": IN_INFO,
  matches: MATCHES_INFO,
  "!matches": MATCHES_INFO,
  string_contains: STRING_CONTAINS_INFO,
  "!string_contains": STRING_CONTAINS_INFO,
  date_within_last: WITHIN_LAST_INFO,
  "!date_within_last": WITHIN_LAST_INFO,
  date_after: DATE_INFO,
  date_before: DATE_INFO,
  "<": NUMBER_INFO,
  ">": NUMBER_INFO
};
