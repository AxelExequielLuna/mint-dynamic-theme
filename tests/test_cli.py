import contextlib
import io
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from mint_dynamic_theme import cli


def run_cli(argv):
    out = io.StringIO()
    with patch.object(sys, "argv", ["mdt"] + argv), contextlib.redirect_stdout(out):
        cli.main()
    return out.getvalue()


class TestCliParsing(unittest.TestCase):
    def test_parse_bool(self):
        self.assertTrue(cli._parse_config_value("notifications", "on"))
        self.assertFalse(cli._parse_config_value("notifications", "off"))
        with self.assertRaises(ValueError):
            cli._parse_config_value("notifications", "maybe")

    def test_parse_choice_and_json(self):
        self.assertEqual(cli._parse_config_value("mode", "LIGHT"), "light")
        self.assertEqual(cli._parse_config_value("exclusions", '["a", "b"]'), ["a", "b"])
        with self.assertRaises(ValueError):
            cli._parse_config_value("mode", "sepia")


class TestCliCommands(unittest.TestCase):
    def test_set_uses_ipc(self):
        with patch.object(
            cli,
            "try_request",
            return_value={"applied": True, "wallpaper": "/w.jpg"},
        ) as request:
            output = run_cli(["set", "red", "--once", "--gtk"])
        request.assert_called_once_with(
            "apply", color="Red", remember=False, kinds=["gtk"]
        )
        self.assertIn("Applied Red theme.", output)

    def test_config_set_persists(self):
        with patch.object(cli, "CONFIG_MANAGER") as config:
            with patch.object(cli, "try_request", return_value={"paused": False}):
                output = run_cli(["config", "set", "mode", "light"])
        config.set.assert_called_once_with("mode", "light")
        self.assertIn("mode = light", output)

    def test_config_get_invalid_key(self):
        output = run_cli(["config", "get", "nope"])
        self.assertIn("Unknown configuration key", output)

    def test_completion_bash(self):
        output = run_cli(["completion", "bash"])
        self.assertIn("complete -F _mdt_completion mdt", output)

    def test_status_json_uses_snapshot(self):
        with patch.object(
            cli,
            "_status_data",
            return_value={"status": "running", "pid": 1, "paused": False},
        ):
            output = run_cli(["status", "--json"])
        self.assertIn('"status": "running"', output)

    def test_toggle_falls_back_to_config(self):
        with patch.object(cli, "try_request", return_value=None):
            with patch.object(cli, "CONFIG_MANAGER") as config:
                config.get_paused.return_value = False
                output = run_cli(["toggle"])
        config.set_paused.assert_called_once_with(True)
        self.assertIn("paused", output)


if __name__ == "__main__":
    unittest.main()
