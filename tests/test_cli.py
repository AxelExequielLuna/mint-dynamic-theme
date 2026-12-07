import contextlib
import io
import json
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

    def test_parse_rejects_invalid_structured_values(self):
        with self.assertRaises(ValueError):
            cli._parse_config_value("schedule", '{"light_start": "25:00"}')
        with self.assertRaises(ValueError):
            cli._parse_config_value("schedule", '{"meal": "12:00"}')
        with self.assertRaises(ValueError):
            cli._parse_config_value("exclusions", '{"a": 1}')
        with self.assertRaises(ValueError):
            cli._parse_config_value("apply", '{"gtk": "yes"}')
        with self.assertRaises(ValueError):
            cli._parse_config_value("theme_profile", "does-not-exist")
        with self.assertRaises(ValueError):
            cli._parse_config_value("language", "not-a-language")

    def test_parse_language(self):
        self.assertEqual(cli._parse_config_value("language", "es"), "es")
        self.assertEqual(cli._parse_config_value("language", "system"), "")
        self.assertEqual(cli._parse_config_value("language", ""), "")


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

    def test_set_accepts_colors_from_user_profiles(self):
        with patch.object(cli, "try_request", return_value={"applied": True, "wallpaper": "/w.jpg"}) as request:
            with patch.object(cli.ThemeService, "available_colors", return_value=["Custom"]):
                output = run_cli(["set", "custom", "--once"])
        request.assert_called_once_with(
            "apply", color="Custom", remember=False, kinds=None
        )
        self.assertIn("Applied Custom theme.", output)

    def test_preview_respects_color_mode_and_resolved_mode(self):
        daemon = patch("mint_dynamic_theme.daemon.Daemon")
        rgb = patch.object(
            cli.ColorService, "get_rgb_for_image", return_value=(180, 20, 20)
        )
        themes = patch.object(
            cli.ThemeService,
            "get_themes_for_color",
            return_value={"gtk": "Mint-Y-Red"},
        )
        with daemon as daemon_cls, rgb as rgb_mock, themes as themes_mock:
            daemon_cls.return_value.desktop_env.get_wallpaper.return_value = "/w.jpg"
            with patch.object(cli.CONFIG_MANAGER, "get_color_mode", return_value="vibrant"):
                with patch.object(cli.CONFIG_MANAGER, "get_theme_profile", return_value="mint-y"):
                    with patch.object(cli.CONFIG_MANAGER, "get_mode", return_value="schedule"):
                        with patch.object(
                            cli.CONFIG_MANAGER,
                            "get_schedule",
                            return_value={"light_start": "07:00", "dark_start": "19:00"},
                        ):
                            with patch.object(cli, "resolve_mode", return_value="light"):
                                output = run_cli(["preview", "--json"])

        payload = json.loads(output)
        self.assertEqual(payload["color_mode"], "vibrant")
        self.assertEqual(payload["mode"], "light")
        self.assertEqual(payload["profile"], "mint-y")
        rgb_mock.assert_called_once_with("/w.jpg", color_mode="vibrant")
        themes_mock.assert_called_once_with(
            "Red", profile="mint-y", mode="light"
        )


if __name__ == "__main__":
    unittest.main()
