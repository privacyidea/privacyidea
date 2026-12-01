.. _webhookhandler:

WebHook Handler Module
----------------------

.. index:: WebHook Handler, Handler Modules

The webhook event handler module can be used to trigger a webhook in case of certain events.

For example, you may have a machine or service with a webhook API, like an IoT coffee maker.
Assume you want your coffee maker to start when the first person logs in in the morning. The event of
the authentication request can trigger the webhook to the coffee maker, turning on the coffee machine.

The endpoint is not configured in the handler. It is a :ref:`webhook_config` object, which owns the URL, the
HTTP method, the authentication, the static headers and the TLS, proxy and timeout settings. This handler
picks one of them and contributes the payload. Several handlers can therefore share one endpoint, and a URL
that changes or a credential that is rotated is edited in one place.

Possible Actions
~~~~~~~~~~~~~~~~

post_webhook
............

The handler has a single action, ``post_webhook``. It needs a **webhook** -- that is where it posts. The
remaining options are optional, each with a meaningful empty state.

**webhook**

The webhook to post to, selected from the configured ones. The select lists the identifiers of all webhooks
to every administrator who may read the event handlers (:ref:`policy_eventhandling_read`), as the handlers
list the SMTP servers and SMS gateways. An identifier is only a name; the configuration of a webhook needs
:ref:`policy_webhook_read`.

Delivery is synchronous and there are no retries, so a slow endpoint delays the request that triggered the
event; see :ref:`webhook_synchronous`. By default, a webhook that fails does not fail the request: the failure
is logged and audited, and the remaining handlers still run. See :ref:`event_abort_on_error`. The
:ref:`webhook_outbound_guard` applies to what the handler sends, as it does to every webhook.

**URL** and **content_type** (shown only)

Where the handler posts and which MIME type it sends, taken from the webhook selected above. Both are shown
so that the endpoint is visible while editing the handler; neither can be changed here, because both belong
to the webhook. They are read from the webhook configuration, so they stay empty for an administrator
without :ref:`policy_webhook_read`.

**data**

The body posted to the endpoint. Leave it empty to send the webhook's own ``default_payload``, which is how
one webhook can serve several handlers with one body. The placeholders of **replace** are replaced only in this
option; the ``default_payload`` is sent unchanged.

**replace**

If enabled, the placeholders in the data are replaced.

.. note:: You can use placeholders for more flexibility of the webhook, if the option **replace** is enabled.
    For example: If the user John authenticates and the webhook handler text is "This webhook is triggered by
    {logged_in_user}", then this text is sent: "This webhook is triggered by John".
    Possible placeholders are ``{admin}``, ``{realm}``, ``{action}``, ``{serial}``, ``{url}``, ``{user}``,
    ``{surname}``, ``{givenname}``, ``{username}``, ``{userrealm}``, ``{tokentype}``, ``{tokendescription}``,
    ``{time}``, ``{date}``, ``{client_ip}``, ``{ua_browser}``, ``{ua_string}`` and ``{challenge}``.
    For backward compatibility the aliases ``{logged_in_user}``, ``{token_serial}`` (= ``{serial}``),
    ``{token_owner}`` (= ``{givenname}``) and ``{user_realm}`` (= ``{userrealm}``) also work.
    The availability of the tags depends on the endpoint.

    ``{logged_in_user}`` and ``{realm}`` are the login name and the realm of the user the request is about (the
    user who authenticates, or the user an administrator acts on); only if the request names no user, they are
    the logged in user. ``{admin}`` is the logged in administrator. (In the other handlers ``{realm}`` is the
    realm of the logged in user.)

    ``{serial}`` is the ``serial`` parameter of the request. If the request has none, it is the comma-separated
    list of the serials of all tokens of the user, e.g. on ``/validate/check`` (the token that authenticated is
    not reported) or on ``/token/init`` without a serial (the new serial only appears within this list).

    ``{url}`` is the URL set in ``PI_BASE_URL`` (see :ref:`cfgfile`) and empty if it is not set.

    A payload that is a JSON object or array is substituted value by value, with any content type, so a
    placeholder carrying a quote cannot break the document. Anything else -- including a plain sentence sent to a
    webhook whose content type is ``application/json`` -- is substituted as plain text. Write a brace that is not
    part of a placeholder twice: ``{{`` or ``}}``. If the setting **Encode placeholder values** of the webhook is
    on, the replaced values of a plain-text payload are encoded for the content type: URL-encoded for
    ``application/x-www-form-urlencoded``, escaped as JSON string content for the JSON types, and escaped as XML
    text for the XML types. A ``Content-Type`` header of the webhook decides over its content type setting. See
    :ref:`webhook_config`. A handler with an inline ``URL`` sends the values unencoded.

    In a JSON payload that is substituted as plain text, put each placeholder in quotes, for example
    ``[{{"user": "{username}"}}]``. The encoding keeps a value inside its string, but a value outside quotes can
    add elements or keys. Use placeholders only as values: the encoding does not protect a form field name, an XML
    name, or JSON inside a form field or inside a JSON string.

    If the placeholders can not be replaced, for example because of a single brace in the data or in one string
    of a JSON document, the handler sends the data as it is configured. The same applies if a placeholder in a key
    of a JSON document gives a key that the document has already. The run then counts as failed, and the
    audit entry says "Unable to replace the placeholders in the data."

.. deprecated:: 3.15
    Before privacyIDEA 3.15 the handler carried the endpoint itself, in its own ``URL`` and ``content_type``
    options. Such a handler keeps working and shows its stored values in the two fields above, but it always
    verifies TLS, waits a fixed 10 seconds and can not carry authentication. The options will be removed in
    privacyIDEA 3.16, after which it sends nothing.

    Convert it before that release by selecting a webhook above. The upgrade to 3.15 does it automatically,
    and ``pi-manage config import`` converts an export taken before 3.15 on the way in. The webhook that the
    conversion creates sends a ``POST`` request to the same URL with the same content type. Like the handler,
    it does not encode the replaced values. It differs from the handler in two points:

    * If the handler has no ``data``, the handler sends an empty body with a ``Content-Type`` header. The
      webhook sends no body and no ``Content-Type`` header.
    * The handler applies its timeout of 10 seconds to each wait for data. The timeout of 10 seconds of the
      webhook limits the connection, the wait for the answer and the read of the response body together.

    If the upgrade or an earlier import already created the webhook of the handler, the import links the
    handler to it and does not change the webhook. The webhook holds the endpoint after the conversion, so a
    different ``URL`` in the export is not used. To use it, edit the webhook. With ``--replace``, the import
    keeps the webhook of a converted handler, also if the export has no webhooks.

    The conversion leaves a handler alone that sends nothing as it stands, so that the handler does not start
    to send. Such a handler has one of these options:

    * no ``URL``, or a ``URL`` that does not start with ``http://`` or ``https://``
    * no ``content_type``, or a ``content_type`` other than ``json``, ``urlencoded``, ``application/json`` and
      ``application/x-www-form-urlencoded``

    The upgrade names such a handler in its output and in the log. To repair it, select a webhook in it. The
    import plan shows such a handler as ``skip`` with the reason, and the import does not write it. The import
    writes the other event handlers. Without ``--skip-invalid``, the command then ends with an error. The
    handlers of the export replace the stored handlers of their name and handler module one by one, in the
    order of the IDs. Such a handler also counts, so the stored handler at its place stays as it is. Correct
    the handler in the export and import it again.

Auditing
~~~~~~~~

Each run writes an audit entry naming the webhook and what the endpoint answered, for example
``My Hook (webhook 'siem': HTTP 200)``, or the reason on a failure. The URL never appears there: it belongs
to the webhook and may embed a token.

Code
~~~~

.. automodule:: privacyidea.lib.eventhandler.webhookeventhandler
   :members:
   :undoc-members:
