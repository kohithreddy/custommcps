import unittest
from unittest.mock import MagicMock, call, patch

from azure.core.exceptions import (
    ClientAuthenticationError, HttpResponseError, ResourceNotFoundError, ServiceRequestError,
)
from pydantic import ValidationError

from MDPMCP import setup
from MDPMCP.azure_cli import AuthenticationRequired, AzureCLI, SetupError
from MDPMCP.storage import BlobStore, Settings

TENANT = "11111111-1111-1111-1111-111111111111"
SUBSCRIPTION = "22222222-2222-2222-2222-222222222222"
OTHER_TENANT = "33333333-3333-3333-3333-333333333333"
OTHER_SUBSCRIPTION = "44444444-4444-4444-4444-444444444444"


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.cli = MagicMock(spec=AzureCLI)
        self.cloud = {"name": "AzureCloud"}
        self.tenants = {"value": [{"tenantId": TENANT, "displayName": "My tenant"}]}
        self.subscriptions = [{
            "id": SUBSCRIPTION, "tenantId": TENANT, "name": "My subscription",
            "state": "Enabled", "cloudName": "AzureCloud",
            "homeTenantId": TENANT, "isDefault": True, "managedByTenants": [],
            "user": {"name": "example@example.invalid", "type": "user"},
        }]
        self.accounts = [{"name": "mylogs123", "resourceGroup": "my-resource-group"}]
        self.cli.json.side_effect = [self.cloud, self.tenants, self.subscriptions, self.accounts]
        cli_patch = patch("MDPMCP.setup.ensure_azure_cli", return_value=self.cli)
        print_patch = patch("builtins.print")
        store_patch = patch("MDPMCP.setup.BlobStore", spec=BlobStore)
        save_patch = patch("MDPMCP.setup.save_configuration")
        cli_patch.start()
        self.print = print_patch.start()
        self.store_factory = store_patch.start()
        self.save = save_patch.start()
        for item in [cli_patch, print_patch, store_patch, save_patch]:
            self.addCleanup(item.stop)
        self.store = self.store_factory.return_value

    def test_guided_setup_orders_discovery_and_saves_only_after_container_validation(self):
        self.store.check_connection.side_effect = lambda: self.save.assert_not_called()
        with patch("builtins.input", side_effect=["1", "1", "1"]):
            setup.run_setup()
        self.assertEqual(self.cli.json.call_args_list, [
            call(["cloud", "show"]),
            call(["rest", "--method", "get", "--url", setup.TENANTS_URL]),
            call(["account", "list", "--all", "--refresh"]),
            call(["storage", "account", "list", "--subscription", SUBSCRIPTION]),
        ])
        self.cli.login.assert_not_called()
        settings = self.store_factory.call_args.args[0]
        self.assertEqual(settings, Settings(
            "mylogs123", setup.CONTAINER, tenant_id=TENANT, subscription_id=SUBSCRIPTION,
        ))
        self.store.check_connection.assert_called_once()
        self.store.close.assert_called_once()
        self.save.assert_called_once_with({
            "account": "mylogs123", "container": setup.CONTAINER,
            "tenant_id": TENANT, "subscription_id": SUBSCRIPTION,
        })

    def test_wrong_tenant_disabled_tenant_level_and_nonpublic_accounts_are_excluded(self):
        self.subscriptions = [
            dict(self.subscriptions[0], id=OTHER_SUBSCRIPTION, tenantId=OTHER_TENANT),
            dict(self.subscriptions[0], state="Disabled"),
            dict(self.subscriptions[0], id=TENANT, name="N/A(tenant level account)"),
            dict(self.subscriptions[0], cloudName="AzureUSGovernment", name="Nonpublic subscription"),
            self.subscriptions[0],
        ]
        self.cli.json.side_effect = [self.cloud, self.tenants, self.subscriptions, self.accounts]
        with patch("builtins.input", side_effect=["1", "1", "1"]):
            setup.run_setup()
        self.assertEqual(self.save.call_args.args[0]["subscription_id"], SUBSCRIPTION)
        displayed = [str(item) for item in self.print.call_args_list]
        self.assertFalse(any(OTHER_SUBSCRIPTION in item for item in displayed))
        self.assertFalse(any("N/A(tenant level account)" in item for item in displayed))
        self.assertFalse(any("Nonpublic subscription" in item for item in displayed))

    def test_missing_cloud_name_is_rejected_without_defaulting_or_saving(self):
        del self.subscriptions[0]["cloudName"]
        with patch("builtins.input", return_value="1"):
            with self.assertRaises(ValidationError) as raised:
                setup.run_setup()
        self.assertEqual(raised.exception.errors()[0]["loc"], ("cloudName",))
        self.cli.login.assert_not_called()
        self.save.assert_not_called()
        self.store_factory.assert_not_called()

    def test_missing_container_requests_external_creation_and_never_saves(self):
        self.store.check_connection.side_effect = ResourceNotFoundError("private-marker")
        with patch("builtins.input", side_effect=["1", "1", "1"]):
            with self.assertRaisesRegex(SetupError, "No blob container named") as raised:
                setup.run_setup()
        message = str(raised.exception)
        self.assertIn(setup.CONTAINER, message)
        self.assertIn("owner to create it", message)
        self.assertIn("This MCP cannot create containers", message)
        self.assertNotIn("private-marker", message)
        self.save.assert_not_called()
        self.store.close.assert_called_once()
        self.assertEqual(self.store.method_calls, [call.check_connection(), call.close()])
        self.cli.login.assert_not_called()

    def test_permission_failure_is_not_reported_as_a_missing_container(self):
        error = HttpResponseError("private-marker")
        error.status_code = 403
        self.store.check_connection.side_effect = error
        with patch("builtins.input", side_effect=["1", "1", "1"]):
            with self.assertRaisesRegex(SetupError, "does not mean the container is missing") as raised:
                setup.run_setup()
        self.assertNotIn("private-marker", str(raised.exception))
        self.save.assert_not_called()
        self.store.close.assert_called_once()
        self.cli.login.assert_not_called()

    def test_authentication_failure_stops_without_persistence(self):
        self.store.check_connection.side_effect = ClientAuthenticationError("private-marker")
        with patch("builtins.input", side_effect=["1", "1", "1"]):
            with self.assertRaisesRegex(SetupError, "Sign in again"):
                setup.run_setup()
        self.save.assert_not_called()
        self.assertEqual(self.store.close.call_count, 2)
        self.cli.login.assert_called_once_with(TENANT)

    def test_network_failure_is_not_reported_as_missing_container(self):
        self.store.check_connection.side_effect = ServiceRequestError("private-marker")
        with patch("builtins.input", side_effect=["1", "1", "1"]):
            with self.assertRaisesRegex(SetupError, "network access") as raised:
                setup.run_setup()
        self.assertNotIn("private-marker", str(raised.exception))
        self.assertNotIn("owner to create", str(raised.exception))
        self.save.assert_not_called()
        self.store.close.assert_called_once()
        self.cli.login.assert_not_called()

    def test_missing_or_expired_initial_session_signs_in_once_not_at_each_selection(self):
        self.cli.json.side_effect = [
            self.cloud, AuthenticationRequired("Sign-in required"),
            self.tenants, self.subscriptions, self.accounts,
        ]
        with patch("builtins.input", side_effect=["1", "1", "1"]):
            setup.run_setup()
        self.cli.login.assert_called_once_with(None)
        self.save.assert_called_once()

    def test_expired_selected_tenant_session_is_reauthenticated_once(self):
        self.cli.json.side_effect = [
            self.cloud, self.tenants, AuthenticationRequired("Sign-in required"),
            self.subscriptions, self.accounts,
        ]
        with patch("builtins.input", side_effect=["1", "1", "1"]):
            setup.run_setup()
        self.cli.login.assert_called_once_with(TENANT)
        self.save.assert_called_once()

    def test_storage_discovery_reuses_session_without_a_forced_login(self):
        with patch("builtins.input", side_effect=["1", "1", "1"]):
            setup.run_setup()
        self.cli.login.assert_not_called()
        self.assertEqual(self.cli.json.call_args_list[-1], call([
            "storage", "account", "list", "--subscription", SUBSCRIPTION,
        ]))

    def test_container_authentication_can_retry_once_with_fresh_clients(self):
        self.store.check_connection.side_effect = [ClientAuthenticationError("private-marker"), None]
        with patch("builtins.input", side_effect=["1", "1", "1"]):
            setup.run_setup()
        self.cli.login.assert_called_once_with(TENANT)
        self.assertEqual(self.store_factory.call_count, 2)
        self.assertEqual(self.store.close.call_count, 2)
        self.save.assert_called_once()

    def test_repeated_authentication_requirements_stop_instead_of_repeated_login(self):
        self.cli.json.side_effect = [
            self.cloud, AuthenticationRequired("Initial sign-in required"), self.tenants,
            AuthenticationRequired("Another sign-in required"),
        ]
        with patch("builtins.input", return_value="1"):
            with self.assertRaisesRegex(SetupError, "will not repeat device-login prompts"):
                setup.run_setup()
        self.cli.login.assert_called_once_with(None)
        self.save.assert_not_called()
        self.store_factory.assert_not_called()

    def test_permission_failure_in_cli_does_not_trigger_reauthentication(self):
        self.cli.json.side_effect = [
            self.cloud, self.tenants, self.subscriptions, SetupError("Permission denied"),
        ]
        with patch("builtins.input", return_value="1"):
            with self.assertRaisesRegex(SetupError, "Permission denied"):
                setup.run_setup()
        self.cli.login.assert_not_called()
        self.save.assert_not_called()

    def test_selection_stages_are_labeled_and_resource_specific(self):
        with patch("builtins.input", side_effect=["1", "1", "1"]):
            setup.run_setup()
        output = "\n".join(str(item) for item in self.print.call_args_list)
        self.assertIn("[1/3] Select tenants", output)
        self.assertIn("[2/3] Select subscriptions", output)
        self.assertIn("[3/3] Select storage accounts", output)
        self.assertIn("Loading accessible storage accounts", output)

    def test_invalid_discovery_response_is_not_used_as_a_selection(self):
        self.cli.json.side_effect = [self.cloud, self.tenants, [
            dict(self.subscriptions[0], id="private-marker"),
        ]]
        with patch("builtins.input", return_value="1"):
            with self.assertRaises(ValidationError):
                setup.run_setup()
        self.save.assert_not_called()
        self.store_factory.assert_not_called()

    def test_empty_discovery_at_any_stage_is_explicit_and_does_not_save(self):
        responses = [
            [self.cloud, {"value": []}],
            [self.cloud, self.tenants, []],
            [self.cloud, self.tenants, self.subscriptions, []],
        ]
        for response in responses:
            with self.subTest(response=response), patch("builtins.input", return_value="1"):
                self.cli.json.side_effect = response
                with self.assertRaisesRegex(SetupError, "No .* are available"):
                    setup.run_setup()
                self.save.assert_not_called()
                self.store_factory.assert_not_called()

    def test_cancellation_at_any_selection_never_saves_or_accesses_storage(self):
        for answers in [["q"], ["1", "q"], ["1", "1", "q"]]:
            self.cli.json.side_effect = [self.cloud, self.tenants, self.subscriptions, self.accounts]
            with self.subTest(answers=answers), patch("builtins.input", side_effect=answers):
                with self.assertRaisesRegex(SetupError, "cancelled"):
                    setup.run_setup()
                self.save.assert_not_called()
                self.store_factory.assert_not_called()

    def test_invalid_selection_is_reprompted_not_defaulted(self):
        with patch("builtins.input", side_effect=["", "0", "2", "not-a-number", "1"]):
            self.assertEqual(setup.select("tenants", [(TENANT, "My tenant")]), TENANT)

    def test_tenant_pagination_is_followed_and_deduplicated(self):
        next_url = setup.TENANTS_URL + "&skiptoken=second"
        self.cli.json.side_effect = [
            dict(self.tenants, nextLink=next_url),
            {"value": [self.tenants["value"][0], {"tenantId": OTHER_TENANT}]},
        ]
        tenants = setup.list_tenants(self.cli)
        self.assertEqual([tenant.tenant_id for tenant in tenants], [TENANT, OTHER_TENANT])
        self.assertEqual(self.cli.json.call_args_list[-1], call(["rest", "--method", "get", "--url", next_url]))

    def test_invalid_or_looping_tenant_links_are_not_requested(self):
        for link in ["https://untrusted.example/tenants", setup.TENANTS_URL, "http://management.azure.com/tenants"]:
            with self.subTest(link=link):
                self.cli.json.reset_mock()
                self.cli.json.side_effect = [dict(self.tenants, nextLink=link)]
                with self.assertRaisesRegex(SetupError, "pagination link"):
                    setup.list_tenants(self.cli)
                self.cli.json.assert_called_once()

    def test_non_public_cloud_is_rejected_before_sign_in_or_discovery(self):
        self.cli.json.side_effect = [{"name": "AzureUSGovernment"}]
        with self.assertRaisesRegex(SetupError, "public cloud only"):
            setup.run_setup()
        self.cli.login.assert_not_called()
        self.save.assert_not_called()

    def test_noninteractive_entrypoint_does_not_prompt_or_install(self):
        with patch("MDPMCP.setup.sys.stdin.isatty", return_value=False):
            with self.assertRaises(SystemExit) as raised:
                setup.main()
        self.assertEqual(raised.exception.code, 1)
        self.cli.json.assert_not_called()

    def test_entrypoint_sanitizes_invalid_response_and_exits_nonzero(self):
        self.cli.json.side_effect = [self.cloud, {"value": [{"tenantId": "private-marker"}]}]
        with patch("MDPMCP.setup.sys.stdin.isatty", return_value=True):
            with self.assertRaises(SystemExit) as raised:
                setup.main()
        self.assertEqual(raised.exception.code, 1)
        self.assertFalse(any("private-marker" in str(item) for item in self.print.call_args_list))
        self.save.assert_not_called()


if __name__ == "__main__":
    unittest.main()
