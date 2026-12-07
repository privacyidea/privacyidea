.. _pimanage:

The pi-manage Script
====================

.. index:: pi-manage

*pi-manage* is the command line tool that sets up the database during the
installation and manages the privacyIDEA server afterwards.

.. note:: pi-manage does not need the server to run, as it acts directly on
   the database. Therefore you need read access to /etc/privacyidea/pi.cfg and
   the encryption key.

If you want to use a config file other than /etc/privacyidea/pi.cfg, you can
set an environment variable::

   PRIVACYIDEA_CONFIGFILE=/home/user/pi.cfg pi-manage

pi-manage takes a command, often one or two levels of sub commands, and their
options::

   pi-manage <command> [<subcommand> ...] [<options>]

For example ``pi-manage config challenge cleanup --dryrun``. Every level lists
its commands and options with ``-h``, e.g. ``pi-manage config -h``.

.. note:: ``pi-manage run`` is the exception: there ``-h`` sets the host. Use
   ``pi-manage run --help`` instead.

``pi-manage --version`` shows the versions of privacyIDEA, Python and Flask.

In the Docker deployment pi-manage runs in the container of the ``pi``
service, see ``deploy/docker/README.Docker.md`` in the source tree.

The commands are grouped as follows. The cleanup commands among them have to
run regularly, see :ref:`cleanup_jobs`.

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - Command
     - Purpose
   * - ``setup``
     - Create the encryption key, the audit keys and the database tables, see
       :ref:`pimanage_setup`.
   * - ``admin``
     - Manage the local administrators, see :ref:`pimanage_admin`.
   * - ``db``
     - Run the database schema migrations, see :ref:`pimanage_db`.
   * - ``backup``
     - Back up and restore the database and the configuration, see
       :ref:`pimanage_backup`.
   * - ``audit``
     - Rotate and dump the audit log, see :ref:`pimanage_audit`.
   * - ``config challenge``, ``config remembered_device``,
       ``config authcache``, ``authlog``, ``config metrics``
     - Delete expired or old entries, see :ref:`pimanage_challenge`,
       :ref:`pimanage_remembered_device`, :ref:`pimanage_authcache`,
       :ref:`pimanage_authlog` and :ref:`pimanage_metrics`.
   * - ``config policy``
     - List, enable, disable, create and delete policies, see
       :ref:`pimanage_policy`.
   * - ``conditionalaccess``
     - Manage conditional access policies, locks and IP blocks, see
       :ref:`pimanage_conditional_access`.
   * - ``config realm``, ``config resolver``, ``config event``, ``config ca``,
       ``config hsm``
     - Manage realms, resolvers, events, CA connectors and HSM keys, see
       :ref:`pimanage_config_objects`.
   * - ``token``
     - Import tokens from a file, see :ref:`pimanage_token_import`.
   * - ``api``
     - Create API keys (deprecated), see :ref:`pimanage_api_keys`.
   * - ``config export``, ``config import``
     - Export and import the server configuration, see
       :ref:`pimanage_config_export`.
   * - ``run``, ``shell``, ``routes``
     - Development tools of the web framework, see :ref:`pimanage_development`.

.. _pimanage_setup:

Setting up a New Installation
-----------------------------

``pi-manage setup`` creates the keys and the database tables of a new
installation. The :ref:`installation guides <installation>` tell you when to
run which command.

Encryption key
~~~~~~~~~~~~~~

Create the encryption key::

   pi-manage setup create_enckey

The file name of the encryption key is read from ``PI_ENCFILE`` in the
configuration. An existing key file is never overwritten: the command refuses
and exits with an error. The new file gets the permissions ``0400``; make sure
it is owned by the user privacyIDEA runs as.

The key can also be passed with ``--enckey_b64``. This is not recommended, as
the key then ends up in the shell history. The value must be the base64
encoding of exactly 96 bytes (128 characters).

You can also encrypt the encryption key with a passphrase. The command asks
for the passphrase (or takes it from ``--password``) and writes the encrypted
key to standard output or to the file given with ``-o``::

   pi-manage setup encrypt_enckey /etc/privacyidea/enckey -o /etc/privacyidea/enckey.enc

A new file given with ``-o`` gets the permissions ``0600``. Make sure it is
owned by the user privacyIDEA runs as. An existing file keeps its owner and
permissions. ``-o`` can not be the key file itself. Point ``PI_ENCFILE`` to the
encrypted file. The server recognizes an encrypted
key and waits for the passphrase after every start. The passphrase unlocks the
key only in the server process that receives it (``POST /system/hsm``), which
then keeps the decrypted key in memory: with several server processes (WSGI
workers), each of them has to receive it, also every process that is started
anew later. A process that has not received it answers requests that need the
key with the error ``ERR707: hsm not ready!``. pi-manage cannot ask for it, so
while the key is encrypted, commands that have to encrypt or decrypt data fail.
Read more about the database encryption and the *enckey* in
:ref:`securitymodule`.

Audit signing keys
~~~~~~~~~~~~~~~~~~

::

   pi-manage setup create_audit_keys

creates the RSA key pair that signs the audit entries, in the files given by
``PI_AUDIT_KEY_PRIVATE`` and ``PI_AUDIT_KEY_PUBLIC``. ``-k`` sets the key size
in bits (default ``2048``). An existing private key is not overwritten.

Database tables
~~~~~~~~~~~~~~~

::

   pi-manage setup create_tables

creates the tables in the database given by ``SQLALCHEMY_DATABASE_URI``. The
database itself has to exist; only an SQLite database file is created.
Afterwards the database is stamped with the newest schema revision, so that
later upgrades know where to start. ``-n`` skips the stamp. Stamp such a
database with ``pi-manage db stamp head`` before installing a newer version:
``privacyidea-schema-upgrade`` stops on a database without stamp.

``create_tables`` stops on a database that holds privacyIDEA tables or a
schema revision stamp, because it only adds the missing tables and leaves the
existing ones unchanged. Without ``-n``, it then stamps the newest revision, so
the schema upgrade skips the migrations that the database needs. With ``-n``,
the schema upgrade later runs its migrations also on the added tables and can
fail. Upgrade a stamped database with ``pi-manage db upgrade``, see
:ref:`pimanage_db`. A database without stamp needs the stamp first: ``head``
for the tables of the installed version, or the newest revision of the older
version that created the tables, see :ref:`upgrade`.

.. warning:: ``-f``/``--force`` runs the command on such a database anyway.
   Use it only if you know that the existing tables match the installed
   version.

PGP keys
~~~~~~~~

::

   pi-manage setup create_pgp_keys

creates the GPG key pair privacyIDEA uses to decrypt GPG encrypted token seed
files, see :ref:`import`. The keys are stored in ``PI_GNUPG_HOME`` (default
``/etc/privacyidea/gpg``) without a passphrase, so restrict the access to this
directory. The command refuses if there is a private key already; ``-f``
generates an additional key and keeps the existing ones. ``-k`` sets the key
size in bits (default ``2048``).

Dropping all tables
~~~~~~~~~~~~~~~~~~~

::

   pi-manage setup drop_tables --dropit yes

.. warning:: This drops every privacyIDEA table in the database, with all
   tokens and the complete configuration. There is no confirmation question.
   Without ``--dropit yes`` the command does nothing.

.. _pimanage_admin:

Local Administrators
--------------------

.. index:: admin accounts

Local administrators are stored in the privacyIDEA database and log in to the
WebUI with their name and password. They log in without a second factor. Use them
for the first setup and for recovery work only, and delete them when an admin realm
works, see :ref:`faq_admins`.

Manage them with these commands::

   pi-manage admin add <name> [-e <email>]
   pi-manage admin list
   pi-manage admin change <name> [-e <email>]
   pi-manage admin delete <name>

``add`` and ``change`` ask for the password twice, unless it is given with
``-p`` (``add``) or ``--password`` (``change``), which leaves it in the shell
history. Both commands create the administrator if the name does not exist, and
otherwise set a new password and, if ``-e`` is given, a new email address;
``add`` does not check whether the name is taken. A new administrator needs a
password. To change only the email address of an existing administrator, use
``change`` with ``--password ''``.
``delete`` does not ask for confirmation and ends with an error if the name
does not exist.

A local administrator locked by :ref:`conditional access <conditional_access>`
is unlocked with ``pi-manage conditionalaccess unlock-user <name> --admin``,
see :ref:`conditional_access_local_admins`.

.. _pimanage_db:

Database Migrations
-------------------

.. index:: database migration, schema upgrade

``pi-manage db`` runs the schema migrations of the privacyIDEA database. An
upgrade runs them for you through ``privacyidea-schema-upgrade``, see
:ref:`upgrade`. To check or run them by hand::

   pi-manage db current     # the revision the database is at
   pi-manage db heads       # the newest revision of the installed version
   pi-manage db upgrade     # migrate the database to the installed version

The migrations of the installed version are used. ``-d`` takes them from
another directory::

   pi-manage db upgrade -d /path/to/privacyidea/migrations

``db stamp <revision>`` only records a revision in the database without
running any migration; a wrong stamp makes later upgrades skip or repeat
migrations. ``db downgrade <revision>`` reverts migrations and can drop tables
and columns with their data. A relative revision has to follow ``--``, e.g.
``pi-manage db downgrade -- -1``.

.. warning:: ``init``, ``revision``, ``migrate``, ``merge`` and ``edit`` create
   or change migration scripts. They are meant for the development of
   privacyIDEA and must not be used on an installation.

The upgrade to privacyIDEA 3.15 converts the WebHook event handlers with an
inline URL to webhooks, see :ref:`webhookhandler`. Before it changes them, it
writes a snapshot of their options to a file. The file goes to
``/var/lib/privacyidea/backup`` if this directory exists and is writable, else
to the temporary directory of the system. The environment variable
``PRIVACYIDEA_MIGRATION_SNAPSHOT_DIR`` sets another directory, and
``PRIVACYIDEA_MIGRATION_NO_SNAPSHOT=1`` turns the snapshot off.

If the conversion fails, run ``pi-manage db upgrade`` again. It continues where
it stopped. To undo the conversion instead, start ``pi-manage shell`` and enter
these statements, with the path of the snapshot file that the upgrade printed::

   from privacyidea.models import db
   from privacyidea.migrations.versions.e1f2a3b4c5d6_add_webhook_tables import restore_snapshot
   with db.engine.begin() as conn:
       restore_snapshot(conn, '/var/lib/privacyidea/backup/privacyidea-e1f2a3b4c5d6-<timestamp>.json')

The statements delete the webhooks that the conversion created and restore the
options of the WebHook event handlers. The ``with`` block commits the changes
at its end. The next ``pi-manage db upgrade`` converts the handlers again.

.. _pimanage_backup:

Backup and Restore
------------------

.. index:: Backup, Restore

Creating a backup
~~~~~~~~~~~~~~~~~

::

   pi-manage backup create

writes an archive with a dump of the privacyIDEA database and the complete
configuration directory */etc/privacyidea* to
*/var/lib/privacyidea/backup/privacyidea-backup-<YYYYMMDD-HHMM>.tgz*, readable
only by its owner. The options are:

* ``-e``/``--enckey`` also archives the encryption key file, as long as it lies
  inside the configuration directory. Without ``-e``, or if ``PI_ENCFILE``
  points to a file outside of it, the key is not in the backup, and you have to
  keep a copy of it elsewhere.
* ``-d <directory>`` writes the archive to another directory. If this directory
  is the configuration directory or lies inside it, the archive does not
  contain the earlier archives and database dumps from it.
* ``-c <directory>`` backs up another configuration directory.
* ``-r <directory>`` also adds a FreeRADIUS configuration directory.

.. warning:: If the backup includes the database dump and the encryption key
   all seeds of the OTP tokens can be read from the backup.

An archive created with ``--enckey`` is all you need to restore the
installation, with these limits:

* Only the database of ``SQLALCHEMY_DATABASE_URI`` is dumped. An audit log in
  a database of its own (``PI_AUDIT_SQL_URI``, see :ref:`audit_parameters`) is
  not part of the backup.
* The restore needs a file named *pi.cfg* in the backed up configuration
  directory. A configuration file outside of this directory is not backed up.
  A file with another name is backed up, but the restore refuses the archive.
* Besides the database dump, only the configuration directory (and a
  FreeRADIUS directory given with ``-r``) is archived. Files that privacyIDEA
  uses outside of it are not in the backup: the encryption key
  (``PI_ENCFILE``), the audit signing keys (``PI_AUDIT_KEY_PRIVATE``,
  ``PI_AUDIT_KEY_PUBLIC``), the GPG keys (``PI_GNUPG_HOME``), a logging
  configuration (``PI_LOGCONFIG``) and the directory of a local CA connector
  are only included if they lie inside the backed up configuration directory.
* The restore does not migrate the database: it keeps the schema of the
  privacyIDEA version the backup was taken with. After restoring the backup of
  an older version, run ``pi-manage db upgrade``, see :ref:`pimanage_db`. On
  MySQL/MariaDB and PostgreSQL, restore such a backup into an empty database:
  the restore only replaces the tables contained in the backup, and the tables
  that only the newer version has would stay in place.

The Docker deployment keeps its configuration in environment variables and
secret files and comes with its own backup and restore scripts, see
``deploy/docker/README.Docker.md`` in the source tree.

Supported databases
~~~~~~~~~~~~~~~~~~~

SQLite, MySQL/MariaDB and PostgreSQL are supported. Other databases, such as
Oracle or MSSQL, are not: ``backup create`` and ``backup restore`` exit with an
error, so use the backup tools of the database instead. The database is dumped
and restored with the command line tools of the respective database, which have
to be installed on the privacyIDEA machine:

.. list-table::
   :header-rows: 1

   * - Database
     - Commands used
     - Debian/Ubuntu package
   * - SQLite
     - none, the database file is copied
     - --
   * - MySQL/MariaDB
     - ``mysqldump``, ``mysql``
     - *mariadb-client* or *mysql-client*
   * - PostgreSQL
     - ``pg_dump``, ``psql``
     - *postgresql-client*

For PostgreSQL the client has to be at least as new as the server it connects
to. Dumping a PostgreSQL 17 server with the ``pg_dump`` of an older major
version fails, so install the *postgresql-client-<version>* package that
matches your server.

Restoring
~~~~~~~~~

The restore overwrites the contents of the database the restored *pi.cfg*
points to::

   pi-manage backup restore /var/lib/privacyidea/backup/privacyidea-backup-<YYYYMMDD-HHMM>.tgz

The database user has to exist. Whether the database has to exist depends on
the database:

* PostgreSQL: the database has to exist.
* MySQL/MariaDB: the restore creates a missing database, if the user may do
  this. See the warning below.
* SQLite: the restore writes the database file. Its directory has to exist.

.. warning:: The restore extracts every file of the archive to its original
   path and overwrites the file there: the configuration directory with
   *pi.cfg*, the encryption key if the archive contains it, and a FreeRADIUS
   directory. Run it as a user that may write these files, usually root. If the
   archive contains no encryption key, the restore warns about it; put the key
   back in place yourself.

.. note:: The archive also contains the *pi.cfg* of the machine the backup was
   taken on, including its ``SQLALCHEMY_DATABASE_URI``. If your database has a
   different URI, use ``--keep-db-uri``. It reads the URI from the *pi.cfg*
   that the restore overwrites, and writes it into the restored file. If there
   is no such file, the restore shows a warning and uses the URI from the
   backup.

.. warning:: On MySQL/MariaDB the dump contains the name of the database it was
   taken from and creates that database if it is missing, so the restore always
   writes into a database of that name - also with ``--keep-db-uri``, which
   only changes the server, the credentials and the port that are connected to.
   Restore a MySQL/MariaDB backup only into an installation that uses the same
   database name, otherwise the data ends up in a newly created copy of the
   original database while the configured one stays untouched.

A backup can only be restored into the database engine it was taken with
(SQLite, MySQL/MariaDB or PostgreSQL): a dump written by one engine cannot be
read by another one. If the configured database uses a different engine, the
restore aborts before it changes any file or the database. It does the same if
the archive lacks *pi.cfg* or the database dump, if the *pi.cfg* in the archive
names no database, or if the client command for the restore is not installed.

.. _pimanage_audit:

Audit Log
---------

Rotating the audit log
~~~~~~~~~~~~~~~~~~~~~~

Audit logs are written to the database. You can use pi-manage to perform a
log rotation, e.g. delete the entries older than 365 days::

   pi-manage audit rotate --age 365

You can specify a highwatermark and a lowwatermark (``-hw``, ``-lw``), an age
in days (``--age``) or a config file (``--config``). ``--dryrun`` only reports
how many entries would be deleted, ``--chunksize`` deletes in batches. The
command rotates the audit table of the SQL audit module, in the database of
``PI_AUDIT_SQL_URI`` or, if that is not set, of ``SQLALCHEMY_DATABASE_URI``. If
``PI_AUDIT_MODULE`` names another module, it prints a warning and rotates that
table anyway; this is what you want with the container audit module when it
writes to the SQL audit module. Read more about it at
:ref:`cleaning up audit entries <audit_rotate>`.

.. warning:: Without options, ``audit rotate`` deletes all but the newest 5000
   entries once there are more than 10000.

Dumping the audit log
~~~~~~~~~~~~~~~~~~~~~

``pi-manage audit dump`` writes the audit log as CSV to standard output or to
the file given with ``-f``. ``-t`` limits it to the recent entries, given as a
number with one of the units ``s``, ``m``, ``h``, ``d`` or ``y``, e.g. ``-t 5d``
for the last five days::

   pi-manage audit dump -t 30d -f audit.csv

.. _pimanage_challenge:

Clean up challenges
-------------------

The challenges of challenge-response tokens are stored in a database table.
Each challenge has a validity time. Challenges that have not been answered
persist in the database until they are cleaned up. The Ubuntu packages and the
Docker image do this for you, see :ref:`cleanup_jobs`. To clean up all expired
challenges use::

   pi-manage config challenge cleanup

To clean up challenges older than a certain age (in minutes), use the parameter
``--age``::

   pi-manage config challenge cleanup --age 10

This will clean up challenges that were created more than 10 minutes ago, also
those that are still valid, such as a push challenge that is still waiting for
its answer. ``--age 0`` deletes all challenges.

Use ``--chunksize`` to avoid deadlocks when cleaning up a large challenge table.
To get only the number of challenges which would be deleted, use ``--dryrun``.

Challenges kept in Redis (see :ref:`redis_cache`) expire on their own. The
command does not touch them, so in a deployment that keeps all challenges in
Redis it reports 0 deleted entries.

.. _pimanage_remembered_device:

Clean up remembered devices
---------------------------

Devices remembered through the :ref:`policy_remember_device` policy stay in
the database after they expire. To delete the expired ones use::

   pi-manage config remembered_device cleanup

``--chunksize`` deletes in batches, ``--dryrun`` only reports how many entries
would be deleted. The Ubuntu packages and the Docker image run this daily, see
:ref:`cleanup_jobs`.

.. _pimanage_authcache:

Clean up the authentication cache
---------------------------------

::

   pi-manage config authcache cleanup

deletes the entries of the authentication cache that no active
:ref:`policy_auth_cache` policy accepts any more, i.e. those that have not been
used for longer than the most generous policy allows. Without such a policy it
deletes all entries. ``-m``/``--minutes`` instead deletes all entries that have
not been used for the given number of minutes.

With the :ref:`redis_auth_cache` enabled, cached authentications expire in
Redis on their own; the command then only deletes the entries that were written
to the database while Redis could not be reached. The Ubuntu packages and the
Docker image run this daily, see :ref:`cleanup_jobs`.

.. _pimanage_authlog:

Clean up the authentication log
-------------------------------

.. index:: retention time

The :ref:`authentication_log` records every authentication request and is not
pruned automatically, so its retention period is enforced by a cron job running::

   pi-manage authlog cleanup --age 365

``--age`` is required and is given in days: the command deletes every entry
older than that, together with the classified reasons and the conditional-access
outcomes recorded on those entries. As with the challenge cleanup, ``--chunksize``
deletes in batches to avoid long locks on a large table, and ``--dryrun`` only
reports how many entries would be removed.

Keep the retention period comfortably longer than the longest time window used
by a conditional access policy - deleted entries no longer count towards its
thresholds, see :ref:`authentication_log_cleanup`. The Ubuntu packages ship this
job commented out, see :ref:`cleanup_jobs`.

.. _pimanage_metrics:

Clean up metrics
----------------

.. index:: metrics, metric_aggregate

The ``metric_aggregate`` table behind the *Resolver Timing* and *Notification
Delivery* panels of the :ref:`dashboard` gains rows every five minutes. To delete
the rows older than 24 hours use::

   pi-manage config metrics cleanup

``--older-than-hours`` sets a different age, at least ``1`` so that the window
still being written is kept. ``--dryrun`` only reports how many rows would be
removed. The Ubuntu packages and the Docker image run this daily, see
:ref:`cleanup_jobs`.

.. _pimanage_policy:

Policies
--------

``pi-manage config policy`` works without the WebUI, so it is the way back in
when an admin policy has locked you out of it::

   pi-manage config policy list
   pi-manage config policy disable <name>
   pi-manage config policy enable <name>
   pi-manage config policy delete <name>
   pi-manage config policy create <name> <scope> <action> [-f <file>]

``delete`` does not ask for confirmation. ``create`` creates an active policy
with the given scope and a comma separated list of actions, without any realm,
user, client or time condition, e.g.::

   pi-manage config policy create helpdesk admin "tokenlist, enable, disable"

If a policy with this name exists, ``create`` changes it: it sets the new
scope and actions. All other attributes stay as they are, unless the file of
``-f`` sets them. A disabled policy stays disabled. To activate it, use
``pi-manage config policy enable``.

With ``-f`` the policy is read from a file that contains a Python dictionary
with the attributes of the policy. Only ``name``, ``scope``, ``action``,
``realm``, ``resolver``, ``user``, ``time``, ``client``, ``active``,
``adminrealm``, ``adminuser`` and ``check_all_resolvers`` are read; other
attributes, such as ``priority``, ``conditions``, ``pinode``, ``description``,
``user_agents`` or ``user_case_insensitive``, are ignored without a message.
Without ``active`` in the file, a new policy is active. Without
``check_all_resolvers``, that option is off for a new policy. An existing
policy keeps both values. The ``name``, ``scope`` and
``action`` in the file take precedence over the arguments, which still have to
be given. If the policy cannot be created, the command prints the error and
exits with a non-zero status. To transfer complete policies, or many of them,
use ``pi-manage config import``, see :ref:`pimanage_config_export`.

Conditional access policies are managed with ``pi-manage conditionalaccess``,
see :ref:`pimanage_conditional_access`.

.. _pimanage_conditional_access:

Conditional Access
------------------

``pi-manage conditionalaccess`` manages the :ref:`conditional access
<conditional_access>` policies and the locks and IP blocks they produce. It is
the escape hatch when a policy has locked you out of the WebUI itself: you can
list the policies, disable one, put it into dry run or delete it, and lift the
locks and blocks that are in force::

   pi-manage conditionalaccess list-policies
   pi-manage conditionalaccess disable-policy <name>
   pi-manage conditionalaccess list-locked-users
   pi-manage conditionalaccess unlock-user <login> --realm <realm>
   pi-manage conditionalaccess clear-blocks

The commands are described in :ref:`conditional_access_policies_cli`,
:ref:`conditional_access_policies_lifting` and
:ref:`conditional_access_manual_restrictions`.
``purge-expired-blocks`` and ``purge-expired-locks`` remove the blocks and locks
that have run out; the Ubuntu packages and the Docker image run them daily, see
:ref:`cleanup_jobs`.

.. warning:: ``clear-blocks`` removes all IP blocks and ``clear-locks`` all
   user locks (with ``--realm`` only those of one realm), including the
   permanent ones and those set by hand. Both ask for confirmation, ``--yes``
   skips it. To lift a single block or lock use ``unblock-ip`` or
   ``unlock-user``.

.. _pimanage_config_objects:

Realms, Resolvers, Events, CA Connectors and HSM
------------------------------------------------

These commands cover the basic tasks. The complete configuration is edited in
the WebUI or transferred with ``pi-manage config import``, see
:ref:`pimanage_config_export`.

:ref:`Realms <realms>`::

   pi-manage config realm list
   pi-manage config realm create <name> [<resolver> ...]
   pi-manage config realm delete <name> [--delete-custom-attributes]
                                        [--ignore-conditional-access-policies]
   pi-manage config realm set_default <name>
   pi-manage config realm clear_default

``list`` marks the default realm with ``*``. ``create`` replaces an existing
realm of the same name. ``delete`` asks before it deletes a realm that still
has custom user attributes or that a conditional access policy uses.
``--delete-custom-attributes`` and ``--ignore-conditional-access-policies`` skip
the question. The conditional access policies are not changed and still name
the deleted realm.

:ref:`Resolvers <useridresolvers>`::

   pi-manage config resolver list [-v]
   pi-manage config resolver create <name> <type> <file>
   pi-manage config resolver create_internal <name>

``list -v`` also prints the configuration of each resolver. Passwords and
other secrets are shown as ``__CENSORED__``. ``create`` reads the parameters
of the resolver from a file that contains a Python dictionary; ``<type>`` is
the resolver type, e.g. ``ldapresolver`` or ``sqlresolver``.
``create_internal`` creates an editable SQL resolver whose users are stored in
a new table ``users_<name>`` in the privacyIDEA database.

:ref:`Events <eventhandler>`::

   pi-manage config event list
   pi-manage config event enable <id>
   pi-manage config event disable <id>
   pi-manage config event delete <id>

Events are addressed by the ID that ``list`` shows. ``delete`` does not ask
for confirmation.

:ref:`CA connectors <caconnectors>`::

   pi-manage config ca list [-v]
   pi-manage config ca create <name> [-t <type>]
   pi-manage config ca create_crl <name> [-f]

``create`` with the default type ``local`` asks for the details of a new local
CA and creates its files as well, see :ref:`local_caconnector`. ``list -v``
shows the configuration, with secrets as ``__CENSORED__``.
``create_crl`` creates and publishes a new CRL if the current one is about to
expire; ``-f`` creates one in any case.

:ref:`Hardware security module <securitymodule>`::

   pi-manage config hsm create_keys

creates the three encryption keys on the AES hardware security module
configured with ``PI_HSM_MODULE`` and its ``PI_HSM_MODULE_*`` settings, and
prints the ``PI_HSM_MODULE_KEY_LABEL_*`` lines to add to *pi.cfg*. The keys get
new labels (``token_``, ``config_`` and ``value_`` followed by random
characters), so the printed lines are required. The command logs in to the HSM
with ``PI_HSM_MODULE_PASSWORD``, so the password has to be in *pi.cfg* while the
keys are created, even if the server gets it at runtime later
(``POST /system/hsm``).

.. _pimanage_token_import:

Importing Tokens
----------------

::

   pi-manage token import <file> [-t <realm>]

imports the tokens of a file in the :ref:`OATH CSV <import_oath_csv>` format.
A token whose serial exists already is updated with the data from the file if
it has the same token type. A serial that exists with another token type ends
the import with an error at that line: the tokens before it are imported, the
ones after it are not.
``-t`` puts the tokens into a realm and can be given several times. If a realm
does not exist, or the file contains an unknown token type, no token is
imported. The file
has to be plain text; GPG encrypted files and the other formats are imported
in the WebUI or through the API, see :ref:`import`.

.. _pimanage_api_keys:

API Keys
--------

.. deprecated:: 3.14
   The ``pi-manage api createtoken`` JWT API keys described here (and the
   :ref:`policy_api_key` policy) are deprecated and will be removed in a future
   release. The :ref:`api_clients` feature (``X-API-Key``) is intended to replace
   them — API clients are stored, individually revocable and rotatable, and
   auditable — but it does not yet cover every use of these JWTs.

You can use ``pi-manage`` to create API keys. API keys can be used to

1. secure the access to the ``/validate/check`` API or
2. access administrative tasks via the REST API.

Create an API key for ``/validate/check`` with::

   pi-manage api createtoken -r validate -u <name>

To require such a key on ``/validate/check``, define the
:ref:`policy_api_key` policy in scope ``authorization``.

To automate administrative REST API calls, create a key with the role
``admin``::

   pi-manage api createtoken -r admin -u <name>

``-u`` is required for both roles. An admin key acts as the administrator
``<name>`` in the realm ``API``; ``-R`` sets another realm. No administrator
account has to exist for it. As for every administrator, the key may do
everything as long as no admin policy is active, except the few actions that
always need their policy. Once an admin policy is active, it may only do what a
policy with a matching administrative realm and user allows, see
:ref:`admin_policies`.

Send the key in the ``PI-Authorization`` header (or in ``Authorization``), see
:ref:`rest_auth`.

.. note:: The API key is valid for 365 days; ``-d`` sets another number of
   days. It is not stored on the server, but signed with the ``SECRET_KEY`` of
   *pi.cfg*. It cannot be revoked on its own: it stays valid until it expires
   or until ``SECRET_KEY`` is changed, which invalidates all API keys and logs
   out all WebUI sessions.

.. _pimanage_config_export:

Exporting and Importing the Configuration
-----------------------------------------

.. index:: Configuration export, Configuration import

Using ``pi-manage config export`` and ``pi-manage config import`` you can export
and import these parts of the server configuration: policies, resolvers, machine
resolvers, realms, events, periodic tasks, CA connectors, SMS gateways, SMTP,
RADIUS and privacyIDEA server definitions, webhooks and the global configuration. Run
``pi-manage config export -h`` to see the list of available configuration types
on your installation.

Not included are tokens, local administrators, conditional access policies, API
clients, service IDs, token groups and container templates. Set these up on the
target instance separately. Entries of the global configuration whose key starts
with ``__``, such as the config timestamp, belong to the instance that wrote them:
they are neither exported nor imported.

.. versionchanged:: 3.14.1 Entries whose key starts with ``__`` are left out of the
   export and skipped by the import. Earlier versions exported them, and an import
   of such an entry replaced the one of the target instance.

This can be used to keep a versionable, human-readable copy of single
configuration objects, or to transfer a configuration from one privacyIDEA
instance to another - for example from a staging to a production system.

Export the complete configuration to a file::

   pi-manage config export -o backup.json

The export can be restricted to certain types with ``-t`` (which can be given
multiple times) and to a single object with ``-n``. The output format is chosen
with ``-f`` and can be ``json`` (default) or ``yaml``. To export only one
policy as YAML::

   pi-manage config export -t policy -n my_policy -f yaml -o my_policy.yaml

Importing works the other way round. The input format (JSON, YAML or a Python
dictionary) is detected automatically and is read from a file given with ``-i``
or from standard input::

   pi-manage config import -i backup.json

Existing configuration objects with the same name are overwritten, all other
existing configuration is kept as is. As with the export, ``-t`` and ``-n``
restrict the import to certain types or to a single object.

Events and periodic tasks are also found by their name, not by their ID. For
events, the handler module must match as well. Several events can have the same
name and handler module. Then the file must contain at least as many of them as
the instance has, and they replace all of them. The first event of the file
replaces the event of the instance with the lowest ID, the second event the next
one, and so on. The import creates the remaining events of the file. If the file
contains fewer of them, these events are not imported, and neither is an event
without a name. The other events are imported, and the command ends with an
error. A periodic task keeps its nodes from the export.
Check them if the target instance uses other node names.

.. note:: In contrast to ``pi-manage backup``, the configuration export does not
   contain any tokens and is not a full disaster-recovery backup. It exports the
   *logical* configuration, which is portable between instances and - in most
   cases - between versions. Use ``pi-manage backup`` if you want a complete
   database dump to restore the very same instance.

.. warning:: By default the exported data contains decrypted secrets - for
   example the bind password of an LDAP resolver, the password of an SQL
   resolver, a RADIUS secret, an SMTP password or the password entries of the
   global configuration - in clear text, so that it can be imported into an
   instance with a different encryption key. Store the exported files in a
   secure location or use the ``--censor`` option described below.

.. versionchanged:: 3.14 The password entries of the global configuration are
   exported decrypted as well. An export written by an earlier version contains
   them encrypted with the key of its instance, and importing it stores them
   unusable, so set them again after importing such a file.

Censoring secrets on export
~~~~~~~~~~~~~~~~~~~~~~~~~~~

If you do not want the secrets to leave the server in clear text, use the
``--censor`` option. Every secret - resolver, machine resolver and CA connector
passwords, the RADIUS secret, the SMTP password and private key password,
secret-looking SMS gateway options and headers and the password entries of the
global configuration - is then replaced with the placeholder
``__CENSORED__``::

   pi-manage config export --censor -o config.json

A censored export is useful to

* share or review the configuration (for example in a version control system or
  attached to a support ticket) without disclosing any secret, and
* take a configuration snapshot of an instance that you can re-import into the
  *same* instance later, for example to roll back a change.

On import, ``__CENSORED__`` means "keep the stored secret unchanged". This only
works on the instance the data was exported from, because that is where the
original secrets still exist:

* When importing into the **same** instance, the existing secret is kept and the
  rest of the configuration is updated. For an SMTP server this only applies if
  server, port, username and TLS flag are unchanged, see
  :ref:`smtpserver_password`. Otherwise the import of the SMTP servers fails.
* When importing into a **different or fresh** instance, there is no stored
  secret to keep. A censored entry of the global configuration is not imported
  at all, and the other affected objects are created without a usable secret.
  You then have to set the passwords manually afterwards.

In other words: use the default (clear text) export to migrate a configuration
including its secrets to another instance, and use ``--censor`` to produce a
shareable artifact or a same-instance snapshot.

Importing a configuration that was exported from a different privacyIDEA version
may fail if it contains options that are no longer available - for example a
policy action of a token type that has been removed. In this case the affected
object is not imported while the rest of the configuration still is, and the
command exits with a non-zero status. You can use the ``--skip-invalid`` option
to drop the parts that are not valid for the running version and import the
remaining configuration::

   pi-manage config import -i backup.json --skip-invalid

``--skip-invalid`` works for policies and event handlers. For a policy, it removes actions
that this version does not know. If no action is left, the policy is not imported. For the
event handlers, it skips a WebHook event handler in the format before privacyIDEA 3.15 that
the import does not convert to a webhook, see :ref:`webhookhandler`. The other event
handlers are imported with or without ``--skip-invalid``. Such an event handler still
counts for the number of events with its name and handler module. The event of the
instance at its place stays as it is.

The import plan
~~~~~~~~~~~~~~~

Before anything is written, ``pi-manage config import`` compares the import with
the running system and prints a plan with one line per entry and type: ``create``,
``update`` (followed by the names of the changed fields), ``unchanged`` and
``skip``. Entries marked ``unchanged`` are not written again. The plan only
shows names, a changed secret appears as a changed field and its value is never
printed. Event handlers and periodic tasks are matched by their name (event
handlers additionally by their handler module), not by the id of the exporting
system. A name matches the entry that the import itself would update: if the
database compares names without regard to case (as MySQL and MariaDB do by
default), an imported name that differs only in case from a stored one updates
that entry and the stored entry is not deleted with ``--replace``.

After the entries, the plan shows notes and warnings:

* For a WebHook event handler in the format before privacyIDEA 3.15, the plan
  notes the webhook that the import creates for it, see :ref:`webhookhandler`.
  For a new event handler, the note does not name the webhook. The name contains
  the ID of the event handler, and this ID exists only after the import. If the
  import links the event handler to an existing webhook, the plan shows no note.
* An event handler that the import creates or updates can name a webhook that is
  neither on the system nor in the import. The plan then shows a warning, because
  the event handler sends nothing until the webhook exists. With ``-t event``,
  the import does not import the webhooks of the file.

The import writes all webhooks of the file in one transaction. If the system
refuses one of them, for example because a value is too long, the import writes
none of them and reports the error. An event handler that the import writes and
that names such a webhook is reported as an error of the type ``event`` after
the import, unless the plan already warned about it. The event handler stays.

With ``--dry-run`` only the plan is printed and nothing is changed::

   pi-manage config import -i backup.json --dry-run

With ``--replace`` the plan also contains ``delete`` lines for every entry of an
imported type that is missing from the import. The types given with ``-t`` and
the object given with ``-n`` limit what is deleted as well::

   pi-manage config import -i backup.json --replace

* Deleting runs after the import, in the reverse order of the import, so that
  for example policies and event handlers are removed before realms and realms
  before resolvers.
* The instance can have more events with a name and handler module than the
  file. Then the import deletes the events of the instance after the last one of
  the file. A WebHook event handler that the import does not convert counts for
  this, so the event of the instance at its place stays.
* Nothing is forced. A realm that still contains tokens or containers, or a
  resolver that is used by a realm, is kept and reported as an error. The other
  deletions go on.
* A webhook that an event handler or a conditional access policy uses after the
  import is not deleted. The import does not carry conditional access policies,
  so all of them stay. The plan shows a note for such a webhook instead of a
  ``delete`` line. This includes the webhook that the import links a WebHook
  event handler in the format before privacyIDEA 3.15 to, see
  :ref:`webhookhandler`.
* The type ``config`` is never replaced. Global configuration keys that are
  missing from the import are kept.
* If the realms are replaced (without ``-n``) and no realm in the file is marked
  as default, the system has no default realm after the import. The plan warns
  that a user who logs in without a realm is then not found. If the import keeps
  the default realm because it still contains tokens or containers, the realm
  stays the default realm.
* If no active admin policy is left after the import, the plan warns that every
  administrator may then do everything.

A realm that is marked as default in the file becomes the default realm, also
without ``--replace``. If the file does not mark the current default realm as
default, it stays the default realm. Only ``--replace`` without ``-n`` removes
the default realm, as described above. On a system without realms, an import
without ``--replace`` makes the first realm that it creates the default realm.
The plan shows a change of the default realm as ``default realm: "old" -> "new"``.

With ``--interactive`` the plan is printed and you are asked once whether to
apply it::

   pi-manage config import -i backup.json --replace --interactive

This needs an input file given with ``-i`` and a terminal, so the data can not
be read from standard input. It can not be combined with ``--dry-run``.

If the import of a type or a deletion fails, the command prints the error, still
processes the remaining types and exits with status 1.

.. _pimanage_development:

Development Commands
--------------------

``pi-manage run`` starts a development web server, ``pi-manage shell`` opens a
Python shell with the privacyIDEA application loaded and ``pi-manage routes``
lists the URL routes of the application. These commands come with the web
framework. The development server is not meant for production; run
privacyIDEA through a web server instead, see :ref:`wsgiscript`.

.. _pimanage_deprecated:

Deprecated Command Names
------------------------

Older guides use command names that still work, but print a deprecation
warning and are not listed by ``-h``. Use the current commands instead:

.. list-table::
   :header-rows: 1
   :widths: 50 50

   * - Deprecated
     - Current
   * - ``pi-manage createdb``, ``pi-manage create_tables``
     - ``pi-manage setup create_tables``
   * - ``pi-manage dropdb``, ``pi-manage drop_tables``
     - ``pi-manage setup drop_tables``
   * - ``pi-manage create_enckey``, ``encrypt_enckey``, ``create_audit_keys``,
       ``create_pgp_keys``
     - ``pi-manage setup <same name>``
   * - ``pi-manage rotate_audit``
     - ``pi-manage audit rotate``
   * - ``pi-manage realm``, ``resolver``, ``policy``, ``event``, ``ca``,
       ``authcache``, ``hsm``
     - ``pi-manage config <same name>``
   * - ``pi-manage config exporter``, ``pi-manage config importer``
     - ``pi-manage config export``, ``pi-manage config import``
   * - ``pi-manage runserver``
     - ``pi-manage run``
