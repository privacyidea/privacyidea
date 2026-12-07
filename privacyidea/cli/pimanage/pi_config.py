# SPDX-FileCopyrightText: (C) 2023 Paul Lettich <paul.lettich@netknights.it>
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Info: https://privacyidea.org
#
# This code is free software: you can redistribute it and/or
# modify it under the terms of the GNU Affero General Public License
# as published by the Free Software Foundation, either
# version 3 of the License, or any later version.
#
# This code is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public
# License along with this program. If not, see <http://www.gnu.org/licenses/>.
"""CLI commands for configuring the privacyIDEA server"""
import copy
import datetime
import math
import sys
import ast
import inspect
from functools import partial
from typing import Any, TextIO
import click
from flask import current_app
from flask.cli import AppGroup
import json
import yaml

from privacyidea.lib.authcache import cleanup, get_idle_limit
from privacyidea.lib.caconnector import (get_caconnector_list,
                                         get_caconnector_class,
                                         get_caconnector_object,
                                         save_caconnector)
from privacyidea.lib.caconnectors.localca import ATTR
from privacyidea.lib.crypto import create_hsm_object
from privacyidea.lib.error import Error, ResourceNotFoundError, UserError
from privacyidea.lib.event import EventConfiguration, enable_event, delete_event
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policy import (PolicyClass, enable_policy, delete_policy,
                                    set_policy, SCOPE)
from privacyidea.lib.realm import (get_realms, delete_realm, set_default_realm,
                                   get_default_realm)
from privacyidea.lib.resolver import (save_resolver, get_resolver_list)
from privacyidea.lib.utils import get_version_number
from privacyidea.lib.utils.export import EXPORT_FUNCTIONS, IMPORT_FUNCTIONS
from privacyidea.lib.utils.import_plan import (MissingWebhookError, PlanEntry, apply_import_plan, build_import_plan,
                                               format_import_plan, plan_has_changes)
import privacyidea.lib.webhook  # noqa: F401
from privacyidea.cli.pimanage.challenge import challenge_cli
from privacyidea.cli.pimanage.metrics import metrics_cli
from privacyidea.cli.pimanage.remembered_device import remembered_device_cli

config_cli = AppGroup("config", help="Manage the privacyIDEA server configuration")

config_cli.add_command(challenge_cli)
config_cli.add_command(metrics_cli)
config_cli.add_command(remembered_device_cli)

ca_cli = AppGroup("ca", help="Manage Certificate Authorities")


@ca_cli.command("list")
@click.option("-v", "--verbose", is_flag=True,
              help="Additionally output the configuration of the CA connector")
def ca_list(verbose):
    """
    List the Certificate Authorities.
    """
    # The configuration is only printed with --verbose, and only then it has to be censored
    lst = get_caconnector_list(censor=verbose)
    for ca in lst:
        click.echo(f"{ca.get('connectorname')} (type {ca.get('type')})")
        if verbose:
            for (k, v) in ca.get("data").items():
                click.echo(f"\t{k:20}: {v}")


@ca_cli.command("create", short_help="Create a new CA connector.")
@click.argument('name', type=str)
@click.option('-t', '--type', "catype", default="local",
              help='The type of the new CA', show_default=True)
@click.pass_context
def ca_create(ctx, name, catype):
    """
    Create a new CA connector identified by NAME.

    If the type "local" is given, also the directory
    structure, the openssl.cnf and the CA key pair will be created.
    """
    ca = get_caconnector_object(name)
    if ca:
        click.secho(f"A CA connector with the name '{name}' already exists.",
                    fg="red")
        ctx.exit(1)
    click.echo(f"Creating CA connector of type {catype}.")
    ca_class = get_caconnector_class(catype)
    if not ca_class:
        click.secho(f"Unknown CA type {catype}.", fg="red")
        ctx.exit(1)
    ca_params = ca_class.create_ca(name)
    r = save_caconnector(ca_params)
    if r:
        click.secho(f"Saved CA Connector with ID {r}.", fg="green")
        if ca_params["type"] == "local":
            click.secho(f"Warning: Be sure to set the correct access rights "
                        f"to the directory {ca_params[ATTR.WORKING_DIR]}.", fg="yellow")
    else:
        click.secho(f"Error saving CA connector {name}.", fg="red")


@ca_cli.command("create_crl", short_help="Create and publish CRL")
@click.argument("name", type=str)
@click.option("-f", "--force", is_flag=True,
              help="Enforce creation of a new CRL")
@click.pass_context
def ca_create_crl(ctx, name, force):
    """
    Create and publish the CRL for the CA NAME.
    """
    ca_obj = get_caconnector_object(name)
    if not ca_obj:
        click.secho(f"A CA connector with the name '{name}' does not exist.", fg="red")
        ctx.exit(1)
    r = ca_obj.create_crl(check_validity=not force)
    if not r:
        click.secho("The CRL was not created.", fg="yellow")
    else:
        click.echo(f"The CRL {r} was created.")


config_cli.add_command(ca_cli)
hsm_cli = AppGroup("hsm", help="Manage hardware security modules")


@hsm_cli.command("create_keys")
def hsm_create_keys():
    """
    Create new encryption keys on the HSM.
    Be sure to first set up the HSM module, the PKCS11
    module and the slot/password for the given HSM in your pi.cfg.
    Set the variables PI_HSM_MODULE, PI_HSM_MODULE_MODULE, PI_HSM_MODULE_SLOT
    and PI_HSM_MODULE_PASSWORD.
    """
    hsm_object = create_hsm_object(current_app.config)
    r = hsm_object.create_keys()
    click.echo("Please add the following to your pi.cfg:")
    click.echo(f"PI_HSM_MODULE_KEY_LABEL_TOKEN = {r.get('token')!r}")
    click.echo(f"PI_HSM_MODULE_KEY_LABEL_CONFIG = {r.get('config')!r}")
    click.echo(f"PI_HSM_MODULE_KEY_LABEL_VALUE = {r.get('value')!r}")


config_cli.add_command(hsm_cli)
realm_cli = AppGroup("realm", help="Manage realms")


@realm_cli.command("list")
def realm_list():
    """
    list the available realms.
    The '*' denotes the default realm.
    """
    realm_lst = get_realms()
    def_realm = get_default_realm()
    for (name, realm_data) in realm_lst.items():
        if name == def_realm:
            name = f"* {name}"
        resolver_names = [x.get("name") for x in realm_data.get("resolver")]
        click.echo(f"{name:16}: {resolver_names}")


@realm_cli.command("create")
@click.argument("name")
@click.argument("resolvers", nargs=-1)
def realm_create(name, resolvers):
    """
    Create a new realm.
    This command will create a new realm with the given resolvers.

    An existing realm with the same name will be replaced.
    """
    from privacyidea.lib.realm import set_realm
    (added, failed) = set_realm(name, [{'name': res} for res in resolvers])
    if failed:
        click.secho(f"Realm '{name}' created. Following resolvers could not be "
                    f"assigned: {failed}", fg="yellow")
    else:
        click.secho(f"Successfully created realm '{name}' with resolver: {added}.",
                    fg="green")


@realm_cli.command("delete")
@click.argument("realm", type=str)
@click.option("--delete-custom-attributes", is_flag=True, default=False,
              help="Also delete the realm's custom user attributes instead of refusing the deletion.")
@click.option("--ignore-conditional-access-policies", is_flag=True, default=False,
              help="Delete the realm although conditional-access policies still reference it "
                   "instead of refusing the deletion. The policies are not changed and still "
                   "name the deleted realm.")
@click.pass_context
def realm_delete(ctx, realm, delete_custom_attributes, ignore_conditional_access_policies):
    """
    Delete the given REALM
    """
    while True:
        try:
            delete_realm(realm, delete_custom_attributes=delete_custom_attributes,
                         confirm_ca_policies=ignore_conditional_access_policies)
        except UserError as e:
            # The realm still has custom user attributes or is referenced by
            # conditional-access policies. Ask for confirmation and try again.
            if e.id == Error.REALM_DELETE_CUSTOM_ATTRIBUTES and click.confirm(e.message):
                delete_custom_attributes = True
            elif e.id == Error.REALM_DELETE_CA_POLICY_REFERENCE and click.confirm(e.message):
                ignore_conditional_access_policies = True
            else:
                click.secho(f"Could not delete realm '{realm}': {e!r}", fg="red")
                ctx.exit(1)
        except ResourceNotFoundError as e:
            click.secho(f"Could not delete realm '{realm}': {e!r}", fg="red")
            ctx.exit(1)
        else:
            click.secho(f"Realm '{realm}' successfully deleted.", fg="green")
            return


@realm_cli.command("set_default")
@click.argument("realm", type=str)
@click.pass_context
def realm_set_default(ctx, realm):
    """
    Set the given REALM as the default realm
    """
    try:
        set_default_realm(realm)
    except ResourceNotFoundError as e:
        click.secho(f"Could not set realm {realm} as default: {e!r}", fg="red")
        ctx.exit(1)
    else:
        click.secho(f"Realm {realm} set as default realm.", fg="green")


@realm_cli.command("clear_default")
def realm_clear_default():
    """
    Unset the default realm
    """
    set_default_realm(None)
    click.secho("cleared default realm.", fg="green")


config_cli.add_command(realm_cli)

resolver_cli = AppGroup("resolver", help="Manage user resolver")


@resolver_cli.command("list")
@click.option("-v", "--verbose", is_flag=True,
              help="Additionally output the configuration of the resolvers")
def resolver_list(verbose):
    """
    List the available resolvers and their type.
    """
    reso_list = get_resolver_list(censor=verbose)

    if not verbose:
        for (name, resolver) in reso_list.items():
            click.echo(f"{name:16} - ({resolver.get('type')})")
    else:
        for (name, resolver) in reso_list.items():
            click.echo(f"{name:16} - ({resolver.get('type')})")
            click.echo("." * 32)
            data = resolver.get("data", {})
            for (k, v) in data.items():
                click.echo(f"{k:>24}: {v!r}")
            click.echo("\n")


@resolver_cli.command("create")
@click.argument("name", type=str)
@click.argument("rtype", type=str)
@click.argument("conf_file", type=click.File())
def resolver_create(name, rtype, conf_file):
    """
    Create a new resolver with the specified name and type.

    The necessary resolver parameters are read from the file given with CONF_FILE.
    The file should contain a python dictionary.

    \b
    NAME:     The name of the resolver
    RTYPE:    The type of the resolver (ldapresolver, sqlresolver, passwdresolver,
              scimresolver, httpresolver, entraidresolver or keycloakresolver)
    CONF_FILE: The name of the config file with the resolver parameters.

    \b
    Note: it might be more convenient to use the
        pi-manage config import
    command since it simplifies the import of the server configuration.
    """
    contents = conf_file.read()

    params = ast.literal_eval(contents)
    params["resolver"] = name
    params["type"] = rtype
    save_resolver(params)


@resolver_cli.command("create_internal")
@click.argument("name")
@click.pass_context
def resolver_create_internal(ctx, name):
    """
    This creates a new internal, editable sqlresolver. The users will be
    stored in the token database in a table called 'users_<NAME>'. You can then
    add this resolver to a new realm using the command
    'pi-manage config realm create <realm-name> <NAME>'.
    """
    sqluri = current_app.config.get("SQLALCHEMY_DATABASE_URI")
    sqlelements = sqluri.split("/")
    # mysql://user:password@localhost/pi
    # sqlite:////home/cornelius/src/privacyidea/data.sqlite
    sql_driver = sqlelements[0][:-1]
    user_pw_host = sqlelements[2]
    database = "/".join(sqlelements[3:])
    username = ""
    password = ""
    host = ""
    # determine host and user
    hostparts = user_pw_host.split("@")
    if len(hostparts) > 2:
        click.secho(f"Invalid database URI: {sqluri}", fg="red")
        ctx.exit(2)
    elif len(hostparts) == 1:
        host = hostparts[0] or "/"
    elif len(hostparts) == 2:
        host = hostparts[1] or "/"
        # split hostname and password
        userparts = hostparts[0].split(":")
        if len(userparts) == 2:
            username = userparts[0]
            password = userparts[1]
        elif len(userparts) == 1:
            username = userparts[0]
        else:
            click.secho(f"Invalid username and password in database URI: {sqluri}",
                        fg="red")
            ctx.exit(3)
    # now we can create the resolver
    params = {
        'resolver': name,
        'type': "sqlresolver",
        'Server': host,
        'Driver': sql_driver,
        'User': username,
        'Password': password,
        'Database': database,
        'Table': 'users_' + name,
        'Limit': '500',
        'Editable': '1',
        'Map': '{"userid": "id", "username": "username", '
               '"email":"email", "password": "password", '
               '"phone":"phone", "mobile":"mobile", "surname":"surname", '
               '"givenname":"givenname", "description": "description"}'}
    save_resolver(params)

    # Now we create the database table
    from sqlalchemy import create_engine
    from sqlalchemy import Table, MetaData, Column, Identity
    from sqlalchemy import Integer, String
    engine = create_engine(sqluri)
    metadata = MetaData()
    Table(f'users_{name}',
          metadata,
          Column('id', Integer, Identity(), primary_key=True),
          Column('username', String(40), unique=True),
          Column('email', String(80)),
          Column('password', String(255)),
          Column('phone', String(40)),
          Column('mobile', String(40)),
          Column('surname', String(40)),
          Column('givenname', String(40)),
          Column('description', String(255)))
    metadata.create_all(engine)


config_cli.add_command(resolver_cli)

event_cli = AppGroup("event", help="Manage events")


@event_cli.command("list")
def event_list():
    """
    List events
    """
    events = EventConfiguration().events
    click.echo("\n{:7} {:4} {:30}\t{:20}\t{}".format("Active", "ID", "Name", "Module", "Action"))
    click.echo(90 * "=")
    for event in events:
        click.echo(f"{event['active']!r:7} {event['id']:<4} {event['name']:30}"
                   f"\t{event['handlermodule']:20}\t{event['action']}")


@event_cli.command("enable")
@click.argument("eid", type=int)
@click.pass_context
def event_enable(ctx, eid):
    """
    Enable event with id EID
    """
    try:
        r = enable_event(eid)
    except ResourceNotFoundError as e:
        click.secho(f"Could not enable event {eid}: {e!r}", fg="red")
        ctx.exit(1)
    else:
        click.secho(f"Enabled Event with ID {r}", fg="green")


@event_cli.command("disable")
@click.argument("eid", type=int)
@click.pass_context
def event_disable(ctx, eid):
    """
    Disable event with id EID
    """
    try:
        r = enable_event(eid, enable=False)
    except ResourceNotFoundError as e:
        click.secho(f"Could not disable event {eid}: {e!r}", fg="red")
        ctx.exit(1)
    else:
        click.secho(f"Disabled Event with ID {r}", fg="green")


@event_cli.command("delete")
@click.argument("eid", type=int)
@click.pass_context
def event_delete(ctx, eid):
    """
    Delete event with id EID
    """
    try:
        r = delete_event(eid)
    except ResourceNotFoundError as e:
        click.secho(f"Could not delete event with ID {eid}: {e!r}", fg="red")
        ctx.exit(1)
    else:
        click.secho(f"Deleted Event with ID {r}", fg="green")


config_cli.add_command(event_cli)

policy_cli = AppGroup("policy", help="Manage policies")


@policy_cli.command("list")
def policy_list():
    """
    list the policies
    """
    pol_cls = PolicyClass()
    policies = pol_cls.list_policies()
    click.echo("Active   Name " + 16 * ' ' + "Scope")
    click.echo(40 * "=")
    for policy in policies:
        click.echo(f"{policy.get('active')!r:8} {policy.get('name'):20} "
                   f"{policy.get('scope')}")


@policy_cli.command("enable")
@click.argument("name", type=str)
@click.pass_context
def policy_enable(ctx, name):
    """
    enable the policy NAME.
    """
    try:
        enable_policy(name)
    except ResourceNotFoundError as e:
        click.secho(f"Could not enable policy {name}: {e!r}", fg="red")
        ctx.exit(1)
    else:
        click.secho(f"Successfully enabled policy '{name}'", fg="green")


@policy_cli.command("disable")
@click.argument("name", type=str)
@click.pass_context
def policy_disable(ctx, name):
    """
    disable the policy NAME
    """
    try:
        enable_policy(name, enable=False)
    except ResourceNotFoundError as e:
        click.secho(f"Could not disable policy {name}: {e!r}", fg="red")
        ctx.exit(1)
    else:
        click.secho(f"Successfully disabled policy '{name}'", fg="green")


@policy_cli.command("delete")
@click.argument("name", type=str)
@click.pass_context
def policy_delete(ctx, name):
    """
    delete the policy NAME
    """
    try:
        delete_policy(name)
    except ResourceNotFoundError as e:
        click.secho(f"Could not delete policy {name}: {e!r}", fg="red")
        ctx.exit(1)
    else:
        click.secho(f"Successfully deleted policy '{name}'", fg="green")


@policy_cli.command("create")
@click.argument("name")
@click.argument("scope")
@click.argument("action")
@click.option("-f", "--file", type=click.File(),
              help="The file to import the policy configuration from.")
@click.pass_context
def policy_create(ctx: click.Context, name: str, scope: str, action: str, file: TextIO | None) -> int:
    """
    Create a new policy.

    The file given with the option '-f' must contain a Python dictionary and its
    content takes precedence over the other CLI arguments.
    I.e. if you are specifying a configuration file with '-f',
    the arguments name, scope and action need to be specified, but are ignored.

    \b
    Note: it might be more convenient to use the
        pi-manage config import
    command since it simplifies the import of the server configuration.
    """
    if file:
        try:
            contents = file.read()
            params = ast.literal_eval(contents)
            if params.get("name"):
                if params.get("name") != name:
                    print("Found name '{!s}' in file, will use that instead of "
                          "'{!s}'.".format(params.get("name"), name))
            else:
                print("name not defined in file, will use the cli value "
                      f"{name!s}.")
                params["name"] = name

            if params.get("scope"):
                if params.get("scope") != scope:
                    print("Found scope '{!s}' in file, will use that instead of "
                          "'{!s}'.".format(params.get("scope"), scope))
            else:
                print("scope not defined in file, will use the cli value "
                      f"{scope!s}.")
                params["scope"] = scope

            if params.get("action"):
                if params.get("action") != action:
                    print("Found action in file: '{!s}', will use that instead "
                          "of: '{!s}'.".format(params.get("action"), action))
            else:
                print("action not defined in file, will use the cli value "
                      f"{action!s}.")
                params["action"] = action

            r = set_policy(params.get("name"),
                           scope=params.get("scope"),
                           action=params.get("action"),
                           realm=params.get("realm"),
                           resolver=params.get("resolver"),
                           user=params.get("user"),
                           time=params.get("time"),
                           client=params.get("client"),
                           active=params.get("active"),
                           adminrealm=params.get("adminrealm"),
                           adminuser=params.get("adminuser"),
                           check_all_resolvers=params.get("check_all_resolvers"))
            return r

        except Exception as e:
            click.secho(f"Could not create the policy from the file {file.name}: {e!r}", fg="red", err=True)
            ctx.exit(1)

    else:
        try:
            return set_policy(name, scope, action)
        except Exception as e:
            click.secho(f"Could not create the policy {name}: {e!r}", fg="red", err=True)
            ctx.exit(1)


config_cli.add_command(policy_cli)

# The order matters: a python dict literal is also valid YAML, but YAML would
# e.g. read None as the string "None". So python must be tried before YAML.
imp_fmt_dict = {
    'json': json.loads,
    'python': ast.literal_eval,
    'yaml': yaml.safe_load
}


def _accepts_parameter(func, parameter):
    """Whether the registered importer/exporter function accepts the given
    keyword parameter. Used to pass optional flags ('skip_invalid', 'censor')
    only to the functions that support them."""
    return parameter in inspect.signature(func).parameters


def _is_interactive() -> bool:
    """Whether a terminal is connected to stdin, so that the user can answer a question."""
    return sys.stdin.isatty()


def _reads_stdin(infile: Any) -> bool:
    """Whether the import data is read from stdin (no -i or -i -)."""
    return infile in (sys.stdin, sys.__stdin__) or getattr(infile, "name", None) in ("<stdin>", "-")


def _plan_entry_name(typ: str, entry: PlanEntry) -> str:
    """The quoted name of a plan entry as the plan prints it, with the handler module for event."""
    return f'"{entry.key[0]}" ({entry.key[1]})' if typ == "event" else f'"{entry.key}"'


@config_cli.command("import")
@click.option('-i', '--input', "infile", type=click.File('r'),
              default=sys.stdin, show_default=False,
              help='The filename to import the data from. Read '
                   'from <stdin> if this argument is not given.')
@click.option('-t', '--types', multiple=True, default=['all'], show_default=True,
              type=click.Choice(['all'] + list(IMPORT_FUNCTIONS.keys()), case_sensitive=False),
              help='The types of configuration to import. By default, import all '
                   'available data if a corresponding importer type exists. '
                   'Currently registered importer types are: '
                   '{!s}'.format(', '.join(['all'] + list(IMPORT_FUNCTIONS.keys()))))
@click.option('-n', '--name', metavar="NAME",
              help='The name of the configuration object to import (default: import all)')
@click.option('--skip-invalid', is_flag=True, default=False,
              help='Skip parts of the configuration that are not valid for this '
                   'privacyIDEA version (e.g. policy actions of a removed token '
                   'type) instead of failing, and import the rest.')
@click.option('--replace', is_flag=True, default=False,
              help='Delete the entries of the imported types that are missing from '
                   'the import (system settings of the type config are never deleted).')
@click.option('--dry-run', is_flag=True, default=False,
              help='Only print the import plan, change nothing.')
@click.option('--interactive', is_flag=True, default=False,
              help='Print the import plan and ask before applying it. Needs an input '
                   'file and a terminal.')
@click.pass_context
def config_import(ctx: click.Context, infile: TextIO, types: tuple[str, ...], name: str | None,
                  skip_invalid: bool, replace: bool, dry_run: bool, interactive: bool) -> None:
    """
    Import server configuration using specific or all registered importer types.

    The import is compared with this system first and the resulting plan is
    printed: which entries are created, updated, left unchanged, deleted (with
    --replace) or skipped. Unchanged entries are not written again.

    Note: Existing configuration with the same name will be overwritten, other
    existing configurations will be kept as is unless --replace is given.
    """
    if interactive and dry_run:
        raise click.UsageError("--interactive can not be combined with --dry-run.")
    if interactive and (_reads_stdin(infile) or not _is_interactive()):
        click.secho("--interactive needs an input file (-i FILE) and a terminal.", fg="red")
        ctx.exit(1)

    data = None
    imp_types = IMPORT_FUNCTIONS.keys() if 'all' in types else types

    content = infile.read()

    for fmt in imp_fmt_dict:
        try:
            data = imp_fmt_dict[fmt](content)
        # The Python parser fails with RecursionError or MemoryError on deeply nested data, which YAML can read
        except (SyntaxError, ValueError, TypeError, RecursionError, MemoryError, json.decoder.JSONDecodeError,
                yaml.error.YAMLError) as _e:
            continue
        # e.g. plain text is valid YAML, but only a dictionary is a valid configuration
        if isinstance(data, dict):
            break
        data = None
    if data is None:
        click.secho("Could not determine input format! ", fg="red")
        click.secho(f"Accepted formats are: {', '.join(imp_fmt_dict.keys())}.",
                    fg="yellow")
        ctx.exit(1)
    if not data:
        click.secho("The input is an empty dictionary. There is nothing to import.", fg="yellow")
        return

    def minver(s: str) -> str:
        """Get major.minor version number from string."""
        return ".".join(s.split('.')[0:2])

    # Check the version in the import data
    if "privacyIDEA_version" not in data:
        click.secho("Unable to determine the version of exported data.", fg="yellow")
        click.secho("Please make sure that the imported configuration works as "
                    "expected.", fg="yellow")

    else:
        if minver(data["privacyIDEA_version"]) != minver(get_version_number()):
            click.secho(f"Version of export ({minver(data['privacyIDEA_version'])}) "
                        f"does not match current privacyIDEA "
                        f"version ({minver(get_version_number())}).", fg="yellow")
            click.secho("Please make sure that the imported configuration "
                        "works as expected.", fg="yellow")

    try:
        plans = build_import_plan(data, imp_types, name=name, replace=replace, skip_invalid=skip_invalid)
    except Exception as e:
        click.secho(f"Could not compare the import data with this system: {e!r}", fg="red")
        ctx.exit(1)

    for line in format_import_plan(plans):
        click.echo(line)

    if dry_run:
        click.echo("Dry run: nothing was changed.")
        return

    if interactive and plan_has_changes(plans):
        click.confirm("Apply this import plan?", abort=True)

    def on_error(typ: str, entry: PlanEntry | None, e: Exception) -> None:
        if entry is not None:
            click.secho(f"Could not delete {typ} {_plan_entry_name(typ, entry)}: {e}", fg="red")
            return
        if isinstance(e, MissingWebhookError):
            # The event handlers are imported, so neither "could not import" nor --skip-invalid applies
            click.secho(f"After the import of type {typ}: {e.message}", fg="red")
            return
        click.secho(f"Could not successfully import data of type {typ}: {e!r}", fg="red")
        if _accepts_parameter(IMPORT_FUNCTIONS[typ]['func'], "skip_invalid") and not skip_invalid:
            click.secho("  Hint: some entries may use configuration "
                        "not available in this privacyIDEA version. "
                        "Re-run with '--skip-invalid' to skip them and "
                        "import the rest.", fg="yellow")

    failed_types = apply_import_plan(plans, name=name, skip_invalid=skip_invalid,
                                     on_import=lambda typ: click.echo(f"Importing configuration type '{typ}'."),
                                     on_error=on_error)

    if failed_types:
        click.secho(f"Import finished with errors. Failed configuration types: "
                    f"{', '.join(failed_types)}.", fg="red")
        ctx.exit(1)


# Create the "importer" command as a hidden and deprecated alias for "import"
importer_cmd = copy.copy(config_cli.get_command(None, "import"))
importer_cmd.hidden = True
importer_cmd.deprecated = True
importer_cmd.name = "importer"
importer_cmd.epilog = "This command is deprecated. Please use 'pi-manage config import' instead."
config_cli.add_command(importer_cmd)

exp_fmt_dict = {
    'json': partial(json.dumps, indent=2),
    'yaml': yaml.safe_dump
}


@config_cli.command("export")
@click.option('-o', '--output', type=click.File('w'),
              default=sys.stdout, show_default=False,
              help='The filename to export the data to. Write to '
                   '<stdout> if this argument is not given or is \'-\'.')
@click.option('-f', '--format', "fmt", default='json',
              type=click.Choice(list(exp_fmt_dict.keys()), case_sensitive=False),
              help='The output format')
# TODO: we need to have an eye on the help output, it might get less readable
#  when more exporter functions are added
@click.option('-t', '--types', multiple=True, default=['all'],
              type=click.Choice(['all'] + list(EXPORT_FUNCTIONS.keys()), case_sensitive=False),
              help=f"The types of configuration to export (can be given multiple "
                   f"times). By default, export all available types. Currently, "
                   f"registered exporter types are: "
                   f"{', '.join(['all'] + list(EXPORT_FUNCTIONS.keys()))}")
@click.option('-n', '--name', metavar="NAME",
              help='The name of the configuration object to export (default: export all)')
@click.option('--censor', is_flag=True, default=False,
              help="Replace secrets (passwords, RADIUS secrets, secret-looking "
                   "options/headers) with the placeholder '__CENSORED__' instead "
                   "of exporting them in clear text. The resulting file is safe to "
                   "share but can only be re-imported on the same instance, where "
                   "the original secrets are kept unchanged.")
def config_export(output, fmt, types, name, censor):
    """
    Export server configuration using specific or all registered exporter types.
    """
    exp_types = EXPORT_FUNCTIONS.keys() if 'all' in types else types

    out = {}
    for typ in exp_types:
        func = EXPORT_FUNCTIONS[typ]
        kwargs = {"name": name}
        # only pass 'censor' to exporters that support it (those that hold secrets)
        if _accepts_parameter(func, "censor"):
            kwargs["censor"] = censor
        out.update({typ: func(**kwargs)})

    if censor:
        click.secho("Secrets have been replaced with '__CENSORED__'. This export "
                    "can only be re-imported on the same instance.",
                    fg="yellow", err=True)

    if out:
        # Add version information to output
        out["privacyIDEA_version"] = get_version_number()
        res = exp_fmt_dict.get(fmt.lower())(out) + '\n'
        output.write(res)


# Create the "exporter" command as a hidden and deprecated alias for "export"
exporter_cmd = copy.copy(config_cli.get_command(None, "export"))
exporter_cmd.hidden = True
exporter_cmd.deprecated = True
exporter_cmd.name = "exporter"
exporter_cmd.epilog = "This command is deprecated. Please use 'pi-manage config export' instead."
config_cli.add_command(exporter_cmd)

authcache_cli = AppGroup("authcache", help="Manage authentication cache")


def _longest_idle_limit() -> datetime.timedelta:
    """
    The longest time an active ``auth_cache`` policy accepts an unused authcache entry,
    or no time at all if there is no such policy. A value that does not parse is left
    out: the policy can not accept any entry, as reading the value fails before the
    cache is consulted.
    """
    policies = PolicyClass().list_policies(scope=SCOPE.AUTH, action=PolicyAction.AUTH_CACHE, active=True)
    limits = [datetime.timedelta(0)]
    for value, policy_names in PolicyClass.extract_action_values(policies, PolicyAction.AUTH_CACHE).items():
        try:
            limits.append(get_idle_limit(value))
        except TypeError:
            click.secho(f"Ignoring the invalid auth_cache value {value!r} of the policies {', '.join(policy_names)}.",
                        fg="yellow", err=True)
    return max(limits)


@authcache_cli.command("cleanup")
@click.option("-m", "--minutes", type=click.IntRange(min=0),
              help="Clean up authcache entries not used for this number of minutes. By default the entries are "
                   "removed that no active auth_cache policy accepts any more.")
def authcache_cleanup(minutes):
    """
    Remove entries from the authcache.

    By default an entry is removed once no active auth_cache policy accepts it any
    more, i.e. once it has not been used for longer than the most generous policy
    allows. Without such a policy all entries are removed. With --minutes, all
    entries are removed that have not been used for the given number of minutes.

    With PI_REDIS_CACHE_AUTH enabled, cached authentications live in Redis and
    expire on their own. The table is still cleaned: an entry written while Redis
    was unreachable went to the database, and once Redis answers again nothing
    reads or deletes that row, so this is the only thing that reclaims it.
    """
    from privacyidea.lib.cache.auth import cache_enabled
    if minutes is None:
        # Rounded up, so that an entry is never removed before the policy stops accepting it
        minutes = math.ceil(_longest_idle_limit().total_seconds() / 60)
        if minutes:
            click.echo(f"Removing authcache entries not used for {minutes} minutes, the longest an active "
                       f"auth_cache policy accepts an unused entry.")
        else:
            click.echo("No active auth_cache policy accepts cached entries, removing all of them.")
    r = cleanup(minutes)
    click.echo(f"{r} entries deleted from authcache")
    if cache_enabled():
        click.echo("Cached authentications are kept in Redis, where they expire on their own. "
                   "Any entries deleted here were written while Redis was unreachable.")


config_cli.add_command(authcache_cli)
