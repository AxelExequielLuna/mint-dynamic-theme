import logging
import os
import threading
import time
from typing import Any, Dict, Iterable, Optional, Tuple

from . import __version__
from .color import ColorService
from .config import CONFIG_MANAGER, MANUAL_WALL
from .desktop.base import DesktopEnvironment
from .desktop.cinnamon import CinnamonDesktop
from .desktop.mate import MateDesktop
from .desktop.xfce import XfceDesktop
from .ipc import IpcServer, socket_path
from .theme import ThemeService

log = logging.getLogger("mint-dynamic-theme")


class Daemon:
    def __init__(self):
        self.last_wallpaper: Optional[str] = None
        self.last_theme: Optional[str] = None
        self.paused: bool = False
        self.running: bool = True
        self.desktop_env = self._detect_desktop()
        self.ipc_server: Optional[IpcServer] = None

    def _detect_desktop(self) -> DesktopEnvironment:
        de = os.getenv("XDG_CURRENT_DESKTOP", "").lower()
        if "cinnamon" in de:
            return CinnamonDesktop()
        if "mate" in de:
            return MateDesktop()
        if "xfce" in de:
            return XfceDesktop()
        return CinnamonDesktop()  # Fallback

    def run(self) -> None:
        log.info(f"Starting daemon for {type(self.desktop_env).__name__}")
        import signal
        import sys

        def sigterm_handler(signum, frame):
            log.info("Received SIGTERM. Stopping daemon...")
            self.stop()
            sys.exit(0)

        signal.signal(signal.SIGTERM, sigterm_handler)

        try:
            self.ipc_server = IpcServer(self.handle_command)
            try:
                self.ipc_server.start()
            except Exception as e:
                log.warning("Could not start IPC server: %s", e)
                self.ipc_server = None

            self._process()  # Initial run
            backoff = 1
            while self.running:
                started = time.monotonic()
                try:
                    self.desktop_env.monitor_changes(self._process)
                except Exception as e:
                    log.error(f"Monitor error: {e}", exc_info=True)

                if not self.running:
                    break

                # A monitor that stayed alive for a while is considered healthy;
                # only rapid failure loops increase the delay.
                if time.monotonic() - started > 60:
                    backoff = 1
                else:
                    log.warning(
                        "Monitor stopped unexpectedly; reconnecting in %ss", backoff
                    )
                    time.sleep(backoff)
                    backoff = min(backoff * 2, 30)

                self._process()
        except KeyboardInterrupt:
            self.stop()
        except Exception as e:
            log.error(f"Daemon runtime error: {e}", exc_info=True)
            self.stop()
        finally:
            if self.ipc_server is not None:
                self.ipc_server.stop()
                self.ipc_server = None

    def status_snapshot(self) -> Dict[str, Any]:
        return {
            "version": __version__,
            "pid": os.getpid(),
            "running": self.running,
            "paused": CONFIG_MANAGER.get_paused(),
            "wallpaper": self.last_wallpaper,
            "theme": self.last_theme,
            "desktop": type(self.desktop_env).__name__,
            "socket": socket_path(),
        }

    def handle_command(self, request: Dict[str, Any]) -> Any:
        """Handles a command received through the local IPC socket."""
        command = request.get("command")
        params = request.get("params") or {}

        if command == "status":
            return self.status_snapshot()

        if command == "pause":
            CONFIG_MANAGER.set_paused(True)
            return self.status_snapshot()

        if command == "resume":
            CONFIG_MANAGER.set_paused(False)
            self.last_wallpaper = None
            self.last_theme = None
            self._process()
            return self.status_snapshot()

        if command == "toggle":
            paused = CONFIG_MANAGER.get_paused()
            return self.handle_command(
                {"command": "pause" if not paused else "resume"}
            )

        if command == "apply":
            color = str(params.get("color", "")).capitalize()
            if not color:
                raise ValueError("apply requires a color")
            remember = bool(params.get("remember", True))
            kinds = params.get("kinds")
            applied, wallpaper = self.force_apply(
                color, remember=remember, kinds=kinds
            )
            return {
                "applied": applied,
                "wallpaper": wallpaper,
                "color": color,
                "status": self.status_snapshot(),
            }

        if command == "reload":
            CONFIG_MANAGER.reload()
            MANUAL_WALL.reload()
            self.last_wallpaper = None
            self.last_theme = None
            self._process()
            return self.status_snapshot()

        if command == "stop":
            threading.Timer(0.2, self.stop).start()
            return {"stopping": True}

        raise ValueError(f"unknown command: {command}")

    def stop(self) -> None:
        self.running = False
        self.desktop_env.stop_monitoring()

    def _resolve_theme(self, wallpaper: str) -> Tuple[Optional[str], bool]:
        """Returns ``(theme_name, is_manual)`` for a wallpaper."""
        manual_color = MANUAL_WALL.get_for_wallpaper(wallpaper)
        if manual_color:
            return manual_color.capitalize(), True

        rgb = ColorService.get_dominant_color(wallpaper)
        if not rgb:
            return None, False
        return ColorService.get_theme_name_for_color(*rgb), False

    def _apply_theme(
        self, theme_name: str, kinds: Optional[Iterable[str]] = None
    ) -> bool:
        applied = ThemeService.apply_theme_set(self.desktop_env, theme_name, kinds=kinds)
        if applied:
            self.last_theme = theme_name
            return True
        return False

    def force_apply(
        self,
        color: str,
        remember: bool = True,
        kinds: Optional[Iterable[str]] = None,
    ) -> Tuple[bool, str]:
        """Applies a theme for the current wallpaper manually.

        Optionally registers the wallpaper->color association and applies the
        theme right away. Returns ``(applied_any, wallpaper_path)``.
        """
        color = color.capitalize()
        wallpaper = self.desktop_env.get_wallpaper()
        if not wallpaper:
            return False, ""

        if remember:
            MANUAL_WALL.add_wall(wallpaper, color)

        applied = self._apply_theme(color, kinds=kinds)
        return applied, wallpaper

    def _process(self) -> None:
        if CONFIG_MANAGER.get_paused() or not self.running:
            return

        try:
            wallpaper = self.desktop_env.get_wallpaper()
            if not wallpaper or wallpaper == self.last_wallpaper:
                return

            # Update immediately to avoid recursion from monitor callbacks.
            self.last_wallpaper = wallpaper

            theme_name, is_manual = self._resolve_theme(wallpaper)
            if not theme_name or theme_name == self.last_theme:
                return

            log.info(f"Applying theme color: {theme_name} (Manual: {is_manual})")
            self._apply_theme(theme_name)

        except Exception as e:
            log.error(f"Error processing wallpaper change: {e}", exc_info=True)
