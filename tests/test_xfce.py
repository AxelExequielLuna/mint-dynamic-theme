import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from mint_dynamic_theme.daemon import Daemon
from mint_dynamic_theme.desktop.xfce import XfceDesktop


class TestXfceWallpaper(unittest.TestCase):
    def test_reads_last_image_from_xfconf(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = os.path.join(tmp, "wall.png")
            with open(image, "wb") as f:
                f.write(b"not-an-image")

            def fake_run(args, **kwargs):
                if "-l" in args:
                    return subprocess.CompletedProcess(
                        args,
                        0,
                        "/backdrop/screen0/monitor0/workspace0/last-image\n"
                        "/backdrop/screen0/monitor0/workspace0/image-style\n",
                        "",
                    )
                return subprocess.CompletedProcess(args, 0, image + "\n", "")

            desktop = XfceDesktop()
            with patch("subprocess.run", side_effect=fake_run):
                self.assertEqual(desktop.get_wallpaper(), image)

    def test_falls_back_to_cache_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = os.path.join(tmp, "wall.png")
            with open(image, "wb") as f:
                f.write(b"not-an-image")

            desktop = XfceDesktop()
            desktop.wallpaper_dir = tmp
            with patch("subprocess.run", side_effect=FileNotFoundError):
                self.assertEqual(desktop.get_wallpaper(), image)


class TestXfceMonitor(unittest.TestCase):
    def test_xfconf_monitor_calls_callback(self):
        proc = MagicMock()
        proc.stdout = iter(["changed\n", "changed\n"])
        proc.wait.return_value = 0

        desktop = XfceDesktop()
        callback = MagicMock()
        with patch("subprocess.Popen", return_value=proc):
            desktop.monitor_changes(callback)

        self.assertEqual(callback.call_count, 2)
        proc.terminate.assert_called()


class TestDaemonSupervision(unittest.TestCase):
    def test_run_reconnects_when_monitor_returns(self):
        daemon = Daemon()
        daemon.desktop_env = MagicMock()

        with patch.object(daemon, "_process") as process:
            with patch("mint_dynamic_theme.daemon.IpcServer") as ipc_server:
                with patch(
                    "mint_dynamic_theme.daemon.time.sleep",
                    side_effect=lambda _seconds: daemon.stop(),
                ):
                    daemon.run()

        ipc_server.return_value.start.assert_called_once()
        ipc_server.return_value.stop.assert_called_once()

        process.assert_called()
        daemon.desktop_env.monitor_changes.assert_called_once()
        daemon.desktop_env.stop_monitoring.assert_called()


if __name__ == "__main__":
    unittest.main()
