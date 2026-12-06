import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from mint_dynamic_theme import tray


class TestDescribeStatus(unittest.TestCase):
    def test_running_uses_running_flag(self):
        # The daemon IPC payload exposes ``running``; the tray must not require
        # the older ``status`` key to consider it alive.
        with patch.dict(os.environ, {"MDT_LANG": "en"}):
            state = tray.describe_status(
                {
                    "running": True,
                    "paused": False,
                    "wallpaper": "/home/u/beach.png",
                    "theme": "Blue",
                    "mode": "dark",
                }
            )
        self.assertTrue(state["running"])
        self.assertEqual(state["state"], "State: Active")

    def test_running_status_key_still_works(self):
        with patch.dict(os.environ, {"MDT_LANG": "en"}):
            state = tray.describe_status(
                {"status": "running", "paused": True, "mode": "light"}
            )
        self.assertTrue(state["running"])
        self.assertEqual(state["state"], "State: Paused")

    def test_long_wallpaper_is_ellipsized(self):
        with patch.dict(os.environ, {"MDT_LANG": "en"}):
            state = tray.describe_status(
                {"running": True, "wallpaper": "/tmp/" + "x" * 120 + ".jpg"}
            )
        self.assertLessEqual(len(state["wallpaper"]), tray.WALLPAPER_MAX_CHARS)
        self.assertIn("…", state["wallpaper"])


class TestEllipsize(unittest.TestCase):
    def test_short_text_is_unchanged(self):
        self.assertEqual(tray.ellipsize("wall.jpg", 20), "wall.jpg")

    def test_long_text_keeps_both_ends(self):
        value = "start-" + "x" * 60 + "-end"
        result = tray.ellipsize(value, 20)
        self.assertEqual(len(result), 20)
        self.assertTrue(result.startswith("start"))
        self.assertTrue(result.endswith("end"))
        self.assertIn("…", result)


class TestAutostart(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = patch.dict(os.environ, {"HOME": self.tmp.name})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.system = patch.object(
            tray, "SYSTEM_AUTOSTART", os.path.join(self.tmp.name, "system.desktop")
        )
        self.system.start()
        self.addCleanup(self.system.stop)

    def test_disable_writes_hidden_override(self):
        tray.manage_autostart_desktop_file(False)
        path = tray._user_autostart_path()
        with open(path, encoding="utf-8") as handle:
            content = handle.read()
        self.assertIn("Hidden=true", content)
        self.assertIn("X-GNOME-Autostart-enabled=false", content)
        self.assertFalse(tray.is_autostart_file_enabled(path))
        self.assertFalse(tray.tray_autostart_enabled())

    def test_enable_overrides_system_hidden_state(self):
        tray.manage_autostart_desktop_file(False)
        tray.manage_autostart_desktop_file(True)
        path = tray._user_autostart_path()
        self.assertTrue(tray.is_autostart_file_enabled(path))
        self.assertTrue(tray.tray_autostart_enabled())

    def test_system_file_counts_as_enabled(self):
        with open(tray.SYSTEM_AUTOSTART, "w", encoding="utf-8") as handle:
            handle.write("[Desktop Entry]\nHidden=false\n")
        self.assertTrue(tray.tray_autostart_enabled())

    def test_config_fallback_when_no_files_exist(self):
        with patch.object(tray.CONFIG_MANAGER, "get_tray_autostart", return_value=True):
            self.assertTrue(tray.tray_autostart_enabled())


class TestDemoAndStatus(unittest.TestCase):
    def test_demo_snapshot_looks_running(self):
        snapshot = tray.demo_snapshot()
        self.assertTrue(snapshot["running"])
        self.assertEqual(snapshot["status"], "running")
        self.assertTrue(snapshot["wallpaper"])

    def test_status_snapshot_demo_bypasses_ipc(self):
        with patch.object(tray, "try_request") as request:
            snapshot = tray.status_snapshot(demo=True)
        request.assert_not_called()
        self.assertTrue(snapshot["running"])

    def test_status_snapshot_normalizes_old_payload(self):
        with patch.object(tray, "try_request", return_value={"running": True}):
            snapshot = tray.status_snapshot()
        self.assertEqual(snapshot["status"], "running")


@unittest.skipUnless(
    tray.GUI_AVAILABLE and (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")),
    "GUI not available",
)
class TestTrayGuiSmoke(unittest.TestCase):
    def test_constructs_in_demo_mode(self):
        app = tray.MDTTrayApp(demo=True)
        try:
            app.refresh_menu_labels()
            window = tray.MDTSettingsWindow(app, demo=True)
            window.show_all()
            window.destroy()
            app.icon.set_primary_menu(None)
        finally:
            app.icon.set_primary_menu(None)


if __name__ == "__main__":
    unittest.main()
