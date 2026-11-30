"""
This file contains the event handlers tests. It tests:

lib/eventhandler/usernotification.py (one event handler module)
lib/event.py (the decorator)
"""
import json
import os
import re
from collections import OrderedDict
from datetime import datetime, timedelta, UTC

from unittest import mock
import requests.exceptions
import socket

import responses
from dateutil.parser import parse as parse_date_string
from dateutil.tz import tzlocal
from flask import Request, Response
from unittest.mock import patch
from sqlalchemy import select
from testfixtures import log_capture
from werkzeug.test import EnvironBuilder

from privacyidea.lib.audit import getAudit
from privacyidea.lib.config import get_config_object
from privacyidea.lib.container import (init_container, find_container_by_serial, get_all_containers,
                                       delete_container_by_serial, add_token_to_container, create_endpoint_url)
from privacyidea.lib.containers.container_info import TokenContainerInfoData, PI_INTERNAL
from privacyidea.lib.counter import increase as counter_increase
from privacyidea.lib.error import ResourceNotFoundError, ConfigAdminError
from privacyidea.lib.event import (delete_event, set_event,
                                   EventConfiguration, get_handler_object,
                                   enable_event, import_event, _stage_event, IMPORT_MARKER,
                                   MIGRATION_MARKER)
from privacyidea.lib.eventhandler.base import BaseEventHandler, CONDITION
from privacyidea.lib.eventhandler.containerhandler import (ContainerEventHandler, ACTION_TYPE as C_ACTION_TYPE)
from privacyidea.lib.eventhandler.counterhandler import CounterEventHandler
from privacyidea.lib.eventhandler.customuserattributeshandler import (CustomUserAttributesHandler,
                                                                      ACTION_TYPE as CUAH_ACTION_TYPE,
                                                                      USER_TYPE)
from privacyidea.lib.eventhandler.federationhandler import FederationEventHandler
from privacyidea.lib.eventhandler.requestmangler import RequestManglerEventHandler
from privacyidea.lib.eventhandler.responsemangler import ResponseManglerEventHandler
from privacyidea.lib.eventhandler.scripthandler import ScriptEventHandler, SCRIPT_WAIT
from privacyidea.lib.eventhandler.tokenhandler import (TokenEventHandler,
                                                       ACTION_TYPE, VALIDITY)
from privacyidea.lib.eventhandler.usernotification import UserNotificationEventHandler
from privacyidea.lib.eventhandler.webhookeventhandler import (ActionType as WHEH_ACTION_TYPE,
                                                              WebHookHandler,
                                                              ContentType,
                                                              DB_CONTENT_TYPE_MAP)
from privacyidea.lib.machine import list_token_machines
from privacyidea.lib.realm import get_default_realm
from privacyidea.lib.token import (init_token, remove_token, get_realms_of_token, get_tokens,
                                   get_one_token, unassign_token, get_tokens_paginate)
from privacyidea.lib.tokenclass import DATE_FORMAT, ChallengeSession
from privacyidea.lib.user import User
from privacyidea.lib.utils import is_true
from privacyidea.lib.webhook import get_webhook, set_webhook
from privacyidea.models.webhook import Webhook
from privacyidea.models import Challenge
from privacyidea.models import EventCounter, TokenOwner
from privacyidea.models import db, EventHandler, EventHandlerOption
from .base import MyTestCase, FakeFlaskG, FakeAudit
from .test_lib_tokencontainer import MockSmartphone


class EventHandlerLibTestCase(MyTestCase):

    def test_01_create_update_delete(self):
        eid = set_event("name1", "token_init", "UserNotification", "sendmail",
                        conditions={"bla": "yes"},
                        options={"emailconfig": "themis"})
        self.assertEqual(eid, 1)
        event_1 = db.session.scalars(select(EventHandler).where(EventHandler.id == eid)).one_or_none()
        self.assertEqual("token_init", event_1.event)
        self.assertEqual("UserNotification", event_1.handlermodule)
        self.assertEqual("sendmail", event_1.action)
        # Defaults
        self.assertEqual(0, event_1.ordering)
        self.assertTrue(event_1.active)
        self.assertEqual("post", event_1.position)
        self.assert_empty_string(event_1.condition)
        self.assertFalse(event_1.abort_on_error)
        # Relationships
        self.assertEqual("emailconfig", event_1.options[0].Key)
        self.assertEqual("themis", event_1.options[0].Value)
        self.assertEqual("bla", event_1.conditions[0].Key)
        self.assertEqual("yes", event_1.conditions[0].Value)

        # create a new event!
        r = set_event("name2", ["token_init", "token_assign"],
                      "UserNotification", "sendmail",
                      conditions={},
                      options={"emailconfig": "themis",
                               "always": "immer"})
        # retrieve the current config timestamp
        current_timestamp = get_config_object().timestamp

        self.assertEqual(r, 2)
        # Update the first event
        r = set_event("name1", "token_init, token_assign",
                      "UserNotification", "sendmail",
                      conditions={},
                      options={"emailconfig": "themis",
                               "always": "immer"},
                      id=eid)
        self.assertEqual(r, eid)
        event_1 = db.session.scalars(select(EventHandler).where(EventHandler.id == eid)).one_or_none()
        self.assertEqual("token_init, token_assign", event_1.event)
        self.assertEqual(0, len(event_1.conditions.all()))
        self.assertSetEqual({"emailconfig", "always"}, {option.Key for option in event_1.options})
        for opt in event_1.options:
            if opt.Key == "emailconfig":
                self.assertEqual("themis", opt.Value)
            if opt.Key == "always":
                self.assertEqual("immer", opt.Value)

        # Update the name of the first event (regression test for #5591)
        r = set_event("renamed_event", "token_init, token_assign",
                      "UserNotification", "sendmail",
                      conditions={},
                      options={"emailconfig": "themis",
                               "always": "immer"},
                      id=eid)
        self.assertEqual(r, eid)
        event_1 = db.session.scalars(select(EventHandler).where(EventHandler.id == eid)).one_or_none()
        self.assertEqual("renamed_event", event_1.name)

        # check that the config timestamp has been updated
        self.assertGreater(get_config_object().timestamp, current_timestamp)
        current_timestamp = get_config_object().timestamp

        event_config = EventConfiguration()
        self.assertEqual(len(event_config.events), 2)
        # delete
        r = delete_event(eid)
        self.assertTrue(r)

        # check that the config timestamp has been updated
        self.assertGreater(get_config_object().timestamp, current_timestamp)
        current_timestamp = get_config_object().timestamp
        event_config = EventConfiguration()
        self.assertEqual(len(event_config.events), 1)

        # Now we have one event left.
        events = event_config.get_handled_events("token_init")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].get("name"), "name2")
        n_eid = events[0].get("id")
        # Disable this event in the database
        enable_event(n_eid, False)
        # check that the config timestamp has been updated
        self.assertGreater(get_config_object().timestamp, current_timestamp)
        # Reread event config from the database
        event_config = EventConfiguration()
        events = event_config.get_handled_events("token_init")
        self.assertEqual(len(events), 0)
        # Enable the event in the database again
        enable_event(n_eid, True)
        # Reread event config from the database
        event_config = EventConfiguration()
        events = event_config.get_handled_events("token_init")
        self.assertEqual(len(events), 1)
        # If eventid is None, then the whole list is returned
        r = event_config.get_event(None)
        self.assertEqual(r, event_config.events)
        # return a distinct eventid
        r = event_config.get_event(events[0].get("id"))
        self.assertEqual(r[0].get("id"), events[0].get("id"))
        self.assertEqual(r[0].get("position"), "post")

        # We can not enable an event, that does not exist.
        self.assertRaises(ResourceNotFoundError, enable_event, 1234567, True)

        # Cleanup
        r = delete_event(n_eid)
        self.assertTrue(r)
        event_config = EventConfiguration()
        self.assertEqual(len(event_config.events), 0)

    def test_01b_update_keeps_options_when_omitted(self):
        # Regression test: reordering an event handler (an update that does not
        # supply options/conditions) must not wipe the stored options and
        # conditions. See the "change order in the overview deletes actions" bug.
        eid = set_event("keepme", "token_init", "UserNotification", "sendmail",
                        conditions={"bla": "yes"},
                        options={"emailconfig": "themis"})
        # Update only the ordering, omit options and conditions (options=None,
        # conditions=None means "keep the stored values")
        set_event("keepme", "token_init", "UserNotification", "sendmail",
                  id=eid, ordering=5)
        event = db.session.scalars(select(EventHandler).where(EventHandler.id == eid)).one_or_none()
        self.assertEqual(5, event.ordering)
        # options and conditions are still there
        self.assertEqual("emailconfig", event.options[0].Key)
        self.assertEqual("themis", event.options[0].Value)
        self.assertEqual("bla", event.conditions[0].Key)
        self.assertEqual("yes", event.conditions[0].Value)

        # An explicit empty dict clears the options/conditions
        set_event("keepme", "token_init", "UserNotification", "sendmail",
                  id=eid, options={}, conditions={})
        event = db.session.scalars(select(EventHandler).where(EventHandler.id == eid)).one_or_none()
        self.assertEqual(0, len(event.options.all()))
        self.assertEqual(0, len(event.conditions.all()))

        delete_event(eid)

    def test_01c_empty_option_and_condition_are_empty_strings(self):
        # An option or condition saved empty reaches the handler as an empty string on every database
        eid = set_event("empty_option", "token_init", "UserNotification", "sendmail",
                        conditions={"realm": "", "result_value": "True"},
                        options={"emailconfig": "themis", "mimetype": ""})
        event = db.session.scalars(select(EventHandler).where(EventHandler.id == eid)).one_or_none()
        self.assertEqual({"emailconfig": "themis", "mimetype": ""}, event.get()["options"])
        self.assertEqual({"realm": "", "result_value": "True"}, event.get()["conditions"])

        delete_event(eid)

    def test_02_get_handler_object(self):
        h_obj = get_handler_object("UserNotification")
        self.assertEqual(type(h_obj), UserNotificationEventHandler)

        h_obj = get_handler_object("Token")
        self.assertEqual(type(h_obj), TokenEventHandler)

        h_obj = get_handler_object("Script")
        self.assertEqual(type(h_obj), ScriptEventHandler)

        h_obj = get_handler_object("Federation")
        self.assertEqual(type(h_obj), FederationEventHandler)

        h_obj = get_handler_object("Container")
        self.assertEqual(type(h_obj), ContainerEventHandler)

    def test_03_abort_on_error(self):
        def stored(event_id):
            return db.session.scalars(select(EventHandler).where(EventHandler.id == event_id)).one_or_none()

        # A handler whose result the request consumes is created as aborting, the others are best-effort
        federation_id = set_event("federation", "token_init", "Federation", "forward")
        notification_id = set_event("notification", "token_init", "UserNotification", "sendmail")
        self.assertTrue(stored(federation_id).abort_on_error)
        self.assertFalse(stored(notification_id).abort_on_error)
        for module, action in [("RequestMangler", "set"), ("ResponseMangler", "delete")]:
            mangler_id = set_event(module.lower(), "token_init", module, action)
            self.assertTrue(stored(mangler_id).abort_on_error, module)
            delete_event(mangler_id)

        # An update that does not mention abort_on_error keeps the stored value
        set_event("federation", "token_init", "Federation", "forward", id=federation_id, ordering=2)
        self.assertTrue(stored(federation_id).abort_on_error)

        # The stored value can be changed in both directions
        set_event("federation", "token_init", "Federation", "forward", id=federation_id, abort_on_error=False)
        self.assertFalse(stored(federation_id).abort_on_error)
        set_event("notification", "token_init", "UserNotification", "sendmail", id=notification_id,
                  abort_on_error=True)
        self.assertTrue(stored(notification_id).abort_on_error)

        # The handler definition passed to the event handlers carries the value
        event_config = EventConfiguration()
        handler_definitions = {d.get("id"): d for d in event_config.get_handled_events("token_init")}
        self.assertFalse(handler_definitions[federation_id].get("abort_on_error"))
        self.assertTrue(handler_definitions[notification_id].get("abort_on_error"))

        delete_event(federation_id)
        delete_event(notification_id)


class EventHandlerImportTestCase(MyTestCase):

    def tearDown(self):
        db.session.rollback()
        for event_handler in db.session.scalars(select(EventHandler)).all():
            delete_event(event_handler.id)
        super().tearDown()

    @staticmethod
    def _export_entry(name, handlermodule="UserNotification", action="sendmail", event="token_init",
                      export_id=1000):
        return {"id": export_id, "name": name, "event": [event], "handlermodule": handlermodule, "action": action,
                "ordering": 0, "active": True, "position": "post", "abort_on_error": False, "condition": "",
                "options": {"emailconfig": event}, "conditions": {}}

    @staticmethod
    def _stored_handlers():
        return sorted((e.name, e.handlermodule, e.event) for e in db.session.scalars(select(EventHandler)).all())

    def test_01_import_keeps_event_handler_with_the_exported_id(self):
        own_id = set_event("target_own", "token_unassign", "UserNotification", "sendmail")
        import_event([self._export_entry("imported", export_id=own_id)])
        self.assertEqual([("imported", "UserNotification", "token_init"),
                          ("target_own", "UserNotification", "token_unassign")], self._stored_handlers())

    def test_02_import_updates_event_handler_with_the_same_name(self):
        event_id = set_event("mail_admin", "token_assign", "UserNotification", "sendmail",
                             options={"emailconfig": "old", "subject": "old"})
        import_event([self._export_entry("mail_admin", export_id=event_id + 100)])
        event_handler = db.session.scalars(select(EventHandler)).one()
        self.assertEqual(event_id, event_handler.id)
        self.assertEqual("token_init", event_handler.event)
        self.assertEqual({"emailconfig": "token_init"}, {o.Key: o.Value for o in event_handler.options})

    def test_03_name_used_several_times_replaces_all_event_handlers_with_this_name(self):
        def exported():
            return [self._export_entry("mail_admin", event="token_init", export_id=4),
                    self._export_entry("mail_admin", event="token_delete", export_id=7)]
        expected = [("mail_admin", "UserNotification", "token_delete"),
                    ("mail_admin", "UserNotification", "token_init")]
        for existing in range(3):
            for _ in range(existing):
                set_event("mail_admin", "token_assign", "UserNotification", "sendmail")
            import_event(exported())
            self.assertEqual(expected, self._stored_handlers(), existing)
            import_event(exported())
            self.assertEqual(expected, self._stored_handlers(), existing)
            for event_handler in db.session.scalars(select(EventHandler)).all():
                delete_event(event_handler.id)

    def test_04_event_handlers_are_matched_by_handler_module(self):
        set_event("provisioning", "token_init", "Container", "init")
        set_event("provisioning", "token_init", "Script", "provision.sh")
        set_event("provisioning", "token_revoke", "Script", "provision.sh")

        import_event([self._export_entry("provisioning", handlermodule="Container", action="init",
                                         event="token_delete")])
        expected = [("provisioning", "Container", "token_delete"),
                    ("provisioning", "Script", "token_init"),
                    ("provisioning", "Script", "token_revoke")]
        self.assertEqual(expected, self._stored_handlers())

        with self.assertRaises(ConfigAdminError) as context:
            import_event([self._export_entry("provisioning", handlermodule="Script", action="provision.sh",
                                             event="token_delete")])
        self.assertEqual('Skipped ambiguous event handlers: "provisioning" with handler module "Script".',
                         context.exception.message)
        self.assertEqual(expected, self._stored_handlers())

    def test_05_ambiguous_name_is_skipped(self):
        for event in ("token_assign", "token_revoke", "token_disable"):
            set_event("mail_admin", event, "UserNotification", "sendmail")
        with self.assertRaises(ConfigAdminError) as context:
            import_event([self._export_entry("mail_admin", event="token_init"),
                          self._export_entry("mail_admin", event="token_delete"),
                          self._export_entry("mail_helpdesk")])
        self.assertEqual('Skipped ambiguous event handlers: 2 "mail_admin" with handler module "UserNotification".',
                         context.exception.message)
        self.assertEqual([("mail_admin", "UserNotification", "token_assign"),
                          ("mail_admin", "UserNotification", "token_disable"),
                          ("mail_admin", "UserNotification", "token_revoke"),
                          ("mail_helpdesk", "UserNotification", "token_init")], self._stored_handlers())

    def test_06_event_handler_without_name_is_skipped(self):
        with self.assertRaises(ConfigAdminError) as context:
            import_event([self._export_entry(""), self._export_entry("mail_helpdesk")])
        self.assertEqual("Skipped ambiguous event handlers: one handler without a name.", context.exception.message)
        self.assertEqual([("mail_helpdesk", "UserNotification", "token_init")], self._stored_handlers())

    def test_07_failed_import_changes_no_event_handler(self):
        set_event("mail_admin", "token_assign", "UserNotification", "sendmail")
        calls = []

        def fail_on_second_call(**kwargs):
            calls.append(kwargs)
            if len(calls) == 2:
                raise RuntimeError("database connection lost")
            return _stage_event(**kwargs)

        with patch("privacyidea.lib.event._stage_event", side_effect=fail_on_second_call):
            with self.assertRaises(RuntimeError):
                import_event([self._export_entry("mail_admin", event="token_init"),
                              self._export_entry("mail_admin", event="token_delete")])
        # The first event handler was already written, a later commit of other code must not store it
        db.session.commit()
        self.assertEqual([("mail_admin", "UserNotification", "token_assign")], self._stored_handlers())

    def test_08_create_event_handler_after_import(self):
        # PostgreSQL, MariaDB and Oracle take the ids from a sequence, which an explicitly inserted id does not
        # advance. Importing the next id of the sequence would make the next new event handler fail.
        next_id = set_event("probe", "token_init", "UserNotification", "sendmail") + 1
        delete_event(next_id - 1)
        import_event([self._export_entry("imported", export_id=next_id)])
        set_event("created", "token_init", "UserNotification", "sendmail")
        self.assertEqual([("created", "UserNotification", "token_init"),
                          ("imported", "UserNotification", "token_init")], self._stored_handlers())

    def test_09_import_only_the_given_name(self):
        import_event([self._export_entry("mail_admin"), self._export_entry("mail_helpdesk")], name="mail_helpdesk")
        self.assertEqual([("mail_helpdesk", "UserNotification", "token_init")], self._stored_handlers())

    def test_10_other_handler_module_does_not_replace_event_handler(self):
        set_event("enrollment_audit", "token_init", "Counter", "increase_counter",
                  options={"counter_name": "enrollments"})
        import_event([self._export_entry("enrollment_audit", handlermodule="Logging", action="logging")])
        self.assertEqual([("enrollment_audit", "Counter", "token_init"),
                          ("enrollment_audit", "Logging", "token_init")], self._stored_handlers())

    def test_11_import_entry_without_condition(self):
        entry = self._export_entry("mail_admin")
        del entry["condition"]
        import_event([entry])
        self.assertEqual([("mail_admin", "UserNotification", "token_init")], self._stored_handlers())

    def test_12_deleted_event_handlers_are_part_of_the_import_transaction(self):
        first_id = set_event("mail_admin", "token_assign", "UserNotification", "sendmail")
        surplus_id = set_event("mail_admin", "token_revoke", "UserNotification", "sendmail")
        # Without the deletion the group has more handlers on this system than in the import and is skipped
        import_event([self._export_entry("mail_admin", event="token_init")], delete_ids=[surplus_id])
        self.assertEqual([(first_id, "token_init")],
                         [(e.id, e.event) for e in db.session.scalars(select(EventHandler)).all()])

        # A failed import also restores the deleted event handler
        surplus_id = set_event("mail_admin", "token_revoke", "UserNotification", "sendmail")
        with patch("privacyidea.lib.event._stage_event", side_effect=RuntimeError("database connection lost")):
            with self.assertRaises(RuntimeError):
                import_event([self._export_entry("mail_admin", event="token_delete")], delete_ids=[surplus_id])
        db.session.commit()
        self.assertEqual([("mail_admin", "UserNotification", "token_init"),
                          ("mail_admin", "UserNotification", "token_revoke")], self._stored_handlers())

    def _webhook_twins(self, events: tuple) -> list[int]:
        """Store a WebHook handler "twin" for each event, return their ids."""
        return [set_event("twin", event, "WebHook", "post_webhook", options={"webhook": "siem"}) for event in events]

    def _linked_entry(self, event: str) -> dict:
        """A WebHook handler "twin" that names a webhook, as exported."""
        entry = self._export_entry("twin", handlermodule="WebHook", action="post_webhook", event=event)
        entry["options"] = {"webhook": "siem"}
        return entry

    def _defective_entry(self) -> dict:
        """A WebHook handler "twin" in the inline shape without a URL, as exported."""
        return self._export_entry("twin", handlermodule="WebHook", action="post_webhook")

    @staticmethod
    def _stored_twins() -> list[tuple]:
        return [(e.id, e.event) for e in db.session.scalars(select(EventHandler).order_by(EventHandler.id)).all()]

    def test_13_a_definition_that_is_not_converted_keeps_its_position(self):
        # The definitions of a group are written over the stored handlers in the order of their ids, by position. An
        # inline WebHook definition without a URL is not written, and the stored handler at its position stays.
        for defective_first in (False, True):
            with self.subTest(defective_first=defective_first):
                first_id, second_id = self._webhook_twins(("token_assign", "token_revoke"))
                entries = ([self._defective_entry(), self._linked_entry("token_delete")] if defective_first
                           else [self._linked_entry("token_delete"), self._defective_entry()])

                with self.assertRaises(ConfigAdminError) as context:
                    import_event(entries)
                self.assertEqual('Could not import the following WebHook event handlers: "twin" (it has no URL).',
                                 context.exception.message)
                expected = ([(first_id, "token_assign"), (second_id, "token_delete")] if defective_first
                            else [(first_id, "token_delete"), (second_id, "token_revoke")])
                self.assertEqual(expected, self._stored_twins())
                for handler_id in (first_id, second_id):
                    delete_event(handler_id)

    def test_14_a_definition_that_is_not_converted_counts_for_its_group(self):
        first_id, second_id, third_id = self._webhook_twins(("token_assign", "token_revoke", "token_disable"))

        # Two definitions in the import, three handlers on this system
        with self.assertRaises(ConfigAdminError) as context:
            import_event([self._linked_entry("token_delete"), self._defective_entry()], skip_invalid=True)
        self.assertEqual('Skipped ambiguous event handlers: 2 "twin" with handler module "WebHook".',
                         context.exception.message)
        self.assertEqual([(first_id, "token_assign"), (second_id, "token_revoke"), (third_id, "token_disable")],
                         self._stored_twins())

        # Only the handler after the last definition is surplus
        import_event([self._linked_entry("token_delete"), self._defective_entry()], skip_invalid=True,
                     delete_ids=[third_id])
        self.assertEqual([(first_id, "token_delete"), (second_id, "token_revoke")], self._stored_twins())


class BaseEventHandlerTestCase(MyTestCase):

    @classmethod
    def setup_request(cls, req_data: dict = {}, all_data: dict = None, user: User = None, resp_data: str = None,
                      resp_content_type: str = None, handler_def: dict = {}):
        # Prepare a fake request
        builder = EnvironBuilder(method='POST',
                                 data=req_data,
                                 headers={})
        env = builder.get_environ()
        req = Request(env)
        if all_data:
            req.all_data = all_data
        if user:
            req.User = user

        # fake response
        resp = Response()
        if resp_data:
            resp.data = resp_data
        else:
            resp.data = """{"result": {"value": false}}"""
        if resp_content_type:
            resp.content_type = resp_content_type

        # fake g
        fake_g = FakeFlaskG()
        fake_g.audit_object = getAudit(cls.app.config)

        # options for the event handler
        options = {"g": fake_g,
                   "handler_def": handler_def,
                   "request": req,
                   "response": resp}
        return options

    def test_01_basefunctions(self):
        actions = BaseEventHandler().actions
        self.assertEqual(actions, ["sample_action_1", "sample_action_2"])

        events = BaseEventHandler().events
        self.assertEqual(events, ["*"])

        base_handler = BaseEventHandler()
        r = base_handler.check_condition({})
        self.assertTrue(r)

        base_handler = BaseEventHandler()
        r = base_handler.do("action")
        self.assertTrue(r)

    def test_01b_token_serials_of_the_event(self):
        # The token of the event comes from the request, the response or the audit entry. An audit entry that names
        # tokens the request is not attributed to, e.g. after a wrong response to the challenges of several tokens,
        # is not taken.
        handler = BaseEventHandler()
        g = FakeFlaskG()
        g.audit_object = FakeAudit()
        g.audit_object.audit_data["serial"] = "CHAL1,CHAL2"
        req = Request(EnvironBuilder(method="POST").get_environ())
        req.all_data = {}
        self.assertEqual("CHAL1,CHAL2", handler._get_token_serials(req, {}, g))
        self.assertEqual("FROMRESPONSE", handler._get_token_serials(req, {"detail": {"serial": "FROMRESPONSE"}}, g))

        g.audit_serial_unattributed = True
        self.assertIsNone(handler._get_token_serials(req, {}, g))
        req.all_data = {"serial": "FROMREQUEST"}
        self.assertEqual("FROMREQUEST", handler._get_token_serials(req, {}, g))

    def test_02_check_conditions_only_one_token_no_serial(self):
        # In case there is no token serial in the request (like in a failed
        # auth request of a user with no token) we check if the user has only
        #  one token then this token is used in the conditions

        # prepare
        # setup realms
        self.setUp_user_realms()
        serial = "pw01"
        user = User("cornelius", "realm1")
        remove_token(user=user)
        tok = init_token({"serial": serial,
                          "type": "pw", "otppin": "test", "otpkey": "secret"},
                         user=user)
        self.assertEqual(tok.type, "pw")

        uhandler = BaseEventHandler()
        req_data = {'user': "cornelius@realm1", "pass": "wrongvalue"}
        user = User("cornelius", "realm1")
        handler_def = {"conditions": {CONDITION.TOKENTYPE: "pw"}}
        options = self.setup_request(req_data=req_data, all_data=req_data, user=user, handler_def=handler_def)

        # Do checking
        r = uhandler.check_condition(options)
        # The only token of the user is of type "pw".
        self.assertEqual(r, True)

        remove_token(serial)

    def test_03_check_auth_count_conditions(self):
        self.setUp_user_realms()
        serial = "pw01"
        user = User("cornelius", "realm1")
        remove_token(user=user)
        tok = init_token({"serial": serial,
                          "type": "pw", "otppin": "test", "otpkey": "secret"},
                         user=user)
        self.assertEqual(tok.type, "pw")
        uhandler = BaseEventHandler()
        req_data = {'user': "cornelius@realm1", "pass": "wrongvalue"}
        user = User("cornelius", "realm1")
        handler_def = {"conditions": {CONDITION.COUNT_AUTH: "<100"}}
        options = self.setup_request(req_data=req_data, all_data=req_data, user=user, handler_def=handler_def)

        r = uhandler.check_condition(options)
        self.assertEqual(r, True)

        options["handler_def"] = {"conditions": {CONDITION.COUNT_AUTH: ">100"}}
        r = uhandler.check_condition(options)
        self.assertFalse(r)

        # Set the count_auth and count_auth_success
        token_object = get_one_token(serial=serial)
        token_object.set_count_auth(100)
        token_object.set_count_auth_success(50)
        options["handler_def"] = {"conditions": {CONDITION.COUNT_AUTH: ">99"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)

        options["handler_def"] = {"conditions": {CONDITION.COUNT_AUTH_SUCCESS: ">45"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)

        options["handler_def"] = {"conditions": {CONDITION.COUNT_AUTH_FAIL: ">45"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)

        options["handler_def"] = {"conditions": {CONDITION.COUNT_AUTH_FAIL: "<45"}}
        r = uhandler.check_condition(options)
        self.assertFalse(r)

        # check for failcounter
        tok.set_failcount(8)
        db.session.commit()
        options["handler_def"] = {"conditions": {CONDITION.FAILCOUNTER: "<9"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)

        options["handler_def"] = {"conditions": {CONDITION.FAILCOUNTER: ">9"}}
        r = uhandler.check_condition(options)
        self.assertFalse(r)

        options["handler_def"] = {"conditions": {CONDITION.FAILCOUNTER: "=8"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)

        remove_token(serial)

    def test_04_tokeninfo_condition(self):
        self.setUp_user_realms()
        serial = "pw01"
        user = User("cornelius", "realm1")
        remove_token(user=user)
        tok = init_token({"serial": serial,
                          "type": "pw", "otppin": "test",
                          "otpkey": "secret"},
                         user=user)
        self.assertEqual(tok.type, "pw")
        uhandler = BaseEventHandler()
        req_data = {'user': "cornelius@realm1", "pass": "secret"}
        user = User("cornelius", "realm1")
        resp_data = """{"result": {"value": true}}"""
        options = self.setup_request(req_data=req_data, all_data=req_data, user=user, resp_data=resp_data)

        tok.add_tokeninfo("myValue", "99")
        options["handler_def"] = {"conditions": {CONDITION.TOKENINFO: "myValue<100"}}
        r = uhandler.check_condition(options)
        self.assertEqual(r, True)

        options["handler_def"] = {"conditions": {CONDITION.TOKENINFO: "myValue<98"}}
        r = uhandler.check_condition(options)
        self.assertEqual(r, False)

        tok.add_tokeninfo("myValue", "Hallo")
        options["handler_def"] = {"conditions": {CONDITION.TOKENINFO: "myValue==Hallo"}}
        r = uhandler.check_condition(options)
        self.assertEqual(r, True)

        options["handler_def"] = {"conditions": {CONDITION.TOKENINFO: "myValue==hallo"}}
        r = uhandler.check_condition(options)
        self.assertEqual(r, False)

        # The beginning of the year 2017 is smaller than now
        tok.add_tokeninfo("myDate", "2017-01-01T10:00+0200")
        options["handler_def"] = {"conditions": {CONDITION.TOKENINFO: "myDate < {now}"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)

        # myDate is one hour in the future
        tok.add_tokeninfo("myDate", (datetime.now(tzlocal()) + timedelta(hours=1)).strftime(DATE_FORMAT))
        options["handler_def"] = {"conditions": {CONDITION.TOKENINFO: "myDate > {now}-2h"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)
        remove_token(serial)

    def test_05_detail_messages_condition(self):
        self.setUp_user_realms()
        uhandler = BaseEventHandler()
        req_data = {'user': "cornelius@realm1", "pass": "secret"}
        user = User("cornelius", "realm1")
        resp_data = """{"result": {"value": true, "status": true},
                    "detail": {"message": "something very special happened"}
                    }
                    """
        resp_content_type = "application/json"
        options = self.setup_request(req_data=req_data, all_data=req_data, user=user, resp_data=resp_data,
                                     resp_content_type=resp_content_type)

        options["handler_def"] = {"conditions": {CONDITION.DETAIL_MESSAGE: "special"}}
        r = uhandler.check_condition(options)
        self.assertEqual(r, True)

        options["handler_def"] = {"conditions": {CONDITION.DETAIL_MESSAGE: "^special"}}
        r = uhandler.check_condition(options)
        self.assertEqual(r, False)

        # Check DETAIL_MESSAGE to evaluate to False if it does not exist
        resp = Response()
        resp.data = """{"result": {"value": true, "status": true},
                "detail": {"options": "Nothing"}
                }
                """
        options["response"] = resp
        options["handler_def"] = {"conditions": {CONDITION.DETAIL_MESSAGE: "special"}}
        r = uhandler.check_condition(options)
        self.assertEqual(r, False)

        # Check DETAIL_ERROR_MESSAGE
        resp = Response()
        resp.data = """{"result": {"value": false, "status": false},
            "detail": {"error": {"message": "user does not exist"}}
            }
            """
        resp.content_type = "application/json"
        options["response"] = resp
        options["handler_def"] = {"conditions": {CONDITION.DETAIL_ERROR_MESSAGE: "does not exist$"}}
        r = uhandler.check_condition(options)
        self.assertEqual(r, True)

        options["handler_def"] = {"conditions": {CONDITION.DETAIL_ERROR_MESSAGE: "^does not exist"}}
        r = uhandler.check_condition(options)
        self.assertEqual(r, False)

    def test_06_check_for_client_ip(self):
        uhandler = BaseEventHandler()
        req_data = {'user': "cornelius@realm1", "pass": "secret"}
        user = User("cornelius", "realm1")
        resp_data = """{"result": {"value": true, "status": true},
                        "detail": {"message": "something very special happened"}
                        }
                        """
        resp_content_type = "application/json"
        options = self.setup_request(req_data=req_data, all_data=req_data, user=user, resp_data=resp_data,
                                     resp_content_type=resp_content_type)

        options["g"].client_ip = "10.0.0.1"

        options["handler_def"] = {"conditions": {CONDITION.CLIENT_IP: "10.0.0.0/24"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)

        options["handler_def"] = {"conditions": {CONDITION.CLIENT_IP: "10.0.0.0/24, !10.0.0.1"}}
        r = uhandler.check_condition(options)
        self.assertFalse(r)

    def test_07_check_rollout_state(self):
        self.setUp_user_realms()
        serial = "rs01"
        user = User("cornelius", "realm1")
        remove_token(user=user)
        # Prepare the token
        tok = init_token({"serial": serial,
                          "type": "pw", "otppin": "test", "otpkey": "secret"},
                         user=user)
        tok.token.rollout_state = "fakestate"
        tok.token.save()

        uhandler = BaseEventHandler()
        # Prepare a fake request
        req_data = {'user': "cornelius@realm1", "pass": "wrongvalue"}
        resp_data = """{"result": {"value": false}}"""
        resp_content_type = "application/json"
        options = self.setup_request(req_data=req_data, all_data=req_data, user=user, resp_data=resp_data,
                                     resp_content_type=resp_content_type)

        # Check if the condition matches
        options["handler_def"] = {"conditions": {CONDITION.ROLLOUT_STATE: "fakestate"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)

        # Check if the condition does not match
        options["handler_def"] = {"conditions": {CONDITION.ROLLOUT_STATE: "otherstate"}}
        r = uhandler.check_condition(options)
        self.assertFalse(r)

        remove_token(serial)

    def test_08_counter_condition(self):
        # increase a counter to 4
        for i in range(0, 4):
            counter_increase("myCounter")

        uhandler = BaseEventHandler()
        req_data = {'user': "cornelius@realm1", "pass": "secret"}
        user = User("cornelius", "realm1")
        resp_data = """{"result": {"value": true}}"""
        resp_content_type = "application/json"
        options = self.setup_request(req_data=req_data, all_data=req_data, user=user, resp_data=resp_data,
                                     resp_content_type=resp_content_type)

        options["handler_def"] = {"conditions": {CONDITION.COUNTER: "myCounter<4"}}
        r = uhandler.check_condition(options)
        self.assertFalse(r)

        options["handler_def"] = {"conditions": {CONDITION.COUNTER: "myCounter==4"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)

        options["handler_def"] = {"conditions": {CONDITION.COUNTER: "myCounter>3"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)

        # If we have a nonexisting counter this should be treated as zero
        options["handler_def"] = {"conditions": {CONDITION.COUNTER: "myNonExistingCounter>3"}}
        r = uhandler.check_condition(options)
        self.assertFalse(r)

        options["handler_def"] = {"conditions": {CONDITION.COUNTER: "myNonExistingCounter<3"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)

    def test_09_check_conditions_realm_and_resolver_value(self):
        # prepare
        # setup realms
        self.setUp_user_realms()
        self.setUp_user_realm2()

        serial = "pw01"
        user = User("cornelius", "realm1")
        remove_token(user=user)
        tok = init_token({"serial": serial,
                          "type": "pw", "otppin": "test", "otpkey": "secret"},
                         user=user)
        self.assertEqual(tok.type, "pw")

        uhandler = BaseEventHandler()

        # Checking values of the conditions
        realm_value = uhandler.conditions.get("realm").get("value")
        resolver_value = uhandler.conditions.get("resolver").get("value")
        self.assertEqual([{'name': 'realm1'}, {'name': 'realm2'}], realm_value, realm_value)
        self.assertEqual([{'name': 'resolver1'}], resolver_value, resolver_value)

        req_data = {'user': "cornelius@realm1",
                    "pass": "wrongvalue"}
        resp_data = """{"result": {"value": false}}"""
        options = self.setup_request(req_data=req_data, all_data=req_data, user=user, resp_data=resp_data)

        options["handler_def"] = {"conditions": {CONDITION.REALM: "realm1"}}
        r = uhandler.check_condition(options)
        # Works if the realm is correct
        self.assertEqual(r, True)

        options["handler_def"] = {"conditions": {CONDITION.REALM: "realm3"}}
        r = uhandler.check_condition(options)
        # False if the realm is incorrect
        self.assertEqual(r, False)

        options["handler_def"] = {"conditions": {CONDITION.RESOLVER: "resolver1"}}
        r = uhandler.check_condition(options)
        # Works if the resolver is correct
        self.assertEqual(r, True)

        options["handler_def"] = {"conditions": {CONDITION.REALM: "resolver3"}}
        r = uhandler.check_condition(options)
        # False if the resolver is incorrect
        self.assertEqual(r, False)

        remove_token(serial)

    def test_10_check_challenge_session(self):
        self.setUp_user_realms()
        serial = "rs01"
        user = User("cornelius", "realm1")
        remove_token(user=user)
        tid = "1234567"
        # Prepare the token
        init_token({"serial": serial,
                    "type": "pw", "otppin": "test", "otpkey": "secret"},
                   user=user)
        # Prepare a challenge
        chal = Challenge(serial=serial, session=ChallengeSession.DECLINED, transaction_id=tid)
        chal.save()
        # One token with one declined challenge
        uhandler = BaseEventHandler()
        # Prepare a fake request
        req_data = {'user': "cornelius@realm1", "pass": "wrongvalue", "transaction_id": tid}
        resp_data = """{"result": {"value": false}}"""
        options = self.setup_request(req_data=req_data, all_data=req_data, user=user, resp_data=resp_data)

        # Check if the condition matches
        options["handler_def"] = {"conditions": {CONDITION.CHALLENGE_SESSION: ChallengeSession.DECLINED}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)

        # Check if the condition does not match
        options["handler_def"] = {"conditions": {CONDITION.CHALLENGE_SESSION: ChallengeSession.ENROLLMENT}}
        r = uhandler.check_condition(options)
        self.assertFalse(r)

        # We have two declined challenges, add a 2nd one.
        chal = Challenge(serial=serial, session=ChallengeSession.DECLINED, transaction_id=tid)
        chal.save()
        # Check if the condition matches
        options["handler_def"] = {"conditions": {CONDITION.CHALLENGE_SESSION: ChallengeSession.DECLINED}}
        r = uhandler.check_condition(options)
        # We will receive a False and a log.warning
        self.assertFalse(r)

        remove_token(serial)

    def test_10b_challenge_conditions_without_token_or_container(self):
        # The user owns two tokens and the request names none, so the event has no token to take a challenge from
        self.setUp_user_realms()
        user = User("cornelius", "realm1")
        remove_token(user=user)
        tid = "7654321"
        for serial in ["rs10a", "rs10b"]:
            init_token({"serial": serial, "type": "pw", "otppin": "test", "otpkey": "secret"}, user=user)
        Challenge(serial="rs10a", session=ChallengeSession.DECLINED, transaction_id=tid).save()
        req_data = {"user": "cornelius@realm1", "pass": "wrongvalue", "transaction_id": tid}
        options = self.setup_request(req_data=req_data, all_data=req_data, user=user,
                                     resp_data="""{"result": {"value": false}}""")
        for condition in [{CONDITION.CHALLENGE_SESSION: ChallengeSession.DECLINED},
                          {CONDITION.CHALLENGE_EXPIRED: "False"}]:
            with self.subTest(condition=condition):
                options["handler_def"] = {"conditions": condition}
                self.assertFalse(BaseEventHandler().check_condition(options))
        remove_token(user=user)

    def test_11_check_challenge_expired(self):
        self.setUp_user_realms()
        serial = "rs01"
        user = User("cornelius", "realm1")
        remove_token(user=user)
        tid = "1234567"
        # Prepare the token
        init_token({"serial": serial,
                    "type": "pw", "otppin": "test", "otpkey": "secret"},
                   user=user)
        # Prepare a challenge, that is not yet expired
        chal = Challenge(serial=serial, transaction_id=tid)
        chal.save()
        # One token with one declined challenge
        uhandler = BaseEventHandler()
        # Prepare a fake request
        req_data = {'user': "cornelius@realm1", "pass": "wrongvalue", "transaction_id": tid}
        resp_data = """{"result": {"value": false}}"""
        options = self.setup_request(req_data=req_data, all_data=req_data, user=user, resp_data=resp_data)

        # Check if the condition matches
        options["handler_def"] = {"conditions": {CONDITION.CHALLENGE_EXPIRED: "false"}}
        r = uhandler.check_condition(options)
        # Right, the challenge has not yet expired.
        self.assertTrue(r)

        # Check if the condition does not match, so we have an expired challenge
        chal.delete()
        chal = Challenge(serial=serial, transaction_id=tid, validitytime=-120)
        chal.save()

        options["handler_def"] = {"conditions": {CONDITION.CHALLENGE_EXPIRED: "True"}}
        r = uhandler.check_condition(options)
        # Right, the challenge has expired.
        self.assertTrue(r)

        remove_token(serial)

    def test_12_check_token_is_in_container(self):
        # Prepare the container and token
        container_serial = init_container({"type": "generic"})["container_serial"]
        token_serial = "SPASS01"
        init_token({"serial": "SPASS01", "type": "spass"})

        uhandler = BaseEventHandler()

        # Prepare a fake request
        all_data = {"serial": token_serial}
        resp_data = """{"result": {"value": false}}"""
        options = self.setup_request(all_data=all_data, resp_data=resp_data)

        # Token is not in a container
        # Check if the condition matches
        options['handler_def'] = {"conditions": {CONDITION.TOKEN_IS_IN_CONTAINER: "False"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)

        # Check if the condition does not match
        options['handler_def'] = {"conditions": {CONDITION.TOKEN_IS_IN_CONTAINER: "True"}}
        r = uhandler.check_condition(options)
        self.assertFalse(r)

        # Token is in a container
        add_token_to_container(container_serial, token_serial)
        # Check if the condition matches
        options['handler_def'] = {"conditions": {CONDITION.TOKEN_IS_IN_CONTAINER: "True"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)

        # Check if the condition does not match
        options['handler_def'] = {"conditions": {CONDITION.TOKEN_IS_IN_CONTAINER: "False"}}
        r = uhandler.check_condition(options)
        self.assertFalse(r)

        # Clean up
        delete_container_by_serial(container_serial)
        remove_token(token_serial)

    def test_13_check_container_state(self):
        # Prepare the container
        container_serial = init_container({"type": "generic"})["container_serial"]
        container = find_container_by_serial(container_serial)
        container.set_states(["disabled", "lost"])

        uhandler = BaseEventHandler()
        # Prepare a fake request
        all_data = {"container_serial": container_serial}
        resp_data = """{"result": {"value": true}}"""
        options = self.setup_request(all_data=all_data, resp_data=resp_data)

        # Check if the condition matches
        options['handler_def'] = {"conditions": {CONDITION.CONTAINER_STATE: "disabled"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)

        # Check if the condition does not match
        options["handler_def"] = {"conditions": {CONDITION.CONTAINER_STATE: "active"}}
        r = uhandler.check_condition(options)
        self.assertFalse(r)

        # ------------- Check condition container_single_state --------------
        # Check if the condition does not match due to multiple states
        options["handler_def"] = {"conditions": {CONDITION.CONTAINER_EXACT_STATE: "disabled"}}
        r = uhandler.check_condition(options)
        self.assertFalse(r)

        # Check if the condition does not match due to wrong state
        options["handler_def"] = {"conditions": {CONDITION.CONTAINER_EXACT_STATE: "lost,active"}}
        r = uhandler.check_condition(options)
        self.assertFalse(r)

        # Check if the condition match
        options["handler_def"] = {"conditions": {CONDITION.CONTAINER_EXACT_STATE: "disabled,lost"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)

        container.delete()

    def test_14_check_container_has_owner(self):
        # create user
        self.setUp_user_realms()
        test_user = User(login="cornelius",
                         realm=self.realm1)

        # init container
        container_serial = init_container({"type": "generic"})["container_serial"]
        container = find_container_by_serial(container_serial)
        container.add_user(test_user)

        # event handler
        uhandler = BaseEventHandler()

        # Prepare a fake request
        all_data = {"container_serial": container_serial}
        res_data = """{"result": {"value": false}}"""
        options = self.setup_request(all_data=all_data, user=test_user, resp_data=res_data)

        # Check if the condition matches
        options["handler_def"] = {"conditions": {CONDITION.CONTAINER_HAS_OWNER: "True"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)

        # Check if the condition does not match
        options["handler_def"] = {"conditions": {CONDITION.CONTAINER_HAS_OWNER: "False"}}
        r = uhandler.check_condition(options)
        self.assertFalse(r)

        # Unassign user
        container.remove_user(test_user)

        # Check if the condition matches
        options["handler_def"] = {"conditions": {CONDITION.CONTAINER_HAS_OWNER: "False"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)

        # Check if the condition does not match
        options["handler_def"] = {"conditions": {CONDITION.CONTAINER_HAS_OWNER: "True"}}
        r = uhandler.check_condition(options)
        self.assertFalse(r)

        container.delete()

    def test_15_check_container_type(self):
        # Init container
        container_serial = init_container({"type": "smartphone"})["container_serial"]
        container = find_container_by_serial(container_serial)

        # event handler
        uhandler = BaseEventHandler()

        # Prepare a fake request
        all_data = {"container_serial": container_serial}
        resp_data = """{"result": {"value": false}}"""
        options = self.setup_request(all_data=all_data, resp_data=resp_data)

        # Check if the condition matches
        options["handler_def"] = {"conditions": {CONDITION.CONTAINER_TYPE: "smartphone"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)

        # Check if the condition does not match
        options["handler_def"] = {"conditions": {CONDITION.CONTAINER_TYPE: "generic"}}
        r = uhandler.check_condition(options)
        self.assertFalse(r)

        container.delete()

    def test_16_check_container_has_token(self):
        # Init container
        container_serial = init_container({"type": "generic"})["container_serial"]

        # Init token
        token_serial = "SPASS01"
        init_token({"serial": token_serial, "type": "spass"})

        uhandler = BaseEventHandler()

        # Prepare a fake request
        all_data = {"container_serial": container_serial}
        resp_data = """{"result": {"value": false}}"""
        options = self.setup_request(all_data=all_data, resp_data=resp_data)

        # Container has no token
        # Check if the condition matches
        r = uhandler.check_condition(options)
        self.assertTrue(r)

        # Check if the condition does not match
        options['handler_def'] = {"conditions": {CONDITION.CONTAINER_HAS_TOKEN: "True"}}
        r = uhandler.check_condition(options)
        self.assertFalse(r)

        # Container has a token
        add_token_to_container(container_serial, token_serial)
        # Check if the condition matches
        options['handler_def'] = {"conditions": {CONDITION.CONTAINER_HAS_TOKEN: "True"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)

        # Check if the condition does not match
        options['handler_def'] = {"conditions": {CONDITION.CONTAINER_HAS_TOKEN: "False"}}
        r = uhandler.check_condition(options)
        self.assertFalse(r)

        # Clean up
        delete_container_by_serial(container_serial)
        remove_token(token_serial)

    def test_17_user_token_number(self):
        self.setUp_user_realms()
        user = User("cornelius", "realm1")

        options = self.setup_request(req_data={'user': "cornelius@realm1", "pass": "wrongvalue"},
                                     all_data={"user": "cornelius@realm1", "pass": "wrongvalue"},
                                     user=user,
                                     resp_data="""{"result": {"value": false}}""",
                                     handler_def={"conditions": {CONDITION.USER_TOKEN_NUMBER: "<1"}})

        event_handler = BaseEventHandler()
        r = event_handler.check_condition(options)
        self.assertTrue(r)
        init_token({"serial": "pw01", "type": "pw", "otppin": "test", "otpkey": "secret"}, user=user)
        options["handler_def"] = {"conditions": {CONDITION.USER_TOKEN_NUMBER: "<1"}}
        r = event_handler.check_condition(options)
        self.assertFalse(r)

    def test_18_compare_condition_no_int(self):
        self.setUp_user_realms()

        builder = EnvironBuilder(method='POST',
                                 data={'user': "cornelius@realm1",
                                       "pass": "wrongvalue"},
                                 headers={})
        env = builder.get_environ()
        req = Request(env)
        req.all_data = {"user": "cornelius@realm1",
                        "pass": "wrongvalue"}
        req.User = User("cornelius", "realm1")
        resp = Response()
        resp.data = """{"result": {"value": false}}"""

        fake_g = FakeFlaskG()
        fake_g.audit_object = getAudit(self.app.config)

        event_handler = BaseEventHandler()
        # If the condition is not an integer, the error when converting is caught and false is returned
        r = event_handler.check_condition(
            {"g": fake_g,
             "handler_def": {"conditions": {CONDITION.USER_TOKEN_NUMBER: ">notaninteger"}},
             "request": req,
             "response": resp
             }
        )
        self.assertFalse(r)

    def test_19_check_container_realm(self):
        self.setUp_user_realms()
        self.setUp_user_realm2()
        # Init container
        container_serial = init_container({"type": "generic"})["container_serial"]
        container = find_container_by_serial(container_serial)

        # setup fake request
        all_data = {'container_serial': container_serial}
        options = self.setup_request(all_data=all_data)

        event_handler = BaseEventHandler()

        # Container in no realm: condition shall match
        options["handler_def"] = {"conditions": {CONDITION.CONTAINER_REALM: "realm1"}}
        r = event_handler.check_condition(options)
        self.assertTrue(r)

        # Add container to realm2: condition shall not match
        container.set_realms([self.realm2])
        r = event_handler.check_condition(options)
        self.assertFalse(r)

        # Condition for realm 2 shall match the container
        options["handler_def"] = {"conditions": {CONDITION.CONTAINER_REALM: "realm2"}}
        r = event_handler.check_condition(options)
        self.assertTrue(r)

        options["handler_def"] = {"conditions": {CONDITION.CONTAINER_REALM: "realm1,realm2"}}
        r = event_handler.check_condition(options)
        self.assertTrue(r)

        # Clean up
        container.delete()

    def test_20_check_container_resolver(self):
        self.setUp_user_realms()
        self.setUp_user_realm2()
        # Init container
        container_serial = init_container({"type": "generic"})["container_serial"]
        container = find_container_by_serial(container_serial)
        user = User("hans", self.realm1, self.resolvername1)

        # setup fake request
        all_data = {'container_serial': container_serial}
        options = self.setup_request(all_data=all_data)

        event_handler = BaseEventHandler()

        # Container has no user: condition shall match
        options["handler_def"] = {"conditions": {CONDITION.CONTAINER_RESOLVER: self.resolvername2}}
        r = event_handler.check_condition(options)
        self.assertTrue(r)

        # Add user to container: condition shall not match
        container.add_user(user)
        r = event_handler.check_condition(options)
        self.assertFalse(r)

        # Condition for resolver 1 shall match the container
        options["handler_def"] = {"conditions": {CONDITION.CONTAINER_RESOLVER: self.resolvername1}}
        r = event_handler.check_condition(options)
        self.assertTrue(r)

        options["handler_def"] = {
            "conditions": {CONDITION.CONTAINER_RESOLVER: f"{self.resolvername1},{self.resolvername2}"}}
        r = event_handler.check_condition(options)
        self.assertTrue(r)

        # Clean up
        container.delete()

    def test_19_check_container_info(self):
        # Init container
        container_serial = init_container({"type": "generic"})["container_serial"]
        container = find_container_by_serial(container_serial)

        # setup fake request
        all_data = {'container_serial': container_serial}
        options = self.setup_request(all_data=all_data)

        event_handler = BaseEventHandler()

        # --- Equality ---
        # Condition not match: no info
        options["handler_def"] = {"conditions": {CONDITION.CONTAINER_INFO: "registration_state == registered"}}
        r = event_handler.check_condition(options)
        self.assertFalse(r)

        # Condition not match: wrong info value
        container.set_container_info([TokenContainerInfoData("registration_state", "client_wait")])
        r = event_handler.check_condition(options)
        self.assertFalse(r)

        # Condition match
        container.set_container_info([TokenContainerInfoData("registration_state", "registered")])
        r = event_handler.check_condition(options)
        self.assertTrue(r)

        # --- Smaller ---
        options["handler_def"] = {"conditions": {CONDITION.CONTAINER_INFO: "challenge_ttl < 5"}}

        # Condition not match: no info
        r = event_handler.check_condition(options)
        self.assertFalse(r)

        # Condition not match: value is greater
        container.set_container_info([TokenContainerInfoData("challenge_ttl", "10")])
        r = event_handler.check_condition(options)
        self.assertFalse(r)

        # Condition match
        container.set_container_info([TokenContainerInfoData("challenge_ttl", "3")])
        r = event_handler.check_condition(options)
        self.assertTrue(r)

        # --- Greater ---
        options["handler_def"] = {"conditions": {CONDITION.CONTAINER_INFO: "challenge_ttl > 5"}}

        # condition not match: no info
        container.delete_container_info("challenge_ttl", keep_internal=False)
        r = event_handler.check_condition(options)
        self.assertFalse(r)

        # condition not match: value is smaller
        container.set_container_info([TokenContainerInfoData("challenge_ttl", "3")])
        r = event_handler.check_condition(options)
        self.assertFalse(r)

        # condition match
        container.set_container_info([TokenContainerInfoData("challenge_ttl", "10")])
        r = event_handler.check_condition(options)
        self.assertTrue(r)

        # Clean up
        container.delete()

    def test_20_check_last_authentication(self):
        # Init container
        container_serial = init_container({"type": "generic"})["container_serial"]
        container = find_container_by_serial(container_serial)

        # setup fake request
        all_data = {'container_serial': container_serial}
        options = self.setup_request(all_data=all_data)

        event_handler = BaseEventHandler()

        # last auth not set: condition shall not match
        options["handler_def"] = {"conditions": {CONDITION.CONTAINER_LAST_AUTH: "1d"}}
        r = event_handler.check_condition(options)
        self.assertFalse(r)

        # set last auth to 2 days ago: condition shall not match
        container._db_container.last_seen = datetime.now(UTC) - timedelta(days=2)
        container._db_container.save()
        r = event_handler.check_condition(options)
        self.assertFalse(r)

        # set last auth to now: condition shall match
        container.update_last_authentication()
        r = event_handler.check_condition(options)
        self.assertTrue(r)

    def test_22_check_last_synchronization(self):
        # Init container
        container_serial = init_container({"type": "generic"})["container_serial"]
        container = find_container_by_serial(container_serial)

        # setup fake request
        all_data = {'container_serial': container_serial}
        options = self.setup_request(all_data=all_data)

        event_handler = BaseEventHandler()

        # last sync not set: condition shall not match
        options["handler_def"] = {"conditions": {CONDITION.CONTAINER_LAST_SYNC: "1y"}}
        r = event_handler.check_condition(options)
        self.assertFalse(r)

        # set last auth to 1 year ago: condition shall not match
        container._db_container.last_updated = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=365)
        container._db_container.save()
        r = event_handler.check_condition(options)
        self.assertFalse(r)

        # set last auth to now: condition shall match
        container.update_last_synchronization()
        r = event_handler.check_condition(options)
        self.assertTrue(r)

    def test_23_check_container_challenge_expired(self):
        container_serial = init_container({"type": "generic"})["container_serial"]
        # Prepare a challenge, that is not yet expired
        chal = Challenge(serial=container_serial, validitytime=120)
        chal.save()

        uhandler = BaseEventHandler()
        # Prepare a fake request
        req_data = {'container_serial': container_serial}
        resp_data = """{"result": {"value": true}}"""
        options = self.setup_request(all_data=req_data, resp_data=resp_data)

        # Check if the condition matches
        options["handler_def"] = {"conditions": {CONDITION.CHALLENGE_EXPIRED: "false"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)

        # Check if the condition does not match, so we have an expired challenge
        chal.delete()
        chal = Challenge(serial=container_serial, validitytime=0)
        chal.save()

        options["handler_def"] = {"conditions": {CONDITION.CHALLENGE_EXPIRED: "True"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)

        delete_container_by_serial(container_serial)

    def test_24_invalid_container_serial(self):
        # event handler
        uhandler = BaseEventHandler()

        # Prepare a fake request
        all_data = {"container_serial": "random_serial"}
        resp_data = """{"result": {"value": false}}"""
        options = self.setup_request(all_data=all_data, resp_data=resp_data)

        # The condition matches as the container is not found, hence the condition is not checked
        options["handler_def"] = {"conditions": {CONDITION.CONTAINER_TYPE: "smartphone"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)

        # Try to get container from invalid token serial
        all_data = {"serial": "random_serial"}
        resp_data = """{"result": {"value": false}}"""
        options = self.setup_request(all_data=all_data, resp_data=resp_data)
        options["handler_def"] = {"conditions": {CONDITION.CONTAINER_TYPE: "smartphone"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)

    def test_25_check_token_locked(self):
        token = init_token({"type": "hotp", "genkey": True})

        # event handler
        uhandler = BaseEventHandler()

        # Prepare a fake request
        all_data = {"serial": token.get_serial()}
        resp_data = """{"result": {"value": false}}"""
        options = self.setup_request(all_data=all_data, resp_data=resp_data)

        # Token is not locked
        options["handler_def"] = {"conditions": {CONDITION.TOKEN_LOCKED: "False"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)
        options["handler_def"] = {"conditions": {CONDITION.TOKEN_LOCKED: "True"}}
        r = uhandler.check_condition(options)
        self.assertFalse(r)

        # Token is locked
        token.set_maxfail(1)
        token.inc_failcount()
        options["handler_def"] = {"conditions": {CONDITION.TOKEN_LOCKED: "False"}}
        r = uhandler.check_condition(options)
        self.assertFalse(r)
        options["handler_def"] = {"conditions": {CONDITION.TOKEN_LOCKED: "True"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)

        # Neither a token nor a user: not fulfilled, although a token in the system is locked
        options = self.setup_request(all_data={"type": "hotp"})
        for value in ("True", "False"):
            options["handler_def"] = {"conditions": {CONDITION.TOKEN_LOCKED: value}}
            self.assertFalse(uhandler.check_condition(options), value)

        token.delete_token()

        # A user without tokens: not fulfilled
        self.setUp_user_realms()
        user = User("hans", self.realm1)
        remove_token(user=user)
        options = self.setup_request(all_data={"type": "hotp"}, user=user)
        for value in ("True", "False"):
            options["handler_def"] = {"conditions": {CONDITION.TOKEN_LOCKED: value}}
            self.assertFalse(uhandler.check_condition(options), value)

        # A user with several tokens, none locked
        first = init_token({"type": "hotp", "serial": "HOTP_LOCKED_1", "genkey": True}, user=user)
        init_token({"type": "hotp", "serial": "HOTP_LOCKED_2", "genkey": True}, user=user)
        options["handler_def"] = {"conditions": {CONDITION.TOKEN_LOCKED: "False"}}
        self.assertTrue(uhandler.check_condition(options))
        options["handler_def"] = {"conditions": {CONDITION.TOKEN_LOCKED: "True"}}
        self.assertFalse(uhandler.check_condition(options))

        # One of the tokens of the user is locked
        first.set_maxfail(1)
        first.inc_failcount()
        options["handler_def"] = {"conditions": {CONDITION.TOKEN_LOCKED: "False"}}
        self.assertFalse(uhandler.check_condition(options))
        options["handler_def"] = {"conditions": {CONDITION.TOKEN_LOCKED: "True"}}
        self.assertTrue(uhandler.check_condition(options))

        # A named token that does not exist: not fulfilled, whatever the tokens of the user are
        options = self.setup_request(all_data={"serial": "UNKNOWN_SERIAL"}, user=user)
        for value in ("True", "False"):
            options["handler_def"] = {"conditions": {CONDITION.TOKEN_LOCKED: value}}
            self.assertFalse(uhandler.check_condition(options), value)

        remove_token(user=user)

    def test_26_check_user_container_number(self):
        self.setUp_user_realms()
        hans = User("hans", self.realm1)
        container_serial = init_container({"type": "generic", "user": hans.login, "realm": hans.realm})[
            "container_serial"]

        # event handler
        uhandler = BaseEventHandler()

        # Prepare a fake request
        all_data = {"type": "hotp"}  # just set any data to ensure request.all_data is set
        resp_data = """{"result": {"value": false}}"""
        options = self.setup_request(all_data=all_data, resp_data=resp_data, user=hans)

        # Condition is true
        options["handler_def"] = {"conditions": {CONDITION.USER_CONTAINER_NUMBER: "==1"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)
        options["handler_def"] = {"conditions": {CONDITION.USER_CONTAINER_NUMBER: "<2"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)
        options["handler_def"] = {"conditions": {CONDITION.USER_CONTAINER_NUMBER: ">0"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)

        # Condition is false
        options["handler_def"] = {"conditions": {CONDITION.USER_CONTAINER_NUMBER: "!=1"}}
        r = uhandler.check_condition(options)
        self.assertFalse(r)
        options["handler_def"] = {"conditions": {CONDITION.USER_CONTAINER_NUMBER: ">2"}}
        r = uhandler.check_condition(options)
        self.assertFalse(r)
        options["handler_def"] = {"conditions": {CONDITION.USER_CONTAINER_NUMBER: "<1"}}
        r = uhandler.check_condition(options)
        self.assertFalse(r)

        delete_container_by_serial(container_serial)

    def test_27_token_has_owner(self):
        token = init_token({"type": "hotp", "genkey": True})

        # event handler
        uhandler = BaseEventHandler()

        # Prepare a fake request
        all_data = {"serial": token.get_serial()}
        resp_data = """{"result": {"value": false}}"""
        options = self.setup_request(all_data=all_data, resp_data=resp_data)

        # Token has no owner
        options["handler_def"] = {"conditions": {CONDITION.TOKEN_HAS_OWNER: "False"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)
        options["handler_def"] = {"conditions": {CONDITION.TOKEN_HAS_OWNER: "True"}}
        r = uhandler.check_condition(options)
        self.assertFalse(r)

        # Token has owner
        self.setUp_user_realms()
        user = User("hans", self.realm1)
        token.add_user(user)
        options["handler_def"] = {"conditions": {CONDITION.TOKEN_HAS_OWNER: "False"}}
        r = uhandler.check_condition(options)
        self.assertFalse(r)
        options["handler_def"] = {"conditions": {CONDITION.TOKEN_HAS_OWNER: "True"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)

        token.delete_token()

    def test_28_token_is_orphaned(self):
        token = init_token({"type": "hotp", "genkey": True})

        # event handler
        uhandler = BaseEventHandler()

        # Prepare a fake request
        all_data = {"serial": token.get_serial()}
        resp_data = """{"result": {"value": false}}"""
        options = self.setup_request(all_data=all_data, resp_data=resp_data)

        # Token is not orphaned
        options["handler_def"] = {"conditions": {CONDITION.TOKEN_IS_ORPHANED: "False"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)
        options["handler_def"] = {"conditions": {CONDITION.TOKEN_IS_ORPHANED: "True"}}
        r = uhandler.check_condition(options)
        self.assertFalse(r)

        # Token is orphaned
        self.setUp_user_realms()
        TokenOwner(token_id=token.token.id, user_id="123", resolver=self.resolvername1, realmname=self.realm1).save()
        options["handler_def"] = {"conditions": {CONDITION.TOKEN_IS_ORPHANED: "False"}}
        r = uhandler.check_condition(options)
        self.assertFalse(r)
        options["handler_def"] = {"conditions": {CONDITION.TOKEN_IS_ORPHANED: "True"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)

        token.delete_token()

    def test_29_check_condition_sets_context(self):
        self.setUp_user_realms()
        user = User("hans", self.realm1)
        container_serial = init_container({"type": "generic"})["container_serial"]
        options = self.setup_request(all_data={"serial": "SPASS01", "container_serial": container_serial}, user=user,
                                     handler_def={"conditions": {}})

        event_handler = BaseEventHandler()
        self.assertTrue(event_handler.check_condition(options))
        self.assertIn("context", options)
        context = options["context"]
        self.assertListEqual(["SPASS01"], context.token_serials)
        self.assertEqual(user, context.user)
        self.assertEqual(container_serial, context.container.serial)

        delete_container_by_serial(container_serial)

    def test_30_user_info_condition(self):
        self.setUp_user_realms()
        serial = "pw01"
        user = User("cornelius", "realm1")
        remove_token(user=user)
        tok = init_token({"serial": serial,
                          "type": "pw", "otppin": "test",
                          "otpkey": "secret"},
                         user=user)
        self.assertEqual(tok.type, "pw")
        uhandler = BaseEventHandler()
        req_data = {'user': "cornelius@realm1", "pass": "secret"}
        resp_data = """{"result": {"value": true}}"""
        options = self.setup_request(req_data=req_data, all_data=req_data, user=user, resp_data=resp_data)

        # Verify the user info is what we expect from the passwd resolver
        info = user.info
        self.assertEqual("Cornelius", info.get("givenname"))
        self.assertEqual("user@localhost.localdomain", info.get("email"))

        # Test string equality: givenname matches
        options["handler_def"] = {"conditions": {CONDITION.USER_INFO: "givenname == Cornelius"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)

        # Test string equality: givenname does not match
        options["handler_def"] = {"conditions": {CONDITION.USER_INFO: "givenname == NotCornelius"}}
        r = uhandler.check_condition(options)
        self.assertFalse(r)

        # Test email string equality
        options["handler_def"] = {"conditions": {CONDITION.USER_INFO: "email == user@localhost.localdomain"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)

        # Test email string inequality
        options["handler_def"] = {"conditions": {CONDITION.USER_INFO: "email == other@example.com"}}
        r = uhandler.check_condition(options)
        self.assertFalse(r)

        # Test non-existent key returns False
        options["handler_def"] = {"conditions": {CONDITION.USER_INFO: "nonexistent == somevalue"}}
        r = uhandler.check_condition(options)
        self.assertFalse(r)

        # Test numeric comparison with userid (1000 for cornelius)
        options["handler_def"] = {"conditions": {CONDITION.USER_INFO: "userid < 1001"}}
        r = uhandler.check_condition(options)
        self.assertTrue(r)

        options["handler_def"] = {"conditions": {CONDITION.USER_INFO: "userid > 1001"}}
        r = uhandler.check_condition(options)
        self.assertFalse(r)

        # Test {now} replacement and time offset in user info condition.
        # We mock get_specific_info to return a date value and verify that
        # {now} is correctly replaced and compared.
        future_date = (datetime.now(tzlocal()) + timedelta(days=10)).strftime(DATE_FORMAT)
        past_date = (datetime.now(tzlocal()) - timedelta(days=10)).strftime(DATE_FORMAT)

        # A user info field set to a future date should be > {now}
        with mock.patch.object(user, 'get_specific_info', return_value={"expiration": future_date}):
            options["handler_def"] = {"conditions": {CONDITION.USER_INFO: "expiration > {now}"}}
            r = uhandler.check_condition(options)
            self.assertTrue(r)

        # A user info field set to a past date should be < {now}
        with mock.patch.object(user, 'get_specific_info', return_value={"expiration": past_date}):
            options["handler_def"] = {"conditions": {CONDITION.USER_INFO: "expiration < {now}"}}
            r = uhandler.check_condition(options)
            self.assertTrue(r)

        # Test {now} with a time offset: past_date should be < {now}-5d (now minus 5 days)
        # past_date is 10 days ago, {now}-5d is 5 days ago, so past_date < {now}-5d
        with mock.patch.object(user, 'get_specific_info', return_value={"expiration": past_date}):
            options["handler_def"] = {"conditions": {CONDITION.USER_INFO: "expiration < {now}-5d"}}
            r = uhandler.check_condition(options)
            self.assertTrue(r)

        # future_date should NOT be < {now}+5d ... actually future_date is +10d, {now}+5d is +5d
        # so future_date > {now}+5d should be True
        with mock.patch.object(user, 'get_specific_info', return_value={"expiration": future_date}):
            options["handler_def"] = {"conditions": {CONDITION.USER_INFO: "expiration > {now}+5d"}}
            r = uhandler.check_condition(options)
            self.assertTrue(r)

        # future_date (+10d) should NOT be > {now}+15d
        with mock.patch.object(user, 'get_specific_info', return_value={"expiration": future_date}):
            options["handler_def"] = {"conditions": {CONDITION.USER_INFO: "expiration > {now}+15d"}}
            r = uhandler.check_condition(options)
            self.assertFalse(r)

        remove_token(serial)

    def test_31_token_conditions_for_several_serials(self):
        hotp = init_token({"type": "hotp", "serial": "HOTP_SEVERAL", "genkey": True})
        init_token({"type": "totp", "serial": "TOTP_SEVERAL", "genkey": True})
        uhandler = BaseEventHandler()
        options = self.setup_request(all_data={"serial": "HOTP_SEVERAL,TOTP_SEVERAL"})

        options["handler_def"] = {"conditions": {}}
        self.assertTrue(uhandler.check_condition(options))
        self.assertListEqual(["HOTP_SEVERAL", "TOTP_SEVERAL"], options["context"].token_serials)

        options["handler_def"] = {"conditions": {CONDITION.TOKENTYPE: "totp"}}
        self.assertTrue(uhandler.check_condition(options))
        self.assertListEqual(["TOTP_SEVERAL"], options["context"].token_serials)

        options["handler_def"] = {"conditions": {CONDITION.TOKENTYPE: "spass"}}
        self.assertFalse(uhandler.check_condition(options))

        options["handler_def"] = {"conditions": {CONDITION.SERIAL: "^TOTP"}}
        self.assertTrue(uhandler.check_condition(options))
        self.assertListEqual(["TOTP_SEVERAL"], options["context"].token_serials)

        hotp.set_maxfail(1)
        hotp.inc_failcount()
        options["handler_def"] = {"conditions": {CONDITION.TOKEN_LOCKED: "True"}}
        self.assertTrue(uhandler.check_condition(options))
        self.assertListEqual(["HOTP_SEVERAL"], options["context"].token_serials)
        options["handler_def"] = {"conditions": {CONDITION.TOKEN_LOCKED: "False"}}
        self.assertTrue(uhandler.check_condition(options))
        self.assertListEqual(["TOTP_SEVERAL"], options["context"].token_serials)

        options["handler_def"] = {"conditions": {CONDITION.TOKEN_LOCKED: "True", CONDITION.TOKENTYPE: "totp"}}
        self.assertFalse(uhandler.check_condition(options))

        remove_token("HOTP_SEVERAL")
        remove_token("TOTP_SEVERAL")

    def test_32_token_is_in_container_keeps_container_of_request(self):
        # The container conditions check the container of the request, also with token_is_in_container
        token = init_token({"type": "hotp", "serial": "HOTP_IN_CONTAINER", "genkey": True})
        token_container = init_container({"type": "generic"})["container_serial"]
        request_container = init_container({"type": "smartphone"})["container_serial"]
        uhandler = BaseEventHandler()
        options = self.setup_request(all_data={"serial": token.get_serial(), "container_serial": request_container})

        # Token in another container than the one of the request
        add_token_to_container(token_container, token.get_serial())
        options["handler_def"] = {"conditions": {CONDITION.TOKEN_IS_IN_CONTAINER: "True",
                                                 CONDITION.CONTAINER_TYPE: "smartphone"}}
        self.assertTrue(uhandler.check_condition(options))
        self.assertEqual(request_container, options["context"].container.serial)
        options["handler_def"] = {"conditions": {CONDITION.TOKEN_IS_IN_CONTAINER: "True",
                                                 CONDITION.CONTAINER_TYPE: "generic"}}
        self.assertFalse(uhandler.check_condition(options))

        # Token in no container: the container conditions still check the container of the request
        delete_container_by_serial(token_container)
        options["handler_def"] = {"conditions": {CONDITION.TOKEN_IS_IN_CONTAINER: "False",
                                                 CONDITION.CONTAINER_TYPE: "generic"}}
        self.assertFalse(uhandler.check_condition(options))
        options["handler_def"] = {"conditions": {CONDITION.TOKEN_IS_IN_CONTAINER: "False",
                                                 CONDITION.CONTAINER_TYPE: "smartphone"}}
        self.assertTrue(uhandler.check_condition(options))

        delete_container_by_serial(request_container)
        remove_token(token.get_serial())


class CounterEventTestCase(MyTestCase):

    def test_01_event_counter(self):
        g = FakeFlaskG()
        audit_object = FakeAudit()
        g.logged_in_user = {"username": "admin",
                            "role": "admin",
                            "realm": ""}
        g.audit_object = audit_object
        builder = EnvironBuilder(method='POST',
                                 data={'serial': "SPASS01"},
                                 headers={})
        env = builder.get_environ()
        # Set the remote address so that we can filter for it
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.User = User()
        resp = Response()
        resp.data = """{"result": {"value": true}}"""

        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options": {"counter_name": "hallo_counter"}}}

        t_handler = CounterEventHandler()
        res = t_handler.do("increase_counter", options=options)
        self.assertTrue(res)

        res = t_handler.do("increase_counter", options=options)
        self.assertTrue(res)

        counter = EventCounter.query.filter_by(counter_name="hallo_counter").first()
        self.assertEqual(counter.counter_value, 2)

        if 'decrease_counter' in t_handler.actions:
            t_handler.do("decrease_counter", options=options)
            t_handler.do("decrease_counter", options=options)
            t_handler.do("decrease_counter", options=options)
            counter = EventCounter.query.filter_by(counter_name="hallo_counter").first()
            self.assertEqual(counter.counter_value, 0)
            options['handler_def']['options']['allow_negative_values'] = True
            t_handler.do("decrease_counter", options=options)
            counter = EventCounter.query.filter_by(counter_name="hallo_counter").first()
            self.assertEqual(counter.counter_value, -1)
            t_handler.do("reset_counter", options=options)
            counter = EventCounter.query.filter_by(counter_name="hallo_counter").first()
            self.assertEqual(counter.counter_value, 0)


class ScriptEventTestCase(MyTestCase):

    def test_00_instantiate(self):
        # Default script directory path. Should be unavailable
        del self.app.config['PI_SCRIPT_HANDLER_DIRECTORY']
        sh = ScriptEventHandler()
        with self.assertRaises(ConfigAdminError):
            _actions = sh.actions

    def test_01_runscript(self):
        g = FakeFlaskG()
        audit_object = FakeAudit()
        audit_object.audit_data["serial"] = "SPASS01"

        g.logged_in_user = {"username": "admin",
                            "role": "admin",
                            "realm": ""}
        g.audit_object = audit_object

        builder = EnvironBuilder(method='POST',
                                 data={'serial': "SPASS01"},
                                 headers={})

        env = builder.get_environ()
        # Set the remote address so that we can filter for it
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {"serial": "SPASS01", "type": "spass"}
        req.User = User()
        resp = Response()
        resp.data = """{"result": {"value": true}}"""

        options = {
            "g": g,
            "request": req,
            "response": resp,
            "handler_def": {
                "options": {
                    "user": "1",
                    "realm": "1",
                    "serial": "1",
                    "logged_in_user": "1",
                    "logged_in_role": "1"}
            }
        }

        script_name = "ls.sh"
        d = os.getcwd()
        d = f"{d!s}/tests/testdata/scripts/"
        self.app.config['PI_SCRIPT_HANDLER_DIRECTORY'] = d
        t_handler = ScriptEventHandler()
        res = t_handler.do(script_name, options=options)
        self.assertTrue(res)

    def test_02_failscript(self):
        g = FakeFlaskG()
        audit_object = FakeAudit()
        audit_object.audit_data["serial"] = "SPASS01"

        g.logged_in_user = {"username": "admin",
                            "role": "admin",
                            "realm": ""}
        g.audit_object = audit_object

        builder = EnvironBuilder(method='POST',
                                 data={'serial': "SPASS01"},
                                 headers={})

        env = builder.get_environ()
        # Set the remote address so that we can filter for it
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {"serial": "SPASS01", "type": "spass"}
        req.User = User()
        resp = Response()
        resp.data = """{"result": {"value": true}}"""

        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {
                       "options": {
                           "background": SCRIPT_WAIT,
                           "raise_error": True,
                           "realm": "1",
                           "serial": "1",
                           "logged_in_user": "1",
                           "logged_in_role": "1"}
                   }
                   }

        script_name = "fail.sh"
        d = os.getcwd()
        d = f"{d!s}/tests/testdata/scripts/"
        self.app.config['PI_SCRIPT_HANDLER_DIRECTORY'] = d
        t_handler = ScriptEventHandler()
        self.assertRaises(Exception, t_handler.do, script_name, options=options)

    def test_03_sync_to_db(self):
        g = FakeFlaskG()
        g.logged_in_user = {"username": "admin",
                            "role": "admin",
                            "realm": ""}

        builder = EnvironBuilder(method='POST',
                                 data={'serial': "SPASS01"},
                                 headers={})

        req = Request(builder.get_environ())
        req.all_data = {"serial": "SPASS01", "type": "spass"}
        req.User = User()
        resp = Response()
        resp.data = """{"result": {"value": true}}"""

        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {
                       "options": {
                           "user": "1",
                           "realm": "1",
                           "serial": "1",
                           "logged_in_user": "1",
                           "logged_in_role": "1"}
                   }
                   }

        script_name = "ls.sh"
        d = os.getcwd()
        d = f"{d!s}/tests/testdata/scripts/"
        self.app.config['PI_SCRIPT_HANDLER_DIRECTORY'] = d
        t_handler = ScriptEventHandler()
        # first check that the db session is not synced by default
        with mock.patch('privacyidea.lib.eventhandler.scripthandler.db') as mdb:
            res = t_handler.do(script_name, options=options)
            mdb.session.commit.assert_not_called()
        self.assertTrue(res)
        # now set the parameter to sync the db session before running the script
        options['handler_def']['options']['sync_to_database'] = "1"
        with mock.patch('privacyidea.lib.eventhandler.scripthandler.db') as mdb:
            res = t_handler.do(script_name, options=options)
            mdb.session.commit.assert_called_with()
        self.assertTrue(res)
        # and now with the parameter explicitly disabled
        options['handler_def']['options']['sync_to_database'] = "0"
        with mock.patch('privacyidea.lib.eventhandler.scripthandler.db') as mdb:
            res = t_handler.do(script_name, options=options)
            mdb.session.commit.assert_not_called()
        self.assertTrue(res)


class FederationEventTestCase(MyTestCase):

    def test_00_static_actions(self):
        from privacyidea.lib.eventhandler.federationhandler import ACTION_TYPE
        actions = FederationEventHandler().actions
        self.assertTrue(ACTION_TYPE.FORWARD in actions)

    @responses.activate
    def test_01_forward(self):
        # setup realms
        self.setUp_user_realms()
        self.setUp_user_realm2()

        g = FakeFlaskG()
        audit_object = FakeAudit()
        g.audit_object = audit_object

        # An authentication request for user root with a password, which does
        #  not exist on the local privacyIDEA system
        builder = EnvironBuilder(method='POST',
                                 data={'user': "root", "pass": "lakjsiqdf"},
                                 headers={})
        env = builder.get_environ()
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {'user': "root", "pass": "lakjsiqdf"}
        req.path = "/validate/check"
        resp = Response()
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options":
                                       {"realm": "xyz",
                                        "resolver": "resoremote",
                                        "forward_client_ip": True,
                                        "privacyIDEA": "remotePI"}
                                   }
                   }
        f_handler = FederationEventHandler()
        from privacyidea.lib.eventhandler.federationhandler import ACTION_TYPE
        from privacyidea.lib.privacyideaserver import add_privacyideaserver
        responses.add(responses.POST, "https://remote/validate/check",
                      body="""{
                        "jsonrpc": "2.0",
                        "detail": {},
                        "version": "privacyIDEA 2.20.dev2",
                        "result": {
                          "status": true,
                          "value": true},
                        "time": 1503561105.028947,
                        "id": 1
                        }""",
                      content_type="application/json",
                      )
        add_privacyideaserver("remotePI", url="https://remote", tls=False)
        res = f_handler.do(ACTION_TYPE.FORWARD, options=options)
        self.assertTrue(res)
        response = options.get("response").json
        self.assertEqual(response.get("detail").get("origin"),
                         "https://remote/validate/check")

        # The same with a GET Request
        builder = EnvironBuilder(method='GET',
                                 data={'user': "root", "pass": "lakjsiqdf"},
                                 headers={})
        env = builder.get_environ()
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {'user': "root", "pass": "lakjsiqdf"}
        req.path = "/validate/check"
        resp = Response()
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options":
                                       {"realm": "xyz",
                                        "forward_client_ip": True,
                                        "privacyIDEA": "remotePI"}
                                   }
                   }
        responses.add(responses.GET, "https://remote/validate/check",
                      body="""{
                                "jsonrpc": "2.0",
                                "detail": {},
                                "version": "privacyIDEA 2.20.dev2",
                                "result": {
                                  "status": true,
                                  "value": true},
                                "time": 1503561105.028947,
                                "id": 1
                                }""",
                      content_type="application/json",
                      )
        add_privacyideaserver("remotePI", url="https://remote", tls=False)
        res = f_handler.do(ACTION_TYPE.FORWARD, options=options)
        self.assertTrue(res)
        response = options.get("response").json
        self.assertEqual(response.get("detail").get("origin"),
                         "https://remote/validate/check")

        # The same with a DELETE Request
        builder = EnvironBuilder(method='DELETE',
                                 headers={})
        env = builder.get_environ()
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {}
        req.path = "/token/serial"
        resp = Response()
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options":
                                       {"realm": "xyz",
                                        "forward_client_ip": True,
                                        "privacyIDEA": "remotePI"}
                                   }
                   }
        responses.add(responses.DELETE, "https://remote/token/serial",
                      body="""{
                                        "jsonrpc": "2.0",
                                        "detail": {},
                                        "version": "privacyIDEA 2.20.dev2",
                                        "result": {
                                          "status": true,
                                          "value": true},
                                        "time": 1503561105.028947,
                                        "id": 1
                                        }""",
                      content_type="application/json",
                      )
        add_privacyideaserver("remotePI", url="https://remote", tls=False)
        res = f_handler.do(ACTION_TYPE.FORWARD, options=options)
        self.assertTrue(res)
        response = options.get("response").json
        self.assertEqual(response.get("detail").get("origin"),
                         "https://remote/token/serial")

        # The same with an unsupported Request method
        builder = EnvironBuilder(method='PUT',
                                 data={'user': "root", "pass": "lakjsiqdf"},
                                 headers={})
        env = builder.get_environ()
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {'user': "root", "pass": "lakjsiqdf"}
        req.path = "/token"
        resp = Response()
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options":
                                       {"realm": "xyz",
                                        "forward_client_ip": True,
                                        "privacyIDEA": "remotePI"}
                                   }
                   }
        responses.add(responses.PUT, "https://remote/token",
                      body="""{
                                        "jsonrpc": "2.0",
                                        "detail": {},
                                        "version": "privacyIDEA 2.20.dev2",
                                        "result": {
                                          "status": true,
                                          "value": true},
                                        "time": 1503561105.028947,
                                        "id": 1
                                        }""",
                      content_type="application/json",
                      )
        add_privacyideaserver("remotePI", url="https://remote", tls=False)
        res = f_handler.do(ACTION_TYPE.FORWARD, options=options)
        self.assertFalse(res)
        self.assertIn("is not supported", f_handler.run_details)
        # No Response data, since this method is not supported
        self.assertEqual(options.get("response").data, b"")

    @responses.activate
    def test_02_forward_admin_request(self):
        # setup realms
        self.setUp_user_realms()
        self.setUp_user_realm2()

        g = FakeFlaskG()
        audit_object = FakeAudit()
        g.audit_object = audit_object

        # A token init request
        builder = EnvironBuilder(method='POST',
                                 data={"genkey": "1", "type": "totp"},
                                 headers=[("Authorization", "myAuthToken")])
        env = builder.get_environ()
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {"genkey": "1", "type": "totp"}
        req.path = "/token/init"
        resp = Response()
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options": {
                       "forward_authorization_token": True,
                       "privacyIDEA": "remotePI"}
                   }
                   }
        f_handler = FederationEventHandler()
        from privacyidea.lib.eventhandler.federationhandler import ACTION_TYPE
        from privacyidea.lib.privacyideaserver import add_privacyideaserver
        responses.add(responses.POST, "https://remote/token/init",
                      body="""{"jsonrpc": "2.0",
                               "detail": {"googleurl":
                                              {"value": "otpauth://totp/TOTP0019C11A?secret=5IUZZICQQI7CFA6VZA4HO6L52RA4ZIVC&period=30&digits=6&issuer=privacyIDEA",
                                               "description": "URL for google Authenticator",
                                               "img": "data:image/png;base64,YII="},
                               "threadid": 140161650956032},
                               "versionnumber": "2.20.1",
                               "version": "privacyIDEA 2.20.1",
                               "result": {"status": true,
                                          "value": true},
                               "time": 1510135880.189272,
                               "id": 1}""",
                      content_type="application/json",
                      )
        add_privacyideaserver("remotePI", url="https://remote", tls=False)
        res = f_handler.do(ACTION_TYPE.FORWARD, options=options)
        self.assertTrue(res)
        response = options.get("response").json
        self.assertEqual(response.get("detail").get("origin"),
                         "https://remote/token/init")


class RequestManglerTestCase(MyTestCase):

    def test_01_delete_request_parameter(self):
        actions = RequestManglerEventHandler().actions
        self.assertTrue("delete" in actions, actions)
        self.assertTrue("set" in actions, actions)

        pos = RequestManglerEventHandler().allowed_positions
        self.assertEqual(set(pos), {"post", "pre"})

        g = FakeFlaskG()
        builder = EnvironBuilder(method='POST',
                                 data={'serial': "SPASS01"},
                                 headers={})
        env = builder.get_environ()
        # Set the remote address so that we can filter for it
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {"serial": "SPASS01", "type": "spass", "deleteme": "topsecret"}
        resp = Response()

        # Request
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options":
                                       {"parameter": "deleteme"}
                                   }
                   }
        r_handler = RequestManglerEventHandler()
        res = r_handler.do("delete", options=options)
        self.assertNotIn("deleteme", req.all_data)
        self.assertTrue(res)

        # Delete a non-existing value
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options":
                                       {"parameter": "doesnotexist"}
                                   }
                   }
        r_handler = RequestManglerEventHandler()
        res = r_handler.do("delete", options=options)
        self.assertNotIn("doesnotexist", req.all_data)
        self.assertTrue(res)

    def test_02_set_parameter(self):
        g = FakeFlaskG()
        builder = EnvironBuilder(method='POST',
                                 data={'serial': "SPASS01"},
                                 headers={})
        env = builder.get_environ()
        # Set the remote address so that we can filter for it
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {"serial": "SPASS01", "type": "spass"}
        resp = Response()

        # simple add a parameter with a fixed value
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options":
                                       {"parameter": "newone",
                                        "value": "simpleadd"}
                                   }
                   }
        r_handler = RequestManglerEventHandler()
        res = r_handler.do("set", options=options)
        self.assertTrue(res)
        self.assertEqual("simpleadd", req.all_data.get("newone"))

        # overwrite an existing parameter with a fixed value
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options":
                                       {"parameter": "serial",
                                        "value": "FUN007"}
                                   }
                   }
        r_handler = RequestManglerEventHandler()
        res = r_handler.do("set", options=options)
        self.assertTrue(res)
        self.assertEqual("FUN007", req.all_data.get("serial"))

        # Change a parameter with the part of another parameter
        req.all_data = {"user": "givenname.surname@company.com",
                        "realm": ""}

        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options":
                                       {"parameter": "realm",
                                        "value": "{0}",
                                        "match_parameter": "user",
                                        "match_pattern": ".*@(.*)"}
                                   }
                   }
        r_handler = RequestManglerEventHandler()
        res = r_handler.do("set", options=options)
        self.assertTrue(res)
        self.assertEqual("company.com", req.all_data.get("realm"))
        self.assertEqual("givenname.surname@company.com", req.all_data.get("user"))

        # Only match the complete value, not a subvalue
        req.all_data = {"user": "givenname.surname@company.company",
                        "realm": ""}
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options":
                                       {"parameter": "realm",
                                        "value": "newrealm",
                                        "match_parameter": "user",
                                        "match_pattern": ".*@company.com"}
                                   }
                   }
        r_handler = RequestManglerEventHandler()
        res = r_handler.do("set", options=options)
        self.assertTrue(res)
        # The realm is not changed!
        self.assertEqual("", req.all_data.get("realm"))

        # Now we change the parameter itself.
        # Change company.com of a user to newcompany.com
        req.all_data = {"user": "givenname.surname@company.com"}

        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options":
                                       {"parameter": "user",
                                        "value": "{0}@newcompany.com",
                                        "match_parameter": "user",
                                        "match_pattern": "(.*)@company.com"}
                                   }
                   }
        r_handler = RequestManglerEventHandler()
        res = r_handler.do("set", options=options)
        self.assertTrue(res)
        # todo this is pointless, req.all_data.get("user") is not used anywhere, but req.User...
        self.assertEqual("givenname.surname@newcompany.com", req.all_data.get("user"))

        # The request does not contain the match_parameter, thus the
        # parameter in question will not be modified
        req.all_data = {"user": "givenname.surname@company.com"}
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options":
                                       {"parameter": "user",
                                        "value": "{0}@newcompany.com",
                                        "match_parameter": "username",
                                        "match_pattern": "(.*)@company.com"}
                                   }
                   }
        r_handler = RequestManglerEventHandler()
        res = r_handler.do("set", options=options)
        self.assertTrue(res)
        # The name is still the old one - since there was nothing to match
        self.assertEqual("givenname.surname@company.com", req.all_data.get("user"))

        # Do some nasty replacing, that will not work out
        # We require two tags, but only have one!
        req.all_data = {"user": "givenname.surname@company.com"}

        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options":
                                       {"parameter": "user",
                                        "value": "{1} <{0}@newcompany.com>",
                                        "match_parameter": "user",
                                        "match_pattern": "(.*)@company.com"}
                                   }
                   }
        r_handler = RequestManglerEventHandler()
        res = r_handler.do("set", options=options)
        self.assertFalse(res)
        self.assertIn("names more groups than the match pattern has", r_handler.run_details)
        # The user was not modified, since the number of tags did not match
        self.assertEqual("givenname.surname@company.com", req.all_data.get("user"))

    def test_03_reset_user(self):
        """
        If a param concerning the user is mangled and reset_user is enabled, the user that is appended to the request
        is reset.
        """
        g = FakeFlaskG()
        builder = EnvironBuilder(method='POST',
                                 data={'serial': "SPASS01"},
                                 headers={})
        env = builder.get_environ()
        # Set the remote address so that we can filter for it
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.User = User("cornelius", self.realm1)
        req.all_data = {"serial": "SPASS01", "type": "spass", "user": "cornelius", "realm": self.realm1}
        resp = Response()

        options = {
            "g": g,
            "request": req,
            "response": resp,
            "handler_def":
                {
                    "options":
                        {
                            "parameter": "user",
                            "match_parameter": "user",
                            "value": "hans",
                            "match_pattern": "cornelius",
                            "reset_user": True
                        }
                }
        }
        r_handler = RequestManglerEventHandler()
        res = r_handler.do("set", options=options)
        self.assertTrue(res)
        self.assertTrue(hasattr(req, "User"))
        self.assertEqual(req.User.login, "hans")
        self.assertEqual(req.User.realm, self.realm1)

    def test_04_reset_user_disabled(self):
        """
        If a param concerning the user is mangled and reset_user is enabled, the user that is appended to the request
        is reset.
        """
        g = FakeFlaskG()
        builder = EnvironBuilder(method='POST',
                                 data={'serial': "SPASS01"},
                                 headers={})
        env = builder.get_environ()
        # Set the remote address so that we can filter for it
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.User = User("cornelius", self.realm1)
        req.all_data = {"serial": "SPASS01", "type": "spass", "user": "cornelius", "realm": self.realm1}
        resp = Response()

        options = {
            "g": g,
            "request": req,
            "response": resp,
            "handler_def":
                {
                    "options":
                        {
                            "parameter": "user",
                            "match_parameter": "user",
                            "value": "hans",
                            "match_pattern": "cornelius",
                            "reset_user": "False"
                        }
                }
        }
        r_handler = RequestManglerEventHandler()
        res = r_handler.do("set", options=options)
        self.assertTrue(res)
        self.assertTrue(hasattr(req, "User"))
        self.assertEqual(req.User.login, "cornelius")
        self.assertEqual(req.User.realm, self.realm1)

    @staticmethod
    def _set(request_data: dict, handler_options: dict) -> Request:
        """Run the set action on a request carrying *request_data* and return the request."""
        req = Request(EnvironBuilder(method='POST').get_environ())
        req.User = User()
        req.all_data = dict(request_data)
        options = {"g": FakeFlaskG(), "request": req, "response": Response(),
                   "handler_def": {"options": handler_options}}
        RequestManglerEventHandler().do("set", options=options)
        return req

    def test_05_reset_user_with_a_fixed_value(self):
        # Setting a user parameter to a fixed value resets the user just like a value built from a match.
        self.setUp_user_realms()
        self.setUp_user_realm2()
        req = self._set({"user": "cornelius", "realm": self.realm1},
                        {"parameter": "realm", "value": self.realm2, "reset_user": True})
        self.assertEqual(self.realm2, req.all_data["realm"])
        self.assertEqual(User("cornelius", self.realm2), req.User)

    def test_06_reset_user_reads_the_parameters_like_a_request(self):
        self.setUp_user_realms()
        self.setUp_user_realm2()
        # A login name with the name of a realm is split.
        req = self._set({"user": "hans"},
                        {"parameter": "user", "value": f"cornelius@{self.realm2}", "reset_user": True})
        self.assertEqual(User("cornelius", self.realm2), req.User)
        # The realm parameter takes precedence over the realm in the login name.
        req = self._set({"user": "hans", "realm": self.realm1},
                        {"parameter": "user", "value": f"cornelius@{self.realm2}", "reset_user": True})
        self.assertEqual(User("cornelius", self.realm1), req.User)
        # Without any realm, the user is looked up in the default realm.
        req = self._set({"user": "hans"}, {"parameter": "user", "value": "cornelius", "reset_user": True})
        self.assertEqual(User("cornelius", get_default_realm()), req.User)
        # /auth names the user in the username parameter.
        req = self._set({"username": "hans", "realm": self.realm2},
                        {"parameter": "username", "value": "cornelius", "reset_user": True})
        self.assertEqual(User("cornelius", self.realm2), req.User)

    def test_07_reset_user_ignores_the_realm_the_server_filled_in(self):
        self.setUp_user_realms()
        self.setUp_user_realm2()
        # As on /validate/check: the client sent no realm, the server filled in the realm of the original login name
        g = FakeFlaskG()
        g.request_data = {"user": "hans"}
        req = Request(EnvironBuilder(method="POST").get_environ())
        req.User = User("hans", self.realm1)
        req.all_data = {"user": "hans", "realm": self.realm1}
        RequestManglerEventHandler().do("set", options={
            "g": g, "request": req, "response": Response(),
            "handler_def": {"options": {"parameter": "user", "value": f"cornelius@{self.realm2}",
                                        "reset_user": True}}})
        self.assertEqual(User("cornelius", self.realm2), req.User)
        # A realm the client sent takes precedence
        g.request_data = {"user": "hans", "realm": self.realm1}
        req.all_data = {"user": "hans", "realm": self.realm1}
        RequestManglerEventHandler().do("set", options={
            "g": g, "request": req, "response": Response(),
            "handler_def": {"options": {"parameter": "user", "value": f"cornelius@{self.realm2}",
                                        "reset_user": True}}})
        self.assertEqual(User("cornelius", self.realm1), req.User)


class ResponseManglerTestCase(MyTestCase):

    def test_01_delete_response(self):
        actions = ResponseManglerEventHandler().actions
        self.assertTrue("delete" in actions, actions)
        self.assertTrue("set" in actions, actions)

        pos = ResponseManglerEventHandler().allowed_positions
        self.assertEqual(set(pos), {"post"})

        g = FakeFlaskG()
        builder = EnvironBuilder(method='POST',
                                 data={'serial': "SPASS01"},
                                 headers={})
        env = builder.get_environ()
        # Set the remote address so that we can filter for it
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {"serial": "SPASS01", "type": "spass"}
        resp = Response(mimetype='application/json')

        # delete JSON pointer with two components
        resp.data = """{"result": {"value": true}, "detail": {"message": "Du", "error": 1}}"""
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options":
                                       {"JSON pointer": "/detail/message"}
                                   }
                   }
        r_handler = ResponseManglerEventHandler()
        res = r_handler.do("delete", options=options)
        self.assertTrue(res)
        self.assertEqual(resp.json["detail"]["error"], 1)
        self.assertNotIn("message", resp.json["detail"])

        # delete JSON pointer with one component
        resp.data = """{"result": {"value": true}, "detail": {"message": "Du", "error": 1}}"""
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options":
                                       {"JSON pointer": "/result"}
                                   }
                   }
        r_handler = ResponseManglerEventHandler()
        res = r_handler.do("delete", options=options)
        self.assertTrue(res)
        self.assertIn("message", resp.json["detail"])
        self.assertNotIn("result", resp.json)

        # delete JSON pointer with three components
        resp.data = """{"result": {"value": true}, "detail": {"data": {"Du": "Da"}, "error": 1}}"""
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options":
                                       {"JSON pointer": "/detail/data/Du"}
                                   }
                   }
        r_handler = ResponseManglerEventHandler()
        res = r_handler.do("delete", options=options)
        self.assertTrue(res)
        self.assertIn("error", resp.json["detail"])
        self.assertNotIn("Du", resp.json["detail"]["data"])

        # JSON pointer with more than 3 components not supported
        resp.data = """{"result": {"value": true},
                        "detail": {"message": {"comp1": {"comp2": "test"}}, "error": 1}}"""
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options":
                                       {"JSON pointer": "/detail/message/comp1/comp2"}
                                   }
                   }
        r_handler = ResponseManglerEventHandler()
        res = r_handler.do("delete", options=options)
        self.assertFalse(res)
        self.assertIn("is not supported", r_handler.run_details)
        self.assertIn("comp2", resp.json["detail"]["message"]["comp1"])
        self.assertIn("result", resp.json)

        # Invalid JSON pointer will cause a log warning but will not change the response
        resp.data = """{"result": {"value": true}, "detail": {"message": "Du", "error": 1}}"""
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options":
                                       {"JSON pointer": "/notexist"}
                                   }
                   }
        r_handler = ResponseManglerEventHandler()
        res = r_handler.do("delete", options=options)
        self.assertTrue(res)
        self.assertIn("message", resp.json["detail"])
        self.assertIn("result", resp.json)

        # What happens if we have a non-json response, like in GET /token?outform=csv
        # Nothing is changed!
        csv = b"""column1, column2, column3
        column1, column2, column3
        """
        resp.data = csv
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options":
                                       {"JSON pointer": "/notexist"}
                                   }
                   }
        r_handler = ResponseManglerEventHandler()
        res = r_handler.do("delete", options=options)
        self.assertTrue(res)
        self.assertEqual(resp.data, csv)

    def test_02_set_response(self):
        g = FakeFlaskG()
        builder = EnvironBuilder(method='POST',
                                 data={'serial': "SPASS01"},
                                 headers={})
        env = builder.get_environ()
        # Set the remote address so that we can filter for it
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {"serial": "SPASS01", "type": "spass"}
        resp = Response(mimetype='application/json')

        # add JSON pointer with one component
        resp.data = """{"result": {"value": true}, "detail": {"message": "Du", "error": 1}}"""
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options":
                                       {"JSON pointer": "/something",
                                        "value": "special",
                                        "type": "string"}
                                   }
                   }
        r_handler = ResponseManglerEventHandler()
        res = r_handler.do("set", options=options)
        self.assertTrue(res)
        self.assertEqual(resp.json["something"], "special")

        # add JSON pointer with two components
        resp.data = """{"result": {"value": true}, "detail": {"message": "Du", "error": 1}}"""
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options":
                                       {"JSON pointer": "/detail/something",
                                        "value": "special",
                                        "type": "string"}
                                   }
                   }
        r_handler = ResponseManglerEventHandler()
        res = r_handler.do("set", options=options)
        self.assertTrue(res)
        self.assertEqual(resp.json["detail"]["something"], "special")

        # change JSON pointer with two components
        resp.data = """{"result": {"value": true}, "detail": {"message": "Du", "error": 1}}"""
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options":
                                       {"JSON pointer": "/detail/message",
                                        "value": "special",
                                        "type": "string"}
                                   }
                   }
        r_handler = ResponseManglerEventHandler()
        res = r_handler.do("set", options=options)
        self.assertTrue(res)
        self.assertEqual(resp.json["detail"]["message"], "special")

        # add the components, that do not yet exist
        resp.data = """{"result": {"value": true}, "detail": {"message": "Du", "error": 1}}"""
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options":
                                       {"JSON pointer": "/comp1/comp2/comp3",
                                        "value": "1",
                                        "type": "bool"}
                                   }
                   }
        r_handler = ResponseManglerEventHandler()
        res = r_handler.do("set", options=options)
        self.assertTrue(res)
        self.assertEqual(resp.json["comp1"]["comp2"]["comp3"], True)

        # JSON pointer with more than 3 components not supported
        resp.data = """{"result": {"value": true}, "detail": {"message": "Du", "error": 1}}"""
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options":
                                       {"JSON pointer": "/comp1/comp2/comp3/comp4",
                                        "value": "1",
                                        "type": "integer"}
                                   }
                   }
        r_handler = ResponseManglerEventHandler()
        res = r_handler.do("set", options=options)
        self.assertFalse(res)
        self.assertIn("is not supported", r_handler.run_details)
        self.assertNotIn("comp1", resp.json)

        # Wrong type declaration
        resp.data = """{"result": {"value": true}, "detail": {"message": "Du", "error": 1}}"""
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options":
                                       {"JSON pointer": "/comp1/comp2",
                                        "value": "notint",
                                        "type": "integer"}
                                   }
                   }
        r_handler = ResponseManglerEventHandler()
        res = r_handler.do("set", options=options)
        # The value is set as it is configured, the audit entry of the handler records the failed conversion
        self.assertFalse(res)
        self.assertIn("can not be converted to integer", r_handler.run_details)
        self.assertEqual(resp.json["comp1"]["comp2"], "notint")


class ContainerEventTestCase(MyTestCase):

    @classmethod
    def register_smartphone(cls, smartphone):
        # Register smartphone
        server_url = "https://pi.com"
        scope = create_endpoint_url(server_url, "container/register/finalize")
        init_result = smartphone.init_registration(server_url, scope, registration_ttl=100, ssl_verify="True",
                                                   params={})
        smartphone.update_container_info(
            [TokenContainerInfoData(key="server_url", value=server_url, info_type=PI_INTERNAL)])
        mock_smph = MockSmartphone()
        params = mock_smph.register_finalize(init_result["nonce"],
                                             init_result["time_stamp"],
                                             scope,
                                             smartphone.serial)

        smartphone.finalize_registration(params)
        return mock_smph

    def setup_request(self, container_serial=None):
        g = FakeFlaskG()
        audit_object = FakeAudit()

        g.logged_in_user = {"username": "admin",
                            "role": "admin",
                            "realm": ""}
        g.audit_object = audit_object

        builder = EnvironBuilder(method='POST',
                                 headers={})

        env = builder.get_environ()
        # Set the remote address so that we can filter for it
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {}
        if container_serial:
            req.all_data = {"container_serial": container_serial}
        resp = Response()
        resp.data = """{"result": {"value": true}}"""
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options": {}}}

        return options

    def test_00_missing_container_serial(self):
        options = self.setup_request()
        c_handler = ContainerEventHandler()
        actions = c_handler.actions

        for action in actions:
            # All actions should fail if no container serial is provided
            if action == C_ACTION_TYPE.INIT:
                # except for creating a container
                continue
            res = c_handler.do(action, options=options)
            self.assertFalse(res)

    def test_01_init_container(self):
        # check actions
        actions = ContainerEventHandler().actions
        self.assertTrue("create" in actions, actions)

        # check positions
        pos = ContainerEventHandler().allowed_positions
        self.assertEqual(set(pos), {"post", "pre"}, pos)

        # Setup the request
        options = self.setup_request()
        self.setUp_user_realms()
        user_obj = User("cornelius", self.realm1)
        options['request'].User = user_obj
        options["handler_def"]["options"] = {"type": "smartphone", "user": False, "token": False}

        c_handler = ContainerEventHandler()

        # Init container only with type
        res = c_handler.do(C_ACTION_TYPE.INIT, options=options)
        self.assertTrue(res)
        # Check if the container was created
        containers = get_all_containers(ctype="smartphone")['containers']
        self.assertTrue(len(containers) == 1)

        # Init container with type and user
        options["handler_def"]["options"] = {"type": "yubikey", "user": True}
        res = c_handler.do(C_ACTION_TYPE.INIT, options=options)
        self.assertTrue(res)
        # Check if the container was created
        containers = get_all_containers(ctype="yubikey")['containers']
        self.assertTrue(len(containers) == 1)
        # Check if the user is set
        owners = containers[0].get_users()
        self.assertIn(user_obj, owners)
        containers[0].delete()

        # Init container with type and user, but no user is provided
        options['request'].User = None
        res = c_handler.do(C_ACTION_TYPE.INIT, options=options)
        self.assertTrue(res)
        # Check if the container was created
        containers = get_all_containers(ctype="yubikey")['containers']
        self.assertTrue(len(containers) == 1)
        # Check that no user is set
        owners = containers[0].get_users()
        self.assertEqual(0, len(owners))

        # Init container with type and token
        token_serial = "SPASS01"
        token = init_token({"serial": token_serial, "type": "spass"})
        options['request'].all_data['serial'] = token_serial
        options["handler_def"]["options"] = {"type": "generic", "token": True}
        res = c_handler.do(C_ACTION_TYPE.INIT, options=options)
        self.assertTrue(res)

        # Check if the container was created
        containers = get_all_containers(ctype="generic")['containers']
        self.assertTrue(len(containers) == 1)

        # Check if the token was assigned
        token_serials = [token.get_serial() for token in containers[0].get_tokens()]
        self.assertIn(token_serial, token_serials)

        # Check that user is not assigned
        owners = containers[0].get_users()
        self.assertNotIn(user_obj, owners)

        # Init container without type:
        options["handler_def"]["options"] = {}
        res = c_handler.do(C_ACTION_TYPE.INIT, options=options)
        self.assertFalse(res)

        # Check that no new container is created
        containers = get_all_containers()['containers']
        self.assertEqual(3, len(containers))

        # Clean up
        for container in containers:
            container.delete()
        token.delete_token()

        # Init container with tokens, but no token is provided
        options = self.setup_request()
        options["handler_def"]["options"] = {"type": "generic", "token": True}
        res = c_handler.do(C_ACTION_TYPE.INIT, options=options)
        self.assertTrue(res)
        # Check that container is created without tokens
        containers = get_all_containers()['containers']
        self.assertEqual(1, len(containers))
        self.assertEqual(0, len(containers[0].get_tokens()))

    def test_02_delete_container(self):
        # create container
        container_serial = init_container({"type": "generic"})["container_serial"]

        # Setup request
        options = self.setup_request(container_serial=container_serial)
        user_obj = User("cornelius", self.realm1)
        options['request'].User = user_obj

        c_handler = ContainerEventHandler()

        # Delete container
        res = c_handler.do(C_ACTION_TYPE.DELETE, options=options)
        self.assertTrue(res)

        # check that the container does not exist
        containers = get_all_containers(serial=container_serial)['containers']
        self.assertTrue(len(containers) == 0)

        # Delete non-existing container
        options['request'].all_data = {"container_serial": "doesnotexist"}

        res = c_handler.do(C_ACTION_TYPE.DELETE, options=options)
        self.assertFalse(res)

    def test_03_assign_and_unassign_container(self):
        # create container
        container_serial = init_container({"type": "generic"})["container_serial"]
        container = find_container_by_serial(container_serial)
        # create user
        self.setUp_user_realms()
        test_user = User(login='cornelius', realm=self.realm1)
        # create token with user
        token_serial = "SPASS01"
        token = init_token({"serial": token_serial, "type": "spass"}, user=test_user)
        container.add_token(token)

        # Setup request
        options = self.setup_request()
        options['request'].all_data = {"serial": token_serial}
        options['request'].User = User()

        c_handler = ContainerEventHandler()

        # Assign user from token to its container
        res = c_handler.do(C_ACTION_TYPE.ASSIGN, options=options)
        self.assertTrue(res)

        # check that user is owner of container
        container_owner = container.get_users()[0]
        self.assertEqual(container_owner, test_user)

        # Unassign all users from container
        res = c_handler.do(C_ACTION_TYPE.UNASSIGN, options=options)
        self.assertTrue(res)

        # check that no container owner exists
        container_owners = container.get_users()
        self.assertTrue(len(container_owners) == 0)

        # Use token without user
        options = self.setup_request()
        options['request'].all_data = {"serial": token_serial}
        unassign_token(token_serial)
        res = c_handler.do(C_ACTION_TYPE.ASSIGN, options=options)
        self.assertFalse(res)

        # check that no user is owner of container
        container_owners = container.get_users()
        self.assertEqual(len(container_owners), 0)

        # Unassign all users from container
        res = c_handler.do(C_ACTION_TYPE.UNASSIGN, options=options)
        self.assertFalse(res)

        # Clean up
        container.delete()
        token.delete_token()

    def test_04_set_states(self):
        # create container
        container_serial = init_container({"type": "generic"})["container_serial"]
        container = find_container_by_serial(container_serial)

        # Setup request
        options = self.setup_request(container_serial=container_serial)
        options['handler_def']["options"] = {"disabled": True, "lost": True}

        c_handler = ContainerEventHandler()

        # Set container to disabled and lost
        res = c_handler.do(C_ACTION_TYPE.SET_STATES, options=options)
        self.assertTrue(res)

        # Check the state of the container
        states = container.get_states()
        self.assertEqual(len(states), 2)
        self.assertTrue("disabled" in states)
        self.assertTrue("lost" in states)

        # Set container to active
        options["handler_def"]["options"] = {"active": True}
        res = c_handler.do(C_ACTION_TYPE.SET_STATES, options=options)
        self.assertTrue(res)

        # Check that active is the only state of the container
        states = container.get_states()
        self.assertEqual(len(states), 1)
        self.assertTrue("active" in states)
        self.assertFalse("lost" in states)

        # Set empty states
        options["handler_def"]["options"] = {}
        res = c_handler.do(C_ACTION_TYPE.SET_STATES, options=options)
        self.assertFalse(res)

        # Check the state of the container
        states = container.get_states()
        self.assertEqual(len(states), 1)
        self.assertTrue("active" in states)

        # Set non-existing state
        options["handler_def"]["options"] = {"wrong_state": True}
        res = c_handler.do(C_ACTION_TYPE.SET_STATES, options=options)
        self.assertFalse(res)

        # Check the state of the container
        states = container.get_states()
        self.assertEqual(len(states), 1)
        self.assertTrue("active" in states)

        # Clean up
        container.delete()

    def test_05_add_states(self):
        # create container
        container_serial = init_container({"type": "generic"})["container_serial"]
        container = find_container_by_serial(container_serial)
        initial_states = container.get_states()

        # Setup request
        options = self.setup_request(container_serial=container_serial)
        options['handler_def']["options"] = {"lost": True}

        c_handler = ContainerEventHandler()

        # Add state lost
        res = c_handler.do(C_ACTION_TYPE.ADD_STATES, options=options)
        self.assertTrue(res)

        # Check the states of the container
        states = container.get_states()
        self.assertEqual(len(states), len(initial_states) + 1)
        self.assertTrue(initial_states[0] in states)
        self.assertTrue("lost" in states)

        # Add empty state
        options["handler_def"]["options"] = {}
        res = c_handler.do(C_ACTION_TYPE.ADD_STATES, options=options)
        self.assertFalse(res)

        # Check the state of the container
        states = container.get_states()
        self.assertEqual(len(states), len(initial_states) + 1)
        self.assertTrue(initial_states[0] in states)
        self.assertTrue("lost" in states)

        # Add non-existing state
        options["handler_def"]["options"] = {"wrong_state": True}
        res = c_handler.do(C_ACTION_TYPE.ADD_STATES, options=options)
        self.assertFalse(res)

        # Check the state of the container
        states = container.get_states()
        self.assertEqual(len(states), len(initial_states) + 1)
        self.assertTrue(initial_states[0] in states)
        self.assertTrue("lost" in states)

        # Clean up
        container.delete()

    def test_06_set_description(self):
        # create container
        initial_description = "Initial description"
        container_serial = init_container({"type": "generic", "description": initial_description})["container_serial"]
        container = find_container_by_serial(container_serial)

        # Setup request and options
        options = self.setup_request(container_serial=container_serial)
        new_description = "New description"
        options['handler_def']["options"] = {"description": new_description}

        c_handler = ContainerEventHandler()

        # Set new description
        res = c_handler.do(C_ACTION_TYPE.SET_DESCRIPTION, options=options)
        self.assertTrue(res)

        # Check description
        description = container.description
        self.assertEqual(description, new_description)

        # Set new description without description parameter
        options["handler_def"]["options"] = {}
        res = c_handler.do(C_ACTION_TYPE.SET_DESCRIPTION, options=options)
        self.assertFalse(res)

        # Check description
        description = container.description
        self.assertEqual(description, new_description)

        # Clean up
        container.delete()

    def test_07_remove_tokens(self):
        # create container
        container_serial = init_container({"type": "generic"})["container_serial"]
        container = find_container_by_serial(container_serial)

        # create token
        token_serial_01 = "SPASS01"
        token_01 = init_token({"serial": token_serial_01, "type": "spass"})
        token_serial_02 = "SPASS02"
        token_02 = init_token({"serial": token_serial_02, "type": "spass"})
        container.add_token(token_01)
        container.add_token(token_02)

        # Setup request and options
        options = self.setup_request(container_serial=container_serial)
        new_description = "New description"
        options['handler_def']["options"] = {"description": new_description}

        c_handler = ContainerEventHandler()

        # Remove all tokens
        res = c_handler.do(C_ACTION_TYPE.REMOVE_TOKENS, options=options)
        self.assertTrue(res)

        # check that no tokens are assigned to the container
        container = find_container_by_serial(container_serial)
        tokens = container.get_tokens()
        self.assertEqual(0, len(tokens))

        # Remove all tokens for container without tokens
        res = c_handler.do(C_ACTION_TYPE.REMOVE_TOKENS, options=options)
        self.assertTrue(res)

        # Clean up
        container.delete()
        token_01.delete_token()
        token_02.delete_token()

    def test_08_set_add_del_container_info(self):
        # create container
        container_serial = init_container({"type": "generic"})["container_serial"]

        # Setup request and options
        options = self.setup_request(container_serial=container_serial)
        key = "info_key"
        value = "info_value"
        options['handler_def']["options"] = {"key": key, "value": value}

        c_handler = ContainerEventHandler()

        # Set container info
        res = c_handler.do(C_ACTION_TYPE.SET_CONTAINER_INFO, options=options)
        self.assertTrue(res)

        # check that the info is set
        container = find_container_by_serial(container_serial)
        infos = {container_info.key: container_info.value for container_info in container.get_container_info()}
        self.assertIn(key, infos)
        self.assertEqual(infos[key], value)

        # Set another info
        new_key = "info_key_new"
        new_value = "info_value_new"
        options['handler_def']["options"] = {"key": new_key, "value": new_value}
        res = c_handler.do(C_ACTION_TYPE.SET_CONTAINER_INFO, options=options)
        self.assertTrue(res)

        # check that the info is set and the old one deleted
        container = find_container_by_serial(container_serial)
        infos = {container_info.key: container_info.value for container_info in container.get_container_info()}
        self.assertIn(new_key, infos)
        self.assertEqual(infos[new_key], new_value)
        self.assertNotIn(key, infos)

        # add container info
        added_key = "info_key_add"
        added_value = "info_value_add"
        options['handler_def']["options"] = {"key": added_key, "value": added_value}
        res = c_handler.do(C_ACTION_TYPE.ADD_CONTAINER_INFO, options=options)
        self.assertTrue(res)

        # check that the info is added and the old ones still exists
        container = find_container_by_serial(container_serial)
        infos = {container_info.key: container_info.value for container_info in container.get_container_info()}
        self.assertIn(added_key, infos)
        self.assertEqual(infos[added_key], added_value)
        self.assertIn(new_key, infos)
        self.assertEqual(infos[new_key], new_value)

        # delete container info
        options['handler_def']["options"] = {}
        res = c_handler.do(C_ACTION_TYPE.DELETE_CONTAINER_INFO, options=options)
        self.assertTrue(res)

        # check that all infos are deleted (except for internals)
        infos = {container_info.key: container_info.value for container_info in container.get_container_info()}
        self.assertEqual(1, len(infos))
        self.assertIn("creation_date", infos)

        # Clean up
        container.delete()

    def test_09_enable_disable_all_tokens(self):
        # create container
        container_serial = init_container({"type": "generic"})["container_serial"]
        container = find_container_by_serial(container_serial)

        # create tokens
        token_serial_01 = "SPASS01"
        token_01 = init_token({"serial": token_serial_01, "type": "spass"})
        token_serial_02 = "SPASS02"
        token_02 = init_token({"serial": token_serial_02, "type": "spass"})

        # Setup request and options
        options = self.setup_request(container_serial=container_serial)
        c_handler = ContainerEventHandler()

        # Disable all tokens if container does not have any token
        res = c_handler.do(C_ACTION_TYPE.DISABLE_TOKENS, options=options)
        self.assertTrue(res)

        # Enable all tokens if container does not have any token
        res = c_handler.do(C_ACTION_TYPE.ENABLE_TOKENS, options=options)
        self.assertTrue(res)

        # Add tokens to container
        container.add_token(token_01)
        container.add_token(token_02)

        # Disable all tokens
        res = c_handler.do(C_ACTION_TYPE.DISABLE_TOKENS, options=options)
        self.assertTrue(res)

        # Check that both tokens are disabled
        self.assertFalse(token_01.is_active())
        self.assertFalse(token_02.is_active())

        # Enable all tokens
        res = c_handler.do(C_ACTION_TYPE.ENABLE_TOKENS, options=options)
        self.assertTrue(res)

        # Check that both tokens are enabled
        self.assertTrue(token_01.is_active())
        self.assertTrue(token_02.is_active())

        # clean up
        container.delete()
        token_01.delete_token()
        token_02.delete_token()

    def test_11_description_and_info_tags(self):
        # The description and the container info values support the tags of the
        # notification handlers, including {now} with an offset
        self.setUp_user_realms()
        container_serial = init_container({"type": "generic",
                                           "user": "cornelius",
                                           "realm": self.realm1})["container_serial"]
        options = self.setup_request(container_serial=container_serial)
        c_handler = ContainerEventHandler()

        options["handler_def"]["options"] = {
            "description": "{username}@{userrealm} on {container_serial} at {now}+5d"}
        self.assertTrue(c_handler.do(C_ACTION_TYPE.SET_DESCRIPTION, options=options))
        description = find_container_by_serial(container_serial).description
        self.assertTrue(
            description.startswith(f"cornelius@{self.realm1} on {container_serial} at 20"),
            description)

        # The same tags are available in the value of the container info
        options["handler_def"]["options"] = {"key": "seen_from", "value": "{client_ip}"}
        self.assertTrue(c_handler.do(C_ACTION_TYPE.SET_CONTAINER_INFO, options=options))
        container = find_container_by_serial(container_serial)
        infos = {info.key: info.value for info in container.get_container_info()}
        self.assertEqual("10.0.0.1", infos.get("seen_from"))

        options["handler_def"]["options"] = {"key": "added", "value": "{now}"}
        self.assertTrue(c_handler.do(C_ACTION_TYPE.ADD_CONTAINER_INFO, options=options))
        container = find_container_by_serial(container_serial)
        infos = {info.key: info.value for info in container.get_container_info()}
        self.assertIn(str(datetime.now().year), infos.get("added", ""))
        self.assertEqual("10.0.0.1", infos.get("seen_from"))

        # A value that can not be formatted is written as it was entered
        options["handler_def"]["options"] = {"key": "raw", "value": "{now}+2h {does_not_exist}"}
        self.assertTrue(c_handler.do(C_ACTION_TYPE.ADD_CONTAINER_INFO, options=options))
        container = find_container_by_serial(container_serial)
        infos = {info.key: info.value for info in container.get_container_info()}
        self.assertEqual("{now}+2h {does_not_exist}", infos.get("raw"))

        container.delete()

    def test_10_unregister(self):
        # create container
        smartphone_serial = init_container({"type": "smartphone"})["container_serial"]
        smartphone = find_container_by_serial(smartphone_serial)

        # Register smartphone
        self.register_smartphone(smartphone)

        # Setup request and options
        options = self.setup_request(container_serial=smartphone_serial)
        c_handler = ContainerEventHandler()

        # unregister success
        res = c_handler.do(C_ACTION_TYPE.UNREGISTER, options=options)
        self.assertTrue(res)
        self.assertIsNone(smartphone.get_container_info_dict().get("registration_state"))

        # unregister for not registered container
        res = c_handler.do(C_ACTION_TYPE.UNREGISTER, options=options)
        self.assertTrue(res)
        self.assertIsNone(smartphone.get_container_info_dict().get("registration_state"))


class TokenEventTestCase(MyTestCase):

    def test_01_set_tokenrealm(self):
        # check actions
        actions = TokenEventHandler().actions
        self.assertTrue("set tokeninfo" in actions, actions)
        self.assertTrue("increase tokeninfo" in actions, actions)

        # check positions
        pos = TokenEventHandler().allowed_positions
        self.assertEqual(set(pos), {"post", "pre"}, pos)

        # setup realms
        self.setUp_user_realms()
        self.setUp_user_realm2()

        init_token({"serial": "SPASS01", "type": "spass"})

        g = FakeFlaskG()
        audit_object = FakeAudit()
        audit_object.audit_data["serial"] = "SPASS01"

        g.logged_in_user = {"username": "admin",
                            "role": "admin",
                            "realm": ""}
        g.audit_object = audit_object

        builder = EnvironBuilder(method='POST',
                                 data={'serial': "SPASS01"},
                                 headers={})

        env = builder.get_environ()
        # Set the remote address so that we can filter for it
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {"serial": "SPASS01", "type": "spass"}
        resp = Response()
        resp.data = """{"result": {"value": true}}"""

        # Now the initialized token will be set in realm2
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options": {"realm": "realm2"}, "conditions": {}}
                   }

        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        context = options.get("context")
        self.assertListEqual(["SPASS01"], context.token_serials)
        res = t_handler.do(ACTION_TYPE.SET_TOKENREALM, options=options)
        self.assertTrue(res)

        # Check if the token is contained in realm2
        realms = get_realms_of_token("SPASS01")
        self.assertTrue("realm2" in realms)
        remove_token("SPASS01")

    def test_02_delete(self):
        # setup realms
        self.setUp_user_realms()
        self.setUp_user_realm2()

        init_token({"serial": "SPASS01", "type": "spass"})

        g = FakeFlaskG()
        audit_object = FakeAudit()
        audit_object.audit_data["serial"] = "SPASS01"

        g.logged_in_user = {"username": "admin",
                            "role": "admin",
                            "realm": ""}
        g.audit_object = audit_object

        builder = EnvironBuilder(method='POST',
                                 data={'serial': "SPASS01"},
                                 headers={})

        env = builder.get_environ()
        # Set the remote address so that we can filter for it
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {"serial": "SPASS01", "type": "spass"}
        resp = Response()
        resp.data = """{"result": {"value": true}}"""

        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"conditions": {}}
                   }

        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        context = options.get("context")
        self.assertListEqual(["SPASS01"], context.token_serials)
        res = t_handler.do(ACTION_TYPE.DELETE, options=options)
        self.assertTrue(res)

        # Check if the token does not exist anymore
        s = get_tokens(serial="SPASS01")
        self.assertFalse(s)

    def test_02_delete_user_token(self):
        # setup realms
        self.setUp_user_realms()

        user = User("hans", self.realm1)
        init_token({"serial": "SPASS01", "type": "spass"}, user=user)

        g = FakeFlaskG()
        audit_object = FakeAudit()

        g.logged_in_user = {"username": user.login,
                            "role": "user",
                            "realm": user.realm}
        g.audit_object = audit_object

        builder = EnvironBuilder(method='POST',
                                 data={'user': user.login, "realm": user.realm},
                                 headers={})

        env = builder.get_environ()
        # Set the remote address so that we can filter for it
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {'user': user.login, "realm": user.realm}
        req.User = user
        resp = Response()
        resp.data = """{"result": {"value": true}}"""

        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"conditions": {}}
                   }

        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        context = options.get("context")
        self.assertListEqual(["SPASS01"], context.token_serials)
        res = t_handler.do(ACTION_TYPE.DELETE, options=options)
        self.assertTrue(res)

        # Check if the token does not exist anymore
        s = get_tokens(serial="SPASS01")
        self.assertFalse(s)

    def test_03_enable_disable(self):
        # setup realms
        self.setUp_user_realms()

        init_token({"serial": "SPASS01", "type": "spass"})

        g = FakeFlaskG()
        audit_object = FakeAudit()
        audit_object.audit_data["serial"] = "SPASS01"

        g.logged_in_user = {"username": "admin",
                            "role": "admin",
                            "realm": ""}
        g.audit_object = audit_object

        builder = EnvironBuilder(method='POST',
                                 data={'serial': "SPASS01"},
                                 headers={})

        env = builder.get_environ()
        # Set the remote address so that we can filter for it
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {"serial": "SPASS01", "type": "spass"}
        resp = Response()
        resp.data = """{"result": {"value": true}}"""

        def get_options():
            return {"g": g,
                    "request": req,
                    "response": resp,
                    "handler_def": {"conditions": {}}
                    }

        t_handler = TokenEventHandler()
        options = get_options()
        self.assertTrue(t_handler.check_condition(options))
        context = options.get("context")
        self.assertListEqual(["SPASS01"], context.token_serials)
        res = t_handler.do(ACTION_TYPE.DISABLE, options=options)
        self.assertTrue(res)
        # Check if the token is disabled
        t = get_tokens(serial="SPASS01")
        self.assertFalse(t[0].is_active())

        options = get_options()
        self.assertTrue(t_handler.check_condition(options))
        context = options.get("context")
        self.assertListEqual(["SPASS01"], context.token_serials)
        res = t_handler.do(ACTION_TYPE.ENABLE, options=options)
        self.assertTrue(res)
        # Check if the token is enabled
        t = get_tokens(serial="SPASS01")
        self.assertTrue(t[0].is_active())

        remove_token("SPASS01")

    def test_04_unassign(self):
        # setup realms
        self.setUp_user_realms()

        init_token({"serial": "SPASS01", "type": "spass"},
                   User("cornelius", self.realm1))
        t = get_tokens(serial="SPASS01")
        uid = t[0].get_user_id()
        self.assertEqual(uid, "1000")

        g = FakeFlaskG()
        audit_object = FakeAudit()
        audit_object.audit_data["serial"] = "SPASS01"

        g.logged_in_user = {"username": "admin",
                            "role": "admin",
                            "realm": ""}
        g.audit_object = audit_object

        builder = EnvironBuilder(method='POST',
                                 data={'serial': "SPASS01"},
                                 headers={})

        env = builder.get_environ()
        # Set the remote address so that we can filter for it
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {"serial": "SPASS01", "type": "spass"}
        resp = Response()
        resp.data = """{"result": {"value": true}}"""

        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"conditions": {}}
                   }

        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        context = options.get("context")
        self.assertListEqual(["SPASS01"], context.token_serials)
        res = t_handler.do(ACTION_TYPE.UNASSIGN, options=options)
        self.assertTrue(res)
        # Check if the token was unassigned
        t = get_tokens(serial="SPASS01")
        uid = t[0].get_user_id()
        self.assertEqual(uid, "")

        remove_token("SPASS01")

    def test_05_enroll(self):
        # setup realms
        self.setUp_user_realms()

        g = FakeFlaskG()
        audit_object = FakeAudit()
        audit_object.audit_data["serial"] = "SPASS01"

        g.logged_in_user = {"username": "admin",
                            "role": "admin",
                            "realm": ""}
        g.audit_object = audit_object

        builder = EnvironBuilder(method='POST',
                                 data={'serial': "SPASS01"},
                                 headers={})

        env = builder.get_environ()
        # Set the remote address so that we can filter for it
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {"serial": "SPASS01", "type": "spass"}
        user_obj = User("cornelius", self.realm1)
        req.User = user_obj
        resp = Response()
        resp.data = """{"result": {"value": true}}"""

        # A new paper token will be created and assigned to cornelius
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options": {"tokentype": "paper", "user": "1"},
                                   "conditions": {}}
                   }

        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        context = options.get("context")
        self.assertListEqual(["SPASS01"], context.token_serials)
        self.assertEqual(user_obj, context.user)
        res = t_handler.do(ACTION_TYPE.INIT, options=options)
        self.assertTrue(res)
        # Check if the token was created and assigned
        t = get_tokens(tokentype="paper")[0]
        self.assertTrue(t)
        self.assertEqual(t.user, user_obj)
        remove_token(t.token.serial)

        # Enroll an SMS token
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options": {"tokentype": "sms", "user": "1"}, "conditions": {}}
                   }

        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        context = options.get("context")
        self.assertEqual(user_obj, context.user)
        res = t_handler.do(ACTION_TYPE.INIT, options=options)
        self.assertTrue(res)
        # Check if the token was created and assigned
        t = get_tokens(tokentype="sms")[0]
        self.assertTrue(t)
        self.assertEqual(t.user, user_obj)
        self.assertEqual(t.get_tokeninfo("phone"), user_obj.info.get("mobile"))
        remove_token(t.token.serial)

        # Enroll an SMS token with specific SMS gateway config
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options": {"tokentype": "sms", "user": "1", "sms_identifier": "mySMSGateway"},
                                   "conditions": {}}
                   }

        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        res = t_handler.do(ACTION_TYPE.INIT, options=options)
        self.assertTrue(res)
        # Check if the token was created and assigned
        t = get_tokens(tokentype="sms")[0]
        self.assertTrue(t)
        self.assertEqual(t.user, user_obj)
        self.assertEqual(t.get_tokeninfo("phone"), user_obj.info.get("mobile"))
        self.assertEqual(t.get_tokeninfo("sms.identifier"), "mySMSGateway")
        remove_token(t.token.serial)

        # Enroll an Email token
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options": {"tokentype": "email", "user": "1"}, "conditions": {}}
                   }

        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        res = t_handler.do(ACTION_TYPE.INIT, options=options)
        self.assertTrue(res)
        # Check if the token was created and assigned
        t = get_tokens(tokentype="email")[0]
        self.assertTrue(t)
        self.assertEqual(t.user, user_obj)
        self.assertEqual(t.get_tokeninfo("email"), user_obj.info.get("email"))
        remove_token(t.token.serial)

        # Enroll an Email token with specific SMTP server config
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options": {"tokentype": "email", "user": "1", "smtp_identifier": "myServer"},
                                   "conditions": {}}
                   }

        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        res = t_handler.do(ACTION_TYPE.INIT, options=options)
        self.assertTrue(res)
        # Check if the token was created and assigned
        t = get_tokens(tokentype="email")[0]
        self.assertTrue(t)
        self.assertEqual(t.user, user_obj)
        self.assertEqual(t.get_tokeninfo("email"), user_obj.info.get("email"))
        self.assertEqual(t.get_tokeninfo("email.identifier"), "myServer")
        remove_token(t.token.serial)

        # Enroll an mOTP token
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options": {"tokentype": "motp", "user": "1", "motppin": "1234"},
                                   "conditions": {}}
                   }

        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        res = t_handler.do(ACTION_TYPE.INIT, options=options)
        self.assertTrue(res)
        # Check if the token was created and assigned
        t = get_tokens(tokentype="motp")[0]
        self.assertTrue(t)
        self.assertEqual(t.user, user_obj)
        remove_token(t.token.serial)

        # Enroll an SMS token
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options": {"tokentype": "sms", "user": "1", "dynamic_phone": "1"},
                                   "conditions": {}}
                   }

        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        res = t_handler.do(ACTION_TYPE.INIT, options=options)
        self.assertTrue(res)
        # Check if the token was created and assigned
        t = get_tokens(tokentype="sms")[0]
        self.assertTrue(t)
        self.assertEqual(t.user, user_obj)
        self.assertTrue(is_true(t.get_tokeninfo("dynamic_phone")))
        remove_token(t.token.serial)

        # Enroll a dynamic email token
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options": {"tokentype": "email",
                                               "user": "1",
                                               "dynamic_email": "1"},
                                   "conditions": {}}
                   }

        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        res = t_handler.do(ACTION_TYPE.INIT, options=options)
        self.assertTrue(res)
        # Check if the token was created and assigned
        t = get_tokens(tokentype="email")[0]
        self.assertTrue(t)
        self.assertEqual(t.user, user_obj)
        self.assertTrue(is_true(t.get_tokeninfo("dynamic_email")))
        remove_token(t.token.serial)

        # Enroll an email token to a user, who has no email address
        user_obj_no_email = User("shadow", self.realm1)
        req.User = user_obj_no_email
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options": {"tokentype": "email", "user": "1"}, "conditions": {}}
                   }

        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        res = t_handler.do(ACTION_TYPE.INIT, options=options)
        self.assertTrue(res)
        # Check if the token was created and assigned
        t = get_tokens(tokentype="email")[0]
        self.assertTrue(t)
        self.assertEqual(t.user, user_obj_no_email)
        self.assert_empty_string(t.get_tokeninfo("email"))
        remove_token(t.token.serial)

        # Enroll a totp token with genkey
        req.User = user_obj
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options": {"tokentype": "totp",
                                               "user": "1",
                                               "additional_params": "{'totp.hashlib': 'sha256'}"},
                                   "conditions": {}}
                   }

        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        res = t_handler.do(ACTION_TYPE.INIT, options=options)
        self.assertTrue(res)
        # Check if the token was created and assigned
        t = get_tokens(tokentype="totp")[0]
        self.assertEqual(t.user, user_obj)
        self.assertEqual(t.get_tokeninfo("totp.hashlib"), "sha256")
        remove_token(t.token.serial)

        # Enroll a totp token with additional params but no user assignment
        req.User = user_obj
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options": {"tokentype": "totp",
                                               "additional_params": "{'totp.hashlib': 'sha256'}"},
                                   "conditions": {}}
                   }

        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        res = t_handler.do(ACTION_TYPE.INIT, options=options)
        self.assertTrue(res)
        # Check if the token was created with additional parameter
        t = get_tokens(tokentype="totp")[0]
        self.assertEqual(t.get_tokeninfo("totp.hashlib"), "sha256", t)
        # Check that the token is not assigned to a user
        self.assertFalse(t.user)
        remove_token(t.token.serial)

        # Check error handling, wrong token type
        options["handler_def"]["options"] = {
            "tokentype": "wrong-token-type"
        }
        t_handler = TokenEventHandler()
        res = t_handler.do(ACTION_TYPE.INIT, options=options)
        self.assertFalse(res)
        # Check error handling, broken yaml
        options["handler_def"] = {
            "options": {
                "additional_params": "a:1, b:2"
            }}
        t_handler = TokenEventHandler()
        res = t_handler.do(ACTION_TYPE.INIT, options=options)
        self.assertFalse(res)

        # Enroll token and assign to container
        container_serial = init_container({"type": "generic"})["container_serial"]
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options": {"tokentype": "spass",
                                               "user": False,
                                               "container": True},
                                   "conditions": {}}
                   }
        options['request'].all_data = {"container_serial": container_serial}

        # With container serial
        self.assertTrue(t_handler.check_condition(options))
        res = t_handler.do(ACTION_TYPE.INIT, options=options)
        self.assertTrue(res)

        # Check if the token was created and added to the container
        tokens = get_tokens_paginate(tokentype="spass")
        self.assertEqual(1, tokens['count'])
        self.assertEqual(tokens["tokens"][0]["container_serial"], container_serial)

        # Clean up
        remove_token(tokens["tokens"][0]["serial"])
        delete_container_by_serial(container_serial)

        # Enroll token and assign to container without a container serial
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options": {"tokentype": "spass",
                                               "user": False,
                                               "container": True},
                                   "conditions": {}}
                   }
        options['request'].all_data = {}
        self.assertTrue(t_handler.check_condition(options))
        res = t_handler.do(ACTION_TYPE.INIT, options=options)
        self.assertTrue(res)

        # Check if the token was created and no container added
        tokens = get_tokens_paginate(tokentype="spass")
        self.assertEqual(1, tokens['count'])
        self.assertIn(tokens["tokens"][0]["container_serial"], ['', None])

        # Clean up
        remove_token(tokens["tokens"][0]["serial"])

    def test_06_set_description(self):
        # setup realms
        self.setUp_user_realms()

        init_token({"serial": "SPASS01", "type": "spass"},
                   User("cornelius", self.realm1))
        t = get_tokens(serial="SPASS01")
        uid = t[0].get_user_id()
        self.assertEqual(uid, "1000")

        g = FakeFlaskG()
        audit_object = FakeAudit()
        audit_object.audit_data["serial"] = "SPASS01"

        g.logged_in_user = {"username": "admin",
                            "role": "admin",
                            "realm": ""}
        g.audit_object = audit_object

        builder = EnvironBuilder(method='POST',
                                 data={'serial': "SPASS01"},
                                 headers={})

        env = builder.get_environ()
        # Set the remote address so that we can filter for it
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {"serial": "SPASS01", "type": "spass"}
        resp = Response()
        resp.data = """{"result": {"value": true}}"""

        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options": {"description": "New Description"}, "conditions": {}}
                   }

        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        res = t_handler.do(ACTION_TYPE.SET_DESCRIPTION, options=options)
        self.assertTrue(res)
        # Check if the token was unassigned
        t = get_tokens(serial="SPASS01")
        self.assertEqual(t[0].token.description, "New Description")

        # Now the initialized token will be to a date in the future
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options": {"description": "valid for {now}+5d you know"}, "conditions": {}}
                   }

        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        res = t_handler.do(ACTION_TYPE.SET_DESCRIPTION, options=options)
        self.assertTrue(res)
        # Check if the token was unassigned
        t = get_tokens(serial="SPASS01")
        self.assertTrue(t[0].token.description.startswith("valid for 20"))
        self.assertTrue(t[0].token.description.endswith("0 you know"))

        remove_token("SPASS01")

    def test_07_set_validity(self):
        # setup realms
        self.setUp_user_realms()

        init_token({"serial": "SPASS01", "type": "spass"},
                   User("cornelius", self.realm1))
        t = get_tokens(serial="SPASS01")
        uid = t[0].get_user_id()
        self.assertEqual(uid, "1000")

        g = FakeFlaskG()
        audit_object = FakeAudit()
        audit_object.audit_data["serial"] = "SPASS01"

        g.logged_in_user = {"username": "admin",
                            "role": "admin",
                            "realm": ""}
        g.audit_object = audit_object

        builder = EnvironBuilder(method='POST',
                                 data={'serial': "SPASS01"},
                                 headers={})

        env = builder.get_environ()
        # Set the remote address so that we can filter for it
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {"serial": "SPASS01", "type": "spass"}
        resp = Response()
        resp.data = """{"result": {"value": true}}"""

        # The token will be set to be valid in 10 minutes for 10 days
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options": {VALIDITY.START: "+10m",
                                               VALIDITY.END: "+10d"},
                                   "conditions": {}
                                   }
                   }

        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        res = t_handler.do(ACTION_TYPE.SET_VALIDITY, options=options)
        self.assertTrue(res)
        # Check if the token has the correct validity period
        t = get_tokens(serial="SPASS01")
        end = t[0].get_validity_period_end()
        start = t[0].get_validity_period_start()
        d_end = parse_date_string(end)
        d_start = parse_date_string(start)
        self.assertTrue(datetime.now(tzlocal()) + timedelta(minutes=9) < d_start)
        self.assertTrue(datetime.now(tzlocal()) + timedelta(days=9) < d_end)
        self.assertTrue(datetime.now(tzlocal()) + timedelta(days=11) > d_end)

        remove_token("SPASS01")

    def test_08_set_count_window(self):
        # setup realms
        self.setUp_user_realms()

        init_token({"serial": "SPASS01", "type": "spass"},
                   User("cornelius", self.realm1))
        t = get_tokens(serial="SPASS01")
        uid = t[0].get_user_id()
        self.assertEqual(uid, "1000")

        g = FakeFlaskG()
        audit_object = FakeAudit()
        audit_object.audit_data["serial"] = "SPASS01"

        g.logged_in_user = {"username": "admin",
                            "role": "admin",
                            "realm": ""}
        g.audit_object = audit_object

        builder = EnvironBuilder(method='POST',
                                 data={'serial': "SPASS01"},
                                 headers={})

        env = builder.get_environ()
        # Set the remote address so that we can filter for it
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {"serial": "SPASS01", "type": "spass"}
        resp = Response()
        resp.data = """{"result": {"value": true}}"""

        # The count window of the token will be set to 123
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options": {"count window": "123"}, "conditions": {}}
                   }

        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        res = t_handler.do(ACTION_TYPE.SET_COUNTWINDOW, options=options)
        self.assertTrue(res)
        # Check if the token has the correct sync window
        t = get_tokens(serial="SPASS01")
        sw = t[0].get_count_window()
        self.assertEqual(sw, 123)

        remove_token("SPASS01")

    def test_09_set_delete_tokeninfo(self):
        # setup realms
        self.setUp_user_realms()

        init_token({"serial": "SPASS01", "type": "spass"},
                   User("cornelius", self.realm1))
        t = get_tokens(serial="SPASS01")
        uid = t[0].get_user_id()
        self.assertEqual(uid, "1000")

        g = FakeFlaskG()
        audit_object = FakeAudit()
        audit_object.audit_data["serial"] = "SPASS01"

        g.logged_in_user = {"username": "admin",
                            "role": "admin",
                            "realm": ""}
        g.audit_object = audit_object

        builder = EnvironBuilder(method='POST',
                                 data={'serial': "SPASS01"},
                                 headers={})

        env = builder.get_environ()
        # Set the remote address so that we can filter for it
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {"serial": "SPASS01", "type": "spass"}
        resp = Response()
        resp.data = """{"result": {"value": true}}"""

        # The tokeninfo timeWindow will be set to 33000
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options": {"key": "timeWindow",
                                               "value": "33000"},
                                   "conditions": {}
                                   }
                   }

        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        res = t_handler.do(ACTION_TYPE.SET_TOKENINFO, options=options)
        self.assertTrue(res)
        # Check if the token has the correct sync window
        t = get_tokens(serial="SPASS01")
        tw = t[0].get_tokeninfo("timeWindow")
        self.assertEqual(tw, "33000")

        # Set token info into past
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options": {"key": "pastText",
                                               "value": "it was {current_time}-12h..."},
                                   "conditions": {}
                                   }
                   }

        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        res = t_handler.do(ACTION_TYPE.SET_TOKENINFO, options=options)
        self.assertTrue(res)
        # Check if the token has the correct sync window
        t = get_tokens(serial="SPASS01")
        tw = t[0].get_tokeninfo("pastText")
        self.assertTrue(tw.startswith("it was 20"))
        self.assertTrue(tw.endswith("0..."))
        ti0 = t[0].get_tokeninfo()

        # Delete non existing token
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options": {"key": "SomeNonExistingKey"}, "conditions": {}}
                   }
        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        res = t_handler.do(ACTION_TYPE.DELETE_TOKENINFO, options=options)
        self.assertTrue(res)
        # Check if the token info was deleted
        t = get_tokens(serial="SPASS01")
        ti1 = t[0].get_tokeninfo()
        self.assertEqual(ti0, ti1)

        # Delete token info "pastText"
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options": {"key": "pastText"}, "conditions": {}}
                   }
        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        res = t_handler.do(ACTION_TYPE.DELETE_TOKENINFO, options=options)
        self.assertTrue(res)
        # Check if the token info was deleted
        t = get_tokens(serial="SPASS01")
        tw = t[0].get_tokeninfo("pastText", "key not found")
        self.assertEqual(tw, "key not found")

        # Test 'increase tokeninfo'. Set a tokeninfo to 17.
        tokeninfo_key = "pushMitigation"
        t[0].add_tokeninfo(tokeninfo_key, "17")
        ti = t[0].get_tokeninfo(tokeninfo_key)
        self.assertEqual("17", ti)
        # Now we run an event handler, that increases the tokeninfo by 3
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options": {"key": tokeninfo_key,
                                               "increment": "3"},
                                   "conditions": {}
                                   }
                   }
        self.assertTrue(t_handler.check_condition(options))
        res = t_handler.do(ACTION_TYPE.INCREASE_TOKENINFO, options=options)
        self.assertTrue(res)
        ti = t[0].get_tokeninfo(tokeninfo_key)
        self.assertEqual("20", ti)

        # Now, decrease the tokeninfo
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options": {"key": tokeninfo_key,
                                               "increment": "-10"},
                                   "conditions": {}
                                   }
                   }
        self.assertTrue(t_handler.check_condition(options))
        res = t_handler.do(ACTION_TYPE.INCREASE_TOKENINFO, options=options)
        self.assertTrue(res)
        ti = t[0].get_tokeninfo(tokeninfo_key)
        self.assertEqual("10", ti)

        remove_token("SPASS01")

    def test_10_set_or_change_failcounter(self):
        # setup realms
        self.setUp_user_realms()

        init_token({"serial": "SPASS01", "type": "spass"},
                   User("cornelius", self.realm1))
        t = get_tokens(serial="SPASS01")
        uid = t[0].get_user_id()
        self.assertEqual(uid, "1000")

        g = FakeFlaskG()
        audit_object = FakeAudit()
        audit_object.audit_data["serial"] = "SPASS01"

        g.logged_in_user = {"username": "admin",
                            "role": "admin",
                            "realm": ""}
        g.audit_object = audit_object

        builder = EnvironBuilder(method='POST',
                                 data={'serial': "SPASS01"},
                                 headers={})

        env = builder.get_environ()
        # Set the remote address so that we can filter for it
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {"serial": "SPASS01", "type": "spass"}
        resp = Response()
        resp.data = """{"result": {"value": true}}"""

        # The token fail counter will be set to 7
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options": {"fail counter": "7"}, "conditions": {}}
                   }

        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        res = t_handler.do(ACTION_TYPE.SET_FAILCOUNTER, options=options)
        self.assertTrue(res)
        # Check if the token has the correct fail counter
        t = get_tokens(serial="SPASS01")
        tw = t[0].get_failcount()
        self.assertEqual(tw, 7)

        # check the change failcount option starting with the set failcount of 7
        handler_options = OrderedDict([("-8", -1),
                                       ("2", 1),
                                       ("+1", 2)])
        for diff, failcount in handler_options.items():
            options["handler_def"] = {"options": {"change fail counter": diff}}
            res = t_handler.do(ACTION_TYPE.CHANGE_FAILCOUNTER, options=options)
            self.assertTrue(res)
            db.session.commit()
            # Check if the token has the correct fail counter
            t = get_tokens(serial="SPASS01")
            tw = t[0].get_failcount()
            self.assertEqual(tw, failcount)

        remove_token("SPASS01")

    def test_11_set_random_pin(self):
        # setup realms
        self.setUp_user_realms()

        init_token({"serial": "SPASS01", "type": "spass"},
                   User("cornelius", self.realm1))
        t = get_tokens(serial="SPASS01")
        uid = t[0].get_user_id()
        self.assertEqual(uid, "1000")

        g = FakeFlaskG()
        audit_object = FakeAudit()
        audit_object.audit_data["serial"] = "SPASS01"

        g.logged_in_user = {"username": "admin",
                            "role": "admin",
                            "realm": ""}
        g.audit_object = audit_object

        builder = EnvironBuilder(method='POST',
                                 data={'serial': "SPASS01"},
                                 headers={})

        env = builder.get_environ()
        # Set the remote address so that we can filter for it
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {"serial": "SPASS01", "type": "spass"}
        resp = Response(mimetype='application/json')
        resp.data = """{"result": {"value": true}}"""

        # The token will get a random pin of 8
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options": {"length": "8"}, "conditions": {}}
                   }

        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        res = t_handler.do(ACTION_TYPE.SET_RANDOM_PIN, options=options)
        self.assertTrue(res)
        # Check, if we have a pin
        self.assertIn("pin", resp.json["detail"])
        pin = resp.json["detail"]["pin"]
        self.assertEqual(len(pin), 8)

        # Check if the new PIN will authenticate with the SPass token
        r, _counter, _reply = t[0].authenticate(pin)
        self.assertTrue(r)

        remove_token("SPASS01")

    def test_12_set_max_failcount(self):
        # setup realms
        self.setUp_user_realms()

        init_token({"serial": "SPASS01", "type": "spass"},
                   User("cornelius", self.realm1))
        t = get_tokens(serial="SPASS01")
        uid = t[0].get_user_id()
        self.assertEqual(uid, "1000")

        g = FakeFlaskG()
        audit_object = FakeAudit()
        audit_object.audit_data["serial"] = "SPASS01"

        g.logged_in_user = {"username": "admin",
                            "role": "admin",
                            "realm": ""}
        g.audit_object = audit_object

        builder = EnvironBuilder(method='POST',
                                 data={'serial': "SPASS01"},
                                 headers={})

        env = builder.get_environ()
        # Set the remote address so that we can filter for it
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {"serial": "SPASS01", "type": "spass"}
        resp = Response()
        resp.data = """{"result": {"value": true}}"""

        # The count window of the token will be set to 123
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options": {"max failcount": "123"}, "conditions": {}}
                   }

        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        res = t_handler.do(ACTION_TYPE.SET_MAXFAIL, options=options)
        self.assertTrue(res)
        # Check if the token has the correct sync window
        t = get_tokens(serial="SPASS01")
        fc = t[0].get_max_failcount()
        self.assertEqual(fc, 123)

        remove_token("SPASS01")

    def test_13_tokengroup(self):
        # setup realms
        self.setUp_user_realms()
        # create a tokengroup
        from privacyidea.lib.tokengroup import set_tokengroup
        set_tokengroup("group1")

        init_token({"serial": "SPASS01", "type": "spass"},
                   User("cornelius", self.realm1))
        t = get_tokens(serial="SPASS01")
        uid = t[0].get_user_id()
        self.assertEqual(uid, "1000")

        g = FakeFlaskG()
        audit_object = FakeAudit()
        audit_object.audit_data["serial"] = "SPASS01"

        g.logged_in_user = {"username": "admin",
                            "role": "admin",
                            "realm": ""}
        g.audit_object = audit_object

        builder = EnvironBuilder(method='POST',
                                 data={'serial': "SPASS01"},
                                 headers={})

        env = builder.get_environ()
        # Set the remote address so that we can filter for it
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {"serial": "SPASS01", "type": "spass"}
        resp = Response()
        resp.data = """{"result": {"value": true}}"""

        # The tokengroup of the token will be set to "group1"
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"options": {"tokengroup": "group1"}, "conditions": {}}
                   }

        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        res = t_handler.do(ACTION_TYPE.ADD_TOKENGROUP, options=options)
        self.assertTrue(res)
        # Check if the token as the group assigned
        tok = get_tokens(serial="SPASS01")[0]
        self.assertEqual(1, len(tok.token.tokengroup_list))
        tg = tok.token.tokengroup_list[0]
        self.assertEqual(tg.name, "group1")

        # now remove the tokengroup
        t_handler = TokenEventHandler()
        res = t_handler.do(ACTION_TYPE.REMOVE_TOKENGROUP, options=options)
        self.assertTrue(res)

        tok = get_tokens(serial="SPASS01")[0]
        self.assertEqual(0, len(tok.token.tokengroup_list))

        remove_token("SPASS01")

    def test_14_attach_token(self):
        # create token
        init_token({"serial": "offHOTP", "genkey": 1})

        g = FakeFlaskG()
        audit_object = FakeAudit()
        audit_object.audit_data["serial"] = "SPASS01"

        g.logged_in_user = {"username": "admin",
                            "role": "admin",
                            "realm": ""}
        g.audit_object = audit_object

        builder = EnvironBuilder(method='POST',
                                 data={'serial': "SPASS01"},
                                 headers={})

        env = builder.get_environ()
        # Set the remote address so that we can filter for it
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {"serial": "offHOTP", "type": "hotp"}
        resp = Response()
        resp.data = """{"result": {"value": true}}"""

        # The application of the token will be set to "offline"
        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {
                       "options": {
                           "application": "offline",
                           "count": "12"},
                       "conditions": {}}
                   }

        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        res = t_handler.do("attach application", options=options)
        self.assertTrue(res)

        # check if the options were set.
        token_obj = list_token_machines(serial="offHOTP")[0]
        self.assertEqual(token_obj.get("application"), "offline")
        self.assertEqual(token_obj.get("hostname"), "any host")
        self.assertEqual(token_obj.get("machine_id"), "any machine")

    @log_capture()
    def test_15_missing_serial(self, capture):
        # setup realms
        self.setUp_user_realms()

        init_token({"serial": "SPASS01", "type": "spass"})

        g = FakeFlaskG()
        audit_object = FakeAudit()

        g.logged_in_user = {"username": "admin",
                            "role": "admin",
                            "realm": ""}
        g.audit_object = audit_object

        builder = EnvironBuilder(method='POST',
                                 headers={})

        env = builder.get_environ()
        req = Request(env)
        req.all_data = {}
        resp = Response()
        resp.data = """{"result": {"value": true}}"""

        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {"conditions": {}}
                   }

        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        res = t_handler.do(ACTION_TYPE.DELETE, options=options)
        self.assertFalse(res)
        capture.check_present(
            ("privacyidea.lib.eventhandler.tokenhandler", "INFO",
             "No token serials found for token event handling action 'delete'.")
        )
        remove_token(serial="SPASS01")

    @log_capture()
    def test_16_unknown_action(self, capture):
        # setup realms
        self.setUp_user_realms()
        init_token({"serial": "SPASS01", "type": "spass"})
        g = FakeFlaskG()
        audit_object = FakeAudit()
        g.logged_in_user = {"username": "admin",
                            "role": "admin",
                            "realm": ""}
        g.audit_object = audit_object
        builder = EnvironBuilder(method='POST',
                                 headers={})
        env = builder.get_environ()
        req = Request(env)
        req.all_data = {"serial": "SPASS01"}
        resp = Response()
        resp.data = """{"result": {"value": true}}"""

        options = {"g": g,
                   "request": req,
                   "response": resp,
                   "handler_def": {}
                   }

        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        res = t_handler.do("unknown_tokenhandler_action", options=options)
        self.assertFalse(res)
        capture.check_present(
            ("privacyidea.lib.eventhandler.tokenhandler", "WARNING",
             "Action 'unknown_tokenhandler_action' is not supported by the token handler.")
        )
        remove_token(serial="SPASS01")

    def test_17_set_description_and_tokeninfo_tags(self):
        # The tags of "set description" and "set tokeninfo" are built with
        # create_tag_dict(): {username} and {userrealm} describe the token owner,
        # {admin} and {realm} the acting administrator.
        self.setUp_user_realms()
        init_token({"serial": "SPASS03", "type": "spass"},
                   User("cornelius", self.realm1))
        g = FakeFlaskG()
        g.logged_in_user = {"username": "admin", "role": "admin", "realm": "super"}
        builder = EnvironBuilder(method='POST',
                                 headers={"User-Agent": "privacyidea-keycloak/1.2.3"})
        env = builder.get_environ()
        env["REMOTE_ADDR"] = "10.0.0.7"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {"serial": "SPASS03"}
        req.User = User("cornelius", self.realm1)
        resp = Response()
        resp.data = """{"result": {"value": true}}"""

        # The owner tags describe the token owner, the admin tags the administrator
        options = {"g": g, "request": req, "response": resp,
                   "handler_def": {"options": {
                       "key": "who",
                       "value": "{username}@{userrealm} by {admin}@{realm} "
                                "ip={client_ip} serial={serial} type={tokentype}"},
                       "conditions": {}}}
        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        self.assertTrue(t_handler.do(ACTION_TYPE.SET_TOKENINFO, options=options))
        who = get_tokens(serial="SPASS03")[0].get_tokeninfo("who")
        self.assertEqual(f"cornelius@{self.realm1} by admin@super "
                         f"ip=10.0.0.7 serial=SPASS03 type=spass", who)

        # The description supports the same tags, including {now} with an offset.
        # {ua_browser} is the name of the client application, not the werkzeug
        # user agent object, which has no browser and renders as "None".
        options["handler_def"]["options"] = {
            "description": "{username} {now}+5d {ua_browser}"}
        self.assertTrue(t_handler.check_condition(options))
        self.assertTrue(t_handler.do(ACTION_TYPE.SET_DESCRIPTION, options=options))
        desc = get_tokens(serial="SPASS03")[0].token.description
        self.assertTrue(desc.startswith("cornelius 20"), desc)
        self.assertTrue(desc.endswith(" privacyidea-keycloak"), desc)
        self.assertNotIn("{now}", desc)
        self.assertNotIn("None", desc)

        # The complete user agent stays available as {ua_string}
        options["handler_def"]["options"] = {"key": "client", "value": "{ua_string}"}
        self.assertTrue(t_handler.check_condition(options))
        self.assertTrue(t_handler.do(ACTION_TYPE.SET_TOKENINFO, options=options))
        self.assertEqual("privacyidea-keycloak/1.2.3",
                         get_tokens(serial="SPASS03")[0].get_tokeninfo("client"))

        # An unknown tag must not fail the event handling, the text is kept as the
        # administrator entered it, including a time offset
        options["handler_def"]["options"] = {"description": "{now}+5d {does_not_exist}"}
        self.assertTrue(t_handler.check_condition(options))
        self.assertTrue(t_handler.do(ACTION_TYPE.SET_DESCRIPTION, options=options))
        self.assertEqual("{now}+5d {does_not_exist}",
                         get_tokens(serial="SPASS03")[0].token.description)

        # Without a user in the request, the owner is determined from the serial
        req.User = User()
        options["handler_def"]["options"] = {"key": "who2", "value": "{username}@{userrealm}"}
        self.assertTrue(t_handler.check_condition(options))
        self.assertTrue(t_handler.do(ACTION_TYPE.SET_TOKENINFO, options=options))
        self.assertEqual(f"cornelius@{self.realm1}",
                         get_tokens(serial="SPASS03")[0].get_tokeninfo("who2"))

        remove_token(serial="SPASS03")

    def test_18_tags_describe_the_handled_token(self):
        # When the handler acts on several tokens, the tags of each token describe
        # that token and its owner
        self.setUp_user_realms()
        init_token({"serial": "SPASS04", "type": "spass"},
                   User("cornelius", self.realm1))
        init_token({"serial": "SPASS05", "type": "spass"},
                   User("shadow", self.realm1))
        g = FakeFlaskG()
        g.logged_in_user = {"username": "admin", "role": "admin", "realm": "super"}
        g.audit_object = FakeAudit()
        builder = EnvironBuilder(method='POST', headers={})
        env = builder.get_environ()
        env["REMOTE_ADDR"] = "10.0.0.8"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {"serial": "SPASS04,SPASS05"}
        req.User = User()
        resp = Response()
        resp.data = """{"result": {"value": true}}"""

        options = {"g": g, "request": req, "response": resp,
                   "handler_def": {"options": {"key": "owner",
                                               "value": "{username} {serial}"},
                                   "conditions": {}}}
        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        self.assertListEqual(["SPASS04", "SPASS05"], options["context"].token_serials)
        self.assertTrue(t_handler.do(ACTION_TYPE.SET_TOKENINFO, options=options))

        self.assertEqual("cornelius SPASS04",
                         get_tokens(serial="SPASS04")[0].get_tokeninfo("owner"))
        self.assertEqual("shadow SPASS05",
                         get_tokens(serial="SPASS05")[0].get_tokeninfo("owner"))

        remove_token(serial="SPASS04")
        remove_token(serial="SPASS05")

    def _tokeninfo_handler_options(self, serial: str) -> dict:
        """Return the options of a token handler run that acts on the given token of cornelius."""
        g = FakeFlaskG()
        g.logged_in_user = {"username": "admin", "role": "admin", "realm": ""}
        g.audit_object = FakeAudit()
        env = EnvironBuilder(method="POST", headers={}).get_environ()
        env["REMOTE_ADDR"] = "10.0.0.9"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {"serial": serial}
        req.User = User("cornelius", self.realm1)
        resp = Response()
        resp.data = """{"result": {"value": true}}"""
        return {"g": g, "request": req, "response": resp, "handler_def": {"options": {}, "conditions": {}}}

    def test_19_tokeninfo_the_token_maintains_itself(self):
        # The handler writes and deletes every token info entry, also one the token class maintains itself and
        # the token info endpoints refuse, e.g. "next_pin_change" to have the user change the PIN
        self.setUp_user_realms()
        token = init_token({"serial": "TOTP19", "type": "totp", "genkey": 1}, User("cornelius", self.realm1))
        options = self._tokeninfo_handler_options("TOTP19")
        t_handler = TokenEventHandler()

        entries = {"next_pin_change": "{now}-1d", "next_password_change": "{now}+30d", "tokenkind": "hardware",
                   "timeWindow": "600"}
        for key, value in entries.items():
            self.assertTrue(token.is_owned_tokeninfo_key(key), key)
            options["handler_def"]["options"] = {"key": key, "value": value}
            self.assertTrue(t_handler.check_condition(options))
            self.assertTrue(t_handler.do(ACTION_TYPE.SET_TOKENINFO, options=options), key)
        token = get_one_token(serial="TOTP19")
        self.assertTrue(token.is_pin_change())
        self.assertFalse(token.is_pin_change(password=True))
        self.assertEqual("hardware", token.get_tokeninfo("tokenkind"))
        self.assertEqual("600", token.get_tokeninfo("timeWindow"))

        token.set_count_auth_success(5)
        token.save()
        options["handler_def"]["options"] = {"key": "count_auth_success", "increment": "2"}
        self.assertTrue(t_handler.check_condition(options))
        self.assertTrue(t_handler.do(ACTION_TYPE.INCREASE_TOKENINFO, options=options))
        self.assertEqual(7, get_one_token(serial="TOTP19").get_count_auth_success())

        options["handler_def"]["options"] = {"key": "next_pin_change"}
        self.assertTrue(t_handler.check_condition(options))
        self.assertTrue(t_handler.do(ACTION_TYPE.DELETE_TOKENINFO, options=options))
        token = get_one_token(serial="TOTP19")
        self.assertIsNone(token.get_tokeninfo("next_pin_change"))
        self.assertEqual("hardware", token.get_tokeninfo("tokenkind"))

        remove_token(serial="TOTP19")

    def test_20_tokeninfo_failure_is_reported(self):
        # A token info action that can not be carried out does not report success, so the audit entry of the
        # handler records the failure
        self.setUp_user_realms()
        token = init_token({"serial": "TOTP20", "type": "totp", "genkey": 1}, User("cornelius", self.realm1))
        token.add_tokeninfo("note", "not a number")
        options = self._tokeninfo_handler_options("TOTP20")
        t_handler = TokenEventHandler()

        # A "<key>.type" entry is synthesized from the type of "<key>", a row of that name is refused
        options["handler_def"]["options"] = {"key": "note.type", "value": "password"}
        self.assertTrue(t_handler.check_condition(options))
        self.assertFalse(t_handler.do(ACTION_TYPE.SET_TOKENINFO, options=options))
        self.assertIn("uses the reserved '.type' suffix", t_handler.run_details)

        # Deleting without a key would remove the whole token info
        options["handler_def"]["options"] = {"key": ""}
        self.assertTrue(t_handler.check_condition(options))
        self.assertFalse(t_handler.do(ACTION_TYPE.DELETE_TOKENINFO, options=options))
        self.assertIn("needs the key of the token info entry", t_handler.run_details)
        self.assertEqual("not a number", get_one_token(serial="TOTP20").get_tokeninfo("note"))

        # A token that fails does not keep the remaining tokens from being written
        init_token({"serial": "TOTP20B", "type": "totp", "genkey": 1}, User("cornelius", self.realm1))
        options["request"].all_data = {"serial": "TOTP20,NOSUCHTOKEN,TOTP20B"}
        options["handler_def"]["options"] = {"key": "checked", "value": "yes"}
        t_handler = TokenEventHandler()
        self.assertTrue(t_handler.check_condition(options))
        self.assertFalse(t_handler.do(ACTION_TYPE.SET_TOKENINFO, options=options))
        self.assertIn("NOSUCHTOKEN", t_handler.run_details)
        self.assertEqual("yes", get_one_token(serial="TOTP20").get_tokeninfo("checked"))
        self.assertEqual("yes", get_one_token(serial="TOTP20B").get_tokeninfo("checked"))
        remove_token(serial="TOTP20B")
        options["request"].all_data = {"serial": "TOTP20"}

        options["handler_def"]["options"] = {"key": "note", "increment": "1"}
        self.assertTrue(t_handler.check_condition(options))
        self.assertFalse(t_handler.do(ACTION_TYPE.INCREASE_TOKENINFO, options=options))
        self.assertEqual("Can not increase the token info 'note' of token TOTP20, the value or the increment is "
                         "not an integer.", t_handler.run_details)
        self.assertEqual("not a number", get_one_token(serial="TOTP20").get_tokeninfo("note"))

        remove_token(serial="TOTP20")

    def test_21_failed_action_is_reported(self):
        # An action that can not be carried out, e.g. because of a misconfigured option, does not report success
        # and names the reason for the audit entry of the handler
        self.setUp_user_realms()
        init_token({"serial": "SPASS21", "type": "spass"}, User("cornelius", self.realm1))
        options = self._tokeninfo_handler_options("SPASS21")
        for action, handler_options, reason in [
                (ACTION_TYPE.SET_FAILCOUNTER, {"fail counter": "many"}, "Failed to set the fail counter"),
                (ACTION_TYPE.SET_MAXFAIL, {"max failcount": ""}, "Failed to set the max failcount"),
                (ACTION_TYPE.CHANGE_FAILCOUNTER, {"change fail counter": "x"}, "Failed to increase or decrease"),
                (ACTION_TYPE.ADD_TOKENGROUP, {"tokengroup": "does-not-exist"}, "Failed to add tokengroup"),
                (ACTION_TYPE.INIT, {"tokentype": "does-not-exist"}, "Failed to enroll a does-not-exist token")]:
            t_handler = TokenEventHandler()
            options["handler_def"]["options"] = handler_options
            self.assertTrue(t_handler.check_condition(options))
            self.assertFalse(t_handler.do(action, options=options), action)
            self.assertIn(reason, t_handler.run_details, action)
        self.assertEqual(0, get_one_token(serial="SPASS21").token.failcount)

        remove_token(serial="SPASS21")

    def test_22_enroll_for_a_user_without_phone_or_email(self):
        # A user store entry without a mobile number or email address, which a user store can return as None,
        # still gets its SMS or email token, the number or address is set later
        self.setUp_user_realms()
        user = User("cornelius", self.realm1)
        options = self._tokeninfo_handler_options("")
        options["request"].all_data = {}
        for tokentype, info_key in [("sms", "phone"), ("email", "email")]:
            options["handler_def"]["options"] = {"tokentype": tokentype, "user": "1"}
            t_handler = TokenEventHandler()
            self.assertTrue(t_handler.check_condition(options))
            with (mock.patch.object(User, "get_user_phone", return_value=None),
                  mock.patch.object(User, "get_specific_info", return_value={"email": None})):
                self.assertTrue(t_handler.do(ACTION_TYPE.INIT, options=options), t_handler.run_details)
            tokens = get_tokens(user=user, tokentype=tokentype)
            self.assertEqual(1, len(tokens), tokentype)
            self.assert_empty_string(tokens[0].get_tokeninfo(info_key))
            remove_token(tokens[0].get_serial())


class CustomUserAttributesTestCase(MyTestCase):

    def test_01_event_set_attributes_logged_in_user(self):

        # Setup realm and user
        self.setUp_user_realms()

        user = User("hans", self.realm1)
        g = FakeFlaskG()
        g.logged_in_user = {'username': 'hans',
                            'realm': self.realm1}

        # The attributekey will be set as "test" and the attributevalue as "check"
        options = {"g": g,
                   "handler_def": {
                       "options": {"user": "logged_in_user",
                                   "attrkey": "test",
                                   "attrvalue": "check"}}
                   }
        t_handler = CustomUserAttributesHandler()
        res = t_handler.do("set_custom_user_attributes", options=options)
        self.assertTrue(res)

        # Check that the user has the correct attribute
        a = user.attributes
        self.assertIn('test', a, user)
        self.assertEqual('check', a.get('test'), user)

    def test_02_event_delete_attributes(self):

        # Setup realm and user
        self.setUp_user_realms()

        user = User("hans", self.realm1)
        g = FakeFlaskG()
        g.logged_in_user = {'username': 'hans',
                            'realm': self.realm1}
        # Setup user attribute
        ret = user.set_attribute('test', 'check')
        self.assertTrue(ret)
        a = user.attributes
        if "test" in a:
            b = a.get("test")
            self.assertEqual('check', b)

        # The eventhandler will delete the user-attribute
        options = {"g": g,
                   "attrkey": "test",
                   "attrvalue": "check",
                   "handler_def": {
                       "options": {"user": "logged_in_user"}}
                   }
        t_handler = CustomUserAttributesHandler()
        res = t_handler.do("delete_custom_user_attributes", options)
        self.assertTrue(res)

        # Check that the user attribute is deleted
        self.assertNotIn("test", user.attributes, user)

    def test_03_event_set_attributes_tokenowner(self):
        # Tokenowner is the default
        # Setup realm and user
        self.setUp_user_realms()

        init_token({"serial": "SPASS01", "type": "spass"},
                   User("cornelius", self.realm1))
        g = FakeFlaskG()
        builder = EnvironBuilder(method='POST',
                                 data={'serial': "SPASS01"},
                                 headers={})

        env = builder.get_environ()
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {"serial": "SPASS01"}
        req.User = User("cornelius", self.realm1)

        # The attributekey will be set as "test" and the attributevalue as "check"
        options = {"g": g,
                   "request": req,
                   "handler_def": {"conditions": {"tokentype": "totp,spass,oath,"},
                                   "options": {"attrkey": "test",
                                               "attrvalue": "check",
                                               "user": USER_TYPE.TOKENOWNER}}}
        t_handler = CustomUserAttributesHandler()
        res = t_handler.do(CUAH_ACTION_TYPE.SET_CUSTOM_USER_ATTRIBUTES, options=options)
        self.assertTrue(res)

        # Check that the user has the correct attribute
        a = req.User.attributes
        self.assertIn('test', a, req.User)
        self.assertEqual('check', a.get('test'), req.User)

    def test_04_delete_not_existing_attribute(self):

        # Setup realm and user
        self.setUp_user_realms()

        user = User("hans", self.realm1)
        g = FakeFlaskG()
        g.logged_in_user = {'username': 'hans',
                            'realm': self.realm1}
        # Check that the attribute does not exist
        self.assertNotIn('test', user.attributes, user)

        # The eventhandler will delete the user-attribute
        options = {"g": g,
                   "handler_def": {
                       "options": {"attrkey": "test",
                                   "attrvalue": "check",
                                   "user": USER_TYPE.LOGGED_IN_USER}}
                   }
        t_handler = CustomUserAttributesHandler()
        res = t_handler.do(CUAH_ACTION_TYPE.DELETE_CUSTOM_USER_ATTRIBUTES, options)
        self.assertFalse(res)

        # Check that the user attribute is deleted
        b = user.attributes
        if "test" not in b:
            self.assertTrue(True)
        else:
            self.assertTrue(False)

    def test_05_overwrite_existing_attribute(self):

        # Setup realm and user
        self.setUp_user_realms()

        user = User("hans", self.realm1)
        g = FakeFlaskG()
        g.logged_in_user = {'username': 'hans',
                            'realm': self.realm1}
        # Setup user attribute
        ret = user.set_attribute('test', 'old')
        self.assertTrue(ret)
        a = user.attributes
        if "test" in a:
            b = a.get("test")
            self.assertEqual('old', b)

        # The attributekey will be set as "test" and the attributevalue as "check"
        options = {"g": g,
                   "handler_def": {
                       "options": {"user": USER_TYPE.LOGGED_IN_USER,
                                   "attrkey": "test",
                                   "attrvalue": "new"}}
                   }
        t_handler = CustomUserAttributesHandler()
        res = t_handler.do(CUAH_ACTION_TYPE.SET_CUSTOM_USER_ATTRIBUTES, options=options)
        self.assertTrue(res)

        # Check that the user has the correct attribute
        a = user.attributes
        self.assertIn('test', a, user)
        self.assertEqual('new', a.get('test'), user)

    def test_06_set_attribute_with_tags(self):
        # The attribute value supports tags like {now}, {current_time} (with
        # offsets), {client_ip} and {serial}
        self.setUp_user_realms()
        init_token({"serial": "SPASS02", "type": "spass"},
                   User("cornelius", self.realm1))
        g = FakeFlaskG()
        g.audit_object = FakeAudit()
        builder = EnvironBuilder(method='POST',
                                 data={'serial': "SPASS02"},
                                 headers={})
        env = builder.get_environ()
        env["REMOTE_ADDR"] = "10.0.0.5"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {"serial": "SPASS02"}
        req.User = User("cornelius", self.realm1)

        # {now} with an offset must be replaced by a timestamp, not stored literally
        options = {"g": g,
                   "request": req,
                   "handler_def": {"options": {"attrkey": "last_login",
                                               "attrvalue": "{now}+2h from {client_ip} ({serial})",
                                               "user": USER_TYPE.TOKENOWNER}}}
        t_handler = CustomUserAttributesHandler()
        res = t_handler.do(CUAH_ACTION_TYPE.SET_CUSTOM_USER_ATTRIBUTES, options=options)
        self.assertTrue(res)

        value = req.User.attributes.get("last_login")
        self.assertNotIn("{now}", value, value)
        self.assertNotIn("{client_ip}", value, value)
        self.assertIn("from 10.0.0.5", value, value)
        self.assertIn("(SPASS02)", value, value)
        # The rendered value must contain the current year of the timestamp
        self.assertIn(str(datetime.now().year), value, value)

        # An unknown tag must not fail the handler, the value is kept as the
        # administrator entered it, including a time offset
        options["handler_def"]["options"]["attrvalue"] = "{now}+2h {does_not_exist}"
        res = t_handler.do(CUAH_ACTION_TYPE.SET_CUSTOM_USER_ATTRIBUTES, options=options)
        self.assertTrue(res)
        self.assertEqual("{now}+2h {does_not_exist}", req.User.attributes.get("last_login"))

        # {serial} is taken from the response if the request does not carry one
        req.all_data = {}
        resp = Response(mimetype="application/json",
                        response="""{"detail": {"serial": "SPASS02"},
                                    "result": {"status": true, "value": true}}""",
                        content_type="application/json")
        options["response"] = resp
        options["handler_def"]["options"]["attrvalue"] = "token {serial}"
        res = t_handler.do(CUAH_ACTION_TYPE.SET_CUSTOM_USER_ATTRIBUTES, options=options)
        self.assertTrue(res)
        self.assertEqual("token SPASS02", req.User.attributes.get("last_login"))

        # Without any token in the event, {serial} is empty and the tokens of the
        # user are not enumerated
        init_token({"serial": "SPASS02B", "type": "spass"},
                   User("cornelius", self.realm1))
        del options["response"]
        options["handler_def"]["options"]["attrvalue"] = "token '{serial}'"
        res = t_handler.do(CUAH_ACTION_TYPE.SET_CUSTOM_USER_ATTRIBUTES, options=options)
        self.assertTrue(res)
        self.assertEqual("token ''", req.User.attributes.get("last_login"))
        remove_token(serial="SPASS02B")

        # The user tags describe the user the attribute is written for. With the
        # logged-in user, they do not depend on a user in the request.
        req.User = User()
        g.logged_in_user = {"username": "cornelius", "realm": self.realm1, "role": "user"}
        options["handler_def"]["options"] = {"attrkey": "last_login",
                                             "attrvalue": "{username}@{userrealm}",
                                             "user": USER_TYPE.LOGGED_IN_USER}
        res = t_handler.do(CUAH_ACTION_TYPE.SET_CUSTOM_USER_ATTRIBUTES, options=options)
        self.assertTrue(res)
        user = User("cornelius", self.realm1)
        self.assertEqual(f"cornelius@{self.realm1}", user.attributes.get("last_login"))

        remove_token(serial="SPASS02")


class WebhookTestCase(MyTestCase):

    def setUp(self):
        super().setUp()
        self.setUp_user_realms()

    # ── helpers ──────────────────────────────────────────────────────

    def _make_g(self, username='hans', realm=None):
        """Return a FakeFlaskG pre-populated with a logged_in_user."""
        g = FakeFlaskG()
        g.logged_in_user = {'username': username,
                            'realm': realm or self.realm1}
        return g

    def _make_options(self, g, url='http://test.com',
                      content_type=ContentType.JSON, data='',
                      replace=None, request=None):
        """Build the *options* dict expected by WebHookHandler.do()."""
        handler_opts = {"URL": url, "content_type": content_type, "data": data}
        if replace is not None:
            handler_opts["replace"] = replace
        opts = {"g": g, "handler_def": {"options": handler_opts}}
        if request is not None:
            opts["request"] = request
        return opts

    def _do_webhook(self, options, action=WHEH_ACTION_TYPE.POST_WEBHOOK):
        """Execute the webhook handler and return (result, handler)."""
        handler = WebHookHandler()
        return handler.do(action, options=options), handler

    def _posted_json(self, mock_post):
        """Return the parsed JSON body from the most recent ``requests.post`` call."""
        return json.loads(mock_post.call_args.kwargs["data"])

    @patch('requests.post')
    def test_01_send_webhook(self, mock_post):
        with mock.patch("logging.Logger.info") as mock_log:
            mock_post.return_value.status_code = 200
            mock_post.return_value.json.return_value = 'response'

            g = self._make_g()

            # URLENCODED
            opts = self._make_options(g, url='https://test.com',
                                      content_type=ContentType.URLENCODED,
                                      data='This is a test')
            res, _ = self._do_webhook(opts)
            self.assertTrue(res)
            # The log names the server, the data is what is posted
            text = "A webhook is called at https://test.com"
            mock_log.assert_any_call(text)
            mock_log.assert_called_with(200)
            self.assertEqual("This is a test", mock_post.call_args.kwargs["data"])

            # JSON (no replace → raw string is fine even though it's not valid JSON)
            opts = self._make_options(g, url='https://test.com',
                                      content_type=ContentType.JSON,
                                      data='This is a test')
            res, _ = self._do_webhook(opts)
            self.assertTrue(res)
            mock_log.assert_any_call(text)
            mock_log.assert_called_with(200)
            self.assertEqual("This is a test", mock_post.call_args.kwargs["data"])

    def test_03_wrong_action_type(self):
        with mock.patch("logging.Logger.warning") as mock_log:
            g = self._make_g()
            opts = self._make_options(g, url='https://test.com',
                                      content_type=ContentType.URLENCODED,
                                      data='This is a test')
            res, _ = self._do_webhook(opts, action="False_Type")
            self.assertFalse(res)
            mock_log.assert_any_call('Unknown action value: False_Type')

    def test_04_wrong_content_type(self):
        with mock.patch("logging.Logger.warning") as mock_log:
            g = self._make_g()
            opts = self._make_options(g, url='https://test.com',
                                      content_type='False_Type',
                                      data='This is a test')
            res, _ = self._do_webhook(opts)
            self.assertFalse(res)
            mock_log.assert_any_call('Unknown content type value: False_Type')

    @patch('requests.post')
    def test_05_wrong_url(self, mock_post):
        mock_post.side_effect = requests.exceptions.ConnectionError()
        g = self._make_g()
        opts = self._make_options(g, url='https://xyz.blablba',
                                  content_type=ContentType.JSON,
                                  data='This is a test')
        res, _ = self._do_webhook(opts)
        self.assertFalse(res)

    @patch('requests.post')
    def test_06_replace_function_json(self, mock_post):
        with mock.patch("logging.Logger.info") as mock_log:
            mock_post.return_value.status_code = 200

            g = self._make_g()
            data = '{"{realm}": {"{realm}": {"{realm}": "This is {logged_in_user} from realm {realm}"}}}'
            opts = self._make_options(g, data=data, replace=True)
            res, _ = self._do_webhook(opts)
            self.assertTrue(res)
            expected_body = '{"realm1": {"realm1": {"realm1": "This is hans from realm realm1"}}}'
            mock_log.assert_any_call("A webhook is called at http://test.com")
            mock_log.assert_called_with(200)
            self.assertEqual(expected_body, mock_post.call_args.kwargs["data"])

    @patch('requests.post')
    def test_07_replace_function_urlencoded(self, mock_post):
        with mock.patch("logging.Logger.info") as mock_log:
            mock_post.return_value.status_code = 200

            g = self._make_g()
            opts = self._make_options(g, url='https://test.com',
                                      content_type=ContentType.URLENCODED,
                                      data='This is {logged_in_user} from realm {realm}',
                                      replace=True)
            res, _ = self._do_webhook(opts)
            self.assertTrue(res)
            mock_log.assert_any_call("A webhook is called at https://test.com")
            mock_log.assert_called_with(200)
            self.assertEqual("This is hans from realm realm1", mock_post.call_args.kwargs["data"])

    @patch('requests.post')
    def test_08_an_unknown_tag_is_kept_and_costs_nothing_else(self, mock_post):
        """
        An unknown placeholder is left as written. It used to abort the whole substitution, which
        delivered a payload in which nothing at all was replaced - and the only sign of it was a
        log line, while the webhook reported success.
        """
        mock_post.return_value.status_code = 200

        g = self._make_g(username='cornelius')
        opts = self._make_options(
            g, data='{"user": "{logged_in_user}", "nope": "{unknown_tag}"}', replace=True)
        res, _ = self._do_webhook(opts)

        self.assertTrue(res)
        posted = self._posted_json(mock_post)
        self.assertEqual("cornelius", posted["user"])
        self.assertEqual("{unknown_tag}", posted["nope"])

    @patch('requests.post')
    def test_09_a_typo_no_longer_suppresses_the_other_tags(self, mock_post):
        mock_post.return_value.status_code = 200

        init_token({"serial": "SPASS01", "type": "spass"},
                   User("cornelius", self.realm1))
        g = FakeFlaskG()
        builder = EnvironBuilder(method='POST', data={'serial': "SPASS01"}, headers={})
        env = builder.get_environ()
        env["REMOTE_ADDR"] = "10.0.0.1"
        g.client_ip = env["REMOTE_ADDR"]
        req = Request(env)
        req.all_data = {"serial": "SPASS01"}
        req.User = User("cornelius", self.realm1)

        opts = self._make_options(
            g, data='{"typo": "{token_seril}", "correct": "{token_serial}"}',
            replace=True, request=req)
        res, _ = self._do_webhook(opts)

        self.assertTrue(res)
        posted = self._posted_json(mock_post)
        # The misspelled one arrives verbatim, so the admin can see what went wrong...
        self.assertEqual("{token_seril}", posted["typo"])
        # ...and the one spelled correctly is still substituted.
        self.assertEqual("SPASS01", posted["correct"])

    @patch('requests.post')
    def test_10_content_type_header_is_set_correctly(self, mock_post):
        mock_post.return_value.status_code = 200
        g = self._make_g()

        for ct in (ContentType.JSON, ContentType.URLENCODED):
            with self.subTest(content_type=ct):
                data = '{"key": "value"}' if ct == ContentType.JSON else "key=value"
                opts = self._make_options(g, url='https://test.com',
                                          content_type=ct, data=data)
                self._do_webhook(opts)
                _, kwargs = mock_post.call_args
                self.assertEqual(kwargs["headers"]["Content-Type"], ct)

    def test_11_db_content_type_map_covers_old_and_new_values(self):
        self.assertEqual(DB_CONTENT_TYPE_MAP["json"], ContentType.JSON)
        self.assertEqual(DB_CONTENT_TYPE_MAP["urlencoded"], ContentType.URLENCODED)
        self.assertEqual(DB_CONTENT_TYPE_MAP[ContentType.JSON], ContentType.JSON)
        self.assertEqual(DB_CONTENT_TYPE_MAP[ContentType.URLENCODED], ContentType.URLENCODED)
        self.assertIsNone(DB_CONTENT_TYPE_MAP.get("unknown_type"))

    @patch('requests.post')
    def test_12_legacy_db_values_are_accepted_and_mapped_to_correct_header(self, mock_post):
        mock_post.return_value.status_code = 200
        g = self._make_g()

        for legacy, expected in [("json", ContentType.JSON),
                                 ("urlencoded", ContentType.URLENCODED)]:
            with self.subTest(legacy_value=legacy):
                data = '{"key": "value"}' if legacy == "json" else "key=value"
                opts = self._make_options(g, url='https://test.com',
                                          content_type=legacy, data=data)
                res, _ = self._do_webhook(opts)
                self.assertTrue(res)
                _, kwargs = mock_post.call_args
                self.assertEqual(kwargs["headers"]["Content-Type"], expected)

    @patch('requests.post')
    def test_13_replace_recursive_edge_cases(self, mock_post):
        """replace_recursive must handle multi-key dicts, nested dicts,
        non-string values, and arrays at any depth."""
        mock_post.return_value.status_code = 200
        g = self._make_g()

        cases = [
            # (description, input payload, expected output)
            ("multi-key dict",
             {"user": "{logged_in_user}", "serial": "{token_serial}", "event": "login"},
             {"user": "hans", "serial": "", "event": "login"}),

            ("nested multi-key dict",
             {"outer": {"a": "{realm}", "b": "keep"}, "top": "{logged_in_user}"},
             {"outer": {"a": "realm1", "b": "keep"}, "top": "hans"}),

            ("non-string values pass through",
             {"count": 5, "active": True, "nothing": None, "user": "{logged_in_user}"},
             {"count": 5, "active": True, "nothing": None, "user": "hans"}),

            ("placeholders inside arrays",
             {"tags": ["{realm}", "{logged_in_user}"], "nested": [{"k": "{realm}"}]},
             {"tags": ["realm1", "hans"], "nested": [{"k": "realm1"}]}),
        ]
        for desc, payload, expected in cases:
            with self.subTest(desc):
                opts = self._make_options(g, data=json.dumps(payload), replace=True)
                res, _ = self._do_webhook(opts)
                self.assertTrue(res, f"handler returned False for: {desc}")
                self.assertEqual(self._posted_json(mock_post), expected)

    @patch('requests.post')
    def test_14_replace_with_create_tag_dict_tags(self, mock_post):
        """New create_tag_dict tags and backward-compatible aliases both work."""
        mock_post.return_value.status_code = 200

        init_token({"serial": "SPASS02", "type": "spass"},
                   User("cornelius", self.realm1))
        g = FakeFlaskG()
        g.logged_in_user = {'username': 'admin1', 'realm': self.realm1}
        g.client_ip = "10.0.0.1"
        builder = EnvironBuilder(method='POST',
                                 data={'serial': "SPASS02"},
                                 headers={})
        env = builder.get_environ()
        env["REMOTE_ADDR"] = "10.0.0.1"
        req = Request(env)
        req.all_data = {"serial": "SPASS02"}
        req.User = User("cornelius", self.realm1)

        data = json.dumps({
            "admin": "{admin}",
            "serial": "{serial}",
            "tokentype": "{tokentype}",
            "legacy_user": "{logged_in_user}",
            "legacy_serial": "{token_serial}",
            "ip": "{client_ip}"
        })
        opts = self._make_options(g, data=data, replace=True, request=req)
        res, _ = self._do_webhook(opts)
        self.assertTrue(res)
        posted_data = self._posted_json(mock_post)
        self.assertEqual(posted_data["admin"], "admin1")
        self.assertEqual(posted_data["serial"], "SPASS02")
        self.assertEqual(posted_data["tokentype"], "spass")
        # {logged_in_user} is sourced from request.User (the authenticating end-user),
        # not from g.logged_in_user (the admin) — preserving old behavior
        self.assertEqual(posted_data["legacy_user"], "cornelius")
        self.assertEqual(posted_data["legacy_serial"], "SPASS02")
        self.assertEqual(posted_data["ip"], "10.0.0.1")

    @patch('requests.post')
    def test_15_replace_false_string_does_not_trigger_replacement(self, mock_post):
        """The string 'False' from the DB must not enable placeholder replacement."""
        mock_post.return_value.status_code = 200
        g = self._make_g()
        data = '{"user": "{logged_in_user}"}'
        opts = self._make_options(g, data=data, replace="False")
        res, _ = self._do_webhook(opts)
        self.assertTrue(res)
        # The data should be sent unchanged — no replacement performed
        posted = mock_post.call_args.kwargs["data"]
        self.assertEqual(posted, data)

    @patch('privacyidea.lib.eventhandler.base.get_tokens')
    @patch('requests.post')
    def test_16_token_lookup_failure_does_not_propagate(self, mock_post, mock_get_tokens):
        """A failing token lookup while gathering tags must be swallowed like a
        rendering failure, not propagate out of the handler."""
        mock_post.return_value.status_code = 200
        mock_get_tokens.side_effect = AttributeError("lookup boom")

        with mock.patch("logging.Logger.warning") as mock_log:
            g = self._make_g()
            builder = EnvironBuilder(method='POST', data={'serial': "SPASS01"}, headers={})
            req = Request(builder.get_environ())
            req.all_data = {"serial": "SPASS01"}

            data = '{"user": "{logged_in_user}"}'
            opts = self._make_options(g, data=data, replace=True, request=req)
            res, _ = self._do_webhook(opts)
            self.assertFalse(res)
            mock_log.assert_any_call(
                "Unable to replace placeholder: (lookup boom)!"
                " Please check the webhooks data option.")
        # The unformatted data is still sent — the webhook call itself is not aborted
        posted = mock_post.call_args.kwargs["data"]
        self.assertEqual(posted, data)

    @patch('requests.post')
    def test_17_serial_is_the_token_of_the_event(self, mock_post):
        """{serial} and {token_serial} name the token of the event: the one of the request, of the response or of
        the audit entry. Without such a token they are empty, the tokens of the owner are not listed instead."""
        mock_post.return_value.status_code = 200
        owner = User("cornelius", self.realm1)
        init_token({"serial": "SPASS21", "type": "spass"}, owner)
        init_token({"serial": "SPASS22", "type": "spass"}, owner)
        g = self._make_g()
        g.audit_object = FakeAudit()
        req = Request(EnvironBuilder(method='POST', headers={}).get_environ())
        req.all_data = {"user": "cornelius", "realm": self.realm1}
        req.User = owner
        data = json.dumps({"serial": "{serial}", "legacy_serial": "{token_serial}", "type": "{tokentype}"})

        opts = self._make_options(g, data=data, replace=True, request=req)
        self.assertTrue(self._do_webhook(opts)[0])
        self.assertEqual({"serial": "", "legacy_serial": "", "type": ""}, self._posted_json(mock_post))

        g.audit_object.audit_data["serial"] = "SPASS22"
        self.assertTrue(self._do_webhook(opts)[0])
        self.assertEqual({"serial": "SPASS22", "legacy_serial": "SPASS22", "type": "spass"},
                         self._posted_json(mock_post))

        remove_token("SPASS21")
        remove_token("SPASS22")


def _fake_getaddrinfo(mapping):
    """
    Stand-in for socket.getaddrinfo() that resolves each hostname in *mapping* to the given
    addresses and raises socket.gaierror for anything else. Needed wherever a test has to tell
    the destination and a proxy apart, which a single flat return value cannot.
    """

    def fake(host, port, *args, **kwargs):
        if host not in mapping:
            raise socket.gaierror(f"no mock DNS entry for {host!r}")
        return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, port or 0))
                for ip in mapping[host]]

    return fake


class WebhookObjectHandlerTestCase(MyTestCase):
    """
    The WebHookHandler posting to a configured webhook object instead of to
    an inline URL. See https://github.com/privacyidea/privacyidea/issues/5751
    """

    WEBHOOK_URL = "https://hook.example.com/endpoint"
    INLINE_URL = "https://inline.example.com/endpoint"
    # The audit entry names the server of an inline URL only, the URL is the credential of the receiving service
    INLINE_ORIGIN = "https://inline.example.com"

    def setUp(self):
        super().setUp()
        self.setUp_user_realms()
        self._cleanup()

    def tearDown(self):
        self._cleanup()
        super().tearDown()

    @staticmethod
    def _cleanup():
        for wh in Webhook.query.all():
            wh.delete()

    def _make_g(self, username='hans', realm=None):
        g = FakeFlaskG()
        g.logged_in_user = {'username': username, 'realm': realm or self.realm1}
        return g

    def _make_options(self, g, handler_opts, request=None):
        opts = {"g": g, "handler_def": {"options": handler_opts}}
        if request is not None:
            opts["request"] = request
        return opts

    def _do_webhook(self, options, action=WHEH_ACTION_TYPE.POST_WEBHOOK):
        return WebHookHandler().do(action, options=options)

    @responses.activate
    def test_01_webhook_object_is_used(self):
        """A selected webhook supplies the endpoint; the handler supplies the body."""
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        set_webhook("siem", url=self.WEBHOOK_URL)

        opts = self._make_options(self._make_g(),
                                  {"webhook": "siem", "data": '{"a": 1}'})
        self.assertTrue(self._do_webhook(opts))

        self.assertEqual(len(responses.calls), 1)
        request = responses.calls[0].request
        self.assertEqual(request.url, self.WEBHOOK_URL)
        self.assertEqual(request.body, '{"a": 1}')
        self.assertEqual(request.headers["Content-Type"], "application/json")

    @responses.activate
    def test_02_webhook_wins_over_the_inline_url(self):
        """A migrated definition carries both shapes; the webhook object wins."""
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        responses.add(responses.POST, self.INLINE_URL, json={"ok": True}, status=200)
        set_webhook("siem", url=self.WEBHOOK_URL)

        opts = self._make_options(self._make_g(),
                                  {"webhook": "siem",
                                   "URL": self.INLINE_URL,
                                   "content_type": ContentType.JSON,
                                   "data": '{"a": 1}'})
        self.assertTrue(self._do_webhook(opts))

        self.assertEqual(len(responses.calls), 1)
        self.assertEqual(responses.calls[0].request.url, self.WEBHOOK_URL)

    def _post_form_with_client_ip(self, handler_options: dict) -> str:
        """Run the handler with a client IP that contains form syntax, and return the body sent."""
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        responses.add(responses.POST, self.INLINE_URL, json={"ok": True}, status=200)
        g = self._make_g()
        g.client_ip = "192.0.2.1&admin=1 +x"
        self.assertTrue(self._do_webhook(self._make_options(
            g, {"data": "ip={client_ip}&user={logged_in_user}", "replace": True, **handler_options})))
        return responses.calls[0].request.body

    @responses.activate
    def test_02a_a_form_payload_gets_encoded_values(self):
        set_webhook("siem", url=self.WEBHOOK_URL, content_type=ContentType.URLENCODED)

        body = self._post_form_with_client_ip({"webhook": "siem"})

        self.assertEqual("ip=192.0.2.1%26admin%3D1+%2Bx&user=hans", body)

    @responses.activate
    def test_02a_a_converted_webhook_keeps_the_values_unencoded(self):
        set_webhook("siem", url=self.WEBHOOK_URL, content_type=ContentType.URLENCODED, encode_values=False)

        body = self._post_form_with_client_ip({"webhook": "siem"})

        self.assertEqual("ip=192.0.2.1&admin=1 +x&user=hans", body)

    @responses.activate
    def test_02a_an_inline_url_keeps_the_values_unencoded(self):
        body = self._post_form_with_client_ip({"URL": self.INLINE_URL, "content_type": ContentType.URLENCODED})

        self.assertEqual("ip=192.0.2.1&admin=1 +x&user=hans", body)

    @responses.activate
    def test_02a_a_json_payload_is_not_url_encoded(self):
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        set_webhook("siem", url=self.WEBHOOK_URL)
        g = self._make_g()
        g.client_ip = "192.0.2.1&admin=1"

        self.assertTrue(self._do_webhook(self._make_options(
            g, {"webhook": "siem", "data": '{"ip": "{client_ip}"}', "replace": True})))

        self.assertEqual({"ip": "192.0.2.1&admin=1"}, json.loads(responses.calls[0].request.body))

    @responses.activate
    def test_02a_a_json_text_payload_gets_escaped_values(self):
        # The data is no JSON document as written, so it is substituted as text. A value with a quote stays one
        # JSON string.
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        set_webhook("siem", url=self.WEBHOOK_URL)
        g = self._make_g()
        g.client_ip = '192.0.2.1", "admin": "1'

        self.assertTrue(self._do_webhook(self._make_options(
            g, {"webhook": "siem", "data": '{{"ip": "{client_ip}"}}', "replace": True})))

        self.assertEqual({"ip": '192.0.2.1", "admin": "1'}, json.loads(responses.calls[0].request.body))

    @responses.activate
    def test_02a_a_json_document_is_substituted_value_by_value_with_any_content_type(self):
        # A client value with a quote stays one string, also when the webhook is no application/json webhook
        for content_type in ("text/plain", "application/vnd.api+json", ContentType.URLENCODED):
            with self.subTest(content_type=content_type):
                responses.calls.reset()
                responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
                set_webhook("siem", url=self.WEBHOOK_URL, content_type=content_type)
                g = self._make_g()
                g.client_ip = '192.0.2.1", "admin": "1'

                self.assertTrue(self._do_webhook(self._make_options(
                    g, {"webhook": "siem", "data": '{"ip": "{client_ip}", "n": 1}', "replace": True})))

                self.assertEqual({"ip": '192.0.2.1", "admin": "1', "n": 1},
                                 json.loads(responses.calls[0].request.body))

    @responses.activate
    def test_02a_the_encoding_follows_a_configured_content_type_header(self):
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        set_webhook("siem", url=self.WEBHOOK_URL, content_type="text/plain",
                    headers={"content-type": ContentType.URLENCODED})

        body = self._post_form_with_client_ip({"webhook": "siem"})

        self.assertEqual("ip=192.0.2.1%26admin%3D1+%2Bx&user=hans", body)

    @responses.activate
    def test_02a_a_json_text_payload_of_a_json_suffix_type_gets_escaped_values(self):
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        set_webhook("siem", url=self.WEBHOOK_URL, content_type="application/vnd.api+json")
        g = self._make_g()
        g.client_ip = '192.0.2.1", "admin": "1'

        self.assertTrue(self._do_webhook(self._make_options(
            g, {"webhook": "siem", "data": '{{"ip": "{client_ip}"}}', "replace": True})))

        self.assertEqual({"ip": '192.0.2.1", "admin": "1'}, json.loads(responses.calls[0].request.body))

    @responses.activate
    def test_02a_a_key_of_a_plain_text_json_payload_that_replaces_another_key_is_reported(self):
        # The doubled braces make the data a plain-text payload. A value of the client must not give a key twice.
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        set_webhook("siem", url=self.WEBHOOK_URL)
        g = self._make_g()
        g.client_ip = "severity"
        handler = WebHookHandler()
        data = '{{"severity": "high", "{client_ip}": "low"}}'

        with self.assertLogs("privacyidea.lib.eventhandler.webhookeventhandler", level="WARNING"):
            result = handler.do(WHEH_ACTION_TYPE.POST_WEBHOOK, options=self._make_options(
                g, {"webhook": "siem", "data": data, "replace": True}))

        self.assertFalse(result)
        self.assertIn("Unable to replace the placeholders", handler.run_details)
        self.assertEqual(data, responses.calls[0].request.body)

    @responses.activate
    def test_02a_a_template_that_fails_with_another_error_is_reported(self):
        # The width of the format specification is too large for the memory
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        responses.add(responses.POST, self.INLINE_URL, json={"ok": True}, status=200)
        set_webhook("siem", url=self.WEBHOOK_URL, content_type=ContentType.JSON)
        data = "{username:>999999999999999}"
        for options in ({"webhook": "siem", "data": data, "replace": True},
                        {"URL": self.INLINE_URL, "content_type": ContentType.JSON, "data": data, "replace": True}):
            with self.subTest(options=options):
                handler = WebHookHandler()

                with self.assertLogs("privacyidea.lib.eventhandler.webhookeventhandler", level="WARNING") as logs:
                    result = handler.do(WHEH_ACTION_TYPE.POST_WEBHOOK, options=self._make_options(
                        self._make_g(), options))

                self.assertFalse(result)
                self.assertIn("MemoryError", "\n".join(logs.output))
                self.assertIn("Unable to replace the placeholders", handler.run_details)
                self.assertEqual(data, responses.calls[-1].request.body)

    @responses.activate
    def test_02a_an_inline_url_names_the_template_problem_when_the_redirect_target_can_not_be_parsed(self):
        # requests raises a ValueError for this target of the redirect, no error of its own
        responses.add(responses.POST, self.INLINE_URL, status=302, headers={"Location": "http://[bad"})
        handler = WebHookHandler()

        with self.assertLogs("privacyidea.lib.eventhandler.webhookeventhandler", level="WARNING"):
            result = handler.do(WHEH_ACTION_TYPE.POST_WEBHOOK, options=self._make_options(
                self._make_g(), {"URL": self.INLINE_URL, "content_type": ContentType.URLENCODED,
                                 "data": "user={user&realm={realm}", "replace": True}))

        self.assertFalse(result)
        self.assertIn("could not be called (ValueError)", handler.run_details)
        self.assertIn("Unable to replace the placeholders", handler.run_details)

    @responses.activate
    def test_02a_an_inline_url_names_the_template_problem_also_when_the_delivery_failed(self):
        responses.add(responses.POST, self.INLINE_URL, status=500)
        handler = WebHookHandler()

        with self.assertLogs("privacyidea.lib.eventhandler.webhookeventhandler", level="WARNING"):
            handler.do(WHEH_ACTION_TYPE.POST_WEBHOOK, options=self._make_options(
                self._make_g(), {"URL": self.INLINE_URL, "content_type": ContentType.URLENCODED,
                                 "data": "user={user&realm={realm}", "replace": True}))

        self.assertIn("HTTP 500", handler.run_details)
        self.assertIn("Unable to replace the placeholders", handler.run_details)

    @responses.activate
    def test_02a_a_value_that_is_deeply_nested_json_is_reported(self):
        # Without the encoding, the value of the client is put into the text as it is. The depth at which the JSON
        # parser stops depends on the Python version and the size of the stack, so the parser of the key check is
        # made to stop here.
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        set_webhook("siem", url=self.WEBHOOK_URL, content_type=ContentType.JSON, encode_values=False)
        g = self._make_g()
        g.client_ip = "[" * 100000
        handler = WebHookHandler()
        parser = mock.Mock(wraps=json)
        parser.loads.side_effect = RecursionError

        with (self.assertLogs("privacyidea.lib.eventhandler.webhookeventhandler", level="WARNING"),
              mock.patch("privacyidea.lib.webhook.json", parser)):
            result = handler.do(WHEH_ACTION_TYPE.POST_WEBHOOK, options=self._make_options(
                g, {"webhook": "siem", "data": "{client_ip}", "replace": True}))

        self.assertFalse(result)
        self.assertIn("Unable to replace the placeholders", handler.run_details)
        self.assertEqual("{client_ip}", responses.calls[0].request.body)

    @responses.activate
    def test_02a_a_template_that_is_nested_too_deeply_is_reported(self):
        # The first template is nested too deeply for the substitution of its values. Python 3.11 stops already in
        # the JSON parser. For the second template, the parser is made to stop, because the depth at which it stops
        # depends on the Python version and the size of the stack.
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        set_webhook("siem", url=self.WEBHOOK_URL, content_type=ContentType.JSON)
        parser = mock.Mock(wraps=json)
        parser.loads.side_effect = RecursionError
        for data, json_module in (("[" * 3000 + "]" * 3000, json), ("[[1]]", parser)):
            with self.subTest(data=data[:20]):
                handler = WebHookHandler()

                with (self.assertLogs("privacyidea.lib.eventhandler.webhookeventhandler", level="WARNING"),
                      mock.patch("privacyidea.lib.eventhandler.webhookeventhandler.json", json_module)):
                    result = handler.do(WHEH_ACTION_TYPE.POST_WEBHOOK, options=self._make_options(
                        self._make_g(), {"webhook": "siem", "data": data, "replace": True}))

                self.assertFalse(result)
                self.assertIn("Unable to replace the placeholders", handler.run_details)
                self.assertEqual(data, responses.calls[-1].request.body)

    @responses.activate
    def test_02a_a_key_that_replaces_another_key_is_reported(self):
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        set_webhook("siem", url=self.WEBHOOK_URL)
        g = self._make_g()
        g.client_ip = "severity"
        handler = WebHookHandler()

        with self.assertLogs("privacyidea.lib.eventhandler.webhookeventhandler", level="WARNING"):
            result = handler.do(WHEH_ACTION_TYPE.POST_WEBHOOK, options=self._make_options(
                g, {"webhook": "siem", "data": '{"severity": "high", "{client_ip}": "low"}', "replace": True}))

        self.assertFalse(result)
        self.assertEqual('{"severity": "high", "{client_ip}": "low"}', responses.calls[0].request.body)

    @responses.activate
    def test_02a_a_failed_delivery_also_names_the_template_problem(self):
        responses.add(responses.POST, self.WEBHOOK_URL, status=500)
        set_webhook("siem", url=self.WEBHOOK_URL, content_type=ContentType.URLENCODED)
        handler = WebHookHandler()

        with self.assertLogs("privacyidea.lib.eventhandler.webhookeventhandler", level="WARNING"):
            handler.do(WHEH_ACTION_TYPE.POST_WEBHOOK, options=self._make_options(
                self._make_g(), {"webhook": "siem", "data": "user={user&realm={realm}", "replace": True}))

        self.assertIn("HTTP 500", handler.run_details)
        self.assertIn("Unable to replace the placeholders", handler.run_details)

    @responses.activate
    def test_02a_a_malformed_string_in_a_json_document_is_reported(self):
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        set_webhook("siem", url=self.WEBHOOK_URL)
        handler = WebHookHandler()

        with self.assertLogs("privacyidea.lib.eventhandler.webhookeventhandler", level="WARNING"):
            result = handler.do(WHEH_ACTION_TYPE.POST_WEBHOOK, options=self._make_options(
                self._make_g(), {"webhook": "siem", "data": '{"text": "login {client_ip"}', "replace": True}))

        self.assertFalse(result)
        self.assertIn("Unable to replace the placeholders", handler.run_details)
        self.assertEqual('{"text": "login {client_ip"}', responses.calls[0].request.body)

    @responses.activate
    def test_02a_a_malformed_template_is_sent_unchanged_and_reported(self):
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        set_webhook("siem", url=self.WEBHOOK_URL, content_type=ContentType.URLENCODED)
        handler = WebHookHandler()

        with self.assertLogs("privacyidea.lib.eventhandler.webhookeventhandler", level="WARNING"):
            result = handler.do(WHEH_ACTION_TYPE.POST_WEBHOOK, options=self._make_options(
                self._make_g(), {"webhook": "siem", "data": "user={user&realm={realm}", "replace": True}))

        self.assertFalse(result)
        self.assertIn("Unable to replace the placeholders", handler.run_details)
        self.assertEqual("user={user&realm={realm}", responses.calls[0].request.body)

    @responses.activate
    def test_02b_an_inline_content_type_can_not_override_the_webhook(self):
        """
        The webhook owns the content type as it owns the URL. A stored inline value - left over
        from before the handler was converted, or written straight to the API - must not reach
        the request, or a handler option would silently re-describe what the webhook sends.
        """
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        set_webhook("siem", url=self.WEBHOOK_URL, content_type=ContentType.URLENCODED)

        opts = self._make_options(self._make_g(),
                                  {"webhook": "siem",
                                   "URL": self.INLINE_URL,
                                   "content_type": ContentType.JSON,
                                   "data": "a=1"})
        self.assertTrue(self._do_webhook(opts))

        request = responses.calls[0].request
        self.assertEqual(self.WEBHOOK_URL, request.url)
        self.assertEqual(ContentType.URLENCODED, request.headers["Content-Type"])

    @responses.activate
    def test_02c_empty_inline_options_alongside_a_webhook_change_nothing(self):
        # The shape a definition saved by the WebUI used to have: URL and content_type stored as
        # empty rows. They must be as inert as their absence.
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        set_webhook("siem", url=self.WEBHOOK_URL, content_type=ContentType.JSON)

        opts = self._make_options(self._make_g(),
                                  {"webhook": "siem", "URL": "", "content_type": "",
                                   "data": '{"a": 1}'})
        self.assertTrue(self._do_webhook(opts))

        request = responses.calls[0].request
        self.assertEqual(self.WEBHOOK_URL, request.url)
        self.assertEqual(ContentType.JSON, request.headers["Content-Type"])

    @responses.activate
    def test_03_unknown_webhook_sends_nothing(self):
        """A dangling reference is a configuration error, not a request."""
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)

        opts = self._make_options(self._make_g(),
                                  {"webhook": "does-not-exist", "data": "x"})
        with mock.patch("logging.Logger.warning") as mock_log:
            self.assertFalse(self._do_webhook(opts))
            mock_log.assert_any_call(
                "The webhook 'does-not-exist' configured in this event handler does not exist.")
        self.assertEqual(len(responses.calls), 0)

    @responses.activate
    def test_04_failing_webhook_is_reported_not_raised(self):
        responses.add(responses.POST, self.WEBHOOK_URL, json={"no": True}, status=500)
        set_webhook("siem", url=self.WEBHOOK_URL)

        opts = self._make_options(self._make_g(),
                                  {"webhook": "siem", "data": '{"a": 1}'})
        self.assertFalse(self._do_webhook(opts))

    @responses.activate
    def test_05_tags_are_replaced_as_json(self):
        """The webhook's content type decides how the payload is substituted."""
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        set_webhook("siem", url=self.WEBHOOK_URL, content_type="application/json")

        builder = EnvironBuilder(method='POST', data={'serial': "SPASS01"}, headers={})
        req = Request(builder.get_environ())
        req.all_data = {"serial": "SPASS01"}

        opts = self._make_options(
            self._make_g(),
            {"webhook": "siem", "replace": True,
             "data": '{"user": "{logged_in_user}", "serial": "{token_serial}"}'},
            request=req)
        self.assertTrue(self._do_webhook(opts))

        posted = json.loads(responses.calls[0].request.body)
        self.assertEqual(posted["user"], "hans")
        self.assertEqual(posted["serial"], "SPASS01")

    @responses.activate
    def test_05d_a_content_type_with_parameters_is_still_json(self):
        """
        A Content-Type is a media type plus optional parameters, and the field that stores it
        offers "any valid MIME type". Comparing the whole string sends the document down the
        plain-text branch, where str.format() reads its own braces as placeholder syntax and
        raises - leaving the template unreplaced while the delivery still reports success.
        """
        for content_type in ("application/json; charset=utf-8",
                             "APPLICATION/JSON ;charset=UTF-8",
                             "application/json"):
            with self.subTest(content_type=content_type):
                responses.reset()
                responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
                set_webhook("siem", url=self.WEBHOOK_URL, content_type=content_type)

                opts = self._make_options(
                    self._make_g(),
                    {"webhook": "siem", "replace": True,
                     "data": '{"user": "{logged_in_user}"}'})
                self.assertTrue(self._do_webhook(opts))

                self.assertEqual({"user": "hans"},
                                 json.loads(responses.calls[0].request.body))

    @responses.activate
    def test_05e_a_quote_is_still_escaped_under_a_parameterised_content_type(self):
        # The document-safe path is the whole reason the JSON branch exists, so the parameters
        # must not cost it either.
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        set_webhook("siem", url=self.WEBHOOK_URL,
                    content_type="application/json; charset=utf-8")

        builder = EnvironBuilder(method="POST", data={"serial": 'SP"01'}, headers={})
        req = Request(builder.get_environ())
        req.all_data = {"serial": 'SP"01'}

        opts = self._make_options(
            self._make_g(),
            {"webhook": "siem", "replace": True,
             "data": '{"serial": "{token_serial}"}'},
            request=req)
        self.assertTrue(self._do_webhook(opts))

        self.assertEqual('SP"01', json.loads(responses.calls[0].request.body)["serial"])

    @responses.activate
    def test_05b_a_plain_text_payload_is_replaced_under_a_json_webhook(self):
        """
        The payload decides how it is substituted, not only the content type. Substituting a JSON
        body key by key exists so a tag carrying a quote cannot break the document - a reason that
        does not apply to a payload which is not a document. Before, json.loads() simply raised and
        the text was returned untouched, which in the UI is indistinguishable from `replace` being
        switched off: the admin sees the placeholders arrive verbatim at the endpoint.
        """
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        set_webhook("siem", url=self.WEBHOOK_URL, content_type="application/json")

        builder = EnvironBuilder(method="POST", data={"serial": "SPASS01"}, headers={})
        req = Request(builder.get_environ())
        req.all_data = {"serial": "SPASS01"}

        opts = self._make_options(
            self._make_g(),
            {"webhook": "siem", "replace": True,
             "data": "this is the handler {token_serial}, {logged_in_user}"},
            request=req)
        self.assertTrue(self._do_webhook(opts))

        self.assertEqual("this is the handler SPASS01, hans", responses.calls[0].request.body)

    @responses.activate
    def test_05c_a_json_payload_is_still_substituted_key_by_key(self):
        # The fallback must not cost the document-safe path: a value carrying a quote still has to
        # be escaped into the JSON rather than pasted into the text.
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        set_webhook("siem", url=self.WEBHOOK_URL, content_type="application/json")

        builder = EnvironBuilder(method="POST", data={"serial": 'SP"01'}, headers={})
        req = Request(builder.get_environ())
        req.all_data = {"serial": 'SP"01'}

        opts = self._make_options(
            self._make_g(),
            {"webhook": "siem", "replace": True, "data": '{"serial": "{token_serial}"}'},
            request=req)
        self.assertTrue(self._do_webhook(opts))

        self.assertEqual({"serial": 'SP"01'}, json.loads(responses.calls[0].request.body))

    @responses.activate
    def test_06_tags_are_replaced_as_plain_text(self):
        """A non-JSON webhook substitutes the payload as plain text."""
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        set_webhook("siem", url=self.WEBHOOK_URL,
                    content_type="application/x-www-form-urlencoded")

        opts = self._make_options(self._make_g(),
                                  {"webhook": "siem", "replace": True,
                                   "data": "user={logged_in_user}"})
        self.assertTrue(self._do_webhook(opts))

        self.assertEqual(responses.calls[0].request.body, "user=hans")

    @responses.activate
    def test_07_empty_data_falls_back_to_the_default_payload(self):
        """An empty payload lets the webhook's own default_payload apply."""
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        set_webhook("siem", url=self.WEBHOOK_URL, default_payload='{"from": "webhook"}')

        opts = self._make_options(self._make_g(), {"webhook": "siem", "data": ""})
        self.assertTrue(self._do_webhook(opts))

        self.assertEqual(responses.calls[0].request.body, '{"from": "webhook"}')

    @responses.activate
    def test_07b_the_default_payload_is_sent_unchanged(self):
        # Placeholders are replaced only in the handler's own data. The default payload is shared
        # with conditional access policies, which know other placeholders.
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        set_webhook("siem", url=self.WEBHOOK_URL, default_payload='{"user": "{username}"}')

        opts = self._make_options(self._make_g(), {"webhook": "siem", "data": "", "replace": True})
        self.assertTrue(self._do_webhook(opts))

        self.assertEqual(responses.calls[0].request.body, '{"user": "{username}"}')

    @responses.activate
    def test_08_the_url_is_never_logged(self):
        """The webhook object may embed a token in its URL; log the name instead."""
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        set_webhook("siem", url=self.WEBHOOK_URL)

        opts = self._make_options(self._make_g(), {"webhook": "siem", "data": "x"})
        with self.assertLogs("privacyidea.lib.eventhandler.webhookeventhandler",
                             level="INFO") as logs:
            self.assertTrue(self._do_webhook(opts))
        self.assertTrue(any("siem" in line for line in logs.output))
        self.assertFalse(any(self.WEBHOOK_URL in line for line in logs.output))

    @responses.activate
    def test_09_inline_definition_still_fires(self):
        """The legacy reader stays: a definition without a webhook keeps working."""
        responses.add(responses.POST, self.INLINE_URL, json={"ok": True}, status=200)

        opts = self._make_options(self._make_g(),
                                  {"URL": self.INLINE_URL,
                                   "content_type": ContentType.JSON,
                                   "data": '{"a": 1}'})
        self.assertTrue(self._do_webhook(opts))

        self.assertEqual(len(responses.calls), 1)
        self.assertEqual(responses.calls[0].request.url, self.INLINE_URL)

    def test_10_the_dropdown_offers_the_configured_webhooks(self):
        set_webhook("siem", url=self.WEBHOOK_URL)
        set_webhook("ticket", url=self.WEBHOOK_URL)

        options = WebHookHandler().actions[WHEH_ACTION_TYPE.POST_WEBHOOK]
        self.assertEqual(options["webhook"]["value"], ["siem", "ticket"])
        # The inline fields are no longer mandatory, since a webhook may
        # supply the endpoint instead.
        self.assertFalse(options["URL"]["required"])
        self.assertFalse(options["content_type"]["required"])

    def test_10b_only_the_webhook_is_mandatory(self):
        """
        `webhook` is the one option a handler cannot do without: the endpoint lives on the webhook,
        and `URL` is no longer editable, so a handler saved without one has nowhere to post.

        The others each have a meaningful empty state, and requiring them would only block a valid
        configuration:

        * `data` empty is what makes the selected webhook's own default_payload apply - the reason
          the payload lives on the webhook object at all
        * `replace` off is a plain choice, and the editor counts an untouched checkbox as empty, so
          a required one cannot be saved until it has been switched on once
        * `URL` / `content_type` are shown, not set; they mirror the selected webhook
        """
        options = WebHookHandler().actions[WHEH_ACTION_TYPE.POST_WEBHOOK]

        required = sorted(name for name, option in options.items() if option.get("required"))
        self.assertListEqual(["webhook"], required)

    @responses.activate
    def test_10c_an_empty_payload_sends_the_webhooks_own_default(self):
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        set_webhook("siem", url=self.WEBHOOK_URL, default_payload='{"source": "privacyidea"}')

        opts = self._make_options(self._make_g(), {"webhook": "siem"})
        self.assertTrue(self._do_webhook(opts))

        self.assertEqual({"source": "privacyidea"}, json.loads(responses.calls[0].request.body))

    # --- audit (run_details lands in the audit "info" column, see lib.event) ---

    def _run(self, options, action=WHEH_ACTION_TYPE.POST_WEBHOOK):
        """Run the handler and hand back the object, so its run_details can be read."""
        handler = WebHookHandler()
        return handler.do(action, options=options), handler

    @responses.activate
    def test_11_a_fired_webhook_is_audited_by_identifier_and_status(self):
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        set_webhook("siem", url=self.WEBHOOK_URL)

        result, handler = self._run(self._make_options(
            self._make_g(), {"webhook": "siem", "data": '{"a": 1}'}))

        self.assertTrue(result)
        self.assertEqual("webhook 'siem': HTTP 200", handler.run_details)

    @responses.activate
    def test_12_a_failing_webhook_is_audited_with_the_reason(self):
        responses.add(responses.POST, self.WEBHOOK_URL, json={"no": True}, status=500)
        set_webhook("siem", url=self.WEBHOOK_URL)

        result, handler = self._run(self._make_options(
            self._make_g(), {"webhook": "siem", "data": '{"a": 1}'}))

        self.assertFalse(result)
        self.assertIn("siem", handler.run_details)
        self.assertIn("500", handler.run_details)

    @responses.activate
    def test_13_the_audit_entry_never_carries_the_webhook_url(self):
        """
        The URL is a property of the webhook object, not of the handler definition, so it appears
        nowhere else in the audit entry - and it may embed a token. A transport error quotes the
        endpoint it failed on, which is the way it would otherwise get in.
        """
        secret_url = "https://siem.example.com/t/SUPERSECRETTOKEN"
        responses.add(responses.POST, secret_url,
                      body=requests.exceptions.ConnectionError(
                          "HTTPSConnectionPool(host='siem.example.com', port=443): "
                          "Max retries exceeded with url: /t/SUPERSECRETTOKEN"))
        set_webhook("siem", url=secret_url)

        result, handler = self._run(self._make_options(
            self._make_g(), {"webhook": "siem", "data": '{"a": 1}'}))

        self.assertFalse(result)
        self.assertNotIn("SUPERSECRETTOKEN", handler.run_details)
        self.assertIn("siem", handler.run_details)

    @responses.activate
    def test_14_a_dangling_reference_is_audited(self):
        _, handler = self._run(self._make_options(
            self._make_g(), {"webhook": "does-not-exist", "data": "x"}))

        self.assertEqual("webhook 'does-not-exist' is not configured", handler.run_details)

    @responses.activate
    def test_15_the_inline_path_is_audited_too(self):
        # The pre-3.15 shape. The audit entry names its server, but not the path of the URL, which
        # can embed a token.
        responses.add(responses.POST, self.INLINE_URL, json={"ok": True}, status=200)

        result, handler = self._run(self._make_options(
            self._make_g(), {"URL": self.INLINE_URL,
                             "content_type": ContentType.JSON,
                             "data": '{"a": 1}'}))

        self.assertTrue(result)
        self.assertEqual(f"{self.INLINE_ORIGIN}: HTTP 200", handler.run_details)

    @responses.activate
    def test_16_the_inline_path_obeys_the_outbound_guard(self):
        """
        The inline shape does not go through fire_webhook(), so without its own check it would be
        the one way to reach an address the guard refuses - and it is the older, more widely used
        shape, configured by whoever holds eventhandling_write rather than webhook_write.
        """
        self.app.config["PI_OUTBOUND_GUARD"] = "enforce"
        try:
            responses.add(responses.POST, self.INLINE_URL, json={"ok": True}, status=200)

            with mock.patch("socket.getaddrinfo",
                            return_value=[(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP,
                                           "", ("127.0.0.1", 80))]):
                result, handler = self._run(self._make_options(
                    self._make_g(), {"URL": self.INLINE_URL,
                                     "content_type": ContentType.JSON,
                                     "data": '{"a": 1}'}))

            self.assertFalse(result)
            self.assertIn("outbound request guard", handler.run_details)
            self.assertEqual(0, len(responses.calls))
        finally:
            self.app.config.pop("PI_OUTBOUND_GUARD", None)

    @responses.activate
    def test_16a_a_rejection_of_the_inline_path_names_the_template_problem(self):
        self.app.config["PI_OUTBOUND_GUARD"] = "enforce"
        try:
            with mock.patch("socket.getaddrinfo",
                            return_value=[(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP,
                                           "", ("127.0.0.1", 80))]):
                with self.assertLogs("privacyidea.lib.eventhandler.webhookeventhandler", level="WARNING"):
                    result, handler = self._run(self._make_options(
                        self._make_g(), {"URL": self.INLINE_URL, "content_type": ContentType.URLENCODED,
                                         "data": "user={user&realm={realm}", "replace": True}))

            self.assertFalse(result)
            self.assertIn("outbound request guard", handler.run_details)
            self.assertIn("Unable to replace the placeholders", handler.run_details)
            self.assertEqual(0, len(responses.calls))
        finally:
            self.app.config.pop("PI_OUTBOUND_GUARD", None)

    @responses.activate
    def test_16b_a_rejection_of_the_inline_path_does_not_log_the_url(self):
        # The guard quotes a URL it cannot parse in full, so the path with its token reaches the
        # warning unless it is redacted, as fire_webhook() does.
        secret_url = "https://hooks.example:abc/t/SUPERSECRETTOKEN"
        self.app.config["PI_OUTBOUND_GUARD"] = "enforce"
        try:
            with self.assertLogs("privacyidea.lib.eventhandler.webhookeventhandler",
                                 level="WARNING") as logs:
                result, handler = self._run(self._make_options(
                    self._make_g(), {"URL": secret_url,
                                     "content_type": ContentType.JSON,
                                     "data": '{"a": 1}'}))

            self.assertFalse(result)
            everything = "\n".join(logs.output)
            self.assertIn("could not determine a host and a port", everything)
            self.assertNotIn("SUPERSECRETTOKEN", everything)
            self.assertEqual(0, len(responses.calls))
        finally:
            self.app.config.pop("PI_OUTBOUND_GUARD", None)

    @responses.activate
    def test_17_the_inline_path_still_sends_while_the_guard_is_off(self):
        # The default, and the upgrade-safety case: an installation that has not opted in must see
        # the behaviour of privacyIDEA 3.14 and older.
        self.app.config.pop("PI_OUTBOUND_GUARD", None)
        responses.add(responses.POST, self.INLINE_URL, json={"ok": True}, status=200)

        with mock.patch("socket.getaddrinfo",
                        return_value=[(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP,
                                       "", ("127.0.0.1", 80))]):
            result, _ = self._run(self._make_options(
                self._make_g(), {"URL": self.INLINE_URL,
                                 "content_type": ContentType.JSON,
                                 "data": '{"a": 1}'}))

        self.assertTrue(result)
        self.assertEqual(1, len(responses.calls))

    @responses.activate
    def test_17b_an_unfollowed_redirect_is_a_failure(self):
        """
        Only enforce withholds a redirect, and then nothing is delivered - so reporting the run as
        successful would put a notification in the audit log that never arrived. An endpoint
        answering 301/302 is ordinary (an http->https rewrite, a load balancer), which is why
        fire_webhook() draws the same line for a webhook object.
        """
        self.app.config["PI_OUTBOUND_GUARD"] = "enforce"
        try:
            responses.add(responses.POST, self.INLINE_URL, status=302,
                          headers={"Location": "https://elsewhere.example/x"})
            responses.add(responses.GET, "https://elsewhere.example/x", json={}, status=200)

            with mock.patch("socket.getaddrinfo",
                            return_value=[(socket.AF_INET, socket.SOCK_STREAM,
                                           socket.IPPROTO_TCP, "", ("203.0.113.5", 443))]):
                result, handler = self._run(self._make_options(
                    self._make_g(), {"URL": self.INLINE_URL,
                                     "content_type": ContentType.JSON,
                                     "data": '{"a": 1}'}))

            self.assertFalse(result)
            self.assertIn("302", handler.run_details)
            self.assertIn("nothing was delivered", handler.run_details)
            # The redirect was not followed, so exactly one request went out.
            self.assertEqual(1, len(responses.calls))
        finally:
            self.app.config.pop("PI_OUTBOUND_GUARD", None)

    @responses.activate
    def test_17c_a_redirect_is_still_followed_while_the_guard_is_off(self):
        # The upgrade-safety case: an installation that has not opted in keeps delivering through
        # the redirect and keeps reporting success.
        self.app.config.pop("PI_OUTBOUND_GUARD", None)
        responses.add(responses.POST, self.INLINE_URL, status=302,
                      headers={"Location": "https://elsewhere.example/x"})
        responses.add(responses.GET, "https://elsewhere.example/x", json={}, status=200)

        result, handler = self._run(self._make_options(
            self._make_g(), {"URL": self.INLINE_URL,
                             "content_type": ContentType.JSON,
                             "data": '{"a": 1}'}))

        self.assertTrue(result)
        self.assertEqual(f"{self.INLINE_ORIGIN}: HTTP 200", handler.run_details)
        self.assertEqual(2, len(responses.calls))

    @responses.activate
    def test_17d_an_http_error_status_is_a_failure_under_enforce(self):
        # A receiver that answers with an error status did not take the data, with or without the
        # guard. The audit entry records the status.
        self.app.config["PI_OUTBOUND_GUARD"] = "enforce"
        try:
            responses.add(responses.POST, self.INLINE_URL, json={"no": True}, status=500)

            with mock.patch("socket.getaddrinfo",
                            return_value=[(socket.AF_INET, socket.SOCK_STREAM,
                                           socket.IPPROTO_TCP, "", ("203.0.113.5", 443))]):
                result, handler = self._run(self._make_options(
                    self._make_g(), {"URL": self.INLINE_URL,
                                     "content_type": ContentType.JSON,
                                     "data": '{"a": 1}'}))

            self.assertFalse(result)
            self.assertEqual(f"{self.INLINE_ORIGIN}: HTTP 500", handler.run_details)
        finally:
            self.app.config.pop("PI_OUTBOUND_GUARD", None)

    @responses.activate
    def test_18_the_inline_path_guards_the_proxy_from_the_environment(self):
        """
        requests runs with trust_env=True, so http(s)_proxy in the server's environment is used
        for the inline post even though this shape cannot configure a proxy of its own. Checking
        the destination would then protect against nothing: the connection goes to the proxy,
        which resolves the destination itself.
        """
        self.app.config["PI_OUTBOUND_GUARD"] = "enforce"
        try:
            responses.add(responses.POST, self.INLINE_URL, json={"ok": True}, status=200)
            dns = _fake_getaddrinfo({"inline.example.com": ["203.0.113.5"],
                                     "proxy.internal": ["10.9.9.9"]})

            with patch.dict(os.environ,
                            {"https_proxy": "https://proxy.internal:3128"}, clear=False):
                with mock.patch("socket.getaddrinfo", dns):
                    result, handler = self._run(self._make_options(
                        self._make_g(), {"URL": self.INLINE_URL,
                                         "content_type": ContentType.JSON,
                                         "data": '{"a": 1}'}))

            # The destination is public, but the environment proxy the connection actually goes
            # to resolves into blocked space.
            self.assertFalse(result)
            self.assertIn("outbound request guard", handler.run_details)
            self.assertEqual(0, len(responses.calls))
        finally:
            self.app.config.pop("PI_OUTBOUND_GUARD", None)

    @responses.activate
    def test_20_the_inline_shape_is_reported_as_deprecated_once_per_definition(self):
        """
        The handler definition is the unit, not the event: a WebHook handler on validate_check
        fires on every authentication, and a warning per request would bury what it says.
        """
        import privacyidea.lib.eventhandler.webhookeventhandler as weh
        weh._INLINE_DEPRECATION_REPORTED.clear()
        self.addCleanup(weh._INLINE_DEPRECATION_REPORTED.clear)
        responses.add(responses.POST, self.INLINE_URL, json={"ok": True}, status=200)
        options = self._make_options(self._make_g(),
                                     {"URL": self.INLINE_URL,
                                      "content_type": ContentType.JSON,
                                      "data": '{"a": 1}'})
        options["handler_def"]["id"] = 7
        options["handler_def"]["name"] = "Coffee maker"

        with mock.patch.object(weh.log, "warning") as mock_warning:
            self.assertTrue(self._run(options)[0])
            self.assertTrue(self._run(options)[0])

        deprecations = [call.args[0] for call in mock_warning.call_args_list
                        if "deprecated" in call.args[0]]
        self.assertEqual(1, len(deprecations), deprecations)
        self.assertIn("Coffee maker", deprecations[0])
        self.assertIn("3.16", deprecations[0])
        # Both runs still delivered - a deprecation notice must not change what the handler does.
        self.assertEqual(2, len(responses.calls))

    @responses.activate
    def test_21_a_webhook_object_is_not_reported_as_deprecated(self):
        import privacyidea.lib.eventhandler.webhookeventhandler as weh
        weh._INLINE_DEPRECATION_REPORTED.clear()
        self.addCleanup(weh._INLINE_DEPRECATION_REPORTED.clear)
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        set_webhook("siem", url=self.WEBHOOK_URL)

        with mock.patch.object(weh.log, "warning") as mock_warning:
            self.assertTrue(self._do_webhook(self._make_options(
                self._make_g(), {"webhook": "siem", "data": '{"a": 1}'})))

        self.assertEqual([], [call.args[0] for call in mock_warning.call_args_list
                              if "deprecated" in call.args[0]])

    @responses.activate
    def test_19_no_proxy_puts_the_inline_destination_back_in_scope(self):
        # The other half: get_environ_proxies() applies no_proxy, so a destination excluded there
        # is checked as itself rather than as a proxy it never goes through.
        self.app.config["PI_OUTBOUND_GUARD"] = "enforce"
        try:
            responses.add(responses.POST, self.INLINE_URL, json={"ok": True}, status=200)
            dns = _fake_getaddrinfo({"inline.example.com": ["203.0.113.5"]})

            with patch.dict(os.environ,
                            {"https_proxy": "https://proxy.internal:3128",
                             "no_proxy": "inline.example.com"}, clear=False):
                with mock.patch("socket.getaddrinfo", dns):
                    result, _ = self._run(self._make_options(
                        self._make_g(), {"URL": self.INLINE_URL,
                                         "content_type": ContentType.JSON,
                                         "data": '{"a": 1}'}))

            self.assertTrue(result)
            self.assertEqual(1, len(responses.calls))
        finally:
            self.app.config.pop("PI_OUTBOUND_GUARD", None)


class ImportInlineWebhookHandlerTestCase(MyTestCase):
    """
    pi-manage config import converting the pre-3.15 inline WebHook shape.

    An import is not an upgrade: a configuration exported from 3.14 or older re-creates the inline
    options on an installation that migrated long ago, where no migration will ever see them
    again. See https://github.com/privacyidea/privacyidea/issues/5751
    """

    URL = "https://inline.example.com/hook"

    def setUp(self):
        super().setUp()
        self._cleanup()

    def tearDown(self):
        self._cleanup()
        super().tearDown()

    @staticmethod
    def _cleanup():
        for handler in EventConfiguration().events:
            delete_event(handler["id"])
        for webhook in Webhook.query.all():
            webhook.delete()

    @staticmethod
    def _exported(name="Coffee maker", options=None, handlermodule="WebHook",
                  action="post_webhook", handler_id=1):
        """A single entry as export_event() writes it for a pre-3.15 definition."""
        return [{
            "id": handler_id,
            "name": name,
            "active": True,
            "ordering": 0,
            "position": "post",
            "abort_on_error": False,
            "event": ["validate_check"],
            "handlermodule": handlermodule,
            "action": action,
            "condition": None,
            "conditions": {},
            "options": options if options is not None else {
                "URL": "https://inline.example.com/hook",
                "content_type": "application/json",
                "data": '{"a": 1}',
            },
        }]

    def test_an_inline_definition_gets_a_webhook_object(self):
        import_event(self._exported())

        handler = EventConfiguration().events[0]
        identifier = handler["options"]["webhook"]
        self.assertEqual(f"from_Coffee_maker_{handler['id']}", identifier)

        webhook = get_webhook(identifier)
        self.assertEqual(self.URL, webhook["url"])
        self.assertEqual("application/json", webhook["content_type"])
        self.assertEqual("POST", webhook["http_method"])
        self.assertEqual("none", webhook["auth_type"])
        self.assertTrue(webhook["verify_tls"])
        # The inline shape's fixed TIMEOUT, so the imported handler behaves as it did.
        self.assertEqual(10, webhook["timeout"])
        # The inline handler put the values of the placeholders into a form-encoded payload as they are.
        self.assertFalse(webhook["encode_values"])
        self.assertTrue(webhook["description"].startswith(IMPORT_MARKER), webhook["description"])

    def test_the_rest_of_the_definition_survives_the_conversion(self):
        """
        The conversion must touch nothing but the options. Writing the link through a second
        set_event() did: the fields that call is not given fall back to the signature defaults,
        so action became "" - and a handler whose action do() does not recognise never fires
        again - while position, ordering and active were reset too.
        """
        exported = self._exported()
        exported[0].update(action="post_webhook", active=False, ordering=3, position="pre")

        import_event(exported)

        handler = EventConfiguration().events[0]
        self.assertEqual("post_webhook", handler["action"])
        self.assertFalse(handler["active"])
        self.assertEqual(3, handler["ordering"])
        self.assertEqual("pre", handler["position"])
        # ...and the conversion still happened.
        self.assertIn("webhook", handler["options"])

    def test_the_inline_options_are_kept(self):
        # Exactly as the migration keeps them: the webhook option wins in do(), and they stay
        # readable until the release that removes the inline shape drops them.
        import_event(self._exported())

        options = EventConfiguration().events[0]["options"]
        self.assertEqual(self.URL, options["URL"])
        self.assertEqual("application/json", options["content_type"])
        self.assertEqual('{"a": 1}', options["data"])

    def test_a_legacy_content_type_is_normalised(self):
        import_event(self._exported(options={"URL": self.URL, "content_type": "urlencoded"}))

        identifier = EventConfiguration().events[0]["options"]["webhook"]
        self.assertEqual("application/x-www-form-urlencoded",
                         get_webhook(identifier)["content_type"])

    def test_a_definition_without_a_content_type_is_reported(self):
        # The inline handler sends nothing without a content type. A webhook would send as JSON, so the import would
        # start to send for the handler.
        for options in ({"URL": self.URL}, {"URL": self.URL, "content_type": ""}):
            with self.subTest(options=options):
                with self.assertRaises(ConfigAdminError) as caught:
                    import_event(self._exported(options=options))

                self.assertIn("it has no content_type", str(caught.exception))
                self.assertEqual([], EventConfiguration().events)
                self.assertEqual(0, Webhook.query.count())

    def test_a_definition_with_another_mime_type_is_reported(self):
        # The inline handler sends only JSON and urlencoded data, also if the content type is another valid MIME type.
        with self.assertRaises(ConfigAdminError) as caught:
            import_event(self._exported(options={"URL": self.URL, "content_type": "text/plain"}))

        self.assertIn("'text/plain' is neither", str(caught.exception))
        self.assertEqual([], EventConfiguration().events)
        self.assertEqual(0, Webhook.query.count())

    def test_a_url_that_is_not_text_is_reported(self):
        from privacyidea.lib.event import inline_webhook_defect

        reason = inline_webhook_defect({"name": "Coffee", "handlermodule": "WebHook",
                                        "options": {"URL": 5, "content_type": "json"}})

        self.assertEqual("no webhook can be created from it: The parameter 'url' must be a string, not int.", reason)

    def test_a_url_without_a_scheme_is_reported_and_the_others_are_imported(self):
        # The inline handler sends nothing to such a URL, and a webhook can not be created with it.
        def exported_handlers() -> list[dict]:
            broken = self._exported(name="Broken", options={"URL": "inline.example.com/hook",
                                                            "content_type": "application/json"}, handler_id=1)
            return broken + self._exported(name="Intact", handler_id=2)

        with self.assertRaises(ConfigAdminError) as caught:
            import_event(exported_handlers())
        self.assertIn('"Broken" (no webhook can be created from it: The webhook URL must start with',
                      str(caught.exception))
        self.assertNotIn("inline.example.com", str(caught.exception))
        self.assertEqual(["Intact"], [handler["name"] for handler in EventConfiguration().events])
        self.assertEqual(1, Webhook.query.count())

        self._cleanup()
        import_event(exported_handlers(), skip_invalid=True)
        self.assertEqual(["Intact"], [handler["name"] for handler in EventConfiguration().events])
        self.assertEqual(1, Webhook.query.count())

    def test_an_empty_webhook_option_is_replaced_by_the_link(self):
        # An empty webhook option names no webhook, so the inline handler sends. The handler gets one webhook option.
        import_event(self._exported(options={"URL": self.URL, "content_type": "application/json", "webhook": ""}))

        handler = EventConfiguration().events[0]
        self.assertEqual(f"from_Coffee_maker_{handler['id']}", handler["options"]["webhook"])
        self.assertEqual(self.URL, get_webhook(handler["options"]["webhook"])["url"])
        stored_options = db.session.scalars(select(EventHandlerOption).where(
            EventHandlerOption.eventhandler_id == handler["id"], EventHandlerOption.Key == "webhook")).all()
        self.assertEqual(1, len(stored_options))

    @staticmethod
    def _inline_handler_sends(options: dict) -> bool:
        """Return whether the inline WebHook handler sends a request with these options."""
        with responses.RequestsMock(assert_all_requests_are_fired=False) as mocked:
            mocked.add(responses.POST, re.compile(r".*"), status=200)
            try:
                WebHookHandler()._post_inline(options, "{}", False, None, None)
            except Exception:
                # A handler that raises sends nothing as well
                pass
            return len(mocked.calls) == 1

    def test_the_import_and_the_upgrade_convert_the_handlers_that_send(self):
        # The import and the e1f2a3b4c5d6 migration convert exactly the inline WebHook handlers that the inline
        # handler sends for. A handler that sends nothing stays as it is, so that the conversion does not start to
        # send for it.
        from privacyidea.lib.event import inline_webhook_defect
        from privacyidea.migrations.versions.e1f2a3b4c5d6_add_webhook_tables import _inline_defect

        url = "https://hook.example.com/coffee"
        cases = [(url, "application/json"), (url, "json"), (url, "urlencoded"),
                 (url, "application/x-www-form-urlencoded"), ("HTTPS://hook.example.com/coffee", "json"),
                 (f" {url}", "json"), (None, "json"), ("", "json"), ("   ", "json"), (url, None), (url, ""),
                 (url, "text/plain"), (url, "JSON"), (url, "application/json; charset=utf-8"), (url, "nonsense"),
                 ("hook.example.com/coffee", "json"), ("ftp://hook.example.com/coffee", "json"),
                 ("mailto:admin@example.com", "json")]
        for case_url, content_type in cases:
            with self.subTest(url=case_url, content_type=content_type):
                options = {key: value for key, value in (("URL", case_url), ("content_type", content_type))
                           if value is not None}
                sends = self._inline_handler_sends(options)
                handler = {"name": "Coffee maker", "handlermodule": "WebHook", "options": options}
                self.assertEqual(sends, inline_webhook_defect(handler) is None)
                self.assertEqual(sends, _inline_defect(case_url, content_type) is None)

    def test_a_linked_webhook_keeps_its_url_encoding(self):
        # The import does not change a webhook that it links a handler to, also not the URL encoding.
        import_event(self._exported())
        identifier = EventConfiguration().events[0]["options"]["webhook"]
        set_webhook(identifier, encode_values=True)

        import_event(self._exported(options={"URL": self.URL, "content_type": "urlencoded"}))

        self.assertEqual(identifier, EventConfiguration().events[0]["options"]["webhook"])
        self.assertTrue(get_webhook(identifier)["encode_values"])

    def test_a_definition_that_already_names_a_webhook_is_untouched(self):
        set_webhook("siem", url="https://siem.example.com/hook")
        import_event(self._exported(options={"URL": self.URL, "webhook": "siem"}))

        self.assertEqual("siem", EventConfiguration().events[0]["options"]["webhook"])
        # No second webhook was created for it.
        self.assertEqual(["siem"], [w.identifier for w in Webhook.query.all()])

    def test_a_definition_without_a_url_is_reported(self):
        # It sends nothing as it stands and cannot be given a webhook. Storing it would put a
        # handler into the database that the release removing the inline shape cannot repair, so
        # it is not imported - but the import says so rather than passing over it quietly.
        with self.assertRaises(ConfigAdminError) as caught:
            import_event(self._exported(options={"data": '{"a": 1}'}))

        self.assertIn("Coffee maker", str(caught.exception))
        self.assertIn("no URL", str(caught.exception))
        self.assertEqual([], EventConfiguration().events)
        self.assertEqual(0, Webhook.query.count())

    def test_a_definition_with_an_unusable_content_type_is_reported(self):
        # The inline handler refuses the value, so this one sends nothing either. Reading it as
        # JSON would be a guess about what was meant.
        with self.assertRaises(ConfigAdminError) as caught:
            import_event(self._exported(options={"URL": self.URL, "content_type": "nonsense"}))

        self.assertIn("content_type", str(caught.exception))
        self.assertEqual([], EventConfiguration().events)
        self.assertEqual(0, Webhook.query.count())

    def test_skip_invalid_turns_the_failure_into_a_skip(self):
        # What 'pi-manage config import --skip-invalid' is for: import what can be imported and
        # pass over what cannot, instead of failing the whole configuration type.
        import_event(self._exported(options={"URL": self.URL, "content_type": "nonsense"}),
                     skip_invalid=True)

        self.assertEqual([], EventConfiguration().events)
        self.assertEqual(0, Webhook.query.count())

    def test_the_other_definitions_are_imported_either_way(self):
        # A defective definition must not cost the intact ones, with or without the flag - the
        # failure is reported after everything that could be imported has been.
        def exported_handlers() -> list[dict]:
            broken = self._exported(name="Broken", options={"URL": self.URL,
                                                            "content_type": "nonsense"},
                                    handler_id=1)
            return broken + self._exported(name="Intact", handler_id=2)

        with self.assertRaises(ConfigAdminError):
            import_event(exported_handlers())
        self.assertEqual(["Intact"], [h["name"] for h in EventConfiguration().events])
        self.assertEqual(1, Webhook.query.count())

        self._cleanup()
        import_event(exported_handlers(), skip_invalid=True)
        self.assertEqual(["Intact"], [h["name"] for h in EventConfiguration().events])
        self.assertEqual(1, Webhook.query.count())

    def test_a_webhook_definition_without_a_url_is_imported(self):
        # No URL is only a defect in the inline shape. A definition that names a webhook has no
        # business carrying one.
        set_webhook("siem", url="https://siem.example.com/hook")
        import_event(self._exported(options={"webhook": "siem", "data": '{"a": 1}'}))

        self.assertEqual("siem", EventConfiguration().events[0]["options"]["webhook"])

    def test_a_foreign_webhook_of_the_same_name_is_not_hijacked(self):
        # Adopting it would point the handler at an endpoint nobody chose for it. Leaving the
        # handler inline is no answer either - that shape is being removed - so it gets its own
        # webhook under the next free name.
        # The second import updates the same handler, matched by its name, so its webhook gets the same name again.
        # A webhook of that name that the import did not create is foreign.
        import_event(self._exported())
        taken = EventConfiguration().events[0]["options"]["webhook"]
        set_webhook(taken, url="https://somewhere.else.example/hook", description="Created by an administrator")

        import_event(self._exported())

        identifier = EventConfiguration().events[0]["options"]["webhook"]
        self.assertEqual(f"{taken}_2", identifier)
        self.assertEqual(self.URL, get_webhook(identifier)["url"])
        # The foreign webhook keeps its endpoint.
        self.assertEqual("https://somewhere.else.example/hook", get_webhook(taken)["url"])

    def test_several_foreign_webhooks_push_the_name_further_along(self):
        import_event(self._exported())
        base = EventConfiguration().events[0]["options"]["webhook"]
        set_webhook(base, url="https://one.example/hook", description="Created by an administrator")
        set_webhook(f"{base}_2", url="https://two.example/hook")

        import_event(self._exported())

        self.assertEqual(f"{base}_3",
                         EventConfiguration().events[0]["options"]["webhook"])

    def test_importing_the_same_configuration_twice_reuses_its_own_webhook(self):
        import_event(self._exported())
        import_event(self._exported())

        self.assertEqual(1, len(EventConfiguration().events))
        self.assertEqual(1, Webhook.query.count())
        identifier = EventConfiguration().events[0]["options"]["webhook"]
        self.assertEqual(self.URL, get_webhook(identifier)["url"])

    def test_the_import_of_an_old_export_keeps_the_migrated_webhook(self):
        """
        The migration names the webhook of a handler by the same rule as the import, so the import of a 3.14 export
        links the handler to the migrated webhook. The webhook keeps the settings that an administrator gave it after
        the upgrade: the inline options of the export only create a webhook.
        """
        import_event(self._exported())
        migrated = EventConfiguration().events[0]["options"]["webhook"]
        description = f"{MIGRATION_MARKER} - created from the inline options of WebHook event handler 1 (#5751)"
        set_webhook(migrated, url="https://migrated.example.com/hook", description=description, timeout=5,
                    verify_tls=False, auth_type="basic", username="siem", password="siem-password")

        with self.assertLogs("privacyidea.lib.event", level="INFO") as captured:
            import_event(self._exported())

        self.assertEqual(migrated, EventConfiguration().events[0]["options"]["webhook"])
        self.assertEqual(1, Webhook.query.count())
        webhook = get_webhook(migrated)
        self.assertEqual("https://migrated.example.com/hook", webhook["url"])
        self.assertEqual(5, webhook["timeout"])
        self.assertFalse(webhook["verify_tls"])
        self.assertEqual("basic", webhook["auth_type"])
        self.assertEqual("siem", webhook["username"])
        self.assertEqual("siem-password", webhook["password"])
        # restore_snapshot() of the migration removes the webhooks by this marker.
        self.assertEqual(description, webhook["description"])
        # The log says that the URLs differ, but names neither of them
        kept = [line for line in captured.output if "keeps its URL" in line]
        self.assertEqual(1, len(kept), captured.output)
        self.assertNotIn("example.com", kept[0])

    def test_a_second_import_keeps_the_webhook_of_the_first(self):
        # The webhook that the first import created holds the endpoint, also if the second export names another URL.
        import_event(self._exported())
        identifier = EventConfiguration().events[0]["options"]["webhook"]

        import_event(self._exported(options={"URL": "https://other.example.com/hook",
                                             "content_type": "application/x-www-form-urlencoded"}))

        self.assertEqual(identifier, EventConfiguration().events[0]["options"]["webhook"])
        self.assertEqual(1, Webhook.query.count())
        webhook = get_webhook(identifier)
        self.assertEqual(self.URL, webhook["url"])
        self.assertEqual("application/json", webhook["content_type"])
        self.assertTrue(webhook["description"].startswith(IMPORT_MARKER))

    def test_a_handler_without_a_name_is_reported_and_gets_no_webhook(self):
        # The import matches the event handlers by their name, so it reports one without a name
        # instead of importing it, also in the inline shape.
        with self.assertRaises(ConfigAdminError) as caught:
            import_event(self._exported(name=None))

        self.assertIn("without a name", str(caught.exception))
        self.assertEqual([], EventConfiguration().events)
        self.assertEqual(0, Webhook.query.count())

    def test_another_handler_module_is_untouched(self):
        import_event(self._exported(handlermodule="UserNotification", action="sendmail",
                                    options={"URL": self.URL}))

        self.assertNotIn("webhook", EventConfiguration().events[0]["options"])
        self.assertEqual(0, Webhook.query.count())
