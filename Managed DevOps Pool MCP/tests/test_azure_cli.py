import os
import subprocess
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from MDPMCP.azure_cli import (
    AuthenticationRequired, AzureCLI, SetupError, ensure_azure_cli, find_azure_cli, run_process,
)


class AzureCLITests(unittest.TestCase):
    def setUp(self):
        output_patch = patch("builtins.print")
        output_patch.start()
        self.addCleanup(output_patch.stop)

    def test_existing_cli_is_verified_without_installation_or_consent_prompt(self):
        cli = MagicMock(spec=AzureCLI)
        cli.json.return_value = {"azure-cli": "2.91.0"}
        with (
            patch("MDPMCP.azure_cli.prepare_cli_path", return_value="az.exe"),
            patch("MDPMCP.azure_cli.AzureCLI", return_value=cli),
            patch("MDPMCP.azure_cli.run_process") as run,
            patch("builtins.input") as consent,
        ):
            self.assertIs(ensure_azure_cli(), cli)
            cli.json.assert_called_once_with(["version"])
            run.assert_not_called()
            consent.assert_not_called()

    def test_missing_cli_requires_explicit_consent_before_windows_install(self):
        for answer in ["", "n", "no", "maybe"]:
            with (
                self.subTest(answer=answer),
                patch("MDPMCP.azure_cli.prepare_cli_path", return_value=None),
                patch("MDPMCP.azure_cli.platform.system", return_value="Windows"),
                patch("MDPMCP.azure_cli.shutil.which", return_value="winget.exe"),
                patch("MDPMCP.azure_cli.run_process") as run,
                patch("builtins.input", return_value=answer),
            ):
                with self.assertRaisesRegex(SetupError, "declined"):
                    ensure_azure_cli()
                run.assert_not_called()

    def test_windows_install_runs_only_after_consent_and_verifies_cli(self):
        cli = MagicMock(spec=AzureCLI)
        cli.json.return_value = {"azure-cli": "2.91.0"}
        with (
            patch("MDPMCP.azure_cli.prepare_cli_path", side_effect=[None, "az.exe"]),
            patch("MDPMCP.azure_cli.platform.system", return_value="Windows"),
            patch("MDPMCP.azure_cli.shutil.which", return_value="winget.exe"),
            patch("MDPMCP.azure_cli.run_process") as run,
            patch("MDPMCP.azure_cli.AzureCLI", return_value=cli),
            patch("builtins.input", return_value="yes"),
        ):
            self.assertIs(ensure_azure_cli(), cli)
            run.assert_called_once_with(
                ["winget.exe", "install", "--exact", "--id", "Microsoft.AzureCLI", "--source", "winget"],
                interactive=True, timeout=1200,
            )
            cli.json.assert_called_once_with(["version"])

    def test_mac_install_is_also_consent_gated(self):
        cli = MagicMock(spec=AzureCLI)
        cli.json.return_value = {"azure-cli": "2.91.0"}
        with (
            patch("MDPMCP.azure_cli.prepare_cli_path", side_effect=[None, "az"]),
            patch("MDPMCP.azure_cli.platform.system", return_value="Darwin"),
            patch("MDPMCP.azure_cli.shutil.which", return_value="brew"),
            patch("MDPMCP.azure_cli.run_process") as run,
            patch("MDPMCP.azure_cli.AzureCLI", return_value=cli),
            patch("builtins.input", return_value="y"),
        ):
            ensure_azure_cli()
            self.assertEqual([call.args[0] for call in run.call_args_list], [
                ["brew", "update"], ["brew", "install", "azure-cli"],
            ])

    def test_installer_failure_stops_before_login(self):
        with (
            patch("MDPMCP.azure_cli.prepare_cli_path", return_value=None),
            patch("MDPMCP.azure_cli.platform.system", return_value="Windows"),
            patch("MDPMCP.azure_cli.shutil.which", return_value="winget.exe"),
            patch("MDPMCP.azure_cli.run_process", side_effect=SetupError("Installation failed")),
            patch("builtins.input", return_value="y"),
            patch("MDPMCP.azure_cli.AzureCLI") as factory,
        ):
            with self.assertRaisesRegex(SetupError, "Installation failed"):
                ensure_azure_cli()
            factory.assert_not_called()

    def test_missing_package_manager_does_not_install_anything(self):
        with (
            patch("MDPMCP.azure_cli.prepare_cli_path", return_value=None),
            patch("MDPMCP.azure_cli.platform.system", return_value="Windows"),
            patch("MDPMCP.azure_cli.shutil.which", return_value=None),
            patch("MDPMCP.azure_cli.run_process") as run,
        ):
            with self.assertRaisesRegex(SetupError, "WinGet"):
                ensure_azure_cli()
            run.assert_not_called()

    def test_windows_standard_install_is_found_without_fresh_path(self):
        with (
            patch("MDPMCP.azure_cli.shutil.which", return_value=None),
            patch("MDPMCP.azure_cli.platform.system", return_value="Windows"),
            patch.dict(os.environ, {"ProgramFiles": r"C:\Program Files"}, clear=True),
            patch("MDPMCP.azure_cli.Path.is_file", return_value=True),
        ):
            self.assertEqual(
                find_azure_cli(),
                str(Path(r"C:\Program Files") / "Microsoft SDKs" / "Azure" / "CLI2" / "wbin" / "az.cmd"),
            )

    def test_windows_batch_launcher_is_not_passed_response_arguments(self):
        with (
            patch("MDPMCP.azure_cli.platform.system", return_value="Windows"),
            patch("MDPMCP.azure_cli.Path.is_file", return_value=True),
            patch("MDPMCP.azure_cli.run_process", return_value="{}") as run,
        ):
            root = Path("azure-root") / "CLI2"
            cli = AzureCLI(str(root / "wbin" / "az.cmd"))
            url = "https://management.azure.com/tenants?api-version=2022-12-01&skiptoken=test"
            cli.json(["rest", "--method", "get", "--url", url])
            self.assertEqual(run.call_args.args[0][:3], [
                str(root / "python.exe"), "-IBm", "azure.cli",
            ])
            self.assertIn(url, run.call_args.args[0])

    def test_subprocess_failure_and_timeout_are_sanitized(self):
        with patch("MDPMCP.azure_cli.subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess(
                ["az"], 1, stdout="private-marker", stderr="private-marker",
            )
            with self.assertRaisesRegex(SetupError, "exit code 1") as raised:
                run_process(["az", "account", "list"])
            self.assertNotIn("private-marker", str(raised.exception))
            self.assertFalse(run.call_args.kwargs["shell"])
            run.side_effect = subprocess.TimeoutExpired(["az"], 120, output="private-marker")
            with self.assertRaisesRegex(SetupError, "timed out"):
                run_process(["az", "account", "list"])

    def test_login_is_interactive_and_keeps_settings_process_local(self):
        with patch("MDPMCP.azure_cli.run_process") as run:
            cli = AzureCLI("az")
            cli.login("11111111-1111-1111-1111-111111111111")
            arguments = run.call_args.args[0]
            self.assertIn("--use-device-code", arguments)
            self.assertIn("--allow-no-subscriptions", arguments)
            self.assertEqual(arguments[-2:], ["--tenant", "11111111-1111-1111-1111-111111111111"])
            self.assertTrue(run.call_args.kwargs["interactive"])
            self.assertEqual(run.call_args.kwargs["environment"]["AZURE_CORE_LOGIN_EXPERIENCE_V2"], "off")

    def test_invalid_json_is_not_returned_to_user(self):
        with patch("MDPMCP.azure_cli.run_process", return_value="private-marker"):
            with self.assertRaisesRegex(SetupError, "invalid response") as raised:
                AzureCLI("az").json(["account", "list"])
            self.assertNotIn("private-marker", str(raised.exception))

    def test_authentication_errors_are_classified_without_returning_cli_bodies(self):
        for diagnostic in (
            "Please run 'az login' to setup account. private-marker",
            "To re-authenticate, please run:\naz login private-marker",
            "Run the command below to authenticate interactively:\naz login private-marker",
        ):
            with self.subTest(diagnostic=diagnostic), patch("MDPMCP.azure_cli.subprocess.run") as run:
                run.return_value = subprocess.CompletedProcess(["az"], 1, stdout="", stderr=diagnostic)
                with self.assertRaises(AuthenticationRequired) as raised:
                    run_process(["az", "rest"])
                self.assertNotIn("private-marker", str(raised.exception))

    def test_permissions_and_network_errors_are_not_classified_as_authentication(self):
        for diagnostic in ("AuthorizationFailed private-marker", "403 Forbidden", "Connection timed out"):
            with self.subTest(diagnostic=diagnostic), patch("MDPMCP.azure_cli.subprocess.run") as run:
                run.return_value = subprocess.CompletedProcess(["az"], 1, stdout="", stderr=diagnostic)
                with self.assertRaises(SetupError) as raised:
                    run_process(["az", "storage", "account", "list"])
                self.assertNotIsInstance(raised.exception, AuthenticationRequired)


if __name__ == "__main__":
    unittest.main()
