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


class TestTrayAssets(unittest.TestCase):
    def test_symbolic_icon_is_packaged(self):
        import xml.etree.ElementTree as ET

        root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        path = os.path.join(
            root, "packaging", "files", "mint-dynamic-theme-symbolic.svg"
        )
        self.assertTrue(os.path.isfile(path))
        tree = ET.parse(path)
        self.assertEqual(tree.getroot().tag.split("}")[-1], "svg")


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

    def test_autostart_does_not_call_systemctl(self):
        tray.manage_autostart_desktop_file(True)
        with open(tray._user_autostart_path(), encoding="utf-8") as handle:
            content = handle.read()
        self.assertNotIn("systemctl", content)
        self.assertIn("Exec=mdt tray", content)

    def test_tray_uses_symbolic_icon(self):
        self.assertEqual(tray.TRAY_ICON_NAME, "mint-dynamic-theme-symbolic")
        name = tray.tray_icon_name()
        self.assertIn(
            name,
            (tray.TRAY_ICON_NAME, tray.TRAY_ICON_FALLBACK),
        )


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

    def test_save_keeps_menu_alive(self):
        """Saving settings must not replace/destroy the tray menu.

        The menu is owned by XApp for the whole tray lifetime. Rebuilding it
        from the settings dialog used to free a menu that was still receiving
        events, which crashed the tray with SIGSEGV after Save/Close.
        """
        app = tray.MDTTrayApp(demo=True)
        original_menu = app.menu
        window = tray.MDTSettingsWindow(app, demo=False)
        try:
            with patch.dict(os.environ, {}, clear=False), patch.object(
                tray.CONFIG_MANAGER, "set_many", return_value=[]
            ) as set_values, patch.object(
                tray, "tray_autostart_enabled", return_value=True
            ), patch.object(
                tray, "try_request", return_value={"ok": True}
            ):
                self.assertTrue(window._save())
            set_values.assert_called_once()
            self.assertIs(app.menu, original_menu)
            self.assertTrue(original_menu.get_children())
        finally:
            window.destroy()
            app.icon.set_primary_menu(None)

    def test_closing_settings_keeps_menu_alive(self):
        app = tray.MDTTrayApp(demo=True)
        original_menu = app.menu
        window = tray.MDTSettingsWindow(app, demo=True)
        window.connect("destroy", app._on_settings_destroyed)
        app._settings_window = window
        try:
            window.response(tray.Gtk.ResponseType.CLOSE)
            self.assertIsNone(app._settings_window)
            self.assertIs(app.menu, original_menu)
        finally:
            app.icon.set_primary_menu(None)


if __name__ == "__main__":
    unittest.main()
