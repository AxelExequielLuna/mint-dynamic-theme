import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from mint_dynamic_theme import config as config_module
from mint_dynamic_theme.color import ColorService
from mint_dynamic_theme.config import ManualWallpaper, _int_env
from mint_dynamic_theme.theme import ThemeService


class TestColorCache(unittest.TestCase):
    def setUp(self):
        ColorService.clear_cache()
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "wall.png")

    def tearDown(self):
        self.tmp.cleanup()
        ColorService.clear_cache()

    def _write(self, rgb, ns):
        from PIL import Image

        Image.new("RGB", (32, 32), rgb).save(self.path)
        os.utime(self.path, ns=(ns, ns))

    def test_cache_invalidates_when_file_changes(self):
        self._write((220, 30, 30), 1_000_000_000)
        red = ColorService.get_dominant_color(self.path)
        self.assertIsNotNone(red)
        self.assertGreater(red[0], red[1])

        self._write((30, 30, 220), 2_000_000_000)
        blue = ColorService.get_dominant_color(self.path)
        self.assertIsNotNone(blue)
        self.assertGreater(blue[2], blue[0])

    def test_invalid_file_returns_none(self):
        self.assertIsNone(ColorService.get_dominant_color(self.path))


class TestThemeLookup(unittest.TestCase):
    def setUp(self):
        ThemeService.theme_exists.cache_clear()

    def tearDown(self):
        ThemeService.theme_exists.cache_clear()

    def test_theme_exists_uses_roots(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "Mint-Y-Dark-Red"))
            with patch(
                "mint_dynamic_theme.theme._theme_roots", return_value=[tmp]
            ):
                ThemeService.theme_exists.cache_clear()
                self.assertTrue(ThemeService.theme_exists("gtk", "Mint-Y-Dark-Red"))
                self.assertFalse(ThemeService.theme_exists("gtk", "Nope"))

    def test_apply_theme_set_restricts_kinds_and_skips_missing(self):
        desktop = MagicMock()
        desktop.apply_theme.return_value = True
        with patch.object(
            ThemeService,
            "get_themes_for_color",
            return_value={"gtk": "A", "icon": "B", "desktop": "C"},
        ):
            with patch.object(ThemeService, "theme_exists", return_value=True):
                with patch.object(ThemeService, "notify_change") as notify:
                    applied = ThemeService.apply_theme_set(
                        desktop, "Red", kinds=["gtk", "icon"]
                    )
        self.assertEqual(applied, {"gtk": "A", "icon": "B"})
        self.assertEqual(desktop.apply_theme.call_count, 2)
        notify.assert_called_once_with("Red")

    def test_apply_theme_set_skips_writes_when_already_applied(self):
        desktop = MagicMock()
        desktop.get_theme.side_effect = lambda kind: {
            "gtk": "A",
            "icon": "B",
            "desktop": "C",
        }[kind]
        with patch.object(
            ThemeService,
            "get_themes_for_color",
            return_value={"gtk": "A", "icon": "B", "desktop": "C"},
        ):
            with patch.object(ThemeService, "theme_exists", return_value=True):
                with patch.object(ThemeService, "notify_change") as notify:
                    applied = ThemeService.apply_theme_set(desktop, "Red")
        self.assertEqual(applied, {"gtk": "A", "icon": "B", "desktop": "C"})
        desktop.apply_theme.assert_not_called()
        notify.assert_not_called()

    def test_apply_theme_set_only_applies_changed_kinds(self):
        desktop = MagicMock()
        desktop.get_theme.side_effect = lambda kind: {"gtk": "A"}.get(kind)
        desktop.apply_theme.return_value = True
        with patch.object(
            ThemeService,
            "get_themes_for_color",
            return_value={"gtk": "A", "icon": "B"},
        ):
            with patch.object(ThemeService, "theme_exists", return_value=True):
                with patch.object(ThemeService, "notify_change") as notify:
                    applied = ThemeService.apply_theme_set(desktop, "Red")
        self.assertEqual(applied, {"gtk": "A", "icon": "B"})
        desktop.apply_theme.assert_called_once_with("icon", "B")
        notify.assert_called_once_with("Red")


class TestManualWallpaperIndex(unittest.TestCase):
    def test_get_for_wallpaper_is_normalized(self):
        with tempfile.TemporaryDirectory() as tmp:
            wall_file = os.path.join(tmp, "wallpaper.json")
            with patch.dict(config_module.CONFIG_PATHS, {"wall_file": wall_file}):
                mw = ManualWallpaper()
                mw.clear_history()
                mw.add_wall(os.path.join(tmp, "a.jpg"), "Red")
                self.assertEqual(
                    mw.get_for_wallpaper(os.path.join(tmp, "a.jpg")), "Red"
                )
                self.assertIsNone(mw.get_for_wallpaper(os.path.join(tmp, "b.jpg")))
                mw.clear_history()
                self.assertIsNone(mw.get_for_wallpaper(os.path.join(tmp, "a.jpg")))


class TestConfigHelpers(unittest.TestCase):
    def test_int_env_clamps_and_falls_back(self):
        with patch.dict(os.environ, {"MDT_TEST_INT": "9999"}):
            self.assertEqual(_int_env("MDT_TEST_INT", "X", 300, 100, 1000), 1000)
        with patch.dict(os.environ, {"MDT_TEST_INT": "nope"}):
            self.assertEqual(_int_env("MDT_TEST_INT", "X", 300, 100, 1000), 300)


if __name__ == "__main__":
    unittest.main()
