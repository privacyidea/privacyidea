.. _webhook_config:

Webhook configuration
---------------------

.. index:: webhook

Starting with privacyIDEA 3.15 a webhook is a configuration object of its own,
like an :ref:`smtpserver` or an :ref:`sms_gateway_config`. :ref:`rest_webhook`.

A webhook **owns the endpoint**: the URL, the HTTP method, the authentication,
the static headers and the TLS, proxy and timeout settings. Whoever fires it -
an event handler or a conditional access policy - owns only the **payload**.
That split is what lets several call sites talk to the same endpoint without
each repeating its credentials, and it keeps those credentials out of the
places that merely reference the webhook.

Each webhook is addressed by a *unique identifier*. Under
*Config -> External Services -> Webhooks* you can list, create, edit and delete
them.

On MySQL and MariaDB with their default collation, the identifier does not
depend on case: ``Hook`` and ``hook`` name the same webhook, and a save under
the other spelling changes the stored webhook. PostgreSQL keeps them apart.

Settings
~~~~~~~~

Endpoint
   The **URL** must start with ``http://`` or ``https://``. The **HTTP method**
   is ``POST`` (default), ``GET``, ``PUT`` or ``PATCH``. The **content type** is
   any valid MIME type, ``application/json`` by default.

Default payload
   The body sent when the call site supplies none. An event handler that leaves
   its ``data`` option empty therefore sends this, which is how one webhook can
   serve several policies with one body.

   It is sent **unchanged**: placeholders such as ``{username}`` are replaced
   only in the body of the call site, the ``data`` option of the
   :ref:`webhookhandler` or the payload of a conditional access ``WEBHOOK``
   action. The call sites know different placeholders, so a body that is to
   carry them belongs there.

Encode placeholder values
   If this setting is on, the values that replace the placeholders of a
   plain-text payload are encoded for the content type of the webhook:

   - ``application/x-www-form-urlencoded``: the values are URL-encoded. A value
     with ``&`` or ``=`` then stays the value of one field.
   - ``application/json``, ``text/json``, ``application/x-json``, the
     line-delimited JSON types ``application/x-ndjson``, ``application/jsonl``
     and ``application/x-jsonlines``, and every ``+json`` type, for example
     ``application/vnd.api+json``: the values are escaped as the content of a
     JSON string. A value with ``"`` or ``\`` then stays one string.
   - ``application/xml``, ``text/xml`` and every ``+xml`` type: the values are
     escaped as XML text. A value with ``<`` or ``&`` then adds no element.

   Other content types are not affected. A payload that is a JSON object or
   array is not affected either, because its values are substituted one by one
   (see `Payload placeholders`_).

   The encoding protects a placeholder only where its value is data: inside a
   JSON string, a form value, the text of an XML element or the value of an XML
   attribute. In a form field name, the value of the client chooses the name,
   for example the name of another field. In an XML name, the value can change
   the structure of the body. In a document inside a form field or inside a
   JSON string, for example ``payload={{"text": "{username}"}}``, the value can
   change the structure of that document, because the receiver decodes the
   field or the string first. Use placeholders only as values.

   If a ``Content-Type`` header is configured under **Headers**, its value is
   the content type that counts, because privacyIDEA then sends it in place of
   the content type setting.

   The setting is on for a new webhook. It is off for a webhook that the upgrade
   or the import creates from a WebHook handler of an earlier version, because
   that handler sent the values unencoded.

Authentication
   ``none`` (default), ``basic`` (username and password), ``header`` (the
   credential is one of the static headers below, marked as secret) or ``mtls``
   (a client certificate and key, the key optionally encrypted with a password).
   The certificate and key are read from paths **on the privacyIDEA server**.

Headers
   Any number of static headers. A header marked as **secret** is stored
   encrypted and is never shown again; the editor displays ``__CENSORED__`` in
   its place. Sending that placeholder back keeps the stored value, an empty
   value clears it.

   To store a secret header as not secret, enter its value again. A save that
   keeps the stored value of a secret header but takes away its secret flag is
   refused, because the next read would show the value in clear text.

   A header name contains only letters, digits and the characters
   ``!#$%&'*+-.^_`|~``. Two header names must not differ only in case, because
   HTTP compares header names without case. A header value must not start with
   a space or contain a line break.

   .. note:: Renaming a header keeps its value, including a secret one.

TLS
   Certificate verification is **on** by default and should stay on. A **CA
   bundle** path may be given for an endpoint with a private CA; it is only
   consulted while verification is on.

Proxy
   Separate proxies for ``http://`` and ``https://`` targets.

Timeout
   A whole number of seconds from 1 to 3600, 3 by default. The timeout limits
   the connection, the wait for the answer and the read of the response body
   together. If the endpoint answers in time but its response body does not
   arrive in time, or stops arriving, privacyIDEA stops the read. The status
   code of the answer then decides the result.

   The timeout does not limit these two cases:

   - An endpoint that sends the status line and the headers of its answer very
     slowly can hold a delivery longer.
   - If privacyIDEA follows a redirect, each request of the redirect chain gets
     the full timeout. In ``enforce`` mode of the
     :ref:`webhook_outbound_guard`, privacyIDEA follows no redirects.

   See :ref:`webhook_synchronous` for why this matters more than it looks.

Testing a webhook
~~~~~~~~~~~~~~~~~

The **Test** button fires the **stored** configuration once and reports the
status code and the (truncated) response body. The request really goes out, so
testing a production endpoint has real side effects. Save your changes first -
the button is disabled while the form has unsaved ones, because it would
otherwise report on a configuration other than the one on screen.

.. _webhook_synchronous:

Delivery is synchronous
~~~~~~~~~~~~~~~~~~~~~~~

A webhook is delivered **synchronously, with no retries**. The request that
triggered it waits for the endpoint, bounded by the webhook's timeout.

Pointing a webhook at a slow endpoint therefore adds that much latency to every
triggering request. This is most pronounced for a :ref:`conditional_access`
``WEBHOOK`` action, which fires inside the authentication request itself: a
webhook with a 10 second timeout pointed at a host that does not answer adds 10
seconds to the authentication of the user who tripped the policy.

A failing webhook never fails its caller. The failure is logged and reported,
the authentication and the remaining event handler actions continue.

Payload placeholders
~~~~~~~~~~~~~~~~~~~~

The payload a call site supplies may contain ``{placeholders}``. Which ones are
available depends on the call site - see :ref:`webhookhandler` and
:ref:`conditional_access_policies`. Unknown placeholders are left as written,
also with an index, an attribute, a conversion or a format specification, for
example ``{unknown[0]}`` or ``{unknown!r:>10}``. A conditional access policy
refuses a conversion when it is saved. A placeholder in the format
specification of another placeholder, for example ``{count:{width}}``, makes
the substitution fail: a value must not become a format specification.

A payload that is a JSON object or array is substituted value by value, with any
content type, so a placeholder carrying a quote cannot break the document. For
the event handler, a key of such a payload can have a placeholder, but if the
replaced key equals another key of the same object, the substitution fails. A
plain-text payload that gives JSON must not have a key twice in one object,
also not a key that the template has twice, else the substitution fails. A
conditional access policy refuses a placeholder inside the quotes of a key when
it is saved.
Anything else is substituted as plain text. Write a brace that is not part of a
placeholder twice: ``{{`` or ``}}``. A placeholder starts with a name, so the
brace of a JSON document outside a string can not be read as a placeholder. If
the substitution fails, for example because the template can not be parsed, no
placeholder is replaced: the payload is sent as it is configured, and the
failure is logged. The event handler also writes
it to its audit entry and counts the run as failed.

In a plain-text payload, the values are encoded for the content type of the
webhook if the setting **Encode placeholder values** is on. Keep it on if a
value can come from the client, for example the login name of a user.

.. _webhook_outbound_guard:

The outbound request guard
~~~~~~~~~~~~~~~~~~~~~~~~~~

.. index:: outbound request guard, SSRF

A webhook URL is chosen by an administrator, and privacyIDEA requests it from
the server. An administrator holding :ref:`policy_webhook_write` can therefore
make the server issue requests to any host it can reach, including hosts on
internal networks that are not reachable from outside (a *server-side request
forgery* surface).

The outbound request guard narrows that. It is configured in :ref:`cfgfile` and
is **off by default**, so an upgrade changes nothing until you opt in::

    PI_OUTBOUND_GUARD = "warn"
    PI_OUTBOUND_GUARD_ALLOW = ["10.1.2.0/24", "siem.corp:8443"]

``PI_OUTBOUND_GUARD``
   ``off``
      The default. No checks at all, byte for byte the behaviour of privacyIDEA
      3.14 and older.

   ``warn``
      Every check runs and a rejection is written to the log, but the request is
      still sent and redirects are still followed. A trial run: it tells you what
      ``enforce`` would refuse without refusing it yet.

   ``enforce``
      A rejected request is not sent, and redirects are not followed - a
      redirect target was never checked, so following one would defeat the
      guard. An endpoint that answers with a redirect is therefore reported as a
      failed delivery.

   An unrecognised value is logged and treated as ``off``.

The guard resolves the target host and refuses an address in a blocked range:
loopback, the unspecified addresses, RFC1918 private space, link-local
(which covers the cloud metadata endpoint ``169.254.169.254``), carrier-grade
NAT, IPv6 unique-local. When a proxy is used, the **proxy** is checked rather
than the destination - that is where the connection actually goes, and the
destination is resolved by the proxy rather than by privacyIDEA. This covers a
proxy out of the server's environment (``http_proxy`` / ``https_proxy``) as well
as one configured on the webhook, and it honours ``no_proxy``.

It applies to an event handler that still carries its URL inline, from before
webhooks became configuration objects, just as it does to a webhook object.

``PI_OUTBOUND_GUARD_ALLOW``
   Exceptions, checked against both the configured host name and every address
   it resolves to. An entry is either a CIDR network (``10.1.2.0/24``) or a host
   or address with an optional port (``siem.corp:8443``, ``10.1.2.3``, ``::1``).
   Bracket an IPv6 address only to give it a port (``[::1]:8443``). An entry that
   cannot be parsed matches nothing. Give a list, or a string of comma separated
   entries, as an environment variable sets it
   (``PRIVACYIDEA_PI_OUTBOUND_GUARD_ALLOW=10.1.2.0/24,siem.corp:8443``).

.. note:: The guard resolves the host and then connects, so a name that resolves
   differently between those two moments is not covered (*DNS rebinding*). It
   raises the cost of reaching an internal host; it does not replace treating
   :ref:`policy_webhook_write` as a sensitive right.

Secrets
~~~~~~~

The basic authentication password, the client key password and the values of
headers marked as secret are **encrypted at rest** with the installation's
encryption key. The API and the WebUI never return them in clear text. They show
``__CENSORED__``.

``pi-manage config export`` writes the secrets in clear text. With ``--censor``,
the export shows ``__CENSORED__`` for them. The URL, the proxy URLs and the
values of the other headers are in the export as they are, also if they contain
a token or a password.

A stored secret goes only to the endpoint that it was saved for, and it is
never stored in clear text without being entered again. If a change keeps the
stored password or the stored value of a secret header, the change must not do
these things:

- change the URL, a proxy or the CA bundle
- change the username, if the password is kept
- turn off the certificate verification
- store a secret header as not secret

To make such a change, enter the secret again or clear it. In the WebUI, a
save with an authentication type that does not use the password or the client
key password clears it.

On a redirect to another host, port or scheme, privacyIDEA removes the password
and the values of the secret headers from the request, so they do not reach the
new target. The other headers stay. A redirect from ``http`` to ``https`` on the
same host and the default ports keeps them. In ``enforce`` mode of the
:ref:`webhook_outbound_guard`, privacyIDEA follows no redirects at all.

Importing an export that carries ``__CENSORED__`` keeps an existing secret and
leaves an unknown one empty - a censored export never wipes a stored credential,
and never carries one to another installation either. Such a secret has to be
entered once on the target system.

A URL may itself embed a token, so privacyIDEA never writes a webhook URL to the
log: the log names the identifier and the status code. Where a transport error
quotes the URL it failed on, its path and query are removed before the message
is logged, returned or written to the audit log.
