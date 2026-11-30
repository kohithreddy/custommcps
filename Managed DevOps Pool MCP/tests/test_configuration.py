import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from MDPMCP.configuration import configuration_path, load_configuration, save_configuration
from MDPMCP.storage import Settings

SELECTION = {
    "account": "mylogs123",
    "container": "mdpprovisioningscriptlogs",
    "tenant_id": "11111111-1111-1111-1111-111111111111",
    "subscription_id": "22222222-2222-2222-2222-222222222222",
}


class ConfigurationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "MDPMCP" / "config.json"
        path_patch = patch("MDPMCP.configuration.configuration_path", return_value=self.path)
        path_patch.start()
        self.addCleanup(path_patch.stop)

    def test_missing_configuration_is_not_an_account_default(self):
        self.assertEqual(load_configuration(), {})
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(ValueError, "python -m MDPMCP.setup"):
                Settings.from_environment()

    def test_saved_configuration_round_trip_and_settings(self):
        self.assertEqual(save_configuration(SELECTION), self.path)
        self.assertEqual(load_configuration(), SELECTION)
        with patch.dict(os.environ, {}, clear=True):
            settings = Settings.from_environment()
        self.assertEqual(settings.account, SELECTION["account"])
        self.assertEqual(settings.tenant_id, SELECTION["tenant_id"])
        self.assertEqual(settings.subscription_id, SELECTION["subscription_id"])
        self.assertEqual(list(self.path.parent.glob("*.tmp")), [])

    def test_failed_save_preserves_previous_selection_and_cleans_temp(self):
        save_configuration(SELECTION)
        with patch("MDPMCP.configuration.Path.replace", side_effect=OSError("private-marker")):
            with self.assertRaisesRegex(ValueError, "Cannot save") as raised:
                save_configuration(dict(SELECTION, account="otherlogs123"))
        self.assertNotIn("private-marker", str(raised.exception))
        self.assertEqual(load_configuration(), SELECTION)
        self.assertEqual(list(self.path.parent.glob("*.tmp")), [])

    def test_invalid_configuration_is_explicit_and_sanitized(self):
        self.path.parent.mkdir()
        for contents in ['{"token": "private-marker"}', '["private-marker"]', '{private-marker']:
            with self.subTest(contents=contents):
                self.path.write_text(contents, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "Invalid MDPMCP configuration") as raised:
                    load_configuration()
                self.assertNotIn("private-marker", str(raised.exception))
        self.path.write_bytes(b"\xff")
        with self.assertRaisesRegex(ValueError, "Invalid MDPMCP configuration"):
            load_configuration()

    def test_read_permission_error_is_not_a_missing_configuration(self):
        with patch("MDPMCP.configuration.Path.read_text", side_effect=PermissionError):
            with self.assertRaisesRegex(ValueError, "Cannot read"):
                load_configuration()

    def test_per_user_path_is_independent_of_working_directory(self):
        with patch("MDPMCP.configuration.platform.system", return_value="Windows"):
            with patch.dict(os.environ, {"LOCALAPPDATA": str(self.path.parent)}, clear=True):
                self.assertEqual(
                    configuration_path(),
                    self.path.parent / "MDPMCP" / "config.json",
                )


if __name__ == "__main__":
    unittest.main()
