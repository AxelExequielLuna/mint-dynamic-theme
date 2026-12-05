import logging
import os
import subprocess
import time
from pathlib import Path
from typing import Optional

from .base import DesktopEnvironment
from ..config import CONFIG_PATHS

log = logging.getLogger("mint-dynamic-theme")

try:
    from watchdog.events import FileSystemEventHandler
    from watchdog.observers import Observer

    WATCHDOG_AVAILABLE = True
except ImportError:
    WATCHDOG_AVAILABLE = False


class XfceDesktop(DesktopEnvironment):
    CHANNEL = "xfce4-desktop"

    def __init__(self):
        self.wallpaper_dir = str(CONFIG_PATHS["xfce_wallpaper_dir"])
        self.observer = None
        self.proc = None
        self.theme_proc = None
        self.running = False
        self.keys = {"gtk": "/Net/ThemeName", "icon": "/Net/IconThemeName"}

    def _xfconf_get(self, prop: str, channel: Optional[str] = None) -> Optional[str]:
        try:
            result = subprocess.run(
                ["xfconf-query", "-c", channel or self.CHANNEL, "-p", prop],
                capture_output=True,
                text=True,
                check=True,
            )
        except Exception as e:
            log.debug("Could not read xfconf property %s: %s", prop, e)
            return None
        return result.stdout.strip().strip("'\"")

    def _wallpaper_properties(self) -> list:
        try:
            result = subprocess.run(
                ["xfconf-query", "-c", self.CHANNEL, "-l"],
                capture_output=True,
                text=True,
                check=True,
            )
        except Exception as e:
            log.debug("Could not list xfconf properties: %s", e)
            return []

        props = []
        for line in result.stdout.splitlines():
            prop = line.strip()
            if prop.endswith("/last-image") or prop.endswith("/image-path"):
                props.append(prop)
        return sorted(props)

    def _get_wallpaper_from_xfconf(self) -> Optional[str]:
        for prop in self._wallpaper_properties():
            path = self._xfconf_get(prop)
            if path and os.path.isfile(path):
                return path
        return None

    def _get_wallpaper_from_cache(self) -> Optional[str]:
        """Legacy fallback for setups where xfconf is unavailable."""
        try:
            dir_path = Path(self.wallpaper_dir)
            if not dir_path.exists():
                return None

            files = list(dir_path.rglob("*"))
            files = [
                f
                for f in files
                if f.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")
            ]
            if not files:
                return None

            return str(max(files, key=lambda p: p.stat().st_mtime))
        except Exception as e:
            log.error(f"Error getting XFCE wallpaper from cache: {e}")
            return None

    def get_wallpaper(self) -> Optional[str]:
        return self._get_wallpaper_from_xfconf() or self._get_wallpaper_from_cache()

    def apply_theme(self, theme_type: str, theme_name: str) -> bool:
        if theme_type not in self.keys:
            # XFCE applies GTK/icons via xsettings; there is no desktop theme key.
            return False
        try:
            subprocess.run(
                [
                    "xfconf-query",
                    "-c",
                    "xsettings",
                    "-p",
                    self.keys[theme_type],
                    "-s",
                    theme_name,
                ],
                check=True,
                capture_output=True,
            )
            return True
        except Exception as e:
            log.error(f"Error applying XFCE theme {theme_type}: {e}")
            return False

    def _monitor_with_xfconf(self, callback) -> bool:
        try:
            self.proc = subprocess.Popen(
                ["xfconf-query", "-c", self.CHANNEL, "-m"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
            )
        except Exception as e:
            log.warning("xfconf monitor is not available: %s", e)
            return False

        stdout = self.proc.stdout
        if stdout is None:
            return False

        try:
            for _line in stdout:
                if not self.running:
                    break
                callback()
        finally:
            self.stop_monitoring()
        return True

    def _fallback_monitor(self, callback) -> None:
        self.running = True
        last_wallpaper = self.get_wallpaper()
        while self.running:
            time.sleep(5)
            if not self.running:
                break
            wallpaper = self.get_wallpaper()
            if wallpaper and wallpaper != last_wallpaper:
                last_wallpaper = wallpaper
                callback()

    def _watchdog_monitor(self, callback) -> None:
        if not WATCHDOG_AVAILABLE:
            log.error("Watchdog missing for XFCE, falling back to polling")
            self._fallback_monitor(callback)
            return

        self.running = True

        class Handler(FileSystemEventHandler):
            def on_modified(self, event):
                if not event.is_directory:
                    callback()

        self.observer = Observer()
        self.observer.schedule(Handler(), self.wallpaper_dir, recursive=False)
        self.observer.start()

        try:
            while self.running:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
        finally:
            self.stop_monitoring()

    def monitor_changes(self, callback) -> None:
        self.running = True
        if self._monitor_with_xfconf(callback):
            return
        log.warning("Falling back to cache-directory monitoring for XFCE")
        self._watchdog_monitor(callback)

    def get_theme(self, theme_type: str) -> Optional[str]:
        prop = self.keys.get(theme_type)
        if not prop:
            return None
        return self._xfconf_get(prop, channel="xsettings")

    def monitor_theme_changes(self, callback) -> None:
        """Watches ``xfconf`` xsettings for manual GTK/icon theme changes."""
        self.running = True
        try:
            self.theme_proc = subprocess.Popen(
                ["xfconf-query", "-c", "xsettings", "-m"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
            )
        except Exception as e:
            log.warning("xfconf theme monitor is not available: %s", e)
            return

        stdout = self.theme_proc.stdout
        if stdout is None:
            return

        try:
            for line in stdout:
                if not self.running:
                    break
                kind = None
                prop = None
                if "/Net/ThemeName" in line:
                    kind, prop = "gtk", "/Net/ThemeName"
                elif "/Net/IconThemeName" in line:
                    kind, prop = "icon", "/Net/IconThemeName"
                if kind is None or prop is None:
                    continue
                value = line.split(prop, 1)[1].strip().strip("'\"")
                if not value:
                    continue
                try:
                    callback(kind, value)
                except Exception as e:
                    log.error("Theme change callback failed: %s", e)
        finally:
            self._stop_theme_proc()

    def _stop_theme_proc(self) -> None:
        proc = self.theme_proc
        self.theme_proc = None
        if proc is None:
            return
        try:
            proc.terminate()
            proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            proc.kill()
        except Exception:
            pass

    def stop_monitoring(self) -> None:
        self.running = False
        self._stop_theme_proc()
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.proc.kill()
            self.proc = None
        if self.observer:
            self.observer.stop()
            self.observer.join()
            self.observer = None
