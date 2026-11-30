#!/usr/bin/env python
#
# 2023-11-03 Jona-Samuel Höhmann <jona-samuel.hoehmann@netknights.it>
#            Migrate to click
# 2020-11-11 Timo Sturm <timo.sturm@netknights.it>
#            Select how to validate PSKC imports
# 2018-02-21 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#            Allow to import PSKC file
# 2017-11-21 Cornelius Kölbel <corenlius.koelbel@netknights.it>
#            export to CSV including usernames
# 2017-10-18 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#            Add token export (HOTP and TOTP) to PSKC
# 2017-05-02 Friedrich Weber <friedrich.weber@netknights.it>
#            Improve token matching
# 2017-04-25 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#
# Copyright (c) 2017, Cornelius Kölbel
# All rights reserved.
#
# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions are met:
#
# 1. Redistributions of source code must retain the above copyright notice,
# this list of conditions and the following disclaimer.
#
# 2. Redistributions in binary form must reproduce the above copyright notice,
# this list of conditions and the following disclaimer in the documentation
# and/or other materials provided with the distribution.
#
# 3. Neither the name of the copyright holder nor the names of its
# contributors may be used to endorse or promote products derived from this
# software without specific prior written permission.
#
# THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
# AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
# IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
# ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE
# LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
# CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
# SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
# INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
# CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
# ARISING IN ANY WAY OUT OF THE

from typing import TextIO

from flask.cli import AppGroup
import click

from privacyidea.lib.error import TokenImportException
from privacyidea.lib.token import import_token


loadtokens_cli = AppGroup("load")


@loadtokens_cli.command("load")
@click.argument('pskc', type=click.File())
@click.option('--preshared_key_hex',
              help='The AES encryption key.')
@click.option('--validate_mac', default='check_fail_hard',
              help="How the file should be validated.\n"
                   "'no_check' : Every token is parsed, ignoring HMAC\n"
                   "'check_fail_soft' : Skip tokens with invalid HMAC\n"
                   "'check_fail_hard' : Only import tokens if all HMAC are valid.")
@click.pass_context
def loadtokens(ctx: click.Context, pskc: TextIO, preshared_key_hex: str | None, validate_mac: str) -> None:
    """
    Loads token data from the PSKC file.
    """
    from privacyidea.lib.importotp import parsePSKCdata

    file_contents = pskc.read()

    try:
        tokens, not_parsed_tokens = parsePSKCdata(file_contents,
                                                  preshared_key_hex=preshared_key_hex,
                                                  validate_mac=validate_mac)
    except TokenImportException as error:
        click.secho(f"Error: {error.message} No tokens were imported.", fg="red", err=True)
        ctx.exit(1)
    success = 0
    failed = 0
    failed_tokens = []
    for serial in tokens:
        try:
            print(f"Importing token {serial!s}")
            import_token(serial, tokens[serial])
            success = success + 1
        except Exception as e:
            failed = failed + 1
            failed_tokens.append(serial)
            print(f"--- Failed to import token. {e!s}")

    if not_parsed_tokens:
        print("The following tokens were not imported, because their MAC is not valid or a value is not a number: "
              f"{not_parsed_tokens!s}")
    print(f"Successfully imported {success!s} tokens.")
    print(f"Failed to import {failed!s} tokens: {failed_tokens!s}")
