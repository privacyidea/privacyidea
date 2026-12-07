.. _admin_policies:

Admin policies
--------------

.. index:: admin policies, superuser realm, admin realm, help desk

Admin policies are used to regulate the actions that administrators are
allowed to do.
Technically admin policies control the use of the REST
API :ref:`rest_token`, :ref:`rest_system`, :ref:`rest_realm` and
:ref:`rest_resolver`.

Admin policies are implemented as decorators in :ref:`code_policy` and
:ref:`policy_decorators`.

Admin policies can also store a field "admin
realm". This is used, if you define realms to be superuser realms. See
:ref:`cfgfile` for information how to do this. Read :ref:`faq_admins` for
more information on the admin realms.

This way it is easy to define administrative rights for big groups of
administrative users like helpdesk users in the IT department.

.. figure:: images/admin_policies.png
   :width: 500

   *Policies in the admin scope have the additional conditions Admin Realms and Admin Name.*

All administrative actions also refer to the defined user realm. Meaning
an administrator may have many rights concerning one user realm and only a few
rights concerning another.

Creating a policy with ``scope:admin``, ``adminrealm:helpdesk``,
``adminuser:frank``, ``action:enable`` and ``realm:sales``
means that the administrator *frank* in the admin-realm *helpdesk* is allowed
to enable tokens in the user-realm *sales*. The fields ``user`` and ``resolver``
do not name the administrator, but the users the administrator may act on.

.. note:: Configuration objects that belong to no realm, like policies, event handlers,
   conditional-access policies, API clients, SMTP, RADIUS and privacyIDEA servers, SMS
   gateways, CA connectors, the system configuration and periodic tasks, serve every
   realm. The user realm of an admin policy does not restrict them: an administrator
   with ``smtpserver_write`` changes the SMTP servers of all realms, and an
   administrator with ``policywrite`` can write a policy without a realm, also an admin
   policy, which then applies to every realm. The same holds for
   ``system_documentation``. Do not give such actions to administrators who should
   only act in some realms.

.. note:: As long as no admin policy is active, all administrators are allowed to do
   everything, except the actions that always need their policy:
   :ref:`policy_set_custom_user_attributes`, :ref:`policy_delete_custom_user_attributes`,
   ``otp_pin_set_random`` (needed by ``setrandompin``), ``sms_gateways`` (choosing a
   gateway at enrollment) and :ref:`admin_policy_2step` (two-step enrollment). As soon as
   any admin policy is active - also one that only sets a value such as ``hide_tokeninfo``,
   or one for another admin realm - every administrator may only do what a matching
   policy grants.

.. note:: Admin policies are also checked for all local administrators. A local
   administrator has no admin realm: only the policies without an admin realm, or with
   the admin realm ``*``, apply to them. See :ref:`faq_admins`.

The following actions are available in the scope
*admin*:

.. _policy_tokenlist:

tokenlist
~~~~~~~~~

type: ``bool``

This allows the administrator to list existing tokens in the specified user realm.
Note that the resolver in this policy is ignored.

If the policy with the action ``tokenlist`` is not bound to any user realm, this acts
as a wild card and the admin is allowed to list all tokens. The same holds for the realm ``*``.
A policy for every realm but some - ``*`` together with ``!realm`` - lists the tokens of the
other realms, but not the tokens that are in no realm.

If the action ``tokenlist`` is not active, but admin policies exist, then the admin
is not allowed to list any tokens.

.. note:: As with all boolean policies, multiple *tokenlist* policies add up to
   create the resulting rights of the administrator.
   So if there are multiple matching policies for different realms,
   the admin will have list rights on all mentioned realms
   independent of the priority of the policies.

.. versionadded:: 3.1

enroll
~~~~~~

type: ``bool``

There are enrollment actions per token type, e.g. ``enrollHOTP``. Only those token
types are selectable in the WebUI during enrollment which are allowed by their
corresponding enroll policy action.

.. versionadded:: 2.0

enable
~~~~~~

type: ``bool``

The ``enable`` action allows the administrator to activate
disabled tokens.

.. versionadded:: 2.0

disable
~~~~~~~

type: ``bool``

Tokens can be enabled and disabled. Disabled tokens can not be
used to authenticate. The ``disable`` action allows the
administrator to disable tokens.

.. versionadded:: 2.0

revoke
~~~~~~

type: ``bool``

Tokens can be revoked. Usually this means the token is disabled and locked.
A locked token can not be modified anymore. It can only be deleted.

Certain token types like *certificate* may define special actions when
revoking a token.

.. versionadded:: 2.6

set
~~~

type: ``bool``

Tokens can have additional token information, which can be
viewed in the :ref:`token_details`.

If the ``set`` action is defined, the administrator is allowed
to set those token properties like ``description``, ``max_failcount``
or ``validity_period_start`` at the ``/token/set`` endpoints
(see :ref:`rest_token`).

The endpoint also takes the token info entries that a token type maintains but
declares settable, e.g. ``timeWindow`` and ``timeStep`` of a TOTP token,
``phone`` of an SMS token, ``email`` of an email token, or ``remote.user`` and
``radius.server``. Such an entry is only written to a token of a type that
declares it, so a parameter cannot reach a different token type, and the
entries that carry what a token authenticates with are not settable at all.
These entries are otherwise written during the enrollment of the token.

.. versionadded:: 2.0

setdescription
~~~~~~~~~~~~~~

type: ``bool``

The admin is allowed to set the description of tokens via the endpoint ``/token/description``.

.. note:: An admin can also be allowed to set the description of a token by
   granting the aforementioned policy ``set``.

.. versionadded:: 3.9

setpin
~~~~~~

type: ``bool``

If the ``setpin`` action is defined, the administrator
is allowed to set the OTP PIN of a token.

.. versionadded:: 2.0

setrandompin
~~~~~~~~~~~~

type: ``bool``

If the ``setrandompin`` action is defined, the administrator
is allowed to call the endpoint that sets a random token PIN.

The action ``otp_pin_set_random`` sets the length of the PIN. Without a
matching ``otp_pin_set_random`` policy, the request fails. The WebUI shows the
action only if the administrator has both actions. It does not check the realm
of the token, so the request also fails for a token that no
``otp_pin_set_random`` policy matches.

.. versionadded:: 3.2

token_rollover
~~~~~~~~~~~~~~

type: ``bool``

The administrator is allowed to roll over a token that is already enrolled,
which gives it a new secret.

``POST /token/init`` updates a token when it is called with the serial of a
token that already exists. While the enrollment of that token is still under
way — the second request of a two-step or a FIDO2 enrollment, a token waiting
to be verified — that is part of the enrollment and needs the
``enroll<TOKENTYPE>`` action. Once the token is in use, the same request gives
it a new secret, so it additionally requires this action. In both cases the
policy is matched against the existing token - its owner or one of its realms,
as for the other token actions - rather than against a realm passed in the
request. A user can only name a token they own.

Enrolling a new token is unaffected and needs only the enrollment action of
its token type.

.. note:: There is an action of the same name in the :ref:`webui_policies`
   scope. That one only decides for which token types the WebUI offers a
   rollover button; this one decides whether the request is carried out.

.. versionadded:: 3.14

settokeninfo
~~~~~~~~~~~~

type: ``bool``

The administrator is allowed to manually set and delete token info.

This covers the free-form entries of the token info. Every token type also
keeps entries of its own there, e.g. the public key of a passkey, the server a
RADIUS token forwards to or the questions of a questionnaire token. Those are
written by the token itself and are rejected by this action, because their
value decides how the token authenticates. They remain readable and can still
be used in policy conditions, and the WebUI shows them without an edit field.

A per-token switch that privacyIDEA never writes itself, e.g. ``multichallenge``
of an indexed secret token or ``polling_allowed`` of a push token, is free-form
and is set with this action as before.

The entries that do change over the lifetime of a token are set through the
``set`` action instead, see :http:post:`/token/set`: the generic ones like
``hashlib`` or ``validity_period_end``, and every entry a token type declares
settable, e.g. ``timeWindow`` of a TOTP token, ``phone`` of an SMS token or
``remote.user`` of a remote token.

An offline refill token can be deleted with this action, which revokes the
ability to refill offline OTP values, but it cannot be set to a given value.
Only the token types the offline machine application supports have one, namely
HOTP, WebAuthn and passkey tokens.

.. versionadded:: 2.19

enrollpin
~~~~~~~~~

type: ``bool``

If the action ``enrollpin`` is defined, the administrator
can set a token PIN during enrollment. If the action is not defined and
the administrator tries to set a PIN during enrollment, the enrollment will fail with a PolicyError.
In versions 3.12 and earlier, the PIN was silently deleted and an enrollment was possible.

.. versionadded:: 2.16

hide_tokeninfo
~~~~~~~~~~~~~~

type: ``string``

This specifies a blank-separated list of tokeninfo keys, which should be removed
from the response and therefore will not be shown in the WebUI or JSON response.
A policy restricted to realms, resolvers or users hides the keys for the tokens
whose owner or token realm it names, also in the unfiltered token list and in
the tokens of the container list.

For example a value ``tokenkind auto_renew`` will hide these two tokeninfo entries.

.. versionadded:: 3.7

otp_pin_maxlength
~~~~~~~~~~~~~~~~~

.. index:: PIN policy, Token specific PIN policy

type: ``integer``

range: 0 - 31

This is the maximum allowed PIN length the admin is allowed to
use when setting the OTP PIN.

.. note:: There can be token type specific policies like
   ``spass_otp_pin_maxlength``, ``spass_otp_pin_minlength`` and
   ``spass_otp_pin_contents``. If such a token specific policy exists, it takes
   priority over the common PIN policy.

.. versionadded:: 2.18

otp_pin_minlength
~~~~~~~~~~~~~~~~~

type: ``integer``

range: 0 - 31

This is the minimum required PIN length the admin must use when setting the
OTP PIN.

.. versionadded:: 2.18

.. _admin_policies_otp_pin_contents:

otp_pin_contents
~~~~~~~~~~~~~~~~

type: ``string``

contents: cns

This defines which character groups an OTP PIN set by the admin must contain.
Without a prefix every listed group is required and the characters of all groups
stay allowed: ``cn`` requires at least one letter and one digit, special characters
are still allowed (which is why *test12$$* is valid). Only ``-`` and ``[...]`` narrow
the allowed characters.

**c** are letters matching [a-zA-Z].

**n** are digits matching [0-9].

**s** are special characters, i.e. the ASCII punctuation characters ``!"#$%&'()*+,-./:;<=>?@[\]^_`{|}~``.

**[allowedchars]** is a specific list of allowed characters.

**Example:** The policy action ``otp_pin_contents=cn, otp_pin_minlength=8`` would
require the admin to choose OTP PINs that contain at least one letter and one
digit and have a minimum length of 8.

``cn``

   *test1234* and *test12$$* would be valid OTP PINs. *testABCD* would
   not be a valid OTP PIN.

The logic of the ``otp_pin_contents`` can be enhanced and reversed using the
characters ``+`` and ``-``.

``-cn`` (denial)

   The PIN must not contain a character and must not contain a number.
   *test1234* would not be a valid PIN, since it does contain numbers and characters.
   *test///* would not be a valid PIN, since it contains characters.

``-s`` (denial)

   The PIN must not contain a special character.
   *test1234* would be a valid PIN. *test12$$* would not.

``+cn`` (grouping)

   combines the two required groups. I.e. the OTP PIN should contain
   characters from the sum of the two groups.
   *test1234*, *test12$$*, *test*
   and *1234* would all be valid OTP PINs.
   Note, how this is different to ``-s``, since it allows special characters to be
   included.

``[123456]``

   allows the digits 1-6 to be used.
   *1122* would be a valid PIN.
   *1177* would not be a valid PIN.

.. versionadded:: 2.18

otp_pin_set_random
~~~~~~~~~~~~~~~~~~

type: ``integer``

range: 1-31

The administrator can set a random pin for a token
with the endpoint ``token/setrandompin``.
This policy is needed to define how long the PIN will be.

.. note:: The PIN matches the :ref:`admin_policies_otp_pin_contents` policy (token type
   specific or common) if exactly one value applies; otherwise it consists of digits
   and letters.

.. versionadded:: 3.2

reset
~~~~~

type: ``bool``

The administrator is allowed to reset the fail counter of a token.

.. versionadded:: 2.0

resync
~~~~~~

type: ``bool``

If the ``resync`` action is defined, the administrator is
allowed to resynchronize a token.

.. versionadded:: 2.0

assign
~~~~~~

type: ``bool``

If the ``assign`` action is defined, the administrator is
allowed to assign an existing token to a user (``POST /token/assign``).
Enrolling a new token for a user does not need this action, only the
``enroll<TOKENTYPE>`` action for the realm of the user. Withholding ``assign``
therefore does not prevent an administrator from enrolling tokens for users.

Note that the condition ``realm`` for this action is also evaluated to true if the token is in no realm.

.. versionadded:: 2.0

unassign
~~~~~~~~

type: ``bool``

If the ``unassign`` action is defined, the administrator
is allowed to unassign tokens from a user. Meaning the
administrator can remove the link between the token
and the user. The token still continues to exist in the system.

.. versionadded:: 2.0

importtokens
~~~~~~~~~~~~

type: ``bool``

If the ``importtokens`` action is defined, the administrator is
allowed to import token seeds from a token file, thus
creating many new token objects in the system's database.

The right to upload tokens can be limited to certain realms. Thus the administrator could only upload
tokens into the realms they are allowed to manage. The restriction is checked against the realms selected for
the import, against each token of the file that already exists, and against each user named in a version 2
file; the file is refused if one of them is not allowed.

.. versionadded:: 2.0

delete
~~~~~~

type: ``bool``

If the ``delete`` action is defined, the administrator is
allowed to delete a token from the system.

.. note:: If a token is deleted, it can not be recovered.

.. note:: All audit entries of this token still exist in the audit log.

.. versionadded:: 2.0

spass_otp_pin_contents
~~~~~~~~~~~~~~~~~~~~~~

type: ``string``

This policy defines what characters are allowed when the admin sets an OTP PIN
for a :ref:`spass_token`.

.. versionadded:: 2.18

.. _spass-otp-pin-minlength:
.. _spass-otp-pin-maxlength:


spass_otp_pin_minlength and spass_otp_pin_maxlength
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

type: ``integer``

These policy actions define the required minimal and allowed maximal pin length
for a :ref:`spass_token`.

.. versionadded:: 2.18

.. _policy_userlist:

userlist
~~~~~~~~

type: ``bool``

If the ``userlist`` action is defined, the administrator is
allowed to view the user list in a realm.
An administrator might not be allowed to list the users, if
they should only work with tokens, but not see all users at once.

If the policy names resolvers, the administrator only sees the users of these resolvers,
and if it names users, only these users. Without a realm, it grants the user list of every realm.

Listing or counting the users by whether they own a token additionally requires the
:ref:`policy_tokenlist` action in every realm the users are listed from, since it tells
who owns a token.

.. versionadded:: 2.0

.. _policy_get_user_internal_attributes:

get_user_internal_attributes
~~~~~~~~~~~~~~~~~~~~~~~~~~~~

type: ``bool``

The administrator is allowed to read the privacyIDEA-internal attributes of a user via
``GET /user/internal_attribute``. privacyIDEA writes these attributes itself, e.g. the FIDO2
user ID ``fido2_user_id``. They can not be changed through this endpoint. An administrator
restricted to certain realms can only read the attributes of users in these realms.

.. versionadded:: 3.14

.. _policy_getchallenges:

getchallenges
~~~~~~~~~~~~~

type: ``bool``

If the ``getchallenges`` action is defined, the administrator is
allowed to check the status of open challenge requests.

.. index:: getchallenges

This policy allows the administrator to retrieve a list of active challenges
of a challenge response token. The administrator can view these challenges
in the web UI.

.. versionadded:: 2.9

.. _policy_cancelchallenge:

cancelchallenge
~~~~~~~~~~~~~~~

type: ``bool``

If the ``cancelchallenge`` action is defined, the administrator is
allowed to cancel (delete) an active challenge by its transaction ID via
``DELETE /token/challenges/transaction/<transaction_id>``.

This is a separate, write-scoped permission from ``getchallenges`` -
admins who should only inspect open challenges must *not* be granted
``cancelchallenge``.

.. versionadded:: 3.14

.. _policy_tokenrealms:

tokenrealms
~~~~~~~~~~~

type: ``bool``

If the ``tokenrealms`` action is defined, the administrator is allowed
to manage the realms of a token.

A token may be located in multiple realms. This can be interesting if
you have a pool of spare tokens and several realms but want to
make the spare tokens available to several realm administrators.
(Administrators, who have only rights in one realm)

Then all administrators can see these tokens and assign them.
Assigning a token adds the realm of the user to the token realms and keeps the
other realms, so the administrators of every realm the token is still in can go on
managing it. Remove the other realms with ``tokenrealms`` after the assignment if
only the administrators of the user's realm should manage it.

.. versionadded:: 2.3

.. _tokengroups:

tokengroups
~~~~~~~~~~~

type: ``bool``

If the ``tokengroups`` action is defined, the administrator is allowed to
manage the tokengroups of a token.

Tokens can be grouped into tokengroups, so that such tokens can be more easily
addressed in certain situations.

Administrators can also be allowed to define tokengroups and delete tokengroup definitions.

.. versionadded:: 3.8

.. _policy_tokengroup_list:

tokengroup_list
~~~~~~~~~~~~~~~

type: ``bool``

This allows the administrator to list all defined tokengroups.

.. versionadded:: 3.8

.. _policy_tokengroup_add:

tokengroup_add
~~~~~~~~~~~~~~

type: ``bool``

If the policy ``tokengroup_add`` is defined, the administrator is allowed to
define new tokengroups.

.. versionadded:: 3.8

.. _policy_tokengroup_delete:

tokengroup_delete
~~~~~~~~~~~~~~~~~

type: ``bool``

If the policy ``tokengroup_delete`` is defined, the administrator is allowed to
delete existing tokengroup definitions.

.. versionadded:: 3.8

.. _policy_serviceids:
.. _policy_serviceid_add:

serviceid_add
~~~~~~~~~~~~~

type: ``bool``

.. index:: service ID

This policy allows the administrator to add a new service ID to the list of
defined services. These service IDs can then be used in attaching SSH keys or can be used with
application specific passwords.

See :ref:`serviceids`.

.. versionadded:: 3.9

.. _policy_serviceid_delete:

serviceid_delete
~~~~~~~~~~~~~~~~

type: ``bool``

This policy allows the administrator to delete a service ID definition.

.. versionadded:: 3.9

.. _policy_serviceid_list:

serviceid_list
~~~~~~~~~~~~~~

type: ``bool``

This policy allows the administrator to list all defined service IDs. An action of the same name exists in the user
scope, see :ref:`user_policy_serviceid_list`.

.. versionadded:: 3.9

.. _policy_getserial:

getserial
~~~~~~~~~

type: ``bool``

.. index:: getserial

If the ``getserial`` action is defined, the administrator is
allowed to calculate the token serial number for a given OTP
value.

.. versionadded:: 2.2

.. _policy_sshkey_read:

sshkey_read
~~~~~~~~~~~

type: ``bool``

.. index:: sshkey_read

If the ``sshkey_read`` action is defined, the administrator is allowed to read
the public SSH key of an SSH key token via ``GET /token/sshkey/<serial>``.

The public key of an SSH key token is stored encrypted and is therefore only
contained in encrypted form in the token list, so this action is the way to
retrieve it. The administrator is restricted to the realms of their policies,
and only active tokens hand out their key. See :ref:`sshkey_token`.

.. versionadded:: 3.14

.. _policy_getrandom:

getrandom
~~~~~~~~~

type: ``bool``

.. index:: getrandom

The ``getrandom`` action allows the administrator to retrieve random
keys from the endpoint ``GET /system/random``. This is an endpoint in :ref:`rest_system`.

The endpoint can be used by the client, if the client has no reliable random
number generator. Creating API keys for the Yubico Validation Protocol uses
this endpoint.

.. versionadded:: 2.9

.. _lost_token:

losttoken
~~~~~~~~~

type: ``bool``

If the ``losttoken`` action is defined, the administrator is
allowed to perform the lost token process.

The action is checked against the realms of the lost token, so an administrator
restricted to certain realms can only run the process for tokens of those realms.

To only perform the lost token process the actions ``copytokenuser``
and ``copytokenpin`` are not necessary!

.. versionadded:: 2.0

.. _policy_adduser:

adduser
~~~~~~~

type: ``bool``

.. index:: Add User, Users

If the ``adduser`` action is defined, the administrator is allowed to add
users to a user store.

.. note:: The user store still must be defined as editable, otherwise no
   users can be added, edited or deleted.

.. versionadded:: 2.4

.. _policy_updateuser:

updateuser
~~~~~~~~~~

.. index:: Edit User

type: ``bool``

If the ``updateuser`` action is defined, the administrator is allowed to edit
users in the user store.

.. versionadded:: 2.4

.. _policy_deleteuser:

deleteuser
~~~~~~~~~~

.. index:: Delete User

type: ``bool``

If the ``deleteuser`` action is defined, the administrator is allowed to
delete an existing user from the user store.

.. versionadded:: 2.4

.. _policy_copytokenuser:

copytokenuser
~~~~~~~~~~~~~

type: ``bool``

If the ``copytokenuser`` action is defined, the administrator is
allowed to copy the user assignment of one token to another.

This functionality is also used during the lost token process.
But you only need to define this action, if the administrator
should be able to perform this task manually.

.. versionadded:: 2.0

.. deprecated:: 3.14
   The endpoint this action guards, ``POST /token/copyuser``, is
   deprecated and will be removed in a future release, and this action
   with it. Use the lost token process (:ref:`lost_token`) instead,
   which does not require this action.

.. _policy_copytokenpin:

copytokenpin
~~~~~~~~~~~~

type: ``bool``

If the ``copytokenpin`` action is defined, the administrator is
allowed to copy the OTP PIN from one token to another without
knowing the PIN.

This functionality is also used during the lost token process.
But you only need to define this action, if the administrator
should be able to perform this task manually.

.. versionadded:: 2.0

.. deprecated:: 3.14
   The endpoint this action guards, ``POST /token/copypin``, is
   deprecated and will be removed in a future release, and this action
   with it. Use the lost token process (:ref:`lost_token`) instead,
   which does not require this action.

.. _policy_smtpserver_write:

smtpserver_write
~~~~~~~~~~~~~~~~

type: ``bool``

To be able to define new :ref:`smtpserver` or delete existing ones, the
administrator needs the right ``smtpserver_write``.

.. versionadded:: 2.10

.. _policy_smtpserver_read:

smtpserver_read
~~~~~~~~~~~~~~~

type: ``bool``

Allow the administrator to read the :ref:`smtpserver`.

.. versionadded:: 3.1

.. _policy_smsgateway_write:

smsgateway_write
~~~~~~~~~~~~~~~~

type: ``bool``

To be able to define new :ref:`sms_gateway_config` or delete existing ones, the
administrator needs the right ``smsgateway_write``.

.. versionadded:: 2.13

.. _policy_smsgateway_read:

smsgateway_read
~~~~~~~~~~~~~~~

type: ``bool``

Allow the administrator to read the :ref:`sms_gateway_config`.

.. versionadded:: 3.1

.. _policy_webhook_write:

webhook_write
~~~~~~~~~~~~~

type: ``bool``

To be able to define new webhooks or delete existing ones, the administrator
needs the right ``webhook_write``.

.. note:: This is a sensitive right. A webhook definition contains a freely
   choosable URL, which the privacyIDEA server will request whenever the
   webhook fires. An administrator holding this right can therefore make the
   privacyIDEA server issue requests to any host it can reach, including hosts
   on internal networks that are not reachable from the outside. Grant it only
   to administrators you would also trust with network access to those hosts.

   The :ref:`webhook_outbound_guard` narrows what such a request can reach. It
   is off by default and has to be switched on. It raises the cost of reaching
   an internal host; it does not turn this into an ordinary right.

A webhook definition also carries credentials - a basic authentication password,
a client key password, header values marked as secret. These are encrypted at
rest and are never returned in clear text, so this right does not disclose the
credentials of webhooks that already exist. It does allow replacing them.
A stored credential goes only to the endpoint that it was saved for: a change of
the URL, a proxy, the CA bundle or the certificate verification needs the
credential again. A secret header is stored as not secret only if its value is
entered again. See :ref:`webhook_config`.

.. versionadded:: 3.15

.. _policy_webhook_read:

webhook_read
~~~~~~~~~~~~

type: ``bool``

Allow the administrator to read the webhook definitions. Secrets such as the
basic authentication password, the client key password and the values of
headers marked as encrypted are never returned in clear text, they are
replaced by ``__CENSORED__``. See :ref:`webhook_config`.

.. versionadded:: 3.15

.. _policy_periodictask_write:

periodictask_write
~~~~~~~~~~~~~~~~~~

type: ``bool``

Allow the administrator to write or delete :ref:`periodic_tasks` definitions.

.. versionadded:: 2.23

.. _policy_periodictask_read:

periodictask_read
~~~~~~~~~~~~~~~~~

type: ``bool``

Allow the administrator to read the :ref:`periodic_tasks` definitions.

.. versionadded:: 3.1

.. _policy_eventhandling_write:

eventhandling_write
~~~~~~~~~~~~~~~~~~~

type: ``bool``

Allow the administrator to configure :ref:`Event Handlers<eventhandler>`.

.. versionadded:: 2.12

.. _policy_eventhandling_read:

eventhandling_read
~~~~~~~~~~~~~~~~~~

type: ``bool``

Allow the administrator to read :ref:`Event Handlers<eventhandler>`.

.. note:: Currently the policies do not take into account resolvers
   or realms. Having the right to read event handlers will allow the
   administrator to see all event handler definitions.

.. versionadded:: 3.1

.. _policy_radiusserver_write:

radiusserver_write
~~~~~~~~~~~~~~~~~~

type: ``bool``

Allow the administrator to write or delete :ref:`radiusserver_config` definitions.

.. versionadded:: 2.11

.. _policy_radiusserver_read:

radiusserver_read
~~~~~~~~~~~~~~~~~

type: ``bool``

Allow the administrator to read the :ref:`radiusserver_config` definitions.

.. versionadded:: 3.1

.. _policy_privacyideaserver_write:

privacyideaserver_write
~~~~~~~~~~~~~~~~~~~~~~~

type: ``bool``

Allow the administrator to write or delete :ref:`privacyideaserver_config` definitions.

.. versionadded:: 2.20

.. _policy_privacyideaserver_read:

privacyideaserver_read
~~~~~~~~~~~~~~~~~~~~~~

type: ``bool``

Allow the administrator to read the :ref:`privacyideaserver_config` definitions.

.. versionadded:: 3.1

.. _policywrite:
.. _policyread:
.. _policy_policyread:
.. _policydelete:

policywrite, policyread, policydelete
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

type: ``bool``

Allow the administrator to write, read or delete policies.

.. note:: Currently the policies do not take into account resolvers
   or realms. Having the right to read policies will allow the
   administrator to see all policies.

.. versionadded:: 2.0 ``policywrite`` and ``policydelete``

.. versionadded:: 3.1 ``policyread``

.. _resolverwrite:
.. _resolverread:
.. _resolverdelete:

resolverwrite, resolverread, resolverdelete
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

type: ``bool``

Allow the administrator to write, read or delete user resolvers and realms.

If the admin policy is bound to user realms, the administrator only sees and changes
the resolvers that are part of these realms and the resolvers that are part of no realm
yet. If the policy also names resolvers, only these resolvers are granted. A policy that
names resolvers but no realm grants these resolvers, also if they are part of no realm.
A resolver that does not exist yet can be created with the action, and if the policy
names resolvers, with one of these names. The users of the policy do not restrict the
resolvers.

Changing, testing or deleting a resolver needs the right for it in every realm it is
part of, as the change affects the users of all these realms. Seeing it needs the right
in one of them.

Adding a resolver to a realm, removing it from a realm or changing its priority in
a realm needs the right for the resolver as well, so a resolver of a realm the policy
does not grant can not be added. Setting, changing or removing the default realm needs
the right for the whole current and the whole new default realm: a policy for the realm
that also names resolvers or users does not grant it. Deleting a realm removes all of
its resolvers and, for the default realm, the default realm, so it needs these rights as
well. The only realm is the default realm: a realm that is created or changed as the only
realm, or that is the only realm left after another realm is deleted, becomes the default
realm, which needs ``resolverwrite`` for the whole realm.

.. versionchanged:: 3.14.1 Realm and resolver conditions are considered to restrict these admin rights.

The WebUI also needs ``resolverread`` to offer editing and creating users: the *Edit*
button in the user details needs ``updateuser`` and ``resolverread``, and *Create User*
needs ``adduser`` and ``resolverread``, because it lists the editable user stores.
Without ``resolverread`` both are hidden.

.. versionadded:: 2.0 ``resolverwrite`` and ``resolverdelete``

.. versionadded:: 3.1 ``resolverread``

.. _mresolverwrite:
.. _mresolverread:
.. _mresolverdelete:

mresolverwrite, mresolverread, mresolverdelete
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

type: ``bool``

Allow the administrator to write, read or delete machine resolvers.

.. versionadded:: 2.1 ``mresolverwrite`` and ``mresolverdelete``

.. versionadded:: 3.1 ``mresolverread``

.. _configwrite:
.. _configread:
.. _policy_configread:
.. _configdelete:

configwrite, configread, configdelete
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

type: ``bool``

Allow the administrator to write, read or delete system configuration.
``configread`` also allows reading the *Certificate Health*, *Resolver
Timing* and *Notification Delivery* panels of the dashboard
(``GET /system/health/...``).

.. versionadded:: 2.0 ``configwrite`` and ``configdelete``

.. versionadded:: 3.1 ``configread``

.. _caconnectorwrite:
.. _caconnectorread:
.. _caconnectordelete:

caconnectorwrite, caconnectorread, caconnectordelete
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

type: ``bool``

Allow the administrator to write, read or delete CA connectors.

.. versionadded:: 2.3

.. _policy_statistics_read:

statistics_read
~~~~~~~~~~~~~~~

type: ``bool``

This action allows the reading of the statistics at the :ref:`rest_monitoring`.

.. versionadded:: 2.23

.. _policy_statistics_delete:

statistics_delete
~~~~~~~~~~~~~~~~~

type: ``bool``

This action allows deleting statistics at the :ref:`rest_monitoring`.

.. versionadded:: 2.23

.. _policy_auditlog:

auditlog
~~~~~~~~

type: ``bool``

The administrators are allowed to view the audit log. If the policy contains
a user realm, then the administrator is only allowed to see entries which
contain this very user realm. A list of user realms may be defined. The realm
``*`` stands for every realm, and a realm excluded with ``!realm`` is left out.

Several matching policies add up, so a policy without any restriction lets the
administrator see every entry. The audit log can only be restricted by realm,
so a policy that also names users or resolvers grants no realm at all, rather
than every entry of its realms. An administrator from an admin realm always sees the
entries they caused that carry their admin realm, e.g. their login. Their actions on
users of realms that their ``auditlog`` policies do not grant are not shown to them.
A local administrator sees every entry they caused.

To learn more about the audit log, see :ref:`audit`.

.. versionadded:: 2.0

.. _policy_auditlog_download:

auditlog_download
~~~~~~~~~~~~~~~~~

type: ``bool``

The administrator is allowed to download the audit log. The download contains
the entries of the realms that both the ``auditlog_download`` and the
:ref:`policy_auditlog` policies of the administrator grant, plus the entries
the administrator caused. Without a matching ``auditlog`` policy the download
contains only the administrator's own entries. Grant ``auditlog_download``
together with an ``auditlog`` policy for the same realms.

.. note:: The :ref:`policy_auditlog_age` policy **is** applied to the
   download - older entries are excluded just as in the search view.
   The :ref:`policy_hide_audit_columns` policy, however, is **not**
   applied to the download: hidden columns are still present in the
   exported CSV. If you need that restriction, disallow downloading
   the data.

.. versionadded:: 2.17

.. _policy_auditlog_age:

auditlog_age
~~~~~~~~~~~~

type: ``string``

This limits the maximum age of displayed audit entries. Older entries are not
removed from the audit table, but the administrator is simply not allowed to
view older entries.

Can be something like 10m (10 minutes), 10h (10 hours) or 10d (ten days).

.. versionadded:: 2.17

.. _policy_hide_audit_columns:

hide_audit_columns
~~~~~~~~~~~~~~~~~~

type: ``string``

This specifies a blank-separated list of audit columns that are removed from the
response and from the WebUI. A policy restricted to realms, resolvers or users
removes the columns from the entries of the users and realms it names, also when
the audit log is not filtered. The CSV download of the audit log is not affected
by this policy.
For example a value ``sig_check log_level`` will hide these two columns.

The list of available columns can be checked by examining the response of the
request to the :ref:`rest_audit`.

.. versionadded:: 3.5

.. _policy_authentication_log_read:

authentication_log_read
~~~~~~~~~~~~~~~~~~~~~~~

type: ``bool``

The administrators are allowed to read the :ref:`authentication_log`. If the
policy is scoped to realms, resolvers or users, the administrator only sees
entries matching that scope. Exclusions count as well: with the user
``*, !alice`` the administrator sees the entries of every user but *alice*. An
administrator always also sees their own entries.

.. versionadded:: 3.14

.. _policy_conditional_access_policy_read:

conditional_access_policy_read
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

type: ``bool``

The administrators are allowed to view the policies of
:ref:`conditional_access`, the vocabulary they are built from (event types,
action types, condition types and targets) and the shipped policy templates.

.. versionadded:: 3.14

.. _policy_conditional_access_policy_write:

conditional_access_policy_write
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

type: ``bool``

The administrators are allowed to create, edit, reorder and delete the policies
of :ref:`conditional_access`.

.. versionadded:: 3.14

.. _policy_user_lock_read:

user_lock_read
~~~~~~~~~~~~~~

type: ``bool``

The administrators are allowed to see whether a user is locked and to list the
locked users. If the policy is scoped to realms, resolvers or users, only
matching users are shown, exclusions such as ``*, !alice`` included.

.. versionadded:: 3.14

.. _policy_user_lock_reset:

user_lock_reset
~~~~~~~~~~~~~~~

type: ``bool``

The administrators are allowed to unlock a user that was locked by
:ref:`conditional_access` and to purge the stale records of locks that have
already expired.

.. versionadded:: 3.14

.. _policy_user_lock_set:

user_lock_set
~~~~~~~~~~~~~

type: ``bool``

The administrator is allowed to lock a user by hand, independently of the
conditional-access policies - permanently, or for a chosen duration. The lock is
recorded with the cause *Manual* and is enforced exactly like a policy lock.

Kept separate from :ref:`policy_user_lock_reset` because clearing a
restriction is recoverable and imposing one is not. The target user must lie
within the scope of the policy granting the right.

.. versionadded:: 3.14

.. _policy_blocklist_read:

blocklist_read
~~~~~~~~~~~~~~

type: ``bool``

The administrators are allowed to view the source IP addresses blocked by
:ref:`conditional_access`.

.. note:: The blocklist is keyed on source IP addresses, which carry no realm,
   resolver or user. A policy that grants this action **and** scopes its target
   to named realms, resolvers or users therefore names nothing in the blocklist,
   and the request is refused rather than treated as unrestricted. Grant it
   without a target scope, or with ``realm=*``.

.. versionadded:: 3.14

.. _policy_blocklist_reset:

blocklist_reset
~~~~~~~~~~~~~~~

type: ``bool``

The administrators are allowed to remove entries from the blocklist of
:ref:`conditional_access` and to purge the stale records of blocks that have
already expired.

.. note:: The blocklist is keyed on source IP addresses, which carry no realm,
   resolver or user. A policy that grants this action **and** scopes its target
   to named realms, resolvers or users therefore names nothing in the blocklist,
   and the request is refused rather than treated as unrestricted. Grant it
   without a target scope, or with ``realm=*``.

.. versionadded:: 3.14

.. _policy_blocklist_set:

blocklist_set
~~~~~~~~~~~~~

type: ``bool``

The administrator is allowed to add a source IP to the conditional-access
blocklist by hand, independently of the conditional-access policies -
permanently, or for a chosen duration. The block is recorded with the cause
*Manual* and is enforced exactly like a policy block.

Kept separate from :ref:`policy_blocklist_reset` because clearing a restriction
is recoverable and imposing one is not. This is the IP counterpart of
:ref:`policy_user_lock_set`.

.. note:: The blocklist is keyed on source IP addresses, which carry no realm,
   resolver or user. A policy that grants this action **and** scopes its target
   to named realms, resolvers or users therefore names nothing in the blocklist,
   and the request is refused rather than treated as unrestricted. Grant it
   without a target scope, or with ``realm=*``.

.. versionadded:: 3.14

.. _policy_triggerchallenge:

triggerchallenge
~~~~~~~~~~~~~~~~~

type: ``bool``

If set the administrator is allowed to call the API
``/validate/triggerchallenge``. This API can be used to send an OTP SMS to
a user without having specified the PIN of the SMS token.

A common setup is that one administrative account only has this single
permission enabled and is only used for triggering challenges.

.. versionadded:: 2.17

.. _admin_policy_2step:

hotp_2step and totp_2step
~~~~~~~~~~~~~~~~~~~~~~~~~

type: ``string``

This allows or forces the administrator to enroll a smartphone based token in two steps.
In the second step the smartphone generates a part of the OTP secret, which the administrator
needs to enter. (see :ref:`2step_enrollment`).
Possible values are *allow* and *force*.
This works in conjunction with the enrollment parameters :ref:`2step_parameters`.

Such a policy can also be set for the user. See :ref:`user_policy_2step`.

.. note:: This does not work in combination with the enrollment
   policy :ref:`policy_verify_enrollment`, since the usage of 2step already
   ensures that the user has successfully scanned the QR code.

.. versionadded:: 2.21

.. _admin_policy_hashlib:

hotp_hashlib, totp_hashlib and daypassword_hashlib
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

type: ``string``

Force the admin to enroll HOTP, TOTP or DayPassword tokens with the specified hashlib.
The corresponding input selector will be disabled in the web UI.
Possible values are *sha1*, *sha256* and *sha512*. Without this policy, a request that does not
send the hashlib gets the value of the token configuration (``hotp.hashlib``, ``totp.hashlib`` or
``daypassword.hashlib``), or *sha1* if it is not set there. The WebUI presets its forms with that
value.

.. versionadded:: 3.2 ``hotp_hashlib`` and ``totp_hashlib``

.. versionadded:: 3.9 ``daypassword_hashlib``

.. _admin_policy_otplen:

hotp_otplen, totp_otplen and daypassword_otplen
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

type: ``integer``

Force the admin to enroll HOTP, TOTP or DayPassword tokens with the specified OTP length.
The corresponding input selector will be disabled in the web UI. This policy takes precedence over the value given on the System Config page (OTP length of newly enrolled tokens).
Possible values are *6* or *8*, default is *6*.

.. versionadded:: 3.2 ``hotp_otplen`` and ``totp_otplen``

.. versionadded:: 3.9 ``daypassword_otplen``

.. _admin_policy_force-server-generate:

hotp-, totp-, daypassword-, applspec- and motp_force_server_generate
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

type: ``bool``

Enforce the key generation on the server. Even if an otp key is passed, the server will generate a new key.

In the web UI, a corresponding input field for the key is disabled/hidden.

Default value is *false*.

.. note:: If two step enrollment :ref:`admin_policy_2step` is activated, this policy is not applied.

.. versionadded:: 3.9 ``daypassword_force_server_generate``

.. versionadded:: 3.12 ``hotp_force_server_generate``, ``totp_force_server_generate``, ``applspec_force_server_generate`` and ``motp_force_server_generate``

totp_timestep
~~~~~~~~~~~~~

type: ``integer``

Enforce the timestep of the time-based OTP token.
A corresponding input selection will be disabled/hidden in the web UI.
Possible values are *30* or *60*. Without this policy, a request that does not send the time step
gets the value of the token configuration (``totp.timeStep``), or *30* if it is not set there.
The WebUI presets its form with that value.

.. versionadded:: 3.2

.. _admin_policy_daypassword_timestep:

daypassword_timestep
~~~~~~~~~~~~~~~~~~~~

type: ``string``

Enforce the time step of the DayPassword token, for example ``24h``. The value is a number followed by one
of the units *y*, *d*, *h*, *m* or *s*.

.. versionadded:: 3.9

.. _policy_system_documentation:

system_documentation
~~~~~~~~~~~~~~~~~~~~

type: ``bool``

The administrator is allowed to export a documentation of the system
configuration: the privacyIDEA version, the revision of the database schema
and the nodes, selected settings of the ``pi.cfg``, the local administrators,
the system configuration, the resolvers, realms, policies and event handlers,
the SMTP servers, SMS gateways, RADIUS servers and CA connectors, the machine
resolvers and the number of tokens attached to machines, and the number of
tokens and containers per type. The documentation is created as restructured
text.

The ``pi.cfg``, the resolvers, the event handlers and the external services
are documented by selected settings, which leave out hosts, URLs, paths,
credentials and free text. A connect string is documented by its driver, and
a resolver by the settings that describe how privacyIDEA uses the user store,
like the kind of TLS of an LDAP resolver or the requests of an HTTP resolver.

.. versionadded:: 2.5

sms_gateways
~~~~~~~~~~~~

type: ``string``

Usually an SMS token sends the SMS via the SMS gateway that is defined
system-wide in the :ref:`token settings <sms_token_config>`.
This policy takes a blank-separated list of configured :ref:`SMS gateways <sms_gateway_config>`.
It allows the administrator to select an individual SMS gateway during token enrollment.

.. versionadded:: 3.0

indexedsecret_force_attribute
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

type: ``string``

If an administrator enrolls an indexedsecret token then the value of the given
user attribute is set as the secret.
The admin does not know the secret and can not change the secret.

For more details of this token type see :ref:`indexedsecret_token`.

.. versionadded:: 3.3

.. _admin_trusted_attestation_CA:

certificate_trusted_Attestation_CA_path
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

type: ``string``

An administrator can enroll a certificate token for a user.
If an attestation certificate is provided in addition, this policy holds the
path to a directory, that contains trusted CA paths.
Each PEM encoded file in this directory needs to contain the root CA certificate
at the first position and the consecutive intermediate certificates.

Without this policy the directory ``/etc/privacyidea/trusted_attestation_ca`` is used.
The directories of all matching policies are combined. A failed verification only
makes the enrollment fail if :ref:`require_attestation` is set to ``verify`` or
``require_and_verify``; otherwise it is only logged.

If an attestation certificate is required, see the enrollment policy
:ref:`require_attestation`.

.. versionadded:: 3.5

.. _admin_set_custom_user_attributes:
.. _policy_set_custom_user_attributes:

set_custom_user_attributes
~~~~~~~~~~~~~~~~~~~~~~~~~~

type: ``string``

This policy defines which additional attributes an administrator is allowed to set.
It can also define, to which value the admin is allowed to set such an attribute.
For allowing all values, the asterisk ("*") is used.

.. note:: Commas are not allowed in policy action values, so the setting has to
   be defined by separating colons (":") and spaces.

Each key is enclosed in colons and followed by a list of values separated by whitespaces,
thus values are not allowed to contain whitespaces.

Example:

    ``:department: sales finance :city: * :*: 1 2``

``:department: sales finance`` means that the administrator can set an additional
attribute "department" with the allowed values of "sales" or "finance".

``:city: *`` means that the administrator can set an additional attribute
"city" to any value.

``:*: 1 2`` means that the administrator can set any additional attribute - including
*department* and *city* - to the value "1" or "2". A value is accepted if it is allowed
for the key or for ``*``.

.. note:: If this policy is not set, the admin is not allowed to set any
   custom user attributes.

.. versionadded:: 3.6

.. _admin_delete_custom_user_attributes:

.. _policy_delete_custom_user_attributes:

delete_custom_user_attributes
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

type: ``string``

This takes a space separated list of attributes that the administrator is allowed to
delete. You can use the asterisk "*" to indicate that this policy allows the
administrator to delete any additional attribute.

Example:

    ``attr1 attr2 department``

The administrator is allowed to delete the attributes "attr1", "attr2" and
the attribute "department" of the corresponding users.

.. note:: If this policy is not set, the admin is not allowed to delete any
   custom user attributes.

.. versionadded:: 3.6

.. _admin_machinelist:
.. _policy_machinelist:

machinelist
~~~~~~~~~~~

type: ``bool``

The administrator is allowed to list the machines.

.. versionadded:: 2.1

.. _policy_manage_machine_tokens:

manage_machine_tokens
~~~~~~~~~~~~~~~~~~~~~

type: ``bool``

The administrator is allowed to attach and detach tokens to machines to enable the use with
one of the available applications. See :ref:`machines`.

.. versionadded:: 2.1

.. _policy_fetch_authentication_items:

fetch_authentication_items
~~~~~~~~~~~~~~~~~~~~~~~~~~

type: ``bool``

The administrator is allowed to fetch authentication items of tokens assigned to machines.
It grants access to the ``/machine/authitem`` endpoints (see :ref:`rest_machine`).

.. versionadded:: 2.1

.. _policy_clienttype:

clienttype
~~~~~~~~~~

type: ``bool``

This policy action allows the admin to view the list of clients which authenticate to privacyIDEA
at the :ref:`rest_client`.

.. versionadded:: 2.15

.. _policy_managesubscription:

managesubscription
~~~~~~~~~~~~~~~~~~

type: ``bool``

The administrator is able to view and change the subscriptions.
It grants access to the :ref:`rest_subscriptions`.

.. versionadded:: 2.16

.. _policy_set_hsm_password:

set_hsm_password
~~~~~~~~~~~~~~~~

type: ``bool``

The administrator is able to set the password of the hardware security module.
It grants access to the ``/system/hsm`` endpoint (see :ref:`rest_system`).

.. versionadded:: 2.7

.. _policy_container_info:

container_info
~~~~~~~~~~~~~~

type: ``bool``

The administrator is allowed to edit the container information.

.. versionadded:: 3.10

.. _policy_container_state:

container_state
~~~~~~~~~~~~~~~

type: ``bool``

The administrator is allowed to edit the container states.

.. versionadded:: 3.10

.. _policy_container_description:

container_description
~~~~~~~~~~~~~~~~~~~~~

type: ``bool``

The administrator is allowed to edit the container description.

.. versionadded:: 3.10

.. _policy_container_create:

container_create
~~~~~~~~~~~~~~~~

type: ``bool``

The administrator is allowed to create containers.

.. versionadded:: 3.10

.. _policy_container_delete:

container_delete
~~~~~~~~~~~~~~~~

type: ``bool``

The administrator is allowed to delete containers.

.. versionadded:: 3.10

.. _policy_container_add_token:

container_add_token
~~~~~~~~~~~~~~~~~~~

type: ``bool``

The administrator is allowed to add tokens to a container.

.. versionadded:: 3.10

.. _policy_container_remove_token:

container_remove_token
~~~~~~~~~~~~~~~~~~~~~~

type: ``bool``

The administrator is allowed to remove tokens from containers.

.. versionadded:: 3.10

.. _policy_container_assign_user:

container_assign_user
~~~~~~~~~~~~~~~~~~~~~

type: ``bool``

The administrator is allowed to assign users to containers.

Note that the condition ``realm`` for this action is also evaluated to true if the container is in no realm.

.. versionadded:: 3.10

.. _policy_container_unassign_user:

container_unassign_user
~~~~~~~~~~~~~~~~~~~~~~~
type: ``bool``

The administrator is allowed to unassign users from containers.

.. versionadded:: 3.10

.. _policy_container_realms:

container_realms
~~~~~~~~~~~~~~~~
type: ``bool``

The administrator is allowed to edit the container realms.

.. versionadded:: 3.10

.. _admin_policy_container_register:

container_register
~~~~~~~~~~~~~~~~~~
type: ``bool``

The administrator is allowed to generate the QR code for the registration of a container.

.. versionadded:: 3.11

.. _policy_container_unregister:

container_unregister
~~~~~~~~~~~~~~~~~~~~
type: ``bool``

The administrator is allowed to unregister a container. This terminates the possibility to synchronize the container
with the server.

.. versionadded:: 3.11

.. _policy_container_rollover:

container_rollover
~~~~~~~~~~~~~~~~~~
type: ``bool``

The administrator is allowed to perform a rollover of a container and all contained tokens.

.. versionadded:: 3.11

.. _policy_container_template_create:

container_template_create
~~~~~~~~~~~~~~~~~~~~~~~~~
type: ``bool``

The administrator is allowed to create and edit container templates.

.. versionadded:: 3.11

.. _policy_container_template_delete:

container_template_delete
~~~~~~~~~~~~~~~~~~~~~~~~~
type: ``bool``

The administrator is allowed to delete container templates.

.. versionadded:: 3.11

.. _policy_container_list:

container_list
~~~~~~~~~~~~~~

type: ``bool``

The administrator is allowed to list containers, see their properties, and
read the assigned tokens and users. This is the read counterpart to the
container_* write actions and gates the :http:get:`/container/` endpoint.

.. versionadded:: 3.10

.. _policy_container_template_list:

container_template_list
~~~~~~~~~~~~~~~~~~~~~~~
type: ``bool``

The administrator is allowed to list container templates and see the template properties.
In combination with the ``container_list`` policy, the administrator is allowed to compare templates with containers.

.. versionadded:: 3.11

hide_container_info
~~~~~~~~~~~~~~~~~~~~
type: ``string``

This specifies a whitespace-separated list of container info keys that should be removed from the response of the
:http:get:`/container/` endpoint and therefore will not be shown in the WebUI on the container details page.

.. versionadded:: 3.12

The following actions govern the management of :ref:`api_clients`.

.. _policy_api_client_list:

api_client_list
~~~~~~~~~~~~~~~

type: ``bool``

The administrator is allowed to list the :ref:`api_clients` and view their
non-secret attributes. The API key itself is never returned.

.. versionadded:: 3.14

.. _policy_api_client_add:

api_client_add
~~~~~~~~~~~~~~

type: ``bool``

The administrator is allowed to create API clients and generate their API key.
The plaintext key is returned only once, on creation.

.. versionadded:: 3.14

.. _policy_api_client_edit:

api_client_edit
~~~~~~~~~~~~~~~

type: ``bool``

The administrator is allowed to modify an existing API client (display name,
status, configuration). The API key is not affected.

.. versionadded:: 3.14

.. _policy_api_client_rotate:

api_client_rotate
~~~~~~~~~~~~~~~~~

type: ``bool``

The administrator is allowed to rotate the API key of a client. The previous key
stops working immediately and a new plaintext key is returned once.

.. versionadded:: 3.14

.. _policy_api_client_delete:

api_client_delete
~~~~~~~~~~~~~~~~~

type: ``bool``

The administrator is allowed to delete an API client. Deleting a client also
removes its remembered devices.

.. versionadded:: 3.14

.. _policy_remembered_device_list:

remembered_device_list
~~~~~~~~~~~~~~~~~~~~~~~~

type: ``bool``

The administrator is allowed to list the remembered devices of an API client
(the persistent "remember this device" sessions), including their non-secret
metadata. The rotating token is never returned.

.. versionadded:: 3.14

.. _policy_remembered_device_revoke:

remembered_device_revoke
~~~~~~~~~~~~~~~~~~~~~~~~~~

type: ``bool``

The administrator is allowed to revoke remembered devices: a single device, all
of a client's devices, or - across all clients - every device of a realm or of a
single user. Realm-scoped admins can only revoke within their allowed realms.

.. versionadded:: 3.14

