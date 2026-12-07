import argparse
import importlib.util
import json
import os
import shutil
import sys

from . import __version__
from .color import ColorService
from .config import (
    CONFIG_MANAGER,
    CONFIG_PATHS,
    DEFAULT_CONFIG,
    MANUAL_WALL,
    THEME_CONFIG_KEYS,
)
from .i18n import available_languages, invalidate_language_cache
from .ipc import is_available, try_request
from .schedule import parse_hhmm, resolve_mode
from .theme import THEME_MAPPING, ThemeService
from .utils import get_daemon_status, pid_file_manager, setup_logging


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        sys.stderr.write(f"mdt: error: {message}\n")
        sys.stderr.write("Try 'mdt -h' for help.\n")
        sys.exit(2)


CONFIG_SCHEMA = {
    "notifications": "bool",
    "tray_autostart": "bool",
    "paused": "bool",
    "learn_overrides": "bool",
    "color_mode": ("choice", {"dominant", "vibrant"}),
    "theme_profile": "str",
    "mode": ("choice", {"dark", "light", "auto", "schedule"}),
    "language": "str",
    "schedule": "json",
    "exclusions": "json",
    "apply": "json",
}

COMMANDS = [
    "start",
    "stop",
    "status",
    "list",
    "set",
    "history",
    "notify",
    "clear-history",
    "about",
    "tray",
    "tray-autostart",
    "pause",
    "resume",
    "toggle",
    "doctor",
    "preview",
    "config",
    "completion",
]


def _print_json(data) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def _status_data() -> dict:
    data = try_request("status")
    if isinstance(data, dict):
        data.setdefault("status", "running")
        return data
    st = get_daemon_status()
    return {
        "status": st.get("status", "unknown"),
        "pid": st.get("pid"),
        "paused": CONFIG_MANAGER.get_paused(),
        "version": __version__,
        "socket": None,
    }


def cmd_start():
    status = get_daemon_status()
    if status["status"] == "running":
        print("Daemon is already running.")
        return

    # The pid file may refer to a dead process or to a recycled PID
    # from another process. It is removed so that the daemon can start.
    for key in ("pid_file", "legacy_pid_file"):
        pid_file = CONFIG_PATHS.get(key)
        if not pid_file:
            continue
        try:
            if os.path.exists(pid_file):
                os.remove(pid_file)
        except OSError as e:
            print(f"Warning: could not remove stale pid file: {e}")

    print("Starting daemon in foreground (Ctrl+C to stop).")
    print("Tip: use the systemd user service for background autostart.")
    print("     systemctl --user enable --now mdt")

    log = setup_logging()

    # Create PID file
    try:
        with pid_file_manager(CONFIG_PATHS["pid_file"]):
            from .daemon import Daemon

            daemon = Daemon()
            daemon.run()
    except Exception as e:
        print(f"Error starting daemon: {e}")
        log.error(f"Startup error: {e}")


def cmd_stop():
    data = try_request("stop")
    if data is not None:
        print("Stopped.")
        return

    # Helper to stop via PID
    import signal
    import time

    from .utils import is_mdt_process

    status = get_daemon_status()
    if status["status"] != "running":
        print("Daemon not running.")
        return

    pid = status["pid"]
    if not is_mdt_process(pid):
        print(
            f"Refusing to stop PID {pid}: it does not look like the mdt daemon "
            "(possible recycled PID). Remove the stale pid file manually if needed."
        )
        return

    try:
        os.kill(pid, signal.SIGTERM)
        # Wait
        for _ in range(50):
            if not get_daemon_status()["status"] == "running":
                print("Stopped.")
                return
            time.sleep(0.1)
        os.kill(pid, signal.SIGKILL)
        print("Killed.")
    except Exception as e:
        print(f"Error stopping: {e}")


def cmd_status(args):
    data = _status_data()
    if args.json:
        _print_json(data)
        return

    print(f"Status: {data.get('status', 'unknown')}")
    if data.get("pid"):
        print(f"PID: {data['pid']}")
    if data.get("version"):
        print(f"Version: {data['version']}")
    if data.get("desktop"):
        print(f"Desktop: {data['desktop']}")
    if data.get("wallpaper"):
        print(f"Wallpaper: {data['wallpaper']}")
    if data.get("theme"):
        print(f"Theme: {data['theme']}")
    print(f"Paused: {'yes' if data.get('paused') else 'no'}")


def cmd_list():
    print("Available Color Themes:")
    for color in ThemeService.available_colors():
        print(f" - {color}")


def _selected_kinds(args) -> list:
    kinds = []
    if getattr(args, "gtk", False):
        kinds.append("gtk")
    if getattr(args, "icon", False):
        kinds.append("icon")
    if getattr(args, "desktop", False):
        kinds.append("desktop")
    return kinds


def _known_colors() -> set:
    """Colors defined by the builtin mapping and the active profile."""
    colors = {c.lower() for c in THEME_MAPPING}
    colors.update(c.lower() for c in ThemeService.available_colors())
    return colors


def cmd_set(args):
    color = args.color.capitalize()
    if color.lower() not in _known_colors():
        print(f"Invalid color: {color}")
        return

    remember = not args.once
    kinds = _selected_kinds(args) or None

    data = try_request("apply", color=color, remember=remember, kinds=kinds)
    if isinstance(data, dict):
        applied = bool(data.get("applied"))
        wallpaper = data.get("wallpaper")
    else:
        from .daemon import Daemon

        applied, wallpaper = Daemon().force_apply(
            color, remember=remember, kinds=kinds
        )

    if wallpaper and applied:
        print(f"Applied {color} theme.")
    elif wallpaper:
        print(f"Associated {wallpaper} with {color}, but could not apply any theme.")
    else:
        print("No wallpaper detected.")


def cmd_notify(args):
    state = args.state.lower()
    if state in ["on", "true", "1"]:
        CONFIG_MANAGER.set_notifications(True)
        print("✓ Notifications enabled.")
    elif state in ["off", "false", "0"]:
        CONFIG_MANAGER.set_notifications(False)
        print("✓ Notifications disabled.")
    else:
        print("Error: Use 'on' or 'off'")


def cmd_clear_history():
    try:
        MANUAL_WALL.clear_history()
        print("✓ Manual wallpaper history cleared.")
    except Exception as e:
        print(f"Error clearing history: {e}")


def cmd_history():
    history = MANUAL_WALL.get_history()
    if not history:
        print("No wallpaper associations in history.")
        return

    print(f"Wallpaper history ({len(history)} entries):")
    for i, entry in enumerate(history, 1):
        wp = entry.get("wallpaper") or "(none)"
        color = entry.get("color") or "(auto)"
        print(f"  {i}. {wp} -> {color}")


def cmd_about():
    from .metadata import APP_INFO

    _print_json(APP_INFO)


def cmd_tray(args=None):
    try:
        from .tray import MDTTrayApp, run_tray_self_check

        if getattr(args, "self_check", False):
            raise SystemExit(run_tray_self_check())

        demo = bool(getattr(args, "test", False))
        if demo:
            print("Starting tray in test/demo mode (no settings are written).")
        else:
            print("Starting native Tray Icon...")
        app = MDTTrayApp(demo=demo)
        app.run()
    except SystemExit:
        raise
    except Exception as e:
        print(f"Error starting tray app: {e}")


def cmd_tray_autostart(args):
    from .tray import manage_autostart_desktop_file

    state = args.state.lower()
    if state in ["on", "true", "1"]:
        manage_autostart_desktop_file(True)
        CONFIG_MANAGER.set_tray_autostart(True)
        print("✓ Tray autostart enabled.")
    elif state in ["off", "false", "0"]:
        manage_autostart_desktop_file(False)
        CONFIG_MANAGER.set_tray_autostart(False)
        print("✓ Tray autostart disabled.")
    else:
        print("Error: Use 'on' or 'off'")


def _set_paused(state: bool) -> dict:
    command = "pause" if state else "resume"
    data = try_request(command)
    if not isinstance(data, dict):
        CONFIG_MANAGER.set_paused(state)
        data = {"paused": state}
    return data


def cmd_pause():
    data = _set_paused(True)
    print("✓ Monitoring paused." if data.get("paused") else "Monitoring active.")


def cmd_resume():
    data = _set_paused(False)
    print("Monitoring active." if not data.get("paused") else "✓ Monitoring paused.")


def cmd_toggle():
    data = try_request("toggle")
    if not isinstance(data, dict):
        data = _set_paused(not CONFIG_MANAGER.get_paused())
    if data.get("paused"):
        print("✓ Monitoring paused.")
    else:
        print("Monitoring active.")


def _which(name: str) -> bool:
    return shutil.which(name) is not None


def _doctor_checks() -> list:
    from .daemon import Daemon

    checks = []

    def add(name, status, detail=""):
        checks.append({"name": name, "status": status, "detail": detail})

    desktop = Daemon().desktop_env
    desktop_name = type(desktop).__name__
    add("desktop", "ok", desktop_name)

    if desktop_name == "XfceDesktop":
        add("xfconf-query", "ok" if _which("xfconf-query") else "error")
    else:
        add("gsettings", "ok" if _which("gsettings") else "error")

    add("notify-send", "ok" if _which("notify-send") else "warn")
    add("systemctl", "ok" if _which("systemctl") else "warn")

    for module in ("colorthief", "PIL", "watchdog"):
        add(module, "ok" if importlib.util.find_spec(module) else "error")
    add("gi (tray)", "ok" if importlib.util.find_spec("gi") else "warn")

    missing = []
    seen = set()
    for themes in THEME_MAPPING.values():
        for kind, name in themes.items():
            key = (kind, name)
            if key in seen:
                continue
            seen.add(key)
            if not ThemeService.theme_exists(kind, name):
                missing.append(f"{kind}:{name}")
    add(
        "themes",
        "ok" if not missing else "warn",
        "" if not missing else f"missing {len(missing)} theme(s)",
    )

    add(
        "config-dir",
        "ok" if os.access(CONFIG_PATHS["config_dir"], os.W_OK) else "error",
        str(CONFIG_PATHS["config_dir"]),
    )

    status = _status_data()
    add("daemon", "ok" if status.get("status") == "running" else "warn")
    add("ipc", "ok" if is_available() else "warn")

    return checks


def cmd_doctor(args):
    checks = _doctor_checks()
    ok = all(check["status"] != "error" for check in checks)
    if args.json:
        _print_json({"ok": ok, "checks": checks})
        return

    labels = {"ok": "OK", "warn": "WARN", "error": "FAIL"}
    for check in checks:
        label = labels.get(check["status"], check["status"].upper())
        detail = f": {check['detail']}" if check["detail"] else ""
        print(f"[{label:4}] {check['name']}{detail}")
    print("Doctor result:", "OK" if ok else "problems found")


def cmd_preview(args):
    color = args.color.capitalize() if args.color else None
    if color and color.lower() not in _known_colors():
        print(f"Invalid color: {color}")
        return

    from .daemon import Daemon

    color_mode = CONFIG_MANAGER.get_color_mode()
    profile = CONFIG_MANAGER.get_theme_profile()
    mode = resolve_mode(
        CONFIG_MANAGER.get_mode(), CONFIG_MANAGER.get_schedule()
    )
    wallpaper = Daemon().desktop_env.get_wallpaper()
    rgb = None
    if wallpaper:
        rgb = ColorService.get_rgb_for_image(wallpaper, color_mode=color_mode)

    if not color:
        if not rgb:
            print("Could not determine a color for the current wallpaper.")
            return
        color = ColorService.get_theme_name_for_color(*rgb)

    themes = ThemeService.get_themes_for_color(color, profile=profile, mode=mode)
    result = {
        "wallpaper": wallpaper,
        "rgb": list(rgb) if rgb else None,
        "color": color,
        "color_mode": color_mode,
        "profile": profile,
        "mode": mode,
        "themes": themes,
    }

    if args.json:
        _print_json(result)
        return

    print(f"Wallpaper: {wallpaper or '(none)'}")
    if rgb:
        label = "Vibrant RGB" if color_mode == "vibrant" else "Dominant RGB"
        print(f"{label}: {tuple(rgb)}")
    print(f"Theme color: {color}")
    print(f"Mode: {mode} ({color_mode}), profile: {profile}")
    for kind, name in themes.items():
        exists = "installed" if ThemeService.theme_exists(kind, name) else "missing"
        print(f"  {kind}: {name} ({exists})")


def _parse_config_value(key: str, raw: str):
    rule = CONFIG_SCHEMA[key]
    if rule == "bool":
        lowered = raw.lower()
        if lowered in ("1", "true", "on", "yes"):
            return True
        if lowered in ("0", "false", "off", "no"):
            return False
        raise ValueError("expected a boolean (true/false/on/off)")
    if rule == "str":
        value = raw.strip()
        if key == "theme_profile":
            profiles = ThemeService.available_profiles()
            if value not in profiles:
                raise ValueError(
                    f"unknown profile; available: {', '.join(profiles)}"
                )
        elif key == "language":
            if value.lower() in ("system", "auto", "default"):
                return ""
            if value:
                languages = available_languages()
                if value not in languages:
                    raise ValueError(
                        f"unknown language; available: {', '.join(languages)}"
                    )
        return value
    if isinstance(rule, tuple) and rule[0] == "choice":
        value = raw.lower()
        if value not in rule[1]:
            raise ValueError(f"expected one of: {', '.join(sorted(rule[1]))}")
        return value
    if rule == "json":
        value = json.loads(raw)
        if key == "exclusions":
            if not isinstance(value, list) or not all(
                isinstance(item, str) for item in value
            ):
                raise ValueError("expected a JSON list of strings")
        elif key == "schedule":
            if not isinstance(value, dict):
                raise ValueError("expected a JSON object")
            unknown = set(value) - {"light_start", "dark_start"}
            if unknown:
                raise ValueError(
                    "unknown schedule keys: " + ", ".join(sorted(unknown))
                )
            for name in ("light_start", "dark_start"):
                if name in value:
                    if not isinstance(value[name], str):
                        raise ValueError(f"{name} must be a string (HH:MM)")
                    parse_hhmm(value[name])
        elif key == "apply":
            if not isinstance(value, dict):
                raise ValueError("expected a JSON object")
            unknown = set(value) - {"gtk", "icon", "desktop"}
            if unknown:
                raise ValueError("unknown apply keys: " + ", ".join(sorted(unknown)))
            if not all(isinstance(item, bool) for item in value.values()):
                raise ValueError("apply values must be true/false")
        return value
    raise ValueError("unsupported configuration key")


def cmd_config(args):
    key = args.key
    if key not in CONFIG_SCHEMA:
        print(f"Unknown configuration key: {key}")
        return

    if args.action == "get":
        value = CONFIG_MANAGER.get(key, DEFAULT_CONFIG.get(key))
        if isinstance(value, (dict, list)):
            _print_json(value)
        else:
            print(value)
        return

    if args.value is None:
        print("Error: 'config set' requires a value")
        return

    try:
        value = _parse_config_value(key, args.value)
    except (ValueError, json.JSONDecodeError) as e:
        print(f"Invalid value for {key}: {e}")
        return

    CONFIG_MANAGER.set(key, value)
    if key == "language":
        invalidate_language_cache()
    if key == "paused":
        _set_paused(bool(value))
    elif key in THEME_CONFIG_KEYS:
        try_request("reload")
    print(f"✓ {key} = {json.dumps(value) if isinstance(value, (dict, list)) else value}")


def cmd_completion(args):
    colors = " ".join(ThemeService.available_colors())
    commands = " ".join(COMMANDS)

    if args.shell == "bash":
        print(
            f"""_mdt_completion() {{
    local cur prev
    cur="${{COMP_WORDS[COMP_CWORD]}}"
    prev="${{COMP_WORDS[COMP_CWORD-1]}}"
    if [[ "$prev" == "set" || "$prev" == "preview" ]]; then
        COMPREPLY=( $(compgen -W "{colors}" -- "$cur") )
    else
        COMPREPLY=( $(compgen -W "{commands}" -- "$cur") )
    fi
}}
complete -F _mdt_completion mdt"""
        )
        return

    print(
        f"""#compdef mdt
_mdt() {{
    local -a commands
    commands=({commands})
    _arguments '1:command:->cmds' '*::arg:->args'
    case $state in
        cmds) _describe 'command' commands ;;
        args)
            case $words[2] in
                set|preview) _values 'color' {colors} ;;
            esac
            ;;
    esac
}}
compdef _mdt mdt"""
    )


def main():
    parser = _Parser(
        prog="mdt",
        usage="mdt [-h] [--version] COMMAND ...",
        description="Mint Dynamic Theme (mdt)",
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")

    subparsers.add_parser("start", help="Start the daemon")
    subparsers.add_parser("stop", help="Stop the daemon")

    status_parser = subparsers.add_parser("status", help="Show daemon status")
    status_parser.add_argument("--json", action="store_true", help="JSON output")

    subparsers.add_parser("list", help="List available themes")
    subparsers.add_parser("history", help="List wallpaper-color associations")
    subparsers.add_parser("about", help="Show app information")
    subparsers.add_parser("pause", help="Pause wallpaper monitoring")
    subparsers.add_parser("resume", help="Resume wallpaper monitoring")
    subparsers.add_parser("toggle", help="Toggle wallpaper monitoring")

    notify_parser = subparsers.add_parser("notify", help="Enable/Disable notifications")
    notify_parser.add_argument("state", help="on/off")

    set_parser = subparsers.add_parser(
        "set", help="Manually set theme for current wallpaper"
    )
    set_parser.add_argument("color", help="Color name (e.g. Red, Blue)")
    set_parser.add_argument(
        "--once", action="store_true", help="Do not remember this wallpaper"
    )
    set_parser.add_argument("--gtk", action="store_true", help="Apply GTK theme only")
    set_parser.add_argument("--icons", dest="icon", action="store_true", help="Apply icon theme only")
    set_parser.add_argument(
        "--desktop", action="store_true", help="Apply desktop theme only"
    )

    subparsers.add_parser("clear-history", help="Clear manual wallpaper history")
    tray_parser = subparsers.add_parser("tray", help="Start the native tray icon")
    tray_parser.add_argument(
        "--test",
        action="store_true",
        help="Run in demo mode with fake status data (no settings are written)",
    )
    tray_parser.add_argument(
        "--self-check",
        action="store_true",
        help="Run tray checks without opening a window, for pre-release testing",
    )

    tray_autostart_parser = subparsers.add_parser(
        "tray-autostart", help="Enable/Disable tray autostart with the desktop"
    )
    tray_autostart_parser.add_argument("state", help="on/off")

    doctor_parser = subparsers.add_parser(
        "doctor", help="Check the installation and environment"
    )
    doctor_parser.add_argument("--json", action="store_true", help="JSON output")

    preview_parser = subparsers.add_parser(
        "preview", help="Preview the theme for the current wallpaper"
    )
    preview_parser.add_argument("color", nargs="?", help="Optional color to preview")
    preview_parser.add_argument("--json", action="store_true", help="JSON output")

    config_parser = subparsers.add_parser(
        "config", help="Read or write configuration values"
    )
    config_sub = config_parser.add_subparsers(dest="action", required=True)
    config_get = config_sub.add_parser("get", help="Read a configuration value")
    config_get.add_argument("key")
    config_set = config_sub.add_parser("set", help="Write a configuration value")
    config_set.add_argument("key")
    config_set.add_argument("value", nargs="?")

    completion_parser = subparsers.add_parser(
        "completion", help="Print shell completion script"
    )
    completion_parser.add_argument("shell", choices=["bash", "zsh"])

    args = parser.parse_args()

    if args.command == "start":
        cmd_start()
    elif args.command == "stop":
        cmd_stop()
    elif args.command == "status":
        cmd_status(args)
    elif args.command == "list":
        cmd_list()
    elif args.command == "history":
        cmd_history()
    elif args.command == "about":
        cmd_about()
    elif args.command == "notify":
        cmd_notify(args)
    elif args.command == "set":
        cmd_set(args)
    elif args.command == "clear-history":
        cmd_clear_history()
    elif args.command == "tray":
        cmd_tray(args)
    elif args.command == "tray-autostart":
        cmd_tray_autostart(args)
    elif args.command == "pause":
        cmd_pause()
    elif args.command == "resume":
        cmd_resume()
    elif args.command == "toggle":
        cmd_toggle()
    elif args.command == "doctor":
        cmd_doctor(args)
    elif args.command == "preview":
        cmd_preview(args)
    elif args.command == "config":
        cmd_config(args)
    elif args.command == "completion":
        cmd_completion(args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
