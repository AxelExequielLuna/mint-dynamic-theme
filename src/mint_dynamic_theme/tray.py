from __future__ import annotations

import logging
import os
import subprocess

from .config import CONFIG_MANAGER, CONFIG_PATHS, MANUAL_WALL
from .daemon import Daemon
from .i18n import _, available_languages, current_lang, preload_catalogs
from .ipc import try_request
from .metadata import APP_INFO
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


def manage_autostart_desktop_file(enabled: bool) -> None:
    """Creates or removes the XDG Autostart .desktop file for the tray icon."""

    autostart_dir = os.path.expanduser("~/.config/autostart")
    desktop_file = os.path.join(autostart_dir, "mdt-tray.desktop")

    if enabled:
        try:
            os.makedirs(autostart_dir, exist_ok=True)

            content = (
                "[Desktop Entry]\n"
                "Type=Application\n"
                "Exec=mdt tray\n"
                "Hidden=false\n"
                "NoDisplay=false\n"
                "X-GNOME-Autostart-enabled=true\n"
                "Name=Mint Dynamic Theme Tray\n"
                f"Comment={_('System tray for Mint Dynamic Theme')}\n"
                "Icon=preferences-desktop-wallpaper\n"
                "Categories=Utility;Settings;\n"
            )

            with open(desktop_file, "w") as f:
                f.write(content)

            log.info(f"Created autostart file: {desktop_file}")

        except Exception as e:
            log.error(f"Error creating autostart file: {e}")

    else:
        if os.path.exists(desktop_file):
            try:
                os.remove(desktop_file)
                log.info(f"Removed autostart file: {desktop_file}")

            except Exception as e:
                log.error(f"Error removing autostart file: {e}")


MODE_LABELS = {
    "dark": "Dark",
    "light": "Light",
    "auto": "Auto",
    "schedule": "Scheduled",
}


def wallpaper_basename(path) -> str:
    """Returns the wallpaper file name for display."""
    return os.path.basename(path) if path else ""


def status_snapshot() -> dict:
    """Returns the live daemon snapshot, with a file-based fallback."""
    data = try_request("status")
    if isinstance(data, dict):
        return data

    info = get_daemon_status()
    return {
        "status": info.get("status", "unknown"),
        "paused": CONFIG_MANAGER.get_paused(),
        "wallpaper": None,
        "theme": None,
        "mode": CONFIG_MANAGER.get_mode(),
        "profile": CONFIG_MANAGER.get_theme_profile(),
    }


def describe_status(snapshot: dict) -> dict:
    """Turns a daemon snapshot into tray-ready display strings."""
    running = snapshot.get("status") == "running"
    paused = bool(snapshot.get("paused"))
    if running and paused:
        state = _("State: Paused")
    elif running:
        state = _("State: Active")
    else:
        state = _("State: Not Running")

    mode = str(snapshot.get("mode") or CONFIG_MANAGER.get_mode())
    return {
        "running": running,
        "paused": paused,
        "state": state,
        "wallpaper": wallpaper_basename(snapshot.get("wallpaper")),
        "theme": snapshot.get("theme") or "",
        "mode": MODE_LABELS.get(mode, mode),
        "profile": snapshot.get("profile") or CONFIG_MANAGER.get_theme_profile(),
    }


class MDTTrayApp:
    def __init__(self):

        if not GUI_AVAILABLE:
            raise RuntimeError(
                "GUI Gtk/XApp libraries are not available on this system."
            )

        # Native XApp tray icon
        self.icon = XApp.StatusIcon()

        self.icon.set_name("mint-dynamic-theme")
        self.icon.set_label("MDT")
        self.icon.set_tooltip_text("Mint Dynamic Theme")
        self.icon.set_icon_name("preferences-desktop-wallpaper")

        # Menu state variables
        self.status_item = None
        self.wallpaper_item = None
        self.theme_item = None
        self.pause_item = None
        self.autostart_item = None
        self.profile_item = None
        self.mode_item = None
        self.language_item = None

        # Build menu once
        self.menu = self.build_menu()

        # Let XApp handle popup/menu lifecycle
        self.icon.set_primary_menu(self.menu)

        # Polling refresh
        GLib.timeout_add_seconds(2, self.update_status_loop)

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

    def refresh_menu_labels(self) -> None:
        """Updates menu labels from daemon state."""

        state = describe_status(status_snapshot())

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
        if self.profile_item:
            self.profile_item.set_label(
                _("Profile: {profile}").format(profile=state["profile"])
            )

        if self.pause_item:
            self.pause_item.set_sensitive(state["running"])

            if state["paused"]:
                self.pause_item.set_label(_("Resume Monitoring"))

            else:
                self.pause_item.set_label(_("Pause Monitoring"))

    def build_menu(self) -> Gtk.Menu:

        menu = Gtk.Menu()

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

        self.profile_item = Gtk.MenuItem(label=_("Profile: —"))
        self.profile_item.set_sensitive(False)
        menu.append(self.profile_item)

        menu.append(Gtk.SeparatorMenuItem())

        # Re-apply now
        reapply_item = Gtk.MenuItem(label=_("Re-apply Now"))

        reapply_item.connect("activate", self.on_reapply)

        menu.append(reapply_item)

        # Pause/Resume
        self.pause_item = Gtk.MenuItem(label=_("Pause Monitoring"))

        self.pause_item.connect("activate", self.on_toggle_pause)

        menu.append(self.pause_item)

        # Force color submenu
        color_menu_item = Gtk.MenuItem(label=_("Force Theme Color"))

        color_sub = Gtk.Menu()

        for color_name in ThemeService.available_colors():
            item = Gtk.MenuItem(label=color_name)

            item.connect("activate", self.on_force_color, color_name)

            color_sub.append(item)

        color_menu_item.set_submenu(color_sub)

        menu.append(color_menu_item)

        # Profile submenu
        profile_menu_item = Gtk.MenuItem(label=_("Theme Profile"))

        profile_sub = Gtk.Menu()

        for profile_name in ThemeService.available_profiles():
            item = Gtk.MenuItem(label=profile_name)
            item.connect("activate", self.on_select_profile, profile_name)
            profile_sub.append(item)

        profile_menu_item.set_submenu(profile_sub)

        menu.append(profile_menu_item)

        # Mode submenu
        mode_menu_item = Gtk.MenuItem(label=_("Light/Dark Mode"))

        mode_sub = Gtk.Menu()

        for mode, label in MODE_LABELS.items():
            item = Gtk.MenuItem(label=_(label))
            item.connect("activate", self.on_select_mode, mode)
            mode_sub.append(item)

        mode_menu_item.set_submenu(mode_sub)

        menu.append(mode_menu_item)

        menu.append(Gtk.SeparatorMenuItem())

        # Open configuration folder
        open_config_item = Gtk.MenuItem(label=_("Open Configuration Folder"))

        open_config_item.connect("activate", self.on_open_config)

        menu.append(open_config_item)

        # Clear history
        clear_history_item = Gtk.MenuItem(label=_("Clear Wallpaper History"))

        clear_history_item.connect("activate", self.on_clear_history)

        menu.append(clear_history_item)

        # Tray autostart
        self.autostart_item = Gtk.CheckMenuItem(label="Tray Icon")

        self.autostart_item.set_active(CONFIG_MANAGER.get_tray_autostart())

        self.autostart_item.connect("toggled", self.on_toggle_autostart)

        menu.append(self.autostart_item)

        # Tray Notification

        self.notification_item = Gtk.CheckMenuItem(label=_("Notifications"))

        self.notification_item.set_active(CONFIG_MANAGER.get_notifications())

        self.notification_item.connect("toggled", self.on_toggle_notifications)

        menu.append(self.notification_item)

        menu.append(Gtk.SeparatorMenuItem())

        # Language submenu
        language_menu_item = Gtk.MenuItem(label=_("Language"))

        language_sub = Gtk.Menu()

        active_lang = current_lang()
        for lang in available_languages():
            item = Gtk.CheckMenuItem(label=lang)
            item.set_active(lang == active_lang)
            item.connect("activate", self.on_select_language, lang)
            language_sub.append(item)

        language_menu_item.set_submenu(language_sub)

        menu.append(language_menu_item)

        # About
        about_item = Gtk.MenuItem(label=_("About"))

        about_item.connect("activate", self.on_about)

        menu.append(about_item)

        # Exit
        exit_item = Gtk.MenuItem(label=_("Close Tray"))

        exit_item.connect("activate", self.on_exit)

        menu.append(exit_item)

        menu.show_all()

        self.refresh_menu_labels()

        # Warm up other language catalogs in the background (non-blocking) so
        # runtime language switches are instant without delaying startup.
        preload_catalogs()

        return menu

    def on_toggle_pause(self, menu_item: Gtk.MenuItem) -> None:

        data = try_request("toggle")
        if isinstance(data, dict):
            paused = bool(data.get("paused"))
        else:
            paused = not CONFIG_MANAGER.get_paused()
            CONFIG_MANAGER.set_paused(paused)
            if not paused:
                log.info("Resuming theme monitor: forcing wallpaper color check.")
                try:
                    GLib.idle_add(Daemon()._process)
                except Exception as e:
                    log.error(f"Error executing immediate check on resume: {e}")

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

    def on_reapply(self, menu_item: Gtk.MenuItem) -> None:
        if try_request("reload") is None:
            try:
                GLib.idle_add(Daemon()._process)
            except Exception as e:
                log.error(f"Error re-applying theme: {e}")
        self.refresh_menu_labels()

    def on_select_profile(self, menu_item: Gtk.MenuItem, profile: str) -> None:
        CONFIG_MANAGER.set("theme_profile", profile)
        try_request("reload")
        log.info("Theme profile set to %s", profile)
        self.refresh_menu_labels()

    def on_select_mode(self, menu_item: Gtk.MenuItem, mode: str) -> None:
        CONFIG_MANAGER.set("mode", mode)
        try_request("reload")
        log.info("Light/dark mode set to %s", mode)
        self.refresh_menu_labels()

    def on_open_config(self, menu_item: Gtk.MenuItem) -> None:
        try:
            os.makedirs(str(CONFIG_PATHS["config_dir"]), exist_ok=True)
            subprocess.Popen(
                ["xdg-open", str(CONFIG_PATHS["config_dir"])],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception as e:
            log.error(f"Error opening configuration folder: {e}")

    def on_select_language(self, menu_item: Gtk.MenuItem, lang: str) -> None:
        os.environ["MDT_LANG"] = lang
        self._rebuild_menu()
        self.refresh_menu_labels()

    def _rebuild_menu(self) -> None:
        self.menu = self.build_menu()
        self.icon.set_primary_menu(self.menu)

    def on_clear_history(self, menu_item: Gtk.MenuItem) -> None:

        dialog = Gtk.MessageDialog(
            transient_for=None,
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

    def on_toggle_autostart(self, check_item: Gtk.CheckMenuItem) -> None:

        state = check_item.get_active()

        # Enabling tray
        if state:
            manage_autostart_desktop_file(True)

            CONFIG_MANAGER.set_tray_autostart(True)

            return

        # Confirmation dialog before disabling tray
        dialog = Gtk.MessageDialog(
            transient_for=None,
            flags=0,
            message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.OK_CANCEL,
            text=_("Disable Tray Icon"),
        )

        dialog.format_secondary_text(
            _(
                "If you disable the tray icon, you will have to start it again "
                "manually from the terminal using:\n\n"
                "mdt tray-autostart true"
            )
        )

        dialog.set_title("Mint Dynamic Theme")

        response = dialog.run()

        dialog.destroy()

        # User cancelled
        if response != Gtk.ResponseType.OK:
            check_item.set_active(True)

            return

        # Disable autostart
        manage_autostart_desktop_file(False)

        # Update config
        CONFIG_MANAGER.set_tray_autostart(False)

        log.info("Tray icon disabled by user.")

        # Close tray app
        Gtk.main_quit()

    def on_toggle_notifications(self, check_item: Gtk.CheckMenuItem) -> None:

        state = check_item.get_active()

        CONFIG_MANAGER.set_notifications(state)

        self.refresh_menu_labels()

    def on_about(self, menu_item: Gtk.MenuItem) -> None:

        dialog = Gtk.AboutDialog()

        dialog.set_program_name(APP_INFO["app"])

        dialog.set_version(APP_INFO["version"])

        dialog.set_comments(APP_INFO["description"])

        dialog.set_authors([APP_INFO["author"]])

        dialog.set_license_type(Gtk.License.AGPL_3_0)

        dialog.set_copyright("© 2026 Axel Luna")

        dialog.set_website("https://axel-luna.com.ar")

        dialog.set_website_label("Web")

        dialog.set_logo_icon_name("preferences-desktop-wallpaper")

        dialog.set_modal(True)

        dialog.present()

        dialog.connect("response", lambda d, r: d.destroy())

    def on_exit(self, menu_item: Gtk.MenuItem) -> None:

        log.info("Exiting Tray App.")

        Gtk.main_quit()
