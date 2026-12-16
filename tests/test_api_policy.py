import logging

import responses
from mock import mock
from testfixtures import LogCapture

from privacyidea.lib.config import set_privacyidea_config
from privacyidea.lib.container import create_container_template, get_template_obj
from privacyidea.lib.error import ParameterError
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policies.conditions import ConditionSection, ConditionHandleMissingData
from privacyidea.lib.policy import (set_policy, SCOPE, delete_policy,
                                    rename_policy, get_policies)
from privacyidea.lib.token import init_token, remove_token
from privacyidea.lib.user import User
from privacyidea.lib.utils.compare import PrimaryComparators
from privacyidea.models import db, NodeName, Audit
from .base import MyApiTestCase


class APIPolicyTestCase(MyApiTestCase):
    def test_00_get_policy(self):
        with self.app.test_request_context('/policy/',
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            self.assertTrue(res.json['result']['status'], res.json)
            self.assertEqual(res.json["result"]["value"], [], res.json)

        # test the policy export
        # first without policies (this used to fail due to an index error)
        with self.app.test_request_context('/policy/export/pols.txt',
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            self.assertEqual(res.mimetype, 'text/plain', res)
            self.assertEqual(res.content_length, 0, res)

        # test export with a given policy
        set_policy("hide_welcome", scope=SCOPE.WEBUI, action=PolicyAction.HIDE_WELCOME, client="10.1.2.3")
        with self.app.test_request_context('/policy/export/pols.txt',
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            self.assertEqual(res.mimetype, 'text/plain', res)
            self.assertGreater(res.content_length, 0, res)
            self.assertIn(b'[hide_welcome]', res.data, res)
        delete_policy('hide_welcome')

    def test_01_set_policy(self):
        self.setUp_user_realms()
        with self.app.test_request_context('/policy/pol1',
                                           method='POST',
                                           data={"action": PolicyAction.NODETAILFAIL,
                                                 "client": "10.1.2.3",
                                                 "scope": SCOPE.AUTHZ,
                                                 "check_all_resolvers": "true",
                                                 "realm": self.realm1,
                                                 "priority": 3,
                                                 "description": "This is a test policy"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            result = data.get("result")
            self.assertTrue("setPolicy pol1" in result.get("value"),
                            result.get("value"))

        # get the policies and see if check_all_resolvers and priority are set
        with self.app.test_request_context('/policy/',
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            self.assertTrue(res.json['result']['status'], res.json)
            value = res.json['result']['value']
            self.assertEqual(len(value), 1)
            pol1 = value[0]
            self.assertEqual(pol1.get("check_all_resolvers"), True)
            self.assertEqual(pol1.get("priority"), 3)
            self.assertEqual(pol1.get("description"), "This is a test policy", pol1)

        # get active policies
        with self.app.test_request_context('/policy/?active=true',
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            self.assertTrue(res.json['result']['status'], res.json)
            self.assertEqual(len(value), 1)
            pol1 = value[0]
            self.assertEqual(pol1.get("check_all_resolvers"), True)
            self.assertEqual(pol1.get("priority"), 3)

        # Update policy to check_all_resolvers = false and priority = 5
        with self.app.test_request_context('/policy/pol1',
                                           method='POST',
                                           data={
                                               "action": PolicyAction.NODETAILFAIL,
                                               "client": "10.1.2.3",
                                               "scope": SCOPE.AUTHZ,
                                               "check_all_resolvers": "false",
                                               "priority": 5,
                                               "realm": self.realm1},
                                           headers={
                                               'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            result = data.get("result")
            self.assertTrue("setPolicy pol1" in result.get("value"),
                            result.get("value"))

        # get the policies and see if check_all_resolvers and priority are set
        with self.app.test_request_context('/policy/',
                                           method='GET',
                                           headers={
                                               'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            self.assertTrue(res.json['result']['status'], res.json)
            value = res.json['result']['value']
            self.assertEqual(len(value), 1)
            pol1 = value[0]
            self.assertEqual(pol1.get("check_all_resolvers"), False)
            self.assertEqual(pol1.get("priority"), 5)

        delete_policy("pol1")

        node1 = NodeName(id="8e4272a9-9037-40df-8aa3-976e4a04b5a8", name="Node1")
        db.session.add(node1)
        with self.app.test_request_context('/policy/polpinode',
                                           method='POST',
                                           data={"action": PolicyAction.NODETAILFAIL,
                                                 "client": "10.1.2.3",
                                                 "scope": SCOPE.AUTHZ,
                                                 "pinode": "Node1",
                                                 "priority": 1,
                                                 "realm": self.realm1},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            result = data.get("result")
            self.assertTrue("setPolicy polpinode" in result.get("value"),
                            result.get("value"))
        db.session.delete(node1)

        # get the policies and see if the pinode was set
        with self.app.test_request_context('/policy/',
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            self.assertTrue(res.json['result']['status'], res.json)
            value = res.json['result']['value']
            self.assertEqual(len(value), 1)
            pol1 = value[0]
            self.assertEqual(pol1.get("pinode"), ["Node1"])

        delete_policy("polpinode")

        # Required parameters
        # set policy without scope fails
        with self.app.test_request_context('/policy/pol1',
                                           method='POST',
                                           data={"action": PolicyAction.NODETAILFAIL,
                                                 "client": "10.1.2.3",
                                                 "check_all_resolvers": "true",
                                                 "realm": self.realm1,
                                                 "priority": 3,
                                                 "description": "This is a test policy"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)
            error = res.json['result']['error']
            self.assertEqual(error['code'], 905)
            self.assertIn("Missing parameter: scope", error['message'])

        # set policy without action fails
        with self.app.test_request_context('/policy/pol1',
                                           method='POST',
                                           data={"scope": SCOPE.ADMIN,
                                                 "client": "10.1.2.3",
                                                 "check_all_resolvers": "true",
                                                 "realm": self.realm1,
                                                 "priority": 3,
                                                 "description": "This is a test policy"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)
            error = res.json['result']['error']
            self.assertEqual(error['code'], 905)
            self.assertIn("Missing parameter: action", error['message'])

        # Only for scope USER not setting an action is allowed to restrict the users to only see their own tokens
        with self.app.test_request_context('/policy/pol1',
                                           method='POST',
                                           data={"scope": SCOPE.USER},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)

        policy = get_policies(name="pol1")[0]
        self.assertEqual(policy.get("scope"), SCOPE.USER)
        self.assertEqual({}, policy.get("action"))

        delete_policy("pol1")

    def test_01b_set_policy_user_case_insensitive(self):
        # The user_case_insensitive flag can be configured through the API.
        with self.app.test_request_context('/policy/polci',
                                           method='POST',
                                           data={"scope": SCOPE.USER,
                                                 "action": "disable",
                                                 "user_case_insensitive": "true"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)

        policy = get_policies(name="polci")[0]
        self.assertTrue(policy.get("user_case_insensitive"), policy)

        delete_policy("polci")

    def test_01c_set_policy_active(self):
        policy_name = "policy_inactive"
        with self.app.test_request_context(f"/policy/{policy_name}",
                                           method="POST",
                                           data={"scope": SCOPE.USER,
                                                 "action": "disable",
                                                 "active": False},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)

        policy = get_policies(name=policy_name)[0]
        self.assertFalse(policy.get("active"), policy)

        # activate policy
        with self.app.test_request_context(f"/policy/{policy_name}",
                                           method="POST",
                                           data={"scope": SCOPE.USER,
                                                 "action": "disable",
                                                 "active": True},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)

        policy = get_policies(name=policy_name)[0]
        self.assertTrue(policy.get("active"), policy)

        delete_policy(policy_name)

    def test_01d_update_keeps_omitted_values(self):
        policy_name = "keep_values"
        expected = {"active": False, "check_all_resolvers": True, "user_case_insensitive": True,
                    "priority": 3, "description": "keep me"}
        with self.app.test_request_context(f"/policy/{policy_name}",
                                           method="POST",
                                           json={"scope": SCOPE.USER, "action": "disable", **expected},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)

        with self.app.test_request_context(f"/policy/{policy_name}",
                                           method="POST",
                                           data={"scope": SCOPE.USER,
                                                 "action": "disable"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)

        policy = get_policies(name=policy_name)[0]
        self.assertEqual(expected, {key: policy.get(key) for key in expected})

        delete_policy(policy_name)

    def test_02_set_policy_conditions(self):
        self.setUp_user_realms()
        self.setUp_user_realm2()

        expected_conditions = [[ConditionSection.USERINFO, "groups", PrimaryComparators.CONTAINS, "group1", True,
                                ConditionHandleMissingData.RAISE_ERROR.value],
                               [ConditionSection.USERINFO, "type", PrimaryComparators.EQUALS, "secure", False,
                                ConditionHandleMissingData.RAISE_ERROR.value],
                               [ConditionSection.HTTP_REQUEST_HEADER, "Origin", PrimaryComparators.EQUALS,
                                "https://localhost", True, ConditionHandleMissingData.IS_TRUE.value]]

        # set a policy with conditions
        conditions = [[ConditionSection.USERINFO, "groups", PrimaryComparators.CONTAINS, "group1", True],
                      [ConditionSection.USERINFO, "type", PrimaryComparators.EQUALS, "secure", False, None],
                      [ConditionSection.HTTP_REQUEST_HEADER, "Origin", PrimaryComparators.EQUALS, "https://localhost",
                       True, ConditionHandleMissingData.IS_TRUE.value]]
        with self.app.test_request_context('/policy/cond1',
                                           method='POST',
                                           json={"action": PolicyAction.NODETAILFAIL,
                                                 "client": "10.1.2.3",
                                                 "scope": SCOPE.AUTHZ,
                                                 "realm": self.realm1,
                                                 "conditions": conditions},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)

        # get the policy and check its conditions
        with self.app.test_request_context('/policy/cond1',
                                           method='GET',
                                           headers={
                                               'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            self.assertTrue(res.json['result']['status'], res.json)
            value = res.json['result']['value']
            cond1 = value[0]
            self.assertEqual(cond1["realm"], ["realm1"])
            self.assertEqual(len(cond1["conditions"]), 3)
            # order of conditions is not guaranteed
            for condition in expected_conditions:
                self.assertIn(condition, cond1["conditions"])

        # update the policy, but not its conditions
        with self.app.test_request_context('/policy/cond1',
                                           method='POST',
                                           json={"action": PolicyAction.NODETAILFAIL,
                                                 "client": "10.1.2.3",
                                                 "scope": SCOPE.AUTHZ,
                                                 "realm": self.realm2},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)

        # get the policy and check its conditions
        with self.app.test_request_context('/policy/cond1',
                                           method='GET',
                                           headers={
                                               'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            self.assertTrue(res.json['result']['status'], res.json)
            value = res.json['result']['value']
            cond1 = value[0]
            self.assertEqual(cond1["realm"], [self.realm2])
            self.assertEqual(len(cond1["conditions"]), 3)
            # order of conditions is not guaranteed
            for condition in expected_conditions:
                self.assertIn(condition, cond1["conditions"])

        # update the policy conditions
        with self.app.test_request_context('/policy/cond1',
                                           method='POST',
                                           json={"action": PolicyAction.NODETAILFAIL,
                                                 "client": "10.1.2.3",
                                                 "scope": SCOPE.AUTHZ,
                                                 "conditions": [[ConditionSection.USERINFO, "type",
                                                                 PrimaryComparators.EQUALS, "secure", True]],
                                                 "realm": self.realm2},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)

        # get the policy and check its conditions
        with self.app.test_request_context('/policy/cond1',
                                           method='GET',
                                           headers={
                                               'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            self.assertTrue(res.json['result']['status'], res.json)
            value = res.json['result']['value']
            cond1 = value[0]
            self.assertEqual(cond1["realm"], ["realm2"])
            self.assertEqual(len(cond1["conditions"]), 1)
            # order of conditions is not guaranteed
            self.assertIn([ConditionSection.USERINFO, "type", PrimaryComparators.EQUALS, "secure", True,
                           ConditionHandleMissingData.RAISE_ERROR.value], cond1["conditions"])

        # test some invalid conditions
        # no 5-/6-tuples
        with self.app.test_request_context('/policy/cond1',
                                           method='POST',
                                           json={"action": PolicyAction.NODETAILFAIL,
                                                 "client": "10.1.2.3",
                                                 "scope": SCOPE.AUTHZ,
                                                 "conditions": [[ConditionSection.USERINFO, "type",
                                                                 PrimaryComparators.EQUALS, "secure"]],
                                                 "realm": "realm2"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 400)

        with self.app.test_request_context('/policy/cond1',
                                           method='POST',
                                           json={"action": PolicyAction.NODETAILFAIL,
                                                 "client": "10.1.2.3",
                                                 "scope": SCOPE.AUTHZ,
                                                 "conditions": [[ConditionSection.USERINFO, "type",
                                                                 PrimaryComparators.EQUALS, "secure", True,
                                                                 ConditionHandleMissingData.RAISE_ERROR.value,
                                                                 "extra"]],
                                                 "realm": self.realm2},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 400)

        # wrong types
        with self.app.test_request_context('/policy/cond1',
                                           method='POST',
                                           json={"action": PolicyAction.NODETAILFAIL,
                                                 "client": "10.1.2.3",
                                                 "scope": SCOPE.AUTHZ,
                                                 "conditions": [[ConditionSection.USERINFO, "type",
                                                                 PrimaryComparators.EQUALS, 123, False]],
                                                 "realm": self.realm2},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 400)

        with self.app.test_request_context('/policy/cond1',
                                           method='POST',
                                           json={"action": PolicyAction.NODETAILFAIL,
                                                 "client": "10.1.2.3",
                                                 "scope": SCOPE.AUTHZ,
                                                 "conditions": [[ConditionSection.USERINFO, "type",
                                                                 PrimaryComparators.EQUALS, "123", "true"]],
                                                 "realm": self.realm2},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 400)

        # reset conditions
        with self.app.test_request_context('/policy/cond1',
                                           method='POST',
                                           json={"action": PolicyAction.NODETAILFAIL,
                                                 "client": "10.1.2.3",
                                                 "scope": SCOPE.AUTHZ,
                                                 "conditions": [],
                                                 "realm": self.realm2},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)

        with self.app.test_request_context('/policy/cond1',
                                           method='GET',
                                           headers={
                                               'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            self.assertTrue(res.json['result']['status'], res.json)
            value = res.json['result']['value']
            cond1 = value[0]
            self.assertEqual(cond1["realm"], [self.realm2])
            self.assertEqual(cond1["conditions"], [])

        # delete policy
        with self.app.test_request_context('/policy/cond1',
                                           method='DELETE',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)

    def test_03_set_adminuser_policy(self):
        self.setUp_user_realms()
        # Set an invalid admin realm throws ParameterError
        with self.app.test_request_context("/policy/pol1adminuser", method="POST",
                                           data={"action": f"{PolicyAction.POLICYDELETE}, {PolicyAction.POLICYREAD}",
                                                 "scope": SCOPE.ADMIN,
                                                 "realm": "",
                                                 "adminrealm": "test",
                                                 "client": "10.1.2.3"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code)
            self.assertEqual(905, res.json["result"]["error"]["code"])

        # Set a user realm as admin realm fails
        with self.app.test_request_context("/policy/pol1adminuser", method="POST",
                                           data={"action": f"{PolicyAction.POLICYDELETE}, {PolicyAction.POLICYREAD}",
                                                 "scope": SCOPE.ADMIN,
                                                 "realm": "",
                                                 "adminrealm": self.realm1,
                                                 "client": "10.1.2.3"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code)
            self.assertEqual(905, res.json["result"]["error"]["code"])

        # Set a correct admin realm
        with self.app.test_request_context('/policy/pol1adminuser',
                                           method='POST',
                                           data={"action": f"{PolicyAction.POLICYDELETE}, {PolicyAction.POLICYREAD}",
                                                 "scope": SCOPE.ADMIN,
                                                 "realm": "",
                                                 "adminrealm": "adminrealm",
                                                 "client": "10.1.2.3"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
        delete_policy("pol1adminuser")

        # Set a policy for the user testadmin
        with self.app.test_request_context('/policy/pol1adminuser',
                                           method='POST',
                                           data={"action": f"{PolicyAction.POLICYDELETE}, {PolicyAction.POLICYREAD}",
                                                 "scope": SCOPE.ADMIN,
                                                 "realm": "",
                                                 "adminuser": "testadmin",
                                                 "client": "10.1.2.3"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            result = data.get("result")
            self.assertTrue("setPolicy pol1adminuser" in result.get("value"),
                            result.get("value"))

        # Get the policies
        with self.app.test_request_context('/policy/',
                                           method='GET',
                                           headers={
                                               'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            result = data.get("result")
            policies = result.get("value")
            self.assertEqual(1, len(policies))
            self.assertEqual("pol1adminuser", policies[0].get("name"))

        # The admin is not allowed to enroll a token!
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"genkey": 1},
                                           headers={
                                               'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            # Forbidden
            self.assertTrue(res.status_code == 403, res)
            data = res.json
            result = data.get("result")
            status = result.get("status")
            self.assertFalse(status)
            message = result.get("error").get("message")
            self.assertEqual(message, "Admin actions are defined, but you are not allowed to enroll this token type!")

        # Delete the policy
        with self.app.test_request_context('/policy/pol1adminuser',
                                           method='DELETE',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            result = data.get("result")
            status = result.get("status")
            self.assertTrue(status)

    def test_04_policy_defs(self):
        node1 = NodeName(id="8e4272a9-9037-40df-8aa3-976e4a04b5a9", name="Node1")
        node2 = NodeName(id="d1d7fde6-330f-4c12-88f3-58a1752594bf", name="Node2")
        db.session.add_all([node1, node2])
        with self.app.test_request_context('/policy/defs/conditions',
                                           method='GET',
                                           headers={
                                               'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            result = data.get("result")
            status = result.get("status")
            self.assertTrue(status)
            value = result.get("value")
            self.assertIn("comparators", value)
            self.assertIn("sections", value)

        with self.app.test_request_context('/policy/defs/pinodes',
                                           method='GET',
                                           headers={
                                               'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            result = data.get("result")
            status = result.get("status")
            self.assertTrue(status)
            value = result.get("value")
            self.assertIn("Node1", value)
            self.assertIn("Node2", value)

        db.session.delete(node1)
        db.session.delete(node2)

    def test_05_invalid_client(self):
        with self.app.test_request_context('/policy/condFalse',
                                           method='POST',
                                           json={
                                               "client": "10.1.2.3.4",
                                               "action": PolicyAction.NODETAILSUCCESS,
                                               "realm": "realm1",
                                               "conditions": [[ConditionSection.HTTP_REQUEST_HEADER, "User-Agent",
                                                               "broken", "SpecialApp", True]],
                                               "scope": SCOPE.AUTHZ},
                                           headers={'PI-Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 400)
            data = res.json
            result = data.get("result")
            self.assertEqual(result['error'], {'code': 302, 'message': 'ERR302: Invalid client definition!'})

    def test_06_disabled_bool_action_is_negated(self):
        # A boolean action saved with the value False is stored as the excluded action
        for action in [f"{PolicyAction.PASSONNOTOKEN}=False", {PolicyAction.PASSONNOTOKEN: False}]:
            with self.app.test_request_context('/policy/boolValue',
                                               method='POST',
                                               json={"scope": SCOPE.AUTH, "action": action},
                                               headers={'PI-Authorization': self.at}):
                res = self.app.full_dispatch_request()
                self.assertEqual(res.status_code, 200, res.json)
            self.assertEqual({f"-{PolicyAction.PASSONNOTOKEN}": True}, get_policies(name="boolValue")[0].get("action"))
        delete_policy("boolValue")

    def test_02_rename_policy(self):
        # create a policy pol_old
        with self.app.test_request_context(
                '/policy/pol_old',
                method='POST',
                json={
                    "action": PolicyAction.NODETAILFAIL,
                    "client": "10.1.2.3",
                    "scope": SCOPE.AUTHZ,
                    "realm": "realm1"},
                headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)

        # rename pol_old to pol_new
        with self.app.test_request_context(
                '/policy/pol_old',
                method='PATCH',
                json={"name": "pol_new"},
                headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            self.assertTrue(res.json["result"]["status"], res.json)

        # verify the list now contains only pol_new
        with self.app.test_request_context(
                '/policy/',
                method='GET',
                headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            policies = res.json["result"]["value"]
            self.assertEqual(len(policies), 1, policies)
            self.assertEqual(policies[0]["name"], "pol_new", policies)

        # verify GET /policy/pol_new works
        with self.app.test_request_context(
                '/policy/pol_new',
                method='GET',
                headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            self.assertTrue(res.json["result"]["status"], res.json)

        # verify GET /policy/pol_old returns 404
        with self.app.test_request_context(
                '/policy/pol_old',
                method='GET',
                headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertIn(res.status_code, (200, 404), res)
            if res.status_code == 200:
                self.assertEqual(res.json["result"]["value"], [], res.json)

        # renaming a non‐existent policy should raise ParameterError
        with self.assertRaises(ParameterError) as cm1:
            rename_policy("no_such", "newname")
        self.assertIn("Policy does not exist: no_such", str(cm1.exception))

        with self.app.test_request_context(
                '/policy/no_such',
                method='PATCH',
                json={"name": "newname"},
                headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 400)
            self.assertIn("does not exist",
                          res.json["result"]["error"]["message"])
            self.assertEqual(905, res.json["result"]["error"]["code"])

        # renaming to a name that already exists should raise ParameterError
        with self.app.test_request_context(
                "/policy/pol_a",
                method="POST",
                json={
                    "action": PolicyAction.NODETAILFAIL,
                    "client": "10.1.2.3",
                    "scope": SCOPE.AUTHZ,
                    "realm": "realm1"},
                headers={"Authorization": self.at}):
            self.app.full_dispatch_request()

        with self.app.test_request_context(
                "/policy/pol_b",
                method="POST",
                json={
                    "action": PolicyAction.NODETAILFAIL,
                    "client": "10.1.2.3",
                    "scope": SCOPE.AUTHZ,
                    "realm": "realm1"},
                headers={"Authorization": self.at}):
            self.app.full_dispatch_request()

        with self.assertRaises(ParameterError) as cm2:
            rename_policy("pol_a", "pol_b")
        self.assertIn("Policy already exists: pol_b", str(cm2.exception))

        with self.app.test_request_context(
                "/policy/pol_a",
                method="PATCH",
                json={"name": "pol_b"},
                headers={"Authorization": self.at}):
            res = self.app.full_dispatch_request()

            self.assertEqual(res.status_code, 400)
            self.assertEqual(res.json["result"]["error"]["code"], 905)
            self.assertIn("already exists",
                          res.json["result"]["error"]["message"])

        # clean up
        delete_policy("pol_new")
        delete_policy("pol_a")
        delete_policy("pol_b")


class APIPolicyConditionTestCase(MyApiTestCase):

    def setUp(self):
        self.setUp_user_realms()
        # create a spass token
        init_token({"type": "spass", "pin": "1234", "serial": "sp1"}, user=User("cornelius", self.realm1))

    def test_01_check_httpheader_condition_success(self):
        # set a policy with conditions
        # Request from a certain user agent will not see the detail
        set_policy("policy", scope=SCOPE.AUTHZ, action=PolicyAction.NODETAILSUCCESS, client="10.1.2.3",
                   realm=self.realm1, conditions=[(ConditionSection.HTTP_REQUEST_HEADER, "User-Agent",
                                                   PrimaryComparators.EQUALS, "SpecialApp", True,
                                                   ConditionHandleMissingData.RAISE_ERROR.value)])

        # A request with another header will display the details
        with self.app.test_request_context("/validate/check",
                                           method="POST",
                                           headers={"User-Agent": "somethingelse"},
                                           json={"pass": "1234", "user": "cornelius", "realm": "realm1",
                                                 "client": "10.1.2.3"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json
            self.assertTrue("detail" in result)
            self.assertEqual(result.get("detail").get("message"), "matching 1 tokens")

        # A request with the dedicated header will not display the details
        with self.app.test_request_context("/validate/check",
                                           method="POST",
                                           headers={"User-Agent": "SpecialApp"},
                                           json={"pass": "1234", "user": "cornelius", "realm": "realm1",
                                                 "client": "10.1.2.3"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json
            self.assertFalse("detail" in result)

        delete_policy("policy")

    def test_02_check_httpheader_condition_missing_data(self):
        # ---- Raises error for missing data ----
        set_policy("policy", scope=SCOPE.AUTHZ, action=PolicyAction.NODETAILSUCCESS, client="10.1.2.3",
                   realm=self.realm1, conditions=[(ConditionSection.HTTP_REQUEST_HEADER, "User-Agent",
                                                   PrimaryComparators.EQUALS, "SpecialApp", True,
                                                   ConditionHandleMissingData.RAISE_ERROR.value)])
        # A request without such a header
        with LogCapture(level=logging.ERROR) as lc:
            with self.app.test_request_context('/validate/check',
                                               method='POST',
                                               headers={"Another": "header"},
                                               json={"pass": "1234", "user": "cornelius", "realm": "realm1",
                                                     "client": "10.1.2.3"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(res.status_code, 403)
                result = res.json
                self.assertIn("Unknown HTTP Request header key 'User-Agent' referenced in condition of policy "
                              "'policy'!", result["result"]["error"]["message"])
                # Make sure the missing key is described in the error log
                lc.check_present(("privacyidea.lib.policies.conditions", "ERROR",
                                  "Unknown HTTP Request header key 'User-Agent' referenced in condition of policy "
                                  "'policy'."))

        # A request without such a specific header - always has a header
        with LogCapture(level=logging.ERROR) as lc:
            with self.app.test_request_context('/validate/check',
                                               method='POST',
                                               json={"pass": "1234", "user": "cornelius", "realm": "realm1",
                                                     "client": "10.1.2.3"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(res.status_code, 403)
                result = res.json
                self.assertIn("Unknown HTTP Request header key 'User-Agent' referenced in condition of policy '"
                              "policy'!", result["result"]["error"]["message"])
                # Make sure the missing key is described in the error log
                lc.check_present(("privacyidea.lib.policies.conditions", "ERROR",
                                  "Unknown HTTP Request header key 'User-Agent' "
                                  "referenced in condition of policy 'policy'."))

        # ---- Policy match for missing data ----
        # Define policy shall match if header or key is not present
        set_policy("policy", scope=SCOPE.AUTHZ, action=PolicyAction.NODETAILSUCCESS, client="10.1.2.3",
                   realm=self.realm1, conditions=[(ConditionSection.HTTP_REQUEST_HEADER, "User-Agent", "equals",
                                                   "SpecialApp", True, ConditionHandleMissingData.IS_TRUE.value)])

        # A request without such a header: policy matches, details not included
        with self.app.test_request_context("/validate/check",
                                           method="POST",
                                           headers={"Another": "header"},
                                           json={"pass": "1234", "user": "cornelius", "realm": self.realm1,
                                                 "client": "10.1.2.3"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json
            self.assertFalse("detail" in result)

        # A request without such a specific header - always has a header: policy matches, details not included
        with self.app.test_request_context("/validate/check",
                                           method="POST",
                                           json={"pass": "1234", "user": "cornelius", "realm": self.realm1,
                                                 "client": "10.1.2.3"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json
            self.assertFalse("detail" in result)

        # ---- Policy not match for missing data ----
        # Define policy shall not match if header or key is not present
        set_policy("policy", scope=SCOPE.AUTHZ, action=PolicyAction.NODETAILSUCCESS, client="10.1.2.3",
                   realm=self.realm1, conditions=[(ConditionSection.HTTP_REQUEST_HEADER, "User-Agent", "equals",
                                                   "SpecialApp", True, ConditionHandleMissingData.IS_FALSE.value)])

        # A request without such a header: policy not matches, details are included
        with self.app.test_request_context("/validate/check",
                                           method="POST",
                                           headers={"Another": "header"},
                                           json={"pass": "1234", "user": "cornelius", "realm": "realm1",
                                                 "client": "10.1.2.3"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json
            self.assertTrue("detail" in result)
            self.assertEqual(result.get("detail").get("message"), "matching 1 tokens")

        # A request without such a specific header - always has a header: policy not matches, details are included
        with self.app.test_request_context("/validate/check",
                                           method="POST",
                                           json={"pass": "1234", "user": "cornelius", "realm": "realm1",
                                                 "client": "10.1.2.3"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json
            self.assertTrue("detail" in result)
            self.assertEqual(result.get("detail").get("message"), "matching 1 tokens")

        delete_policy("policy")

    def test_03_check_httpheader_condition_invalid(self):
        # Error for invalid comparator
        set_policy("policy", scope=SCOPE.AUTHZ, action=PolicyAction.NODETAILSUCCESS, client="10.1.2.3",
                   realm=self.realm1, conditions=[(ConditionSection.HTTP_REQUEST_HEADER, "User-Agent",
                                                   PrimaryComparators.CONTAINS, "SpecialApp", True,
                                                   ConditionHandleMissingData.RAISE_ERROR.value)])

        with self.app.test_request_context("/validate/check",
                                           method="POST",
                                           headers={"User-Agent": "SpecialApp"},
                                           json={"pass": "1234", "user": "cornelius", "realm": "realm1",
                                                 "client": "10.1.2.3"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 403)
            result = res.json
            self.assertIn("Invalid comparison in the HTTP Request header conditions of policy",
                          result["result"]["error"]["message"])

        delete_policy("policy")

    def test_04_check_http_environment_condition_success(self):
        # test an auth request
        with self.app.test_request_context("/validate/check",
                                           method="POST",
                                           json={"pass": "1234", "user": "cornelius", "realm": "realm1",
                                                 "client": "10.1.2.3"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json
            self.assertTrue("detail" in result)
            self.assertEqual(result.get("detail").get("message"), "matching 1 tokens")

        # set a policy with conditions
        set_policy("policy", scope=SCOPE.AUTHZ, action=PolicyAction.NODETAILSUCCESS, realm=self.realm1,
                   client="10.1.2.3", conditions=[(ConditionSection.HTTP_ENVIRONMENT, "REQUEST_METHOD",
                                                   PrimaryComparators.EQUALS, "POST", True)])

        # A GET request will contain the details!
        with self.app.test_request_context("/validate/check",
                                           method="GET",
                                           json={"pass": "1234", "user": "cornelius", "realm": "realm1",
                                                 "client": "10.1.2.3"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json
            self.assertTrue("detail" in result)
            self.assertEqual(result.get("detail").get("message"), "matching 1 tokens")

        # A POST request will NOT contain the details!
        with self.app.test_request_context("/validate/check",
                                           method="POST",
                                           json={"pass": "1234", "user": "cornelius", "realm": "realm1",
                                                 "client": "10.1.2.3"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json
            self.assertFalse("detail" in result)

        delete_policy("policy")

        # Now we run a test with a non-existing environment key
        with self.app.test_request_context('/policy/cond1',
                                           method='POST',
                                           json={"action": PolicyAction.NODETAILSUCCESS,
                                                 "realm": "realm1",
                                                 "client": "10.1.2.3",
                                                 "conditions": [[ConditionSection.HTTP_ENVIRONMENT, "NON_EXISTING",
                                                                 PrimaryComparators.EQUALS, "POST", True]],
                                                 "scope": SCOPE.AUTHZ},
                                           headers={'PI-Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)

        with LogCapture(level=logging.ERROR) as lc:
            with self.app.test_request_context('/validate/check',
                                               method='POST',
                                               json={"pass": "1234", "user": "cornelius", "realm": "realm1",
                                                     "client": "10.1.2.3"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(res.status_code, 403)
                result = res.json
                self.assertIn("Unknown HTTP Environment key 'NON_EXISTING' referenced in condition of policy "
                              "'cond1'!",
                              result["result"]["error"]["message"])
                # Make sure the missing key is described in the error log
                lc.check_present(("privacyidea.lib.policies.conditions", "ERROR",
                                  "Unknown HTTP Environment key 'NON_EXISTING' referenced in condition of policy "
                                  "'cond1'."))

        delete_policy("cond1")

    def test_05_check_http_environment_condition_missing_data(self):
        # Raise Error
        set_policy("policy", scope=SCOPE.AUTHZ, action=PolicyAction.NODETAILSUCCESS, realm=self.realm1,
                   client="10.1.2.3", conditions=[(ConditionSection.HTTP_ENVIRONMENT, "NON_EXISTING",
                                                   PrimaryComparators.EQUALS, "POST", True,
                                                   ConditionHandleMissingData.RAISE_ERROR.value)])

        with self.app.test_request_context("/validate/check",
                                           method="POST",
                                           json={"pass": "1234", "user": "cornelius", "realm": "realm1",
                                                 "client": "10.1.2.3"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 403)
            result = res.json
            self.assertEqual("Unknown HTTP Environment key 'NON_EXISTING' referenced in condition of policy 'policy'!",
                             result["result"]["error"]["message"])

        # Policy matches (condition is true)
        set_policy("policy", scope=SCOPE.AUTHZ, action=PolicyAction.NODETAILSUCCESS, realm=self.realm1,
                   client="10.1.2.3", conditions=[(ConditionSection.HTTP_ENVIRONMENT, "NON_EXISTING",
                                                   PrimaryComparators.EQUALS, "POST", True,
                                                   ConditionHandleMissingData.IS_TRUE.value)])

        with self.app.test_request_context("/validate/check",
                                           method="POST",
                                           json={"pass": "1234", "user": "cornelius", "realm": "realm1",
                                                 "client": "10.1.2.3"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json
            self.assertFalse("detail" in result)

        # Policy not matches (condition is false)
        set_policy("policy", scope=SCOPE.AUTHZ, action=PolicyAction.NODETAILSUCCESS, realm=self.realm1,
                   client="10.1.2.3", conditions=[(ConditionSection.HTTP_ENVIRONMENT, "NON_EXISTING",
                                                   PrimaryComparators.EQUALS, "POST", True,
                                                   ConditionHandleMissingData.IS_FALSE.value)])

        with self.app.test_request_context("/validate/check",
                                           method="POST",
                                           json={"pass": "1234", "user": "cornelius", "realm": "realm1",
                                                 "client": "10.1.2.3"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json
            self.assertTrue("detail" in result)
            self.assertEqual(result.get("detail").get("message"), "matching 1 tokens")

        delete_policy("policy")

    def test_06_check_request_data_condition_success(self):
        set_policy("policy_hotp", scope=SCOPE.ENROLL, action={PolicyAction.TOKENLABEL: "pi_offline"},
                   conditions=[(ConditionSection.REQUEST_DATA, "type", PrimaryComparators.EQUALS, "hotp", True,
                                ConditionHandleMissingData.IS_FALSE.value)])
        set_policy("policy_totp", scope=SCOPE.ENROLL, action={PolicyAction.TOKENLABEL: "pi_online"},
                   conditions=[(ConditionSection.REQUEST_DATA, "type", PrimaryComparators.EQUALS, "totp", True,
                                ConditionHandleMissingData.IS_FALSE.value)])

        # Request for hotp token
        with self.app.test_request_context("/token/init", method="POST", json={"type": "hotp", "genkey": True},
                                           headers={"Authorization": self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json
            self.assertTrue("detail" in result)
            enroll_url = result.get("detail").get("googleurl").get("value")
            self.assertTrue(enroll_url.startswith("otpauth://hotp/pi_offline"))
            remove_token(result.get("detail").get("serial"))

        # Request for totp token
        with self.app.test_request_context("/token/init", method="POST", json={"type": "totp", "genkey": True},
                                           headers={"Authorization": self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json
            self.assertTrue("detail" in result)
            enroll_url = result.get("detail").get("googleurl").get("value")
            self.assertTrue(enroll_url.startswith("otpauth://totp/pi_online"))
            remove_token(result.get("detail").get("serial"))

        # Request for another token type
        with self.app.test_request_context("/token/init", method="POST", json={"type": "daypassword", "genkey": True},
                                           headers={"Authorization": self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json
            self.assertTrue("detail" in result)
            enroll_url = result.get("detail").get("googleurl").get("value")
            serial = result.get("detail").get("serial")
            self.assertTrue(enroll_url.startswith(f"otpauth://daypassword/{serial}"))
            remove_token(serial)

        # Cleanup
        delete_policy("policy_hotp")
        delete_policy("policy_totp")

    def test_07_check_request_data_condition_missing_data(self):
        # only allow to create container from template
        set_policy("policy", scope=SCOPE.ADMIN, action=[PolicyAction.CONTAINER_CREATE],
                   conditions=[(ConditionSection.REQUEST_DATA, "template_name", PrimaryComparators.MATCHES, ".+", True,
                                ConditionHandleMissingData.IS_FALSE.value)])
        set_policy("policy_token", scope=SCOPE.ADMIN, action="enrollTOTP")
        create_container_template("smartphone", "test",
                                  {"tokens": [{"type": "totp", "genkey": True}]})

        # Creation with template is allowed
        with self.app.test_request_context("/container/init",
                                           method="POST",
                                           json={"type": "smartphone", "container_serial": "SMPH001",
                                                 "template_name": "test"},
                                           headers={"Authorization": self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json
            self.assertTrue(result.get("result").get("status"))
            container_serial = result.get("result").get("value").get("container_serial")
            self.assertEqual("SMPH001", container_serial)
            tokens = result.get("result").get("value").get("tokens")
            self.assertEqual(1, len(tokens))
            token = list(tokens.values())[0]
            self.assertEqual("totp", token.get("type"))
            remove_token(token.get("serial"))

        # Creation without template is not allowed
        with self.app.test_request_context("/container/init",
                                           method="POST",
                                           json={"type": "smartphone", "container_serial": "SMPH001"},
                                           headers={"Authorization": self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 403)
            result = res.json
            self.assertFalse(result.get("result").get("status"))
            self.assertEqual(303, result.get("result").get("error").get("code"))

        delete_policy("policy")
        delete_policy("policy_token")
        get_template_obj("test").delete()

    def test_08_user_agent(self):
        set_policy(name="policy-cp", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGERESPONSE}=hotp",
                   user_agents=["privacyidea-cp", "PAM"])
        set_policy(name="policy-keycloak", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGERESPONSE}=totp push",
                   user_agents=["privacyIDEA-Keycloak"])
        set_policy(name="policy-no-agent", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGERESPONSE}=daypassword")

        self.setUp_user_realms()
        user = User("selfservice", self.realm1)
        hotp = init_token({"type": "hotp", "genkey": True, "pin": "1234"}, user=user)
        totp = init_token({"type": "totp", "genkey": True, "pin": "1234"}, user=user)
        daypassword = init_token({"type": "daypassword", "genkey": True, "pin": "1234"}, user=user)

        # validate/check with CP triggers challenges for HOTP and daypassword
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": user.login, "pass": "1234"},
                                           headers={"User-Agent": "privacyidea-cp"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertFalse(result.get("value"))
            self.assertEqual(result.get("authentication"), "CHALLENGE")
            challenges = res.json.get("detail").get("multi_challenge")
            self.assertEqual(2, len(challenges))
            challenge_serials = {c.get("serial") for c in challenges}
            self.assertSetEqual({hotp.get_serial(), daypassword.get_serial()}, challenge_serials, challenge_serials)

        # validate/check with Keycloak
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": user.login, "pass": "1234"},
                                           headers={"User-Agent": "privacyidea-Keycloak"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertFalse(result.get("value"))
            self.assertEqual(result.get("authentication"), "CHALLENGE")
            challenges = res.json.get("detail").get("multi_challenge")
            self.assertEqual(2, len(challenges))
            challenge_serials = {c.get("serial") for c in challenges}
            self.assertSetEqual({totp.get_serial(), daypassword.get_serial()}, challenge_serials, challenge_serials)

        # validate/check with Mozilla
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": user.login, "pass": "1234"},
                                           headers={"User-Agent": "Mozilla"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertFalse(result.get("value"))
            self.assertEqual(result.get("authentication"), "CHALLENGE")
            challenges = res.json.get("detail").get("multi_challenge")
            self.assertEqual(1, len(challenges))
            challenge_serials = {c.get("serial") for c in challenges}
            self.assertSetEqual({daypassword.get_serial()}, challenge_serials, challenge_serials)

        # validate/check without user agent
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": user.login, "pass": "1234"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertFalse(result.get("value"))
            self.assertEqual(result.get("authentication"), "CHALLENGE")
            challenges = res.json.get("detail").get("multi_challenge")
            self.assertEqual(1, len(challenges))
            challenge_serials = {c.get("serial") for c in challenges}
            self.assertSetEqual({daypassword.get_serial()}, challenge_serials, challenge_serials)

    def test_08b_user_agent_from_client_header(self):
        chrome = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/142.0.0.0 Safari/537.36")
        set_policy(name="policy-webui", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGERESPONSE}=hotp",
                   user_agents=["privacyIDEA-WebUI"])
        user = User("selfservice", self.realm1)
        # other tests leave tokens of this user behind, the challenge set must only hold the token of this test
        remove_token(user=user)
        hotp = init_token({"type": "hotp", "genkey": True, "pin": "1234"}, user=user)
        try:
            with self.app.test_request_context('/validate/check',
                                               method='POST',
                                               data={"user": user.login, "pass": "1234"},
                                               headers={"User-Agent": chrome,
                                                        "X-PI-Client": "privacyIDEA-WebUI"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res.json)
                result = res.json.get("result")
                self.assertEqual("CHALLENGE", result.get("authentication"), res.json)
                challenges = res.json.get("detail").get("multi_challenge")
                self.assertEqual({hotp.get_serial()}, {c.get("serial") for c in challenges})
            entry = Audit.query.filter(Audit.action == "POST /validate/check").order_by(Audit.id.desc()).first()
            self.assertEqual("privacyIDEA-WebUI", entry.user_agent)
        finally:
            delete_policy("policy-webui")
            remove_token(hotp.get_serial())

    def test_08c_admin_user_agent_from_client_header(self):
        chrome = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/142.0.0.0 Safari/537.36")
        set_policy(name="admin-webui", scope=SCOPE.ADMIN, action=PolicyAction.AUDIT,
                   user_agents=["privacyIDEA-WebUI"])
        try:
            with self.app.test_request_context('/audit/',
                                               method='GET',
                                               headers={"Authorization": self.at, "User-Agent": chrome,
                                                        "X-PI-Client": "privacyIDEA-WebUI"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res.data)
            entry = Audit.query.filter(Audit.action == "GET /audit/").order_by(Audit.id.desc()).first()
            self.assertEqual("privacyIDEA-WebUI", entry.user_agent)
            # Without the client header the browser is just "Mozilla" and the policy does not match
            with self.app.test_request_context('/audit/',
                                               method='GET',
                                               headers={"Authorization": self.at, "User-Agent": chrome}):
                res = self.app.full_dispatch_request()
                self.assertEqual(403, res.status_code, res.data)
        finally:
            delete_policy("admin-webui")

    def test_09_challenge_text(self):
        """
        Test that the policy CHALLENGE_TEXT works and replaces the tags correctly.
        """
        user = User("cornelius", self.realm1)
        # The user "cornelius" already has a "spass" token from setUp.
        # We create a new one to avoid side effects.
        hotp_token = init_token({"type": "hotp", "genkey": True, "pin": "5678"}, user=user)

        text = "Challenge for user {user}. The serial for the {tokentype} token is {serial}."
        # We need to trigger a challenge. A CHALLENGERESPONSE policy does that.
        action = {PolicyAction.CHALLENGERESPONSE: "hotp", PolicyAction.CHALLENGETEXT: text}
        set_policy(name="policy-challenge-text", scope=SCOPE.AUTH, action=action, user="cornelius")

        try:
            # We authenticate with only the PIN of the new token to trigger a challenge
            with self.app.test_request_context('/validate/check',
                                               method='POST',
                                               data={"user": "cornelius", "realm": self.realm1, "pass": "5678"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(res.status_code, 200, res.json)
                result = res.json.get("result")
                self.assertTrue(result.get("status"))
                self.assertEqual(result.get("authentication"), "CHALLENGE")

                challenges = res.json.get("detail").get("multi_challenge")
                self.assertEqual(len(challenges), 1)

                challenge = challenges[0]
                self.assertEqual(challenge.get("serial"), hotp_token.get_serial())

                message = challenge.get("message")
                expected_message = f"Challenge for user Cornelius. The serial for the hotp token is {hotp_token.get_serial()}."
                self.assertEqual(expected_message, message)
        finally:
            # Clean up
            delete_policy("policy-challenge-text")
            remove_token(serial=hotp_token.get_serial())

    @mock.patch('privacyidea.lib.smtpserver.smtplib.SMTP', autospec=True)
    def test_10_challenge_text_email(self, smtp_mock):
        """
        Test that the policy CHALLENGE_TEXT works and replaces the contact info tags correctly.
        """
        smtp_inst = smtp_mock.return_value
        smtp_inst.sendmail.return_value = {"user@example.com": (200, 'OK')}

        user = User("cornelius", self.realm1)

        email_token = init_token({"type": "email", "email": "cornelius@example.com", "pin": "5678"}, user=user)

        email_text = "Email challenge: {email} / {email_redacted}"
        email_action = {'email_challenge_text': email_text}
        set_policy(name="policy-challenge-email", scope=SCOPE.AUTH, action=email_action, user="cornelius")

        try:
            with self.app.test_request_context('/validate/check',
                                               method='POST',
                                               data={"user": "cornelius", "realm": self.realm1, "pass": "5678"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(res.status_code, 200, res.json)
                result = res.json.get("result")
                self.assertTrue(result.get("status"))
                self.assertEqual(result.get("authentication"), "CHALLENGE")

                challenges = res.json.get("detail").get("multi_challenge")

                messages = {c.get("type"): c.get("message") for c in challenges}

                email_message = messages.get("email")
                self.assertIsNotNone(email_message)
                expected_email_message = "Email challenge: cornelius@example.com / co********@e****.com"
                self.assertEqual(email_message, expected_email_message)

        finally:
            # Clean up
            delete_policy("policy-challenge-email")
            if email_token:
                remove_token(serial=email_token.get_serial())

    @responses.activate
    def test_11_challenge_text_sms(self):
        """
        Test that the policy CHALLENGE_TEXT works and replaces the contact info tags correctly.
        """
        user = User("cornelius", self.realm1)
        sms_provider_config = '''{"URL": "http://smsgateway.com/sms_send_api.cgi",
                           "PARAMETER": {"from": "0170111111",
                                         "password": "yoursecret",
                                         "sender": "name",
                                         "account": "company_ltd"},
                           "SMS_TEXT_KEY": "text",
                           "SMS_PHONENUMBER_KEY": "destination",
                           "HTTP_Method": "POST",
                           "PROXY": "http://username:password@your-proxy:8080",
                           "RETURN_SUCCESS": "ID"
            }'''
        success_body = "ID 12345"
        responses.add(responses.POST, "http://smsgateway.com/sms_send_api.cgi", body=success_body)
        set_privacyidea_config("sms.providerConfig", sms_provider_config)

        sms_token = init_token({"type": "sms", "phone": "123456789123", "pin": "5678"}, user=user)

        sms_text = "SMS challenge: {phone} / {phone_redacted}"
        sms_action = {'sms_challenge_text': sms_text}
        set_policy(name="policy-challenge-sms", scope=SCOPE.AUTH, action=sms_action, user="cornelius")

        try:
            with self.app.test_request_context('/validate/check',
                                               method='POST',
                                               data={"user": "cornelius", "realm": self.realm1, "pass": "5678"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(res.status_code, 200, res.json)
                result = res.json.get("result")
                self.assertTrue(result.get("status"))
                self.assertEqual(result.get("authentication"), "CHALLENGE")

                challenges = res.json.get("detail").get("multi_challenge")
                self.assertEqual(len(challenges), 1)

                messages = {c.get("type"): c.get("message") for c in challenges}

                sms_message = messages.get("sms")
                self.assertIsNotNone(sms_message)
                expected_sms_message = "SMS challenge: 123456789123 / ****-******23"
                self.assertEqual(sms_message, expected_sms_message)

        finally:
            # Clean up
            delete_policy("policy-challenge-sms")
            if sms_token:
                remove_token(serial=sms_token.get_serial())
