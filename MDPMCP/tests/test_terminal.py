import io
import os
import unittest
from unittest.mock import patch

from MDPMCP.terminal import emit, supports_color


class TerminalStream(io.StringIO):
    def __init__(self, *, interactive=True, encoding="utf-8"):
        super().__init__()
        self.interactive = interactive
        self.test_encoding = encoding

    @property
    def encoding(self):
        return self.test_encoding

    def isatty(self):
        return self.interactive


class TerminalTests(unittest.TestCase):
    def test_whole_messages_are_safe_for_real_strict_encoded_streams(self):
        for encoding, message, expected in (
            ("ascii", "Caf\u00e9 tenant", r"Caf\xe9 tenant"),
            ("cp1252", "\u79df\u6237 tenant", r"\u79df\u6237 tenant"),
            ("cp1252", "Caf\u00e9 tenant", "Caf\u00e9 tenant"),
            ("utf-8", "\u79df\u6237 Caf\u00e9", "\u79df\u6237 Caf\u00e9"),
        ):
            with self.subTest(encoding=encoding, message=message):
                raw = io.BytesIO()
                with io.TextIOWrapper(raw, encoding=encoding, errors="strict") as stream:
                    emit(message, "tenant", stream=stream)
                    self.assertIn(expected, raw.getvalue().decode(encoding))

    def test_each_resource_has_its_own_color_and_symbol(self):
        colors = {"tenant": "96", "subscription": "93", "storage": "95"}
        for service, color in colors.items():
            with self.subTest(service=service), patch("MDPMCP.terminal.supports_color", return_value=True):
                stream = TerminalStream()
                emit("Choose this resource", service, stream=stream)
                text = stream.getvalue()
                self.assertIn(f"\033[{color}m", text)
                self.assertIn("\033[0m", text)
                self.assertIn("Choose this resource", text)
                self.assertNotIn(f"[{service.upper()}]", text)

    def test_redirected_output_is_plain_and_has_a_text_label(self):
        stream = TerminalStream(interactive=False)
        emit("Choose a tenant", "tenant", stream=stream)
        self.assertEqual(stream.getvalue(), "[TENANT] Choose a tenant\n")
        self.assertNotIn("\033[", stream.getvalue())

    def test_non_unicode_terminal_has_an_encoding_safe_icon_fallback(self):
        stream = TerminalStream(encoding="ascii")
        with patch("MDPMCP.terminal.supports_color", return_value=False):
            emit("Choose a storage account", "storage", stream=stream)
        self.assertIn("[STORAGE]", stream.getvalue())
        stream.getvalue().encode("ascii")

    def test_no_color_and_dumb_terminal_disable_colors(self):
        stream = TerminalStream()
        for environment in ({"NO_COLOR": ""}, {"TERM": "dumb"}):
            with self.subTest(environment=environment), patch.dict(os.environ, environment, clear=True):
                self.assertFalse(supports_color(stream))

    def test_windows_color_is_enabled_only_for_interactive_streams(self):
        with (
            patch.dict(os.environ, {}, clear=True),
            patch("MDPMCP.terminal.os.name", "nt"),
            patch("MDPMCP.terminal._enable_windows_color", return_value=True) as enable,
        ):
            self.assertTrue(supports_color(TerminalStream()))
            enable.assert_called_once()
            enable.reset_mock()
            self.assertFalse(supports_color(TerminalStream(interactive=False)))
            enable.assert_not_called()


if __name__ == "__main__":
    unittest.main()
