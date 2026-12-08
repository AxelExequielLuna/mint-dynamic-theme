import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from mint_dynamic_theme.config import CONFIG_MANAGER
from mint_dynamic_theme.daemon import Daemon


class TestDaemonDetectDesktop(unittest.TestCase):
    @patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "X-Cinnamon"})
    def test_detect_cinnamon(self):
        from mint_dynamic_theme.desktop.cinnamon import CinnamonDesktop

        self.assertIsInstance(Daemon().desktop_env, CinnamonDesktop)

    @patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "MATE"})
    def test_detect_mate(self):
        from mint_dynamic_theme.desktop.mate import MateDesktop

        self.assertIsInstance(Daemon().desktop_env, MateDesktop)

    @patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "XFCE"})
    def test_detect_xfce(self):
        from mint_dynamic_theme.desktop.xfce import XfceDesktop

        self.assertIsInstance(Daemon().desktop_env, XfceDesktop)

    @patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": ""})
    def test_detect_fallback(self):
        from mint_dynamic_theme.desktop.cinnamon import CinnamonDesktop

        self.assertIsInstance(Daemon().desktop_env, CinnamonDesktop)

    def test_status_snapshot_reports_running(self):
        snapshot = Daemon().status_snapshot()
        self.assertEqual(snapshot["status"], "running")
        self.assertTrue(snapshot["running"])
        self.assertIn("mode", snapshot)
        self.assertIn("profile", snapshot)


class TestSchedulerLifecycle(unittest.TestCase):
    def setUp(self):
        self.daemon = Daemon()

    def test_scheduler_starts_for_schedule_and_auto(self):
        for mode in ("schedule", "auto"):
            with patch.object(CONFIG_MANAGER, "get_mode", return_value=mode):
                with patch.object(self.daemon, "_start_scheduler") as start:
                    with patch.object(self.daemon, "_stop_scheduler") as stop:
                        self.daemon._sync_scheduler()
            start.assert_called_once()
            stop.assert_not_called()

    def test_scheduler_stops_for_fixed_modes(self):
        for mode in ("dark", "light"):
            with patch.object(CONFIG_MANAGER, "get_mode", return_value=mode):
                with patch.object(self.daemon, "_start_scheduler") as start:
                    with patch.object(self.daemon, "_stop_scheduler") as stop:
                        self.daemon._sync_scheduler()
            start.assert_not_called()
            stop.assert_called_once()

    def test_scheduler_delay_for_auto_is_one_minute(self):
        with patch.object(CONFIG_MANAGER, "get_mode", return_value="auto"):
            self.assertEqual(self.daemon._scheduler_delay(), 60.0)

    def test_scheduler_delay_uses_the_next_boundary(self):
        with patch.object(CONFIG_MANAGER, "get_mode", return_value="schedule"):
            with patch.object(CONFIG_MANAGER, "get_schedule", return_value={}):
                with patch(
                    "mint_dynamic_theme.daemon.seconds_until_next_change",
                    return_value=7200,
                ):
                    self.assertEqual(self.daemon._scheduler_delay(), 300.0)
                with patch(
                    "mint_dynamic_theme.daemon.seconds_until_next_change",
                    return_value=30,
                ):
                    self.assertEqual(self.daemon._scheduler_delay(), 30.0)

    def test_scheduler_delay_falls_back_for_fixed_modes(self):
        with patch.object(CONFIG_MANAGER, "get_mode", return_value="dark"):
            self.assertEqual(self.daemon._scheduler_delay(), 60.0)


class TestDaemonProcess(unittest.TestCase):
    def setUp(self):
        self.daemon = Daemon()
        self.daemon.desktop_env = MagicMock()
        self.themes = {
            "gtk": "Mint-Y-Dark-Red",
            "icon": "Mint-Y-Red",
            "desktop": "Mint-Y-Dark-Red",
        }

    @patch("mint_dynamic_theme.daemon.ColorService.get_dominant_color")
    @patch("mint_dynamic_theme.daemon.ColorService.get_theme_name_for_color")
    @patch("mint_dynamic_theme.daemon.ThemeService.get_themes_for_color")
    @patch.object(CONFIG_MANAGER, "get_paused", return_value=False)
    def test_process_applies_theme(
        self, mock_paused, mock_themes, mock_name, mock_color
    ):
        self.daemon.desktop_env.get_wallpaper.return_value = "/tmp/wall.jpg"
        mock_color.return_value = (200, 40, 40)
        mock_name.return_value = "Red"
        mock_themes.return_value = self.themes

        with patch("mint_dynamic_theme.daemon.MANUAL_WALL") as mock_manual:
            mock_manual.get_for_wallpaper.return_value = None
            with patch(
                "mint_dynamic_theme.daemon.ThemeService.theme_exists",
                return_value=True,
            ):
                with patch(
                    "mint_dynamic_theme.daemon.ThemeService.notify_change"
                ) as mock_notify:
                    self.daemon._process()

        self.assertEqual(self.daemon.last_theme, "Red")
        self.assertEqual(self.daemon.desktop_env.apply_theme.call_count, 3)
        mock_notify.assert_called_once_with("Red")

    @patch.object(CONFIG_MANAGER, "get_paused", return_value=False)
    def test_process_ignores_same_wallpaper(self, mock_paused):
        self.daemon.desktop_env.get_wallpaper.return_value = "/tmp/wall.jpg"
        self.daemon.last_wallpaper = "/tmp/wall.jpg"

        with patch("mint_dynamic_theme.daemon.MANUAL_WALL"):
            self.daemon._process()

        self.assertFalse(self.daemon.desktop_env.apply_theme.called)

    @patch("mint_dynamic_theme.daemon.ColorService.get_dominant_color")
    @patch("mint_dynamic_theme.daemon.ColorService.get_theme_name_for_color")
    @patch("mint_dynamic_theme.daemon.ThemeService.get_themes_for_color")
    @patch.object(CONFIG_MANAGER, "get_paused", return_value=True)
    def test_process_respects_pause(
        self, mock_paused, mock_themes, mock_name, mock_color
    ):
        self.daemon.desktop_env.get_wallpaper.return_value = "/tmp/wall.jpg"

        with patch("mint_dynamic_theme.daemon.MANUAL_WALL"):
            self.daemon._process()

        self.assertFalse(self.daemon.desktop_env.apply_theme.called)
        self.assertIsNone(self.daemon.last_theme)

    @patch("mint_dynamic_theme.daemon.ColorService.get_dominant_color")
    @patch("mint_dynamic_theme.daemon.ThemeService.get_themes_for_color")
    @patch.object(CONFIG_MANAGER, "get_paused", return_value=False)
    def test_process_manual_override(
        self, mock_paused, mock_themes, mock_color
    ):
        self.daemon.desktop_env.get_wallpaper.return_value = "/tmp/wall.jpg"
        mock_themes.return_value = self.themes

        with patch("mint_dynamic_theme.daemon.MANUAL_WALL") as mock_manual:
            mock_manual.get_for_wallpaper.return_value = "Red"
            with patch(
                "mint_dynamic_theme.daemon.ThemeService.theme_exists",
                return_value=True,
            ):
                with patch(
                    "mint_dynamic_theme.daemon.ThemeService.notify_change"
                ) as mock_notify:
                    self.daemon._process()

        mock_color.assert_not_called()
        self.assertEqual(self.daemon.last_theme, "Red")
        mock_notify.assert_called_once_with("Red")

    @patch.object(CONFIG_MANAGER, "get_paused", return_value=False)
    def test_process_no_wallpaper(self, mock_paused):
        self.daemon.desktop_env.get_wallpaper.return_value = None

        with patch("mint_dynamic_theme.daemon.MANUAL_WALL"):
            self.daemon._process()

        self.assertFalse(self.daemon.desktop_env.apply_theme.called)

    @patch.object(CONFIG_MANAGER, "get_paused", return_value=False)
    def test_mode_only_skips_wallpaper_when_mode_is_unchanged(self, mock_paused):
        self.daemon.last_mode = "dark"

        with patch.object(self.daemon, "_current_mode", return_value="dark"):
            self.daemon._process(mode_only=True)

        self.daemon.desktop_env.get_wallpaper.assert_not_called()
        self.daemon.desktop_env.apply_theme.assert_not_called()

    @patch.object(CONFIG_MANAGER, "get_paused", return_value=False)
    def test_mode_only_reapplies_when_mode_changes(self, mock_paused):
        self.daemon.last_mode = "dark"
        self.daemon.last_wallpaper = "/tmp/wall.jpg"
        self.daemon.last_theme = "Red"
        self.daemon.desktop_env.get_wallpaper.return_value = "/tmp/wall.jpg"

        with patch.object(self.daemon, "_current_mode", return_value="light"):
            with patch.object(
                self.daemon, "_resolve_theme", return_value=("Red", False)
            ):
                with patch.object(self.daemon, "_apply_theme") as apply:
                    self.daemon._process(mode_only=True)

        self.daemon.desktop_env.get_wallpaper.assert_called_once()
        apply.assert_called_once_with("Red")
        self.assertEqual(self.daemon.last_mode, "light")


if __name__ == "__main__":
    unittest.main()