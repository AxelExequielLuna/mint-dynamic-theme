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
from .schedule import resolve_mode, seconds_until_next_change
from .theme import ThemeService
from .utils import is_excluded

log = logging.getLogger("mint-dynamic-theme")

# ``auto`` has no reliable change notification, so it keeps a 60 s poll.
AUTO_POLL_INTERVAL = 60.0
# Schedule mode sleeps until the next boundary, but never longer than this:
# it bounds the drift caused by suspend/resume or a wall-clock change.
MAX_SCHEDULE_SLEEP = 300.0
# Fallback used if the configured mode cannot be resolved.
DEFAULT_SCHEDULER_DELAY = 60.0


class Daemon:
    def __init__(self):
        self.last_wallpaper: Optional[str] = None
        self.last_theme: Optional[str] = None
        self.paused: bool = False
        self.running: bool = True
        self.desktop_env = self._detect_desktop()
        self.ipc_server: Optional[IpcServer] = None
        self.last_mode: Optional[str] = None
        self._timer_stop = threading.Event()
        self._timer_wake = threading.Event()
        self._timer_thread: Optional[threading.Thread] = None
        self._theme_thread: Optional[threading.Thread] = None
        self._applying_until = 0.0
        try:
            self.last_mode = self._current_mode()
        except Exception:
            self.last_mode = "dark"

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
            self._sync_scheduler()
            self._start_theme_monitor()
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
            self._stop_scheduler()
            self._stop_theme_monitor()
            if self.ipc_server is not None:
                self.ipc_server.stop()
                self.ipc_server = None

    def _scheduler_needed(self) -> bool:
        """Only light/dark scheduling needs the periodic reevaluation thread."""
        try:
            return CONFIG_MANAGER.get_mode() in ("schedule", "auto")
        except Exception:
            return False

    def _sync_scheduler(self) -> None:
        """Starts or stops the scheduler according to the current mode."""
        if self._scheduler_needed():
            already_running = self._timer_thread is not None
            self._start_scheduler()
            if already_running:
                # Recompute the deadline with the new configuration.
                self._timer_wake.set()
        else:
            self._stop_scheduler()

    def _start_scheduler(self) -> None:
        """Starts the periodic light/dark reevaluation thread."""
        if self._timer_thread is not None and self._timer_thread.is_alive():
            return
        # Each thread owns its events, so a slow thread that outlives the
        # join timeout cannot be revived by a later start.
        stop_event = threading.Event()
        wake_event = threading.Event()
        self._timer_stop = stop_event
        self._timer_wake = wake_event
        self._timer_thread = threading.Thread(
            target=self._schedule_loop,
            args=(stop_event, wake_event),
            name="mdt-schedule",
            daemon=True,
        )
        self._timer_thread.start()

    def _stop_scheduler(self) -> None:
        thread = self._timer_thread
        self._timer_stop.set()
        self._timer_wake.set()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2)
        if self._timer_thread is thread:
            self._timer_thread = None

    def _scheduler_delay(self) -> float:
        """Returns how long the scheduler should sleep before re-evaluating."""
        try:
            mode = CONFIG_MANAGER.get_mode()
            if mode == "auto":
                return AUTO_POLL_INTERVAL
            if mode == "schedule":
                delay = seconds_until_next_change(CONFIG_MANAGER.get_schedule())
                return max(1.0, min(delay, MAX_SCHEDULE_SLEEP))
        except Exception as e:
            log.warning("Could not compute the scheduler delay: %s", e)
        return DEFAULT_SCHEDULER_DELAY

    def _schedule_loop(
        self, stop_event: threading.Event, wake_event: threading.Event
    ) -> None:
        while not stop_event.is_set():
            if wake_event.wait(self._scheduler_delay()):
                wake_event.clear()
                continue
            if stop_event.is_set() or not self.running:
                break
            try:
                # Only the mode matters on a scheduled tick. If it did not
                # change, skip the wallpaper query and its subprocess.
                self._process(mode_only=True)
            except Exception as e:
                log.error(f"Scheduled reevaluation failed: {e}", exc_info=True)

    def _current_mode(self) -> str:
        try:
            return resolve_mode(
                CONFIG_MANAGER.get_mode(), CONFIG_MANAGER.get_schedule()
            )
        except Exception as e:
            log.warning("Could not resolve mode (%s); using dark", e)
            return "dark"

    def _start_theme_monitor(self) -> None:
        """Starts watching desktop theme settings to learn manual overrides."""
        if self._theme_thread is not None:
            return
        monitor = getattr(type(self.desktop_env), "monitor_theme_changes", None)
        if monitor is None or monitor is DesktopEnvironment.monitor_theme_changes:
            return
        self._theme_thread = threading.Thread(
            target=self._theme_monitor_loop, name="mdt-theme-monitor", daemon=True
        )
        self._theme_thread.start()

    def _stop_theme_monitor(self) -> None:
        thread = self._theme_thread
        self._theme_thread = None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=3)

    def _theme_monitor_loop(self) -> None:
        backoff = 2
        while self.running:
            started = time.monotonic()
            try:
                self.desktop_env.monitor_theme_changes(self._on_theme_change)
            except Exception as e:
                log.error("Theme monitor error: %s", e, exc_info=True)

            if not self.running:
                break

            if time.monotonic() - started > 60:
                backoff = 2
            time.sleep(backoff)
            backoff = min(backoff * 2, 30)

    def _on_theme_change(self, kind: str, value: str) -> None:
        """Learns a wallpaper -> color association from a manual change."""
        if not self.running or CONFIG_MANAGER.get_paused():
            return
        if not CONFIG_MANAGER.get_learn_overrides():
            return
        # Ignore the changes that MDT itself just applied.
        if time.monotonic() < self._applying_until:
            return

        wallpaper = self.desktop_env.get_wallpaper()
        if not wallpaper or is_excluded(wallpaper, CONFIG_MANAGER.get_exclusions()):
            return

        color = ThemeService.color_for_theme(
            value,
            profile=CONFIG_MANAGER.get_theme_profile(),
            mode=self._current_mode(),
        )
        if not color:
            return
        if MANUAL_WALL.get_for_wallpaper(wallpaper) == color:
            return

        log.info(
            "Learning manual override: %s -> %s (%s=%s)",
            wallpaper,
            color,
            kind,
            value,
        )
        MANUAL_WALL.add_wall(wallpaper, color)
        self.last_theme = color

    def status_snapshot(self) -> Dict[str, Any]:
        return {
            "status": "running" if self.running else "stopped",
            "version": __version__,
            "pid": os.getpid(),
            "running": self.running,
            "paused": CONFIG_MANAGER.get_paused(),
            "wallpaper": self.last_wallpaper,
            "theme": self.last_theme,
            "mode": self.last_mode or self._current_mode(),
            "color_mode": CONFIG_MANAGER.get_color_mode(),
            "profile": CONFIG_MANAGER.get_theme_profile(),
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
            ColorService.clear_cache()
            ThemeService.clear_cache()
            self.last_wallpaper = None
            self.last_theme = None
            self.last_mode = None
            self._sync_scheduler()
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

        theme_name = ColorService.get_color_name_for_image(
            wallpaper, color_mode=CONFIG_MANAGER.get_color_mode()
        )
        return theme_name, False

    def _apply_theme(
        self, theme_name: str, kinds: Optional[Iterable[str]] = None
    ) -> bool:
        if kinds is None:
            apply = CONFIG_MANAGER.get_apply()
            kinds = [kind for kind in ("gtk", "icon", "desktop") if apply.get(kind, True)]

        # Any theme event during the next two seconds is caused by MDT.
        self._applying_until = time.monotonic() + 2.0
        applied = ThemeService.apply_theme_set(
            self.desktop_env,
            theme_name,
            kinds=kinds,
            profile=CONFIG_MANAGER.get_theme_profile(),
            mode=self._current_mode(),
        )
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

    def _process(self, mode_only: bool = False) -> None:
        """Reevaluates the current mode, wallpaper and theme.

        ``mode_only`` is used by the scheduler: if the light/dark mode did not
        change, it returns without querying the desktop for the wallpaper.
        That avoids a ``gsettings``/``xfconf-query`` subprocess on every tick.
        """
        if CONFIG_MANAGER.get_paused() or not self.running:
            return

        try:
            mode = self._current_mode()
            mode_changed = mode != self.last_mode
            if mode_only and not mode_changed:
                return

            wallpaper = self.desktop_env.get_wallpaper()
            if not wallpaper:
                return

            if mode_changed:
                self.last_mode = mode
                self.last_theme = None

            if is_excluded(wallpaper, CONFIG_MANAGER.get_exclusions()):
                if wallpaper != self.last_wallpaper:
                    log.info("Skipping excluded wallpaper: %s", wallpaper)
                self.last_wallpaper = wallpaper
                return

            if wallpaper == self.last_wallpaper and not mode_changed:
                return

            # Update immediately to avoid recursion from monitor callbacks.
            self.last_wallpaper = wallpaper

            theme_name, is_manual = self._resolve_theme(wallpaper)
            if not theme_name:
                return
            if theme_name == self.last_theme and not mode_changed:
                return

            log.info(
                "Applying theme color: %s (mode: %s, manual: %s)",
                theme_name,
                mode,
                is_manual,
            )
            self._apply_theme(theme_name)

        except Exception as e:
            log.error(f"Error processing wallpaper change: {e}", exc_info=True)
