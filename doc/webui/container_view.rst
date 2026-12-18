.. _container_functionality:

Functionality of the Container View
-----------------------------------

Administrators can see and edit all containers of the realms they are allowed to manage. A container can be in several
realms. This enables the possibility that administrators of different realms can manage the same container.
Users can only see and edit their own containers.

The containers are found in the *Token* menu: *Container* opens the container list, from which the container details
and the page to create a container are reached. *Templates* opens the list of the container templates.

Container List
~~~~~~~~~~~~~~

.. figure:: images/container_list.png
   :width: 500

   *Container List*

The container list displays all containers that the user or administrator is allowed to see. To view all the tokens
contained in a container, click on the container's row. Clicking on the container
serial will open the container details page.

The container list can be filtered by the serial, type, description, state, user, realm of the user, container realm,
the serial of a contained token and whether a user is assigned. The template filter is only available in the header of
the *Template* column while the comparison with the templates is shown, see :ref:`container_template_comparison`. The
list can also be sorted by the serial, type, and description in ascending and descending order.

Container Details
~~~~~~~~~~~~~~~~~

The container details page displays all container attributes. The administrator and privileged users can perform
different actions on the container and the contained tokens.

.. figure:: images/container_details.png
   :width: 500

   *Container Details*

At the top of the page are container actions such as *Delete*, *Compare to Template* or *Register*. Actions that do not
fit the width of the page are found in the *More* menu. Below, the container information is grouped into cards, where
further actions apply to the specific information, such as editing the states or assigning a user. Which actions are
shown depends on the container type and the rights of the administrator.

Delete
......

Clicking *Delete* deletes the container after a confirmation; the tokens it contains are kept. To delete the tokens
as well, use *Delete All* in the *Actions* menu of the *Tokens in Container* card. Tokens the user is not allowed to
manage will not be deleted.

States
......

A container can be in multiple states. However, there are also states that exclude each other, e.g. active and
disabled. When editing the states, selecting one of two exclusive states deselects the other, and at least one state
must be selected. Editing the states requires the policy action ``container_state``.

Realms
......

A container can be in multiple realms even without having a specific user assigned. If a user is assigned, the container
is automatically in the realm of the user. This realm can not be removed without unassigning the user.

User
....

If no user is assigned, the *User* card shows the button *Assign User*. It requires the policy action
:ref:`policy_container_assign_user`; without it, the card only states that no user is assigned. Click it, select a realm
in *Select Realm of User* and start typing the user's name in *Enter User*. Select one of the suggested users and save
the assignment. The unassign icon button in the header of the *User* card unassigns the user. Clicking on the assigned
user's name redirects to the :ref:`user_details` page.

Users do not see the *User* card, as they only see their own containers. With the policy action
``container_unassign_user``, *Unassign* in the container actions removes the user from the container after a
confirmation. The container then no longer appears in their container list.

.. _container_template_comparison:

Template
........

If the container was created from a template, the template name is displayed.

Additionally, the container can be compared to the template. This is useful if the template was changed after the
container was created. *Compare to Template* requires the policy action :ref:`policy_container_template_list` and opens
a dialog with the result. The container does not record which of its tokens were enrolled from the template, so the
comparison can only count the tokens of each token type. A sentence at the top states the result: the container holds
the tokens its template defines, it holds all of them and additional ones, or tokens of the template are missing.
Below, a table lists for each token type the number of tokens in the template and in the container, and the
difference: *As in the template* in green, the number of additional tokens in yellow, or the number of missing tokens
in red.

If the container holds tokens the administrator or user is not allowed to see, their type is unknown on the page. The
comparison still includes them, but the table then shows only the differences per token type, without the numbers of
tokens, and a row *Unknown Type* with the number of these tokens.

Click *Compare with templates* on the container list to compare all containers of the current page with their own
templates. The button requires the admin right :ref:`policy_container_template_list`. While the comparison is visible,
changing the page, the page size, the sort order or the filter compares the containers shown afterwards again. The
container list then additionally shows the column *Differences* for the compared containers. Token types the template
defines but the container lacks are marked red with a minus, token types the container has in addition are marked yellow
with a plus. A container that matches its template is marked *Equal*, and a container without a template shows an empty
cell in this column and cannot be compared. Containers that were not compared show nothing in this column. Click
*Hide comparison* to remove the column again.

While the comparison is visible, the filter menu in the header of the *Template* column offers three template filters:
containers created with any template, containers without a template, or containers created from a selected template.

Synchronization
...............

Beginning from version 3.11, smartphones can be synchronized with the container on the privacyIDEA server. To enable
the synchronization, registration is required first.
The registration is initiated with *Register* in the *Container Actions*, which opens the *Register Container* dialog.

Optionally, the user can secure the registration with a passphrase. For this, a prompt that will be displayed to the
user in the authenticator app (*Passphrase Prompt*), and the correct passphrase response (*Passphrase Response*) can be
configured. Another possibility is to simply use the passphrase from the user store (*Validate the passphrase against
the user store.*, added in version 3.12). This requires that the container is assigned to a user.
When the passphrase shall be evaluated against the user store you can optionally specify a prompt, otherwise a default
prompt will be displayed.

After clicking *Register* in the dialog, a QR code is displayed. The user has to
scan this QR code with the privacyIDEA Authenticator app to complete the registration.

.. note:: It is required to configure a container policy specifying at least the :ref:`container_policy_server_url`
    action. See :ref:`container_policies` for more information.

.. figure:: images/container_details_synchronization.png
   :width: 500

   *The Register Container Dialog*

If the smartphone is successfully registered, the *Registration State* changes from ``client_wait``
to ``registered``. In case the QR code gets lost or the passphrase needs to be changed, the QR code can be regenerated
by clicking *Register* again. However, this is only possible while the registration is in the
``client_wait`` state.

The time of the last successful authentication with a token of the container (*Last Authentication*) is displayed for
every container. For registered containers, the time of the last synchronization (*Last Synchronization*) is displayed
as well. Both timestamps are reset when a registration or a rollover is started, hence they are not set yet for a newly
registered container.

If the container with all tokens shall be registered on a new smartphone, a rollover can be performed. Similar to
the registration, clicking *Rollover* opens the *Container Rollover* dialog, where you can set a passphrase and
generate a new QR code. The user has to scan the QR code with the new smartphone. If the new smartphone
has been registered successfully, the old smartphone can no longer be synchronized. The rollover generates new secrets
for all tokens in the container. This invalidates all tokens on the old smartphone.
During the rollover, the *Registration State* changes from ``registered`` to ``rollover``. After a successful rollover
and a first synchronization with the new device, it changes back to ``registered``.

The container can always be unregistered by clicking *Unregister*. The smartphone can not be synchronized
with the server anymore.

.. note:: Not all synchronization features work for offline tokens. See :ref:`container_synchronization` for more
    information.

Tokens
......

The *Tokens in Container* card lists all the tokens in the container. You can enable and disable each token. For a token
without owner, the icon button *Assign Owner* in the *User* column assigns the container's user. You can also remove or
delete tokens from the container. The *Actions* menu of the card applies these actions to all tokens of the container at
once. *Assign All* is available while at least one token of the container has no owner, and it assigns every token of
the container to the container's user: tokens that belong to another user are unassigned first, without a confirmation,
which also removes their OTP PIN. If another user's token is in the container, the user only sees its serial, and
actions on that token are refused.

There are two ways to add tokens to the container, both at the top of the card: *Enroll Token* and *Add Tokens*. If the
card is too narrow for both buttons, they are found in the *Add* menu. While the container holds no tokens, they are
shown in the middle of the empty card. *Enroll Token* redirects to the enrollment page, where the user of the container
and the container are pre-selected.

*Add Tokens* opens a dialog that lists the tokens the administrator or user is allowed to see, limited to the token
types the container type supports. By default, only tokens that are not yet in a container are listed. Checking *Include
tokens that are in a container* lists all of them; adding a token that is already in a container removes it from the
previous container. The list can be filtered with queries such as ``type: hotp serial: 123``, by the filter buttons in
the column headers, and sorted. Select one or more tokens and click *Add* to add them to the container in one step. The
button names the number of selected tokens. A selection only covers the tokens shown: a token that leaves the list by
changing the page, the filter or the sort order is deselected.

.. figure:: images/container_details_add_tokens.png
   :width: 500

   *Add tokens to the container on the container details page*

Container Create
~~~~~~~~~~~~~~~~

To create a new container, first of all a type has to be selected. Below the drop-down menu, all token types that are
supported by the container type are displayed. For more information on the different container types, see
:ref:`container_types`. Additionally, you can set a description and assign the container to a user. From version 3.11,
you can also assign the container only to a realm.

.. figure:: images/container_create.png
   :width: 500

   *Container Create*

For a simplified rollout, the container can be created from a template. This will enroll predefined tokens in the
container. It is also possible to modify the template in place for the container under *Added Tokens*. Note that the
changes are only applied to this container and do not change the template itself. The container will not be linked to
the template.

After creating the container with a template, a dialog shows the enrollment information for each token. *Next* and
*Previous* step through the tokens. For HOTP tokens, for example, the QR code to enroll the token on a smartphone is
displayed.

.. figure:: images/container_created_with_template.png
   :width: 500

   *Container Created With a Template*

For smartphone containers, there is an additional option on the create page to register the container on a smartphone.
To register it, check *Generate a QR code to register the container on a smartphone* under *Registration*. The
registration can be secured with a passphrase under *Optional Settings*. To do this, a prompt that is displayed to the
user in the app, and the actual passphrase response must be set. After creating the container, a dialog shows the
registration QR code. The button next to *Create Container* (*Reopen enrollment dialog*) opens it again. Scan the QR
code with the privacyIDEA authenticator app to finalize the registration.

If you create a smartphone container including the registration and also use a template, only the registration QR code
and no enrollment information will be displayed. It is not required to enroll the tokens on the smartphone individually.
After a successful registration, the tokens are automatically added during synchronization.

.. figure:: images/container_created_register.png
   :width: 500

   *Container Created With Registration*

On the user details page, *Create New Container* opens this page with the user preselected. On the token details page
and during the enrollment of a new token, the *Create new container* entry in the container selection opens a dialog for
a basic container creation, which allows defining the container type, setting a description, and assigning the token
owner to the container. The *Create new container* entry requires the right ``container_create``
(:ref:`admin <policy_container_create>` or user policy). Assigning the new container to the token owner additionally
requires the right ``container_assign_user`` (:ref:`admin <policy_container_assign_user>` or user policy) and a token
owner.


Templates
~~~~~~~~~

Templates are used to enroll predefined tokens in a container. *Token > Templates* opens the template list, from
which the template details and the page to create a template are reached.

Template List
.............

The template list displays the name, the container type, whether the template is the default, and the tokens of each
template. Clicking on the template name opens the template details page. *Create Template* opens the page to create a
template; *Copy* and *Delete* act on the selected templates.

.. figure:: images/container_template_list.png
   :width: 500

   *Container Template List*

.. _container_template_details:

Template Details
................

At the top of the page, the name and the container type are displayed. The name of an existing template can not be
changed; to save a template under another name, use *Copy* in the template list. The checkbox *Set as default template*
uses the template as the default for creating new containers. For each container type, one template can be the default.
Setting a template as default will remove the default setting from the previous default template.

.. figure:: images/container_template_details.png
   :width: 500

   *Container Template Details*

**Tokens**

In this section, all tokens of the template are listed by their token type. Expanding a token shows its settings: the
description of the token type with the delete button beside it, the token type specific enroll options and below them
the checkboxes *Assign to user* and *Change PIN on first use*.
The checkbox *Assign to user* assigns the token to the user of the container.
It is only relevant for admins. Users are always assigned to the tokens they enroll. *Change PIN on first use* requires
the user to change the PIN of the token on first use. If it is not selected, the policy
:ref:`policy_change_pin_first_use` still applies when an administrator creates the container, see
:ref:`container_templates`. A token is removed from the template with its delete button; the change is stored when the
template is saved.

.. figure:: images/container_template_details_tokens.png
   :width: 500

   *Token Settings for a Container Template*

New tokens are added to the template by clicking their token type under *Tokens*. They are finally added
after saving the template.

**Containers Created With This Template**

The template page does not list the containers created from the template. To see them, open the container list and click
*Compare with templates*. Then select the template in the filter menu of the *Template* column. This compares the
containers of the current page with their templates. The column *Differences* then shows the missing token types with a
minus, the additional token types with a plus and *Equal* for matching containers.

.. note:: The previous WebUI, see :ref:`legacy_webui`, displays a table of the containers on the template page.
   The button *Compare* adds a column to this table. The row *missing* lists the token types included in the
   template but not in the container. The row *additional* lists the token types included in the container but not
   in the template.

.. figure:: images/container_template_details_containers.png
   :width: 500

   *Comparison of the Template to the Containers Created with this Template*


Template Create
................

To create a new template, a unique name must be specified. It may only contain letters, digits, dots, underscores and
hyphens. If the name contains other characters or an existing name is entered, an error message appears and *Save* is
disabled. Additionally, the container type has to be selected. All token types supported for
templates of the container type are then offered under *Tokens*.

With *Set as default template*, the template can be selected as the default for this container type. For each
container type, one template can be the default. Setting the template as default removes the default setting of the
previous default template.

Finally, the tokens have to be added to the template by clicking their token type under *Tokens*. Expanding a token
shows its settings, which are described in :ref:`container_template_details`.

.. figure:: images/container_template_create.png
   :width: 500

   *Create a Container Template*
