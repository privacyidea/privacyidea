.. index:: Conditional Access, lock, blocklist
.. _conditional_access:

Conditional Access
==================

.. versionadded:: 3.14

Conditional access can :ref:`limit which token types participate in a request
<conditional_access_token_filter>`, or refuse a request because of what happened
*before* it.

Every authentication request is classified and written to the
:ref:`authentication_log`. :ref:`conditional_access_policies` count those entries for one
user or one source IP over a time window. When a threshold is reached, the
configured actions run: the user is locked, the source IP is blocked, an email
is sent, or the request is denied.

This extends the mechanisms privacyIDEA already had. The failcounter bars a
single token and has no time window. The :ref:`policy_auth_max_fail` policy
counts a user's failed authentications over a window, but keeps no state and
cannot look at the source IP. Conditional access counts per user *or* per
source IP, keeps the resulting lock or block until it expires or an
administrator lifts it, and can react to attacks that never hit the same
account twice, such as password spraying and user enumeration.

.. note:: Conditional access does nothing until you create a conditional access
   policy. Nothing is enabled by default.

In the WebUI you will find it here:

* *Policies → Conditional Access* - create, order and enable the policies.
* *Audit → Authentication Log* - the classified authentication events.
* *Audit → Locked Users* and *Audit → IP Blocklist* - the restrictions in force,
  and where to lift them.
* The *Conditional Access* dashboard panel summarizes all of it, see
  :ref:`dashboard`.

Every one of these views requires an administrator right:

* ``authentication_log_read`` - read the authentication log.
* ``conditional_access_policy_read``, ``conditional_access_policy_write`` - view,
  and create/edit/delete, the conditional access policies.
* ``user_lock_read``, ``user_lock_reset`` - view locked users, and unlock them.
* ``blocklist_read``, ``blocklist_reset`` - view blocked addresses, and remove them.

The rights are defined in the :ref:`admin_policies`, starting at
:ref:`policy_authentication_log_read`. Users can be allowed to read their own
authentication log entries with ``authentication_log_read`` in the
:ref:`user scope <user_policies>`.

The following pages describe how a request is evaluated, how a policy is
configured, what the authentication log records, what a refused user is told,
and how a lock or a block is lifted again. Nothing is said to the user unless an
administrator configures it, see :ref:`conditional_access_error_messages`:

.. toctree::
   :maxdepth: 1

   evaluation
   policies
   authentication_log
   error_messages
   locks_and_blocks
