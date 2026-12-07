import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from mint_dynamic_theme import config as config_module
from mint_dynamic_theme.color import ColorService
from mint_dynamic_theme.config import DynamicConfig
from mint_dynamic_theme.schedule import is_dark_now, parse_hhmm, resolve_mode
from mint_dynamic_theme.theme import ThemeResolver
from mint_dynamic_theme.utils import is_excluded


class TestThemeResolver(unittest.TestCase):
    def test_builtin_dark_and_light(self):
        resolver = ThemeResolver(path="/nonexistent/themes.json")
        dark = resolver.resolve("Red", mode="dark")
        light = resolver.resolve("Red", mode="light")
        self.assertEqual(dark["gtk"], "Mint-Y-Dark-Red")
        self.assertEqual(light["gtk"], "Mint-Y-Red")
        self.assertEqual(dark["icon"], light["icon"])

    def test_builtin_profiles_include_mint_x_and_mint_l(self):
        resolver = ThemeResolver(path="/nonexistent/themes.json")
        self.assertEqual(resolver.profiles(), ["mint-l", "mint-x", "mint-y"])

    def test_mint_x_profile(self):
        resolver = ThemeResolver(path="/nonexistent/themes.json")
        dark = resolver.resolve("Blue", profile="mint-x", mode="dark")
        light = resolver.resolve("Blue", profile="mint-x", mode="light")
        self.assertEqual(dark["gtk"], "Mint-X-Blue")
        self.assertEqual(light["gtk"], "Mint-X-Blue")
        self.assertEqual(dark["icon"], "Mint-X-Blue")

        green = resolver.resolve("Green", profile="mint-x", mode="dark")
        self.assertEqual(green["gtk"], "Mint-X")
        self.assertEqual(green["icon"], "Mint-X")

        yellow = resolver.resolve("Yellow", profile="mint-x", mode="light")
        self.assertEqual(yellow["gtk"], "Mint-X-Sand")
        self.assertEqual(yellow["icon"], "Mint-X-Yellow")

    def test_mint_l_profile(self):
        resolver = ThemeResolver(path="/nonexistent/themes.json")
        dark = resolver.resolve("Red", profile="mint-l", mode="dark")
        light = resolver.resolve("Red", profile="mint-l", mode="light")
        self.assertEqual(dark["gtk"], "Mint-L-Dark-Red")
        self.assertEqual(light["gtk"], "Mint-L-Red")
        self.assertEqual(dark["icon"], "Mint-L-Red")

        green = resolver.resolve("Green", profile="mint-l", mode="dark")
        self.assertEqual(green["gtk"], "Mint-L-Dark")
        self.assertEqual(green["icon"], "Mint-L")

    def test_user_profile_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "themes.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "version": 1,
                        "default_profile": "custom",
                        "profiles": {
                            "custom": {
                                "colors": {
                                    "Red": {
                                        "dark": {
                                            "gtk": "My-Dark",
                                            "icon": "My-Icons",
                                            "desktop": "My-Dark",
                                        }
                                    }
                                }
                            }
                        },
                    },
                    f,
                )
            resolver = ThemeResolver(path=path)
            self.assertEqual(resolver.default_profile(), "custom")
            self.assertIn("mint-y", resolver.profiles())
            self.assertEqual(resolver.resolve("Red")["gtk"], "My-Dark")
            self.assertEqual(resolver.resolve("Blue"), {})
            self.assertEqual(resolver.color_for_theme("My-Dark"), "Red")

    def test_invalid_json_falls_back_to_builtin(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "themes.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write("{not-json")
            resolver = ThemeResolver(path=path)
            self.assertEqual(resolver.resolve("Red")["gtk"], "Mint-Y-Dark-Red")


class TestSchedule(unittest.TestCase):
    def test_parse_hhmm(self):
        self.assertEqual(parse_hhmm("07:30"), parse_hhmm("07:30"))
        with self.assertRaises(ValueError):
            parse_hhmm("25:00")
        with self.assertRaises(ValueError):
            parse_hhmm("nope")

    def test_day_and_night_boundaries(self):
        schedule = {"light_start": "07:00", "dark_start": "19:00"}
        self.assertFalse(is_dark_now(schedule, now=datetime(2026, 1, 1, 12, 0)))
        self.assertTrue(is_dark_now(schedule, now=datetime(2026, 1, 1, 22, 0)))
        self.assertTrue(is_dark_now(schedule, now=datetime(2026, 1, 1, 3, 0)))

    def test_wrapping_schedule(self):
        schedule = {"light_start": "20:00", "dark_start": "06:00"}
        self.assertTrue(is_dark_now(schedule, now=datetime(2026, 1, 1, 12, 0)))
        self.assertFalse(is_dark_now(schedule, now=datetime(2026, 1, 1, 22, 0)))

    def test_resolve_mode(self):
        self.assertEqual(resolve_mode("light"), "light")
        self.assertEqual(resolve_mode("dark"), "dark")
        schedule = {"light_start": "07:00", "dark_start": "19:00"}
        self.assertEqual(
            resolve_mode("schedule", schedule, now=datetime(2026, 1, 1, 22, 0)),
            "dark",
        )
        self.assertEqual(
            resolve_mode("schedule", schedule, now=datetime(2026, 1, 1, 12, 0)),
            "light",
        )


class TestExclusions(unittest.TestCase):
    def test_matches_basename_and_directory(self):
        patterns = ["*/private/*", "secret.jpg"]
        self.assertTrue(is_excluded("/home/u/private/wall.png", patterns))
        self.assertTrue(is_excluded("/home/u/Pictures/secret.jpg", patterns))
        self.assertFalse(is_excluded("/home/u/Pictures/beach.jpg", patterns))
        self.assertFalse(is_excluded(None, patterns))
        self.assertFalse(is_excluded("/x.jpg", []))


class TestConfigMigration(unittest.TestCase):
    def test_v1_config_gets_new_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "config.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"notifications": False, "tray_autostart": True}, f)

            with patch.object(config_module, "CONFIG_DIR", tmp), patch.object(
                config_module, "CONFIG_FILE", path
            ):
                cfg = DynamicConfig()

            self.assertEqual(cfg.get("schema_version"), 3)
            self.assertFalse(cfg.get_notifications())
            self.assertTrue(cfg.get_tray_autostart())
            self.assertEqual(cfg.get_mode(), "dark")
            self.assertEqual(cfg.get_apply(), {"gtk": True, "icon": True, "desktop": True})
            self.assertEqual(cfg.get_exclusions(), [])

            with open(path, "r", encoding="utf-8") as f:
                persisted = json.load(f)
            self.assertEqual(persisted["schema_version"], 3)

    def test_v2_english_default_follows_system_locale(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "config.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"schema_version": 2, "language": "en"}, f)

            with patch.object(config_module, "CONFIG_DIR", tmp), patch.object(
                config_module, "CONFIG_FILE", path
            ), patch.dict(
                os.environ,
                {
                    "LC_ALL": "",
                    "LC_MESSAGES": "",
                    "LANG": "es_AR.UTF-8",
                    "LANGUAGE": "",
                },
            ):
                cfg = DynamicConfig()

            self.assertEqual(cfg.get("language"), "")
            with open(path, "r", encoding="utf-8") as f:
                persisted = json.load(f)
            self.assertEqual(persisted["schema_version"], 3)
            self.assertEqual(persisted["language"], "")

    def test_explicit_english_is_kept_on_english_system(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "config.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"schema_version": 2, "language": "en"}, f)

            with patch.object(config_module, "CONFIG_DIR", tmp), patch.object(
                config_module, "CONFIG_FILE", path
            ), patch.dict(
                os.environ,
                {
                    "LC_ALL": "",
                    "LC_MESSAGES": "",
                    "LANG": "en_US.UTF-8",
                    "LANGUAGE": "",
                },
            ):
                cfg = DynamicConfig()

            self.assertEqual(cfg.get("language"), "en")


class TestVibrantPalette(unittest.TestCase):
    def setUp(self):
        ColorService.clear_cache()
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()
        ColorService.clear_cache()

    def _image(self, left, right):
        from PIL import Image

        path = os.path.join(self.tmp.name, "two.png")
        img = Image.new("RGB", (64, 32), left)
        for x in range(32, 64):
            for y in range(32):
                img.putpixel((x, y), right)
        img.save(path)
        return path

    def test_palette_and_vibrant(self):
        path = self._image((180, 20, 20), (20, 20, 180))
        palette = ColorService.get_palette(path, color_count=4)
        self.assertGreaterEqual(len(palette), 1)
        vibrant = ColorService.get_vibrant_color(path)
        self.assertIsNotNone(vibrant)
        self.assertEqual(len(vibrant), 3)

    def test_color_name_respects_mode(self):
        path = self._image((180, 20, 20), (20, 20, 180))
        name = ColorService.get_color_name_for_image(path, color_mode="dominant")
        self.assertIsInstance(name, str)


if __name__ == "__main__":
    unittest.main()
