from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
from typing import Optional

from .config import CONFIG_MANAGER, CONFIG_PATHS, MANUAL_WALL, THEME_CONFIG_KEYS
from .daemon import Daemon
from .i18n import (
    _,
    available_languages,
    catalog_language,
    invalidate_language_cache,
    preload_catalogs,
    system_language,
)
from .ipc import try_request
from .metadata import APP_INFO
from .schedule import parse_hhmm
from .theme import ThemeService
from .utils import get_daemon_status

# Set up logging
log = logging.getLogger("mint-dynamic-theme")

try:
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("XApp", "1.0")

    from gi.repository import GLib, Gtk, XApp

    GUI_AVAILABLE = True

except ImportError as e:
    GUI_AVAILABLE = False
    log.warning(f"GUI Libraries not available: {e}")


AUTOSTART_BASENAME = "mdt-tray.desktop"
SYSTEM_AUTOSTART = f"/etc/xdg/autostart/{AUTOSTART_BASENAME}"
AUTOSTART_EXEC = "mdt tray"
TRAY_ICON_NAME = "mint-dynamic-theme-symbolic"
TRAY_ICON_FALLBACK = "preferences-desktop-wallpaper-symbolic"
APP_ICON_NAME = "mint-dynamic-theme"

WALLPAPER_MAX_CHARS = 38
THEME_MAX_CHARS = 38

MODE_LABELS = ("dark", "light", "auto", "schedule")

COLOR_MODE_LABELS = ("dominant", "vibrant")


def tray_icon_name() -> str:
    """Symbolic icon for the panel, with a theme fallback while developing.

    Symbolic icons are recoloured by Cinnamon/MATE/XFCE, so the same asset
    works on light and dark panels.
    """
    if GUI_AVAILABLE:
        try:
            theme = Gtk.IconTheme.get_default()
            if theme is not None and theme.has_icon(TRAY_ICON_NAME):
                return TRAY_ICON_NAME
        except Exception:
            pass
    return TRAY_ICON_FALLBACK


def mode_label(mode: str) -> str:
    """Localized display name for a light/dark mode."""
    return {
        "dark": _("Dark"),
        "light": _("Light"),
        "auto": _("Auto"),
        "schedule": _("Scheduled"),
    }.get(mode, mode)


def color_mode_label(color_mode: str) -> str:
    """Localized display name for the color extraction strategy."""
    return {
        "dominant": _("Dominant"),
        "vibrant": _("Vibrant"),
    }.get(color_mode, color_mode)


def _user_autostart_path() -> str:
    return os.path.join(
        os.path.expanduser("~"), ".config", "autostart", AUTOSTART_BASENAME
    )


def _autostart_content(enabled: bool) -> str:
    hidden = "false" if enabled else "true"
    autostart = "true" if enabled else "false"
    no_display = "false" if enabled else "true"
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Mint Dynamic Theme Tray\n"
        f"Comment={_('System tray for Mint Dynamic Theme')}\n"
        f"Exec={AUTOSTART_EXEC}\n"
        f"Icon={APP_ICON_NAME}\n"
        "Terminal=false\n"
        f"X-GNOME-Autostart-enabled={autostart}\n"
        f"Hidden={hidden}\n"
        f"NoDisplay={no_display}\n"
        "Categories=Utility;Settings;\n"
    )


def _desktop_entry_values(path: str) -> dict:
    values: dict = {}
    try:
        with open(path, "r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip()
    except OSError:
        return {}
    return values


def is_autostart_file_enabled(path: str) -> bool:
    """Returns whether an XDG autostart desktop file is active."""
    if not os.path.exists(path):
        return False
    values = _desktop_entry_values(path)
    if values.get("Hidden", "").lower() == "true":
        return False
    if values.get("X-GNOME-Autostart-enabled", "").lower() == "false":
        return False
    return True


def tray_autostart_enabled() -> bool:
    """Effective tray autostart state, including the packaged system file."""
    user_file = _user_autostart_path()
    if os.path.exists(user_file):
        return is_autostart_file_enabled(user_file)
    if os.path.exists(SYSTEM_AUTOSTART):
        return True
    return CONFIG_MANAGER.get_tray_autostart()


def manage_autostart_desktop_file(enabled: bool) -> None:
    """Creates or disables the XDG Autostart entry for the tray icon.

    Disabling writes a ``Hidden=true`` override instead of deleting the file,
    so the system-wide autostart entry installed by the .deb package is also
    honoured.
    """

    desktop_file = _user_autostart_path()
    try:
        folder = os.path.dirname(desktop_file)
        if not os.path.isdir(folder):
            os.makedirs(folder, mode=0o700, exist_ok=True)
        temp_file = f"{desktop_file}.tmp"
        with open(temp_file, "w", encoding="utf-8") as handle:
            handle.write(_autostart_content(enabled))
        os.replace(temp_file, desktop_file)
        log.info("Tray autostart %s: %s", "enabled" if enabled else "disabled", desktop_file)
    except Exception as e:
        log.error("Error updating autostart file: %s", e)


def ellipsize(text: str, max_chars: int = WALLPAPER_MAX_CHARS) -> str:
    """Shortens a label in the middle so long wallpapers cannot widen the menu."""
    text = str(text or "")
    if max_chars <= 1 or len(text) <= max_chars:
        return text
    keep = max_chars - 1
    head = (keep + 1) // 2
    tail = keep - head
    suffix = text[-tail:] if tail else ""
    return f"{text[:head]}…{suffix}"


def wallpaper_basename(path) -> str:
    """Returns the wallpaper file name for display."""
    return os.path.basename(path) if path else ""


def demo_snapshot() -> dict:
    """Fake but realistic snapshot used by ``mdt tray --test``."""
    return {
        "status": "running",
        "running": True,
        "paused": False,
        "version": APP_INFO["version"],
        "pid": 4242,
        "wallpaper": (
            "/home/user/Pictures/this-is-a-very-long-wallpaper-name-that-"
            "would-overflow-the-tray-popup.jpg"
        ),
        "theme": "Blue",
        "mode": "schedule",
        "color_mode": "dominant",
        "profile": "mint-y",
    }


def status_snapshot(demo: bool = False) -> dict:
    """Returns the live daemon snapshot, with a file-based fallback."""
    if demo or os.getenv("MDT_TRAY_DEMO"):
        return demo_snapshot()

    data = try_request("status")
    if isinstance(data, dict):
        # Older daemons only reported ``running``; make the payload uniform.
        data.setdefault("status", "running" if data.get("running") else "stopped")
        data.setdefault("running", data.get("status") == "running")
        return data

    info = get_daemon_status()
    running = info.get("status") == "running"
    return {
        "status": info.get("status", "unknown"),
        "running": running,
        "paused": CONFIG_MANAGER.get_paused(),
        "wallpaper": None,
        "theme": None,
        "mode": CONFIG_MANAGER.get_mode(),
        "profile": CONFIG_MANAGER.get_theme_profile(),
    }


def describe_status(snapshot: dict) -> dict:
    """Turns a daemon snapshot into tray-ready display strings."""
    running = bool(snapshot.get("running", snapshot.get("status") == "running"))
    paused = bool(snapshot.get("paused"))
    if running and paused:
        state = _("State: Paused")
    elif running:
        state = _("State: Active")
    else:
        state = _("State: Not Running")

    mode = str(snapshot.get("mode") or CONFIG_MANAGER.get_mode())
    theme = str(snapshot.get("theme") or "")
    return {
        "running": running,
        "paused": paused,
        "state": state,
        "wallpaper": ellipsize(
            wallpaper_basename(snapshot.get("wallpaper")), WALLPAPER_MAX_CHARS
        ),
        "theme": ellipsize(theme, THEME_MAX_CHARS),
        "mode": mode_label(mode),
        "profile": snapshot.get("profile") or CONFIG_MANAGER.get_theme_profile(),
    }


class MDTTrayApp:
    def __init__(self, demo: bool = False):

        if not GUI_AVAILABLE:
            raise RuntimeError(
                "GUI Gtk/XApp libraries are not available on this system."
            )

        self.demo = bool(demo or os.getenv("MDT_TRAY_DEMO"))
        self._settings_window: Optional[MDTSettingsWindow] = None

        # Native XApp tray icon. A symbolic icon is recoloured by the panel so
        # it integrates with both light and dark Mint themes.
        self.icon = XApp.StatusIcon()

        self.icon.set_name("mint-dynamic-theme")
        self.icon.set_label("MDT")
        self.icon.set_tooltip_text("Mint Dynamic Theme")
        self.icon.set_icon_name(tray_icon_name())

        # Menu state variables
        self.status_item: Optional[Gtk.MenuItem] = None
        self.wallpaper_item: Optional[Gtk.MenuItem] = None
        self.theme_item: Optional[Gtk.MenuItem] = None
        self.start_item: Optional[Gtk.MenuItem] = None
        self.pause_item: Optional[Gtk.MenuItem] = None
        self.reapply_item: Optional[Gtk.MenuItem] = None
        self.color_menu_item: Optional[Gtk.MenuItem] = None
        self.settings_item: Optional[Gtk.MenuItem] = None
        self.about_item: Optional[Gtk.MenuItem] = None
        self.exit_item: Optional[Gtk.MenuItem] = None

        # Build menu once
        self.menu = self.build_menu()

        # Refresh right before the menu opens, so the slower idle poll does not
        # show stale state.
        self.menu.connect("show", self._on_menu_show)

        # Let XApp handle popup/menu lifecycle
        self.icon.set_primary_menu(self.menu)

        # Polling refresh. Five seconds is enough for a tray indicator and
        # cuts the idle wakeups/stat calls by more than half.
        GLib.timeout_add_seconds(5, self.update_status_loop)

    def run(self) -> None:
        log.info("Starting GTK main loop for tray icon.")
        Gtk.main()

    def update_status_loop(self) -> bool:
        """Periodic status updater."""

        try:
            self.refresh_menu_labels()

        except Exception as e:
            log.error(f"Error updating tray status: {e}")

        return True

    def _on_menu_show(self, menu) -> None:
        """Refresh labels when the user opens the menu."""
        try:
            self.refresh_menu_labels()
        except Exception as e:
            log.error("Error refreshing tray menu: %s", e)

    def refresh_menu_labels(self) -> None:
        """Updates menu labels from daemon state and the active language."""

        state = describe_status(status_snapshot(demo=self.demo))

        if self.status_item:
            self.status_item.set_label(state["state"])
        if self.wallpaper_item:
            self.wallpaper_item.set_label(
                _("Wallpaper: {name}").format(name=state["wallpaper"] or "—")
            )
        if self.theme_item:
            self.theme_item.set_label(
                _("Theme: {theme} · {mode}").format(
                    theme=state["theme"] or "—", mode=state["mode"]
                )
            )
        if self.start_item:
            self.start_item.set_label(_("Start Daemon"))
            self.start_item.set_visible(not state["running"])
        if self.pause_item:
            self.pause_item.set_visible(state["running"])
            self.pause_item.set_sensitive(state["running"])
            if state["paused"]:
                self.pause_item.set_label(_("Resume Monitoring"))
            else:
                self.pause_item.set_label(_("Pause Monitoring"))
        if self.reapply_item:
            self.reapply_item.set_label(_("Re-apply Now"))
        if self.color_menu_item:
            self.color_menu_item.set_label(_("Force Theme Color"))
        if self.settings_item:
            self.settings_item.set_label(_("Settings…"))
        if self.about_item:
            self.about_item.set_label(_("About"))
        if self.exit_item:
            self.exit_item.set_label(_("Close Tray"))

        self.icon.set_tooltip_text(f"Mint Dynamic Theme — {state['state']}")

    def build_menu(self) -> Gtk.Menu:

        menu = Gtk.Menu()
        menu.set_size_request(320, -1)

        # Status
        self.status_item = Gtk.MenuItem(label=_("State: Loading..."))

        self.status_item.set_sensitive(False)

        menu.append(self.status_item)

        self.wallpaper_item = Gtk.MenuItem(label=_("Wallpaper: —"))
        self.wallpaper_item.set_sensitive(False)
        menu.append(self.wallpaper_item)

        self.theme_item = Gtk.MenuItem(label=_("Theme: —"))
        self.theme_item.set_sensitive(False)
        menu.append(self.theme_item)

        menu.append(Gtk.SeparatorMenuItem())

        # Start the daemon when it is not running (updated by refresh).
        self.start_item = Gtk.MenuItem(label=_("Start Daemon"))
        self.start_item.connect("activate", self.on_start_daemon)
        menu.append(self.start_item)

        # Pause/Resume
        self.pause_item = Gtk.MenuItem(label=_("Pause Monitoring"))

        self.pause_item.connect("activate", self.on_toggle_pause)

        menu.append(self.pause_item)

        # Re-apply now
        self.reapply_item = Gtk.MenuItem(label=_("Re-apply Now"))
        self.reapply_item.connect("activate", self.on_reapply)
        menu.append(self.reapply_item)

        # Force color submenu
        self.color_menu_item = Gtk.MenuItem(label=_("Force Theme Color"))

        color_sub = Gtk.Menu()

        for color_name in ThemeService.available_colors():
            item = Gtk.MenuItem(label=color_name)

            item.connect("activate", self.on_force_color, color_name)

            color_sub.append(item)

        self.color_menu_item.set_submenu(color_sub)

        menu.append(self.color_menu_item)

        menu.append(Gtk.SeparatorMenuItem())

        # Settings window (profile, mode, notifications, language, ...)
        self.settings_item = Gtk.MenuItem(label=_("Settings…"))
        self.settings_item.connect("activate", self.on_open_settings)
        menu.append(self.settings_item)

        # About
        self.about_item = Gtk.MenuItem(label=_("About"))
        self.about_item.connect("activate", self.on_about)
        menu.append(self.about_item)

        # Exit
        self.exit_item = Gtk.MenuItem(label=_("Close Tray"))
        self.exit_item.connect("activate", self.on_exit)
        menu.append(self.exit_item)

        menu.show_all()

        self.refresh_menu_labels()

        # Warm up other language catalogs in the background (non-blocking) so
        # runtime language switches are instant without delaying startup.
        preload_catalogs()

        return menu

    def on_start_daemon(self, menu_item: Optional[Gtk.MenuItem]) -> None:
        log.info("Starting daemon from tray")
        # The tray runs as the user, so it can launch the application's own
        # foreground command in a detached session. This avoids depending on
        # systemd (or calling systemctl) just to control the daemon.
        commands = [["mdt", "start"]]
        if sys.executable:
            commands.append(
                [sys.executable, "-m", "mint_dynamic_theme.cli", "start"]
            )
        for command in commands:
            try:
                subprocess.Popen(
                    command,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                break
            except FileNotFoundError:
                continue
            except Exception as e:
                log.error("Could not start daemon with %s: %s", command[0], e)
                break
        GLib.timeout_add_seconds(2, self._refresh_once)

    def _refresh_once(self) -> bool:
        self.refresh_menu_labels()
        return False

    def on_toggle_pause(self, menu_item: Gtk.MenuItem) -> None:

        data = try_request("toggle")
        if isinstance(data, dict):
            paused = bool(data.get("paused"))
        else:
            paused = not CONFIG_MANAGER.get_paused()
            CONFIG_MANAGER.set_paused(paused)

        log.info("Monitoring %s from tray", "paused" if paused else "resumed")
        self.refresh_menu_labels()

    def on_force_color(self, menu_item: Gtk.MenuItem, color_name: str) -> None:

        log.info(f"Tray menu forced theme color: {color_name}")

        result = try_request("apply", color=color_name, remember=True)
        if not isinstance(result, dict):
            try:
                applied_any, _wp = Daemon().force_apply(color_name)
                if applied_any:
                    log.info(f"Theme successfully applied from Tray: {color_name}")
            except Exception as e:
                log.error(f"Error applying forced color from Tray: {e}")
        self.refresh_menu_labels()

    def on_reapply(self, menu_item: Optional[Gtk.MenuItem]) -> None:
        if try_request("reload") is None:
            try:
                GLib.idle_add(Daemon()._process)
            except Exception as e:
                log.error(f"Error re-applying theme: {e}")
        self.refresh_menu_labels()

    def on_open_settings(self, menu_item: Optional[Gtk.MenuItem]) -> None:
        if self._settings_window is not None:
            self._settings_window.present()
            return
        # Let the tray menu finish closing before showing a window. Showing it
        # from the menu item's activate handler can leave GTK/XApp processing
        # events for a menu that is already gone (segfault on close).
        GLib.timeout_add(60, self._show_settings_window)

    def _show_settings_window(self) -> bool:
        if self._settings_window is not None:
            self._settings_window.present()
            return False
        window = MDTSettingsWindow(self, demo=self.demo)
        window.connect("destroy", self._on_settings_destroyed)
        self._settings_window = window
        window.present()
        return False

    def _on_settings_destroyed(self, window) -> None:
        if self._settings_window is window:
            self._settings_window = None

    def on_open_config(self, menu_item: Optional[Gtk.MenuItem] = None) -> None:
        try:
            folder = str(CONFIG_PATHS["config_dir"])
            if not os.path.isdir(folder):
                os.makedirs(folder, mode=0o700, exist_ok=True)
            subprocess.Popen(
                ["xdg-open", str(CONFIG_PATHS["config_dir"])],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception as e:
            log.error(f"Error opening configuration folder: {e}")

    def on_clear_history(self, menu_item: Optional[Gtk.MenuItem] = None) -> None:
        dialog = Gtk.MessageDialog(
            transient_for=self._settings_window,
            flags=0,
            message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.OK_CANCEL,
            text=_("Clear Wallpaper History"),
        )

        dialog.format_secondary_text(
            _(
                "The entire wallpaper and associated color history will be removed.\n\n"
                "This action cannot be undone."
            )
        )

        dialog.set_title("Mint Dynamic Theme")

        response = dialog.run()

        dialog.destroy()

        # User cancelled
        if response != Gtk.ResponseType.OK:
            return

        try:
            MANUAL_WALL.clear_history()
            log.info("History cleared from Tray Menu.")
        except Exception as e:
            log.error(f"Error clearing history: {e}")

    def on_about(self, menu_item: Optional[Gtk.MenuItem] = None) -> None:
        GLib.timeout_add(60, self._show_about)

    def _show_about(self) -> bool:
        dialog = Gtk.AboutDialog()

        dialog.set_program_name(APP_INFO["app"])

        dialog.set_version(APP_INFO["version"])

        dialog.set_comments(APP_INFO["description"])

        dialog.set_authors([APP_INFO["author"]])

        dialog.set_license_type(Gtk.License.AGPL_3_0)

        dialog.set_copyright("© 2026 Axel Luna")

        dialog.set_website("https://axel-luna.com.ar")

        dialog.set_website_label("Web")

        dialog.set_logo_icon_name(APP_ICON_NAME)

        dialog.set_modal(True)

        dialog.present()

        dialog.connect("response", lambda d, r: d.destroy())
        return False

    def on_exit(self, menu_item: Optional[Gtk.MenuItem] = None) -> None:

        log.info("Exiting Tray App.")

        Gtk.main_quit()


if GUI_AVAILABLE:

    class MDTSettingsWindow(Gtk.Dialog):  # type: ignore[misc]
        """Compact settings window, so the tray menu stays short."""

        def __init__(self, app: MDTTrayApp, demo: bool = False):
            super().__init__(title=_("Mint Dynamic Theme Settings"))
            self.app = app
            self.demo = demo
            self.set_default_size(500, -1)
            self.set_border_width(12)
            self.add_button(_("Close"), Gtk.ResponseType.CLOSE)
            self.add_button(_("Save"), Gtk.ResponseType.OK)
            self.set_default_response(Gtk.ResponseType.OK)
            self.connect("response", self._on_response)

            grid = Gtk.Grid(column_spacing=12, row_spacing=8)
            self.get_content_area().add(grid)
            row = 0

            if demo:
                demo_label = Gtk.Label()
                demo_label.set_markup(f"<b>{_('Demo mode')}</b>")
                demo_label.set_xalign(0)
                grid.attach(demo_label, 0, row, 2, 1)
                row += 1

            # Theme profile
            self.profile_combo = Gtk.ComboBoxText()
            self._profiles = ThemeService.available_profiles()
            for profile in self._profiles:
                self.profile_combo.append_text(profile)
            current_profile = CONFIG_MANAGER.get_theme_profile()
            self.profile_combo.set_active(
                self._profiles.index(current_profile)
                if current_profile in self._profiles
                else 0
            )
            self._add_row(grid, row, _("Theme profile"), self.profile_combo)
            row += 1

            # Light/dark mode
            self.mode_combo = Gtk.ComboBoxText()
            self._modes = list(MODE_LABELS)
            for mode in self._modes:
                self.mode_combo.append_text(mode_label(mode))
            current_mode = CONFIG_MANAGER.get_mode()
            self.mode_combo.set_active(
                self._modes.index(current_mode) if current_mode in self._modes else 0
            )
            self._add_row(grid, row, _("Light/dark mode"), self.mode_combo)
            row += 1

            # Color extraction strategy
            self.color_mode_combo = Gtk.ComboBoxText()
            self._color_modes = list(COLOR_MODE_LABELS)
            for color_mode in self._color_modes:
                self.color_mode_combo.append_text(color_mode_label(color_mode))
            current_color_mode = CONFIG_MANAGER.get_color_mode()
            self.color_mode_combo.set_active(
                self._color_modes.index(current_color_mode)
                if current_color_mode in self._color_modes
                else 0
            )
            self._add_row(grid, row, _("Color extraction"), self.color_mode_combo)
            row += 1

            # Language. An empty value means "follow the system locale",
            # which is the default for new installations.
            self.language_combo = Gtk.ComboBoxText()
            self._languages = [""] + available_languages()
            self.language_combo.append_text(
                _("System default ({lang})").format(
                    lang=catalog_language(system_language())
                )
            )
            for language in self._languages[1:]:
                self.language_combo.append_text(language)
            saved_language = str(CONFIG_MANAGER.get("language", "") or "").strip()
            if saved_language not in self._languages:
                saved_language = ""
            self.language_combo.set_active(self._languages.index(saved_language))
            self._add_row(grid, row, _("Language"), self.language_combo)
            row += 1

            # Schedule
            schedule = CONFIG_MANAGER.get_schedule()
            self.light_entry = Gtk.Entry()
            self.light_entry.set_text(str(schedule.get("light_start", "07:00")))
            self.light_entry.set_max_length(5)
            self.light_entry.set_width_chars(6)
            self._add_row(grid, row, _("Light starts at (HH:MM)"), self.light_entry)
            row += 1

            self.dark_entry = Gtk.Entry()
            self.dark_entry.set_text(str(schedule.get("dark_start", "19:00")))
            self.dark_entry.set_max_length(5)
            self.dark_entry.set_width_chars(6)
            self._add_row(grid, row, _("Dark starts at (HH:MM)"), self.dark_entry)
            row += 1

            # Exclusions
            self.exclusions_entry = Gtk.Entry()
            self.exclusions_entry.set_text(
                ", ".join(str(p) for p in CONFIG_MANAGER.get_exclusions())
            )
            self.exclusions_entry.set_placeholder_text(
                _("e.g. */private/*, login.jpg")
            )
            self._add_row(
                grid, row, _("Excluded wallpapers (comma separated)"),
                self.exclusions_entry,
            )
            row += 1

            # Checkboxes
            self.notifications_check = Gtk.CheckButton(label=_("Notifications"))
            self.notifications_check.set_active(CONFIG_MANAGER.get_notifications())
            grid.attach(self.notifications_check, 0, row, 2, 1)
            row += 1

            self.learn_check = Gtk.CheckButton(
                label=_("Learn manual theme changes")
            )
            self.learn_check.set_active(CONFIG_MANAGER.get_learn_overrides())
            grid.attach(self.learn_check, 0, row, 2, 1)
            row += 1

            self.autostart_check = Gtk.CheckButton(label=_("Start tray at login"))
            self.autostart_check.set_active(tray_autostart_enabled())
            grid.attach(self.autostart_check, 0, row, 2, 1)
            row += 1

            # Actions
            actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            reapply = Gtk.Button(label=_("Re-apply Now"))
            reapply.connect("clicked", self.app.on_reapply)
            actions.pack_start(reapply, False, False, 0)

            clear = Gtk.Button(label=_("Clear Wallpaper History"))
            clear.connect("clicked", self.app.on_clear_history)
            actions.pack_start(clear, False, False, 0)

            open_folder = Gtk.Button(label=_("Open Configuration Folder"))
            open_folder.connect("clicked", self.app.on_open_config)
            actions.pack_start(open_folder, False, False, 0)
            grid.attach(actions, 0, row, 2, 1)

            self.show_all()

        @staticmethod
        def _add_row(grid, row: int, label: str, widget) -> None:
            text = Gtk.Label(label=label, xalign=0)
            widget.set_hexpand(True)
            grid.attach(text, 0, row, 1, 1)
            grid.attach(widget, 1, row, 1, 1)

        @staticmethod
        def _combo_value(combo, values, default):
            index = combo.get_active()
            if 0 <= index < len(values):
                return values[index]
            return default

        def _on_response(self, dialog, response) -> None:
            if response == Gtk.ResponseType.OK and not self._save():
                return
            self.destroy()

        def _save(self) -> bool:
            if self.demo:
                self._message(
                    _("Demo mode"),
                    _("Demo mode: settings are not saved."),
                    Gtk.MessageType.INFO,
                )
                return True

            light = self.light_entry.get_text().strip()
            dark = self.dark_entry.get_text().strip()
            try:
                parse_hhmm(light)
                parse_hhmm(dark)
            except ValueError as e:
                self._message(
                    _("Invalid configuration"),
                    str(e),
                    Gtk.MessageType.ERROR,
                )
                return False

            profile = self._combo_value(
                self.profile_combo,
                self._profiles,
                CONFIG_MANAGER.get_theme_profile(),
            )
            mode = self._combo_value(
                self.mode_combo, self._modes, CONFIG_MANAGER.get_mode()
            )
            color_mode = self._combo_value(
                self.color_mode_combo,
                self._color_modes,
                CONFIG_MANAGER.get_color_mode(),
            )
            language = self._combo_value(
                self.language_combo, self._languages, ""
            )
            exclusions = [
                pattern.strip()
                for pattern in re.split(r"[,\n]", self.exclusions_entry.get_text())
                if pattern.strip()
            ]
            autostart = self.autostart_check.get_active()
            autostart_changed = autostart != tray_autostart_enabled()

            values = {
                "theme_profile": profile,
                "mode": mode,
                "color_mode": color_mode,
                "language": language,
                "schedule": {"light_start": light, "dark_start": dark},
                "exclusions": exclusions,
                "notifications": self.notifications_check.get_active(),
                "learn_overrides": self.learn_check.get_active(),
                "tray_autostart": autostart,
            }
            # One atomic config write instead of one per field.
            changed = CONFIG_MANAGER.set_many(values)
            invalidate_language_cache()

            if autostart_changed:
                manage_autostart_desktop_file(autostart)

            if language:
                os.environ["MDT_LANG"] = language
            else:
                os.environ.pop("MDT_LANG", None)
            self.app.refresh_menu_labels()

            # Only ask the daemon to reload when a theme-related setting
            # changed. Notifications, language or autostart do not need it.
            if any(key in THEME_CONFIG_KEYS for key in changed):
                try_request("reload")
                self.app.refresh_menu_labels()
            log.info("Settings saved from tray")
            return True

        def _message(self, title: str, text: str, message_type) -> None:
            dialog = Gtk.MessageDialog(
                transient_for=self,
                flags=0,
                message_type=message_type,
                buttons=Gtk.ButtonsType.OK,
                text=title,
            )
            dialog.format_secondary_text(text)
            dialog.run()
            dialog.destroy()

else:

    class MDTSettingsWindow:  # type: ignore[no-redef]
        def __init__(self, *args, **kwargs):
            raise RuntimeError("GUI Gtk/XApp libraries are not available.")


def run_tray_self_check() -> int:
    """Smoke test for the tray, useful before publishing a release."""
    checks: list = []

    def check(name, function):
        try:
            function()
            checks.append((name, "ok", ""))
        except Exception as e:  # pragma: no cover - reported to the user
            checks.append((name, "fail", str(e)))

    def _status_detection():
        state = describe_status(
            {"running": True, "paused": False, "mode": "dark", "theme": "Blue"}
        )
        assert state["running"] is True
        assert state["state"] == _("State: Active")

    def _status_fallback():
        state = describe_status({"status": "stopped", "paused": False})
        assert state["running"] is False
        assert state["state"] == _("State: Not Running")

    def _ellipsis():
        short = "wall.jpg"
        assert ellipsize(short, 20) == short
        long_name = "x" * 100
        result = ellipsize(long_name, WALLPAPER_MAX_CHARS)
        assert len(result) == WALLPAPER_MAX_CHARS
        assert result.endswith("x")

    def _autostart_helpers():
        assert is_autostart_file_enabled("/definitely/missing/autostart.desktop") is False

    check("daemon status detection", _status_detection)
    check("stopped daemon detection", _status_fallback)
    check("label ellipsis", _ellipsis)
    check("autostart helpers", _autostart_helpers)

    if not GUI_AVAILABLE:
        checks.append(("gtk", "warn", "Gtk/XApp not available"))
    elif not (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
        checks.append(("gtk", "warn", "no display; skipping GUI smoke test"))
    else:

        def _gui_smoke():
            app = MDTTrayApp(demo=True)
            app.refresh_menu_labels()
            window = MDTSettingsWindow(app, demo=True)
            window.show_all()
            window.destroy()
            app.icon.set_primary_menu(None)

        check("gtk tray + settings window", _gui_smoke)

    failures = 0
    for name, status, detail in checks:
        if status == "fail":
            failures += 1
        suffix = f": {detail}" if detail else ""
        print(f"[{status:4}] {name}{suffix}")
    return 1 if failures else 0
