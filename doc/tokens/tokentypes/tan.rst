.. _tan_token:

TAN Token
---------

.. index:: TAN Token

The token type *tan* is related to the :ref:`paper_token`.

In contrast to the *paper* token, a user can use the OTP values of a *tan* token in
any arbitrary order.

A *tan* token can either be initialized with random OTP values. In this case the HOTP mechanism is used.
Or it can be initialized or imported with a dedicated list of TANs.

After enrollment, you are prompted to print the generated TAN list with *Print OTP Values*. The list is printed
without opening the collapsed section *OTP Values*, which shows the values on screen.

.. figure:: images/enroll_tan2.png
   :width: 500

   *Print the OTP values after the enrollment*

Import of TAN token
~~~~~~~~~~~~~~~~~~~

The import schema for TAN tokens via the OATH CSV file looks like this::

    <serial>, <seed>, tan, <white space separated list of tans>

The TANs are located in the 4th column. TANs are separated by blanks or whitespaces.
The *<seed>* is not used with a TAN token. You can leave this blank or set to any (not used) value.

All TANs of one token must have the same length: the OTP length of the token is the length of the first TAN, and
TANs of another length are imported but never accepted. The same applies to the ``tans`` parameter of
``/token/init``.
