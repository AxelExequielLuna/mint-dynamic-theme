import os
import sys
import time
import unittest
from contextlib import ExitStack
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from mint_dynamic_theme.config import CONFIG_MANAGER
from mint_dynamic_theme.daemon import Daemon
from mint_dynamic_theme.desktop.xfce import XfceDesktop
from mint_dynamic_theme.tray import describe_status, wallpaper_basename


class TestLearningOverrides(unittest.TestCase):
    def setUp(self):
        self.daemon = Daemon()
        self.daemon.desktop_env = MagicMock()
        self.daemon.desktop_env.get_wallpaper.return_value = "/tmp/wall.jpg"
        self.daemon._applying_until = 0

    def _config(self, **overrides):
        defaults = {
            "get_paused": False,
            "get_learn_overrides": True,
            "get_exclusions": [],
            "get_theme_profile": "mint-y",
            "get_mode": "dark",
            "get_schedule": {},
        }
        defaults.update(overrides)
        stack = ExitStack()
        for name, value in defaults.items():
            stack.enter_context(
                patch.object(CONFIG_MANAGER, name, return_value=value)
            )
        stack.__enter__()
        self.addCleanup(stack.close)

    def test_learns_manual_theme_change(self):
        self._config()
        with patch("mint_dynamic_theme.daemon.MANUAL_WALL") as manual:
            manual.get_for_wallpaper.return_value = None
            with patch(
                "mint_dynamic_theme.daemon.ThemeService.color_for_theme",
                return_value="Red",
            ):
                self.daemon._on_theme_change("gtk", "Mint-Y-Dark-Red")

        manual.add_wall.assert_called_once_with("/tmp/wall.jpg", "Red")
        self.assertEqual(self.daemon.last_theme, "Red")

    def test_ignores_theme_changes_during_grace_window(self):
        self._config()
        self.daemon._applying_until = time.monotonic() + 30
        with patch("mint_dynamic_theme.daemon.MANUAL_WALL") as manual:
            with patch(
                "mint_dynamic_theme.daemon.ThemeService.color_for_theme",
                return_value="Red",
            ):
                self.daemon._on_theme_change("gtk", "Mint-Y-Dark-Red")
        manual.add_wall.assert_not_called()

    def test_does_not_learn_when_disabled(self):
        self._config(get_learn_overrides=False)
        with patch("mint_dynamic_theme.daemon.MANUAL_WALL") as manual:
            self.daemon._on_theme_change("gtk", "Mint-Y-Dark-Red")
        manual.add_wall.assert_not_called()

    def test_ignores_unknown_theme(self):
        self._config()
        with patch("mint_dynamic_theme.daemon.MANUAL_WALL") as manual:
            with patch(
                "mint_dynamic_theme.daemon.ThemeService.color_for_theme",
                return_value=None,
            ):
                self.daemon._on_theme_change("gtk", "Some-Other-Theme")
        manual.add_wall.assert_not_called()

    def test_apply_theme_respects_apply_config(self):
        with ExitStack() as stack:
            stack.enter_context(
                patch.object(
                    CONFIG_MANAGER,
                    "get_apply",
                    return_value={"gtk": True, "icon": False, "desktop": True},
                )
            )
            stack.enter_context(
                patch.object(CONFIG_MANAGER, "get_theme_profile", return_value="mint-y")
            )
            stack.enter_context(patch.object(CONFIG_MANAGER, "get_mode", return_value="dark"))
            stack.enter_context(patch.object(CONFIG_MANAGER, "get_schedule", return_value={}))
            apply = stack.enter_context(
                patch(
                    "mint_dynamic_theme.daemon.ThemeService.apply_theme_set",
                    return_value={"gtk": "A"},
                )
            )
            self.assertTrue(self.daemon._apply_theme("Red"))

        kwargs = apply.call_args.kwargs
        self.assertEqual(kwargs["kinds"], ["gtk", "desktop"])
        self.assertEqual(kwargs["profile"], "mint-y")
        self.assertEqual(kwargs["mode"], "dark")


class TestTrayHelpers(unittest.TestCase):
    def test_wallpaper_basename(self):
        self.assertEqual(wallpaper_basename("/home/u/wall.jpg"), "wall.jpg")
        self.assertEqual(wallpaper_basename(None), "")

    def test_describe_status_running(self):
        with patch.dict(os.environ, {"MDT_LANG": "en"}):
            state = describe_status(
                {
                    "status": "running",
                    "paused": False,
                    "wallpaper": "/home/u/beach.png",
                    "theme": "Blue",
                    "mode": "schedule",
                    "profile": "mint-y",
                }
            )
        self.assertTrue(state["running"])
        self.assertEqual(state["state"], "State: Active")
        self.assertEqual(state["wallpaper"], "beach.png")
        self.assertEqual(state["theme"], "Blue")
        self.assertEqual(state["mode"], "Scheduled")

    def test_describe_status_paused_and_stopped(self):
        with patch.dict(os.environ, {"MDT_LANG": "en"}):
            paused = describe_status({"status": "running", "paused": True})
            stopped = describe_status({"status": "stopped", "paused": False})
        self.assertEqual(paused["state"], "State: Paused")
        self.assertEqual(stopped["state"], "State: Not Running")


class TestXfceThemeMonitor(unittest.TestCase):
    def test_parses_xfconf_theme_events(self):
        proc = MagicMock()
        proc.stdout = iter(
            [
                "set: /Net/ThemeName 'Mint-Y-Dark-Red'\n",
                "set: /Net/IconThemeName Mint-Y-Red\n",
                "set: /Net/Other 'Value'\n",
            ]
        )
        proc.wait.return_value = 0

        desktop = XfceDesktop()
        events = []
        with patch("subprocess.Popen", return_value=proc):
            desktop.monitor_theme_changes(lambda kind, value: events.append((kind, value)))

        self.assertEqual(
            events,
            [("gtk", "Mint-Y-Dark-Red"), ("icon", "Mint-Y-Red")],
        )
        proc.terminate.assert_called()


if __name__ == "__main__":
    unittest.main()
