import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from mint_dynamic_theme.daemon import Daemon
from mint_dynamic_theme.ipc import IpcServer, request, try_request


class TestIpcRoundtrip(unittest.TestCase):
    def test_request_response(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "control.sock")

            def handler(req):
                return {"command": req.get("command"), "params": req.get("params")}

            server = IpcServer(handler, path=path).start()
            try:
                data = request("ping", path=path, value=42)
            finally:
                server.stop()

            self.assertEqual(data, {"command": "ping", "params": {"value": 42}})

    def test_try_request_returns_none_without_daemon(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "missing.sock")
            self.assertIsNone(try_request("status", path=path))


class TestDaemonCommands(unittest.TestCase):
    def setUp(self):
        self.daemon = Daemon()
        self.daemon.desktop_env = MagicMock()

    def test_status_snapshot(self):
        snapshot = self.daemon.handle_command({"command": "status"})
        self.assertIn("version", snapshot)
        self.assertEqual(snapshot["desktop"], "MagicMock")
        self.assertEqual(snapshot["pid"], os.getpid())

    def test_pause_and_resume(self):
        with patch("mint_dynamic_theme.daemon.CONFIG_MANAGER") as config:
            config.get_paused.return_value = True
            with patch.object(self.daemon, "_process") as process:
                self.daemon.handle_command({"command": "pause"})
                config.set_paused.assert_called_once_with(True)

                self.daemon.handle_command({"command": "resume"})
                config.set_paused.assert_called_with(False)
                process.assert_called()

    def test_apply_command(self):
        with patch.object(self.daemon, "force_apply", return_value=(True, "/w.jpg")) as apply:
            data = self.daemon.handle_command(
                {
                    "command": "apply",
                    "params": {"color": "red", "remember": False, "kinds": ["gtk"]},
                }
            )
        apply.assert_called_once_with("Red", remember=False, kinds=["gtk"])
        self.assertTrue(data["applied"])
        self.assertEqual(data["wallpaper"], "/w.jpg")

    def test_unknown_command_raises(self):
        with self.assertRaises(ValueError):
            self.daemon.handle_command({"command": "nope"})


if __name__ == "__main__":
    unittest.main()
