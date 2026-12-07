import fcntl
import json
import locale
import logging
import os
from contextlib import contextmanager
from typing import Any, Dict, Iterator, Optional

log = logging.getLogger("mint-dynamic-theme")

# ==================== CONSTANTS ====================
HOME = os.path.expanduser("~")
XDG_CONFIG_HOME = os.getenv("XDG_CONFIG_HOME", f"{HOME}/.config")
# MDT_CONFIG_DIR is mainly useful for tests and isolated environments.
CONFIG_DIR = os.getenv("MDT_CONFIG_DIR") or f"{XDG_CONFIG_HOME}/mint-dynamic-theme"

CONFIG_FILE = f"{CONFIG_DIR}/config.json"
THEMES_FILE = f"{CONFIG_DIR}/themes.json"

DEFAULT_COLOR_QUALITY = 300
DEFAULT_CACHE_SIZE = 32
MAX_LOG_SIZE = 10 * 1024 * 1024  # 10MB

DEFAULT_CONFIG: Dict[str, Any] = {
    "schema_version": 3,
    "notifications": True,
    "tray_autostart": False,
    "paused": False,
    "color_mode": "dominant",
    "theme_profile": "mint-y",
    "mode": "dark",
    "language": "",
    "schedule": {"light_start": "07:00", "dark_start": "19:00"},
    "apply": {"gtk": True, "icon": True, "desktop": True},
    "exclusions": [],
    "learn_overrides": True,
}


def _system_language_base() -> str:
    """Best-effort base system locale used by the config migration."""
    for var in ("LC_ALL", "LC_MESSAGES", "LANG", "LANGUAGE"):
        raw = os.getenv(var, "").strip()
        if not raw:
            continue
        for part in raw.split(":"):
            part = part.strip()
            if part:
                return (
                    part.split(".")[0].replace("-", "_").split("_")[0].lower()
                )
    try:
        detected = locale.getlocale()[0] or ""
    except Exception:
        detected = ""
    return detected.split(".")[0].replace("-", "_").split("_")[0].lower()


def _int_env(primary: str, legacy: str, default: int, minimum: int, maximum: int) -> int:
    """Reads an integer from an env var, with validation and a safe fallback."""
    raw = os.getenv(primary) or os.getenv(legacy) or str(default)
    try:
        value = int(raw)
    except (TypeError, ValueError):
        log.warning("Invalid value %r for %s; using %s", raw, primary, default)
        value = default
    return max(minimum, min(maximum, value))


def ensure_config_dir() -> None:
    """Creates the configuration directory on demand.

    This used to run at import time, which made tests and read-only imports
    create files in the user's home. It is now explicit and idempotent.
    """
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
    except OSError as e:
        log.error("Could not create config directory %s: %s", CONFIG_DIR, e)


@contextmanager
def file_lock(path: str, exclusive: bool = True) -> Iterator[None]:
    """Cross-process advisory lock next to a state file."""
    ensure_config_dir()
    lock_path = f"{path}.lock"
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


CONFIG_PATHS: Dict[str, Any] = {
    "config_dir": CONFIG_DIR,
    "config_file": CONFIG_FILE,
    "themes_file": THEMES_FILE,
    "color_quality": _int_env(
        "MDT_COLOR_QUALITY", "COLOR_QUALITY", DEFAULT_COLOR_QUALITY, 100, 1000
    ),
    "cache_size": _int_env("MDT_CACHE_SIZE", "CACHE_SIZE", DEFAULT_CACHE_SIZE, 1, 512),
    "log_file": f"{CONFIG_DIR}/errors.log",
    "pid_file": f"{CONFIG_DIR}/daemon.pid",
    "wall_file": f"{CONFIG_DIR}/wallpaper.json",
    "xfce_wallpaper_dir": f"{HOME}/.cache/xfce4/desktop",
}


class DynamicConfig:
    """
    Manages persistent configuration with automatic reload.
    Thread-safe for reads.
    """

    def __init__(self):
        import threading

        self.file = CONFIG_FILE
        self.mtime: float = 0
        self._lock = threading.RLock()
        self.data = dict(DEFAULT_CONFIG)
        self.load()

    def load(self) -> None:
        """Loads configuration from file if it has been modified"""
        with self._lock:
            ensure_config_dir()
            if not os.path.exists(self.file):
                self.save()
                return

            try:
                mtime = os.path.getmtime(self.file)
                if mtime <= self.mtime:
                    return

                loaded_data: Optional[Dict[str, Any]] = None
                with open(self.file, "r") as f:
                    content = f.read()
                    if not content.strip():
                        self.data = dict(DEFAULT_CONFIG)
                    else:
                        parsed = json.loads(content)
                        if not isinstance(parsed, dict):
                            log.error("Config file contains invalid data")
                            self.data = dict(DEFAULT_CONFIG)
                        else:
                            loaded_data = parsed
                            self.data = {**DEFAULT_CONFIG, **loaded_data}

                self.mtime = mtime
                if self._migrate(loaded_data):
                    self.save()

            except json.JSONDecodeError as e:
                log.error(f"Error parsing JSON in config: {e}")
                self.data = dict(DEFAULT_CONFIG)
            except OSError as e:
                log.error(f"Error reading config file: {e}")

    def _migrate(self, loaded: Optional[Dict[str, Any]] = None) -> bool:
        """Fills in new settings without discarding existing values."""
        changed = False
        version = 0
        if loaded is not None:
            raw_version = loaded.get("schema_version")
            version = raw_version if isinstance(raw_version, int) else 0
            if version < 3:
                changed = True
            if any(key not in loaded for key in DEFAULT_CONFIG):
                changed = True
        else:
            raw_version = self.data.get("schema_version")
            version = raw_version if isinstance(raw_version, int) else 0
            if version != 3:
                changed = True

        # 4.1.x could persist English when the settings window was opened on a
        # non-English system. Treat that as the old automatic default so the
        # UI follows the system locale again.
        if version < 3 and self.data.get("language") == "en":
            if _system_language_base() not in ("", "en"):
                self.data["language"] = ""
                changed = True

        self.data["schema_version"] = 3

        for key in ("schedule", "apply"):
            default = DEFAULT_CONFIG[key]
            current = self.data.get(key)
            if not isinstance(current, dict):
                self.data[key] = dict(default)
                changed = True
            else:
                merged = {**default, **current}
                if merged != current:
                    self.data[key] = merged
                    changed = True

        if not isinstance(self.data.get("exclusions"), list):
            self.data["exclusions"] = []
            changed = True

        return changed

    def save(self) -> None:
        """Saves the configuration to file"""
        with self._lock:
            try:
                ensure_config_dir()
                with file_lock(self.file):
                    # Write to a temporary file first (atomic write)
                    temp_file = f"{self.file}.tmp"
                    fd = os.open(
                        temp_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600
                    )
                    with os.fdopen(fd, "w") as f:
                        json.dump(self.data, f, indent=2)
                        f.flush()
                        os.fsync(f.fileno())

                    # Rename (atomic operation on UNIX)
                    os.replace(temp_file, self.file)
                    self.mtime = os.path.getmtime(self.file)

            except OSError as e:
                log.error(f"Error saving config: {e}")
            except Exception as e:
                log.error(f"Unexpected error saving config: {e}", exc_info=True)

    def reload(self) -> None:
        """Forces a reload from disk, bypassing the mtime shortcut."""
        with self._lock:
            self.mtime = 0
            self.load()

    def get_notifications(self) -> bool:
        """Gets the notification state."""
        with self._lock:
            self.load()
            return bool(self.data.get("notifications", True))

    def set_notifications(self, state: bool) -> None:
        """
        Sets the notification state.
        state: True to enable, False to disable
        """
        with self._lock:
            self.data["notifications"] = bool(state)
            self.save()

    def get_tray_autostart(self) -> bool:
        """Gets whether the tray icon should start automatically."""
        with self._lock:
            self.load()
            return bool(self.data.get("tray_autostart", False))

    def set_tray_autostart(self, state: bool) -> None:
        """Sets whether the tray icon should start automatically."""
        with self._lock:
            self.data["tray_autostart"] = bool(state)
            self.save()

    def get_paused(self) -> bool:
        """Gets whether the monitoring daemon is paused."""
        with self._lock:
            self.load()
            return bool(self.data.get("paused", False))

    def set_paused(self, state: bool) -> None:
        """Sets whether the monitoring daemon is paused."""
        with self._lock:
            self.data["paused"] = bool(state)
            self.save()

    def get_color_mode(self) -> str:
        """Returns ``dominant`` or ``vibrant``."""
        with self._lock:
            self.load()
            value = str(self.data.get("color_mode", "dominant")).lower()
            return value if value in ("dominant", "vibrant") else "dominant"

    def get_theme_profile(self) -> str:
        with self._lock:
            self.load()
            return str(self.data.get("theme_profile", "mint-y"))

    def get_mode(self) -> str:
        with self._lock:
            self.load()
            value = str(self.data.get("mode", "dark")).lower()
            return value if value in ("dark", "light", "auto", "schedule") else "dark"

    def get_schedule(self) -> dict:
        with self._lock:
            self.load()
            value = self.data.get("schedule")
            if not isinstance(value, dict):
                return dict(DEFAULT_CONFIG["schedule"])
            return {**DEFAULT_CONFIG["schedule"], **value}

    def get_apply(self) -> dict:
        with self._lock:
            self.load()
            value = self.data.get("apply")
            if not isinstance(value, dict):
                return dict(DEFAULT_CONFIG["apply"])
            return {**DEFAULT_CONFIG["apply"], **value}

    def get_exclusions(self) -> list:
        with self._lock:
            self.load()
            value = self.data.get("exclusions")
            return list(value) if isinstance(value, list) else []

    def get_learn_overrides(self) -> bool:
        with self._lock:
            self.load()
            return bool(self.data.get("learn_overrides", True))

    def get(self, key: str, default: Any = None) -> Any:
        """Returns an arbitrary configuration value."""
        with self._lock:
            self.load()
            return self.data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        """Sets an arbitrary configuration value and persists it."""
        with self._lock:
            self.data[key] = value
            self.save()


class ManualWallpaper:
    """
    Manages the persistent set of wallpaper->color associations.
    Only stores the wallpaper and the color (without timestamps).
    Thread-safe for reads/writes.
    """

    def __init__(self, max_entries: int = 256):
        self.file: str = str(CONFIG_PATHS["wall_file"])
        self.mtime: float = 0
        self.history: list = []
        self.max_entries = max_entries
        self._index: Dict[str, Optional[str]] = {}
        import threading

        self._lock = threading.RLock()
        self.load()

    @staticmethod
    def _normalize_path(path: Optional[str]) -> str:
        """Normalizes a wallpaper path for O(1) lookups."""
        if not path:
            return ""
        try:
            return os.path.normcase(os.path.realpath(os.path.expanduser(path)))
        except OSError:
            return path

    def _normalize_value(self, v):
        if isinstance(v, str) and v.lower() == "none":
            return None
        return v

    def _normalize_entry(self, wp, col) -> dict:
        wp = self._normalize_value(wp)
        col = self._normalize_value(col)
        return {"wallpaper": wp, "color": col}

    def _rebuild_index(self) -> None:
        self._index = {}
        for entry in self.history:
            wp = entry.get("wallpaper")
            if wp:
                self._index[self._normalize_path(wp)] = entry.get("color")

    def load(self) -> None:
        """Loads associations from file if it has been modified"""
        with self._lock:
            ensure_config_dir()
            if not os.path.exists(self.file):
                self.history = []
                self._index = {}
                self.save()
                return

            try:
                mtime = os.path.getmtime(self.file)
                if mtime <= self.mtime:
                    return

                with open(self.file, "r") as f:
                    content = f.read()
                    if not content.strip():
                        self.history = []
                        self._index = {}
                    else:
                        loaded = json.loads(content)
                        raw_entries = []

                        # Backward compatibility with different old formats
                        if isinstance(loaded, dict):
                            if "walls" in loaded:
                                walls = loaded["walls"]
                                raw_entries = (
                                    walls if isinstance(walls, list) else [walls]
                                )
                            elif "history" in loaded:
                                raw_entries = loaded["history"]
                            elif "wallpaper" in loaded:
                                raw_entries = [loaded]
                            else:
                                raw_entries = []
                        elif isinstance(loaded, list):
                            raw_entries = loaded

                        # Normalize and deduplicate keeping the last one
                        dedup_map: Dict[Any, Any] = {}
                        order: list = []
                        for item in raw_entries:
                            if isinstance(item, dict) and (
                                "wallpaper" in item or "color" in item
                            ):
                                wp = self._normalize_value(item.get("wallpaper"))
                                col = self._normalize_value(item.get("color"))
                                key = wp
                                if key in dedup_map:
                                    try:
                                        order.remove(key)
                                    except ValueError:
                                        pass
                                dedup_map[key] = col
                                order.append(key)

                        normalized = []
                        for k in order:
                            normalized.append(
                                {"wallpaper": k, "color": dedup_map.get(k)}
                            )

                        if len(normalized) > self.max_entries:
                            normalized = normalized[-self.max_entries :]

                        self.history = normalized
                        self._rebuild_index()

                self.mtime = mtime

            except (json.JSONDecodeError, OSError) as e:
                log.error(f"Error reading wall file: {e}")

    def save(self) -> None:
        """Saves the associations to file (atomic write)"""
        with self._lock:
            try:
                ensure_config_dir()
                with file_lock(self.file):
                    temp_file = f"{self.file}.tmp"
                    payload = {"walls": self.history}
                    fd = os.open(
                        temp_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600
                    )
                    with os.fdopen(fd, "w") as f:
                        json.dump(payload, f, indent=2)
                        f.flush()
                        os.fsync(f.fileno())

                    os.replace(temp_file, self.file)
                    try:
                        self.mtime = os.path.getmtime(self.file)
                    except OSError:
                        pass

            except OSError as e:
                log.error(f"Error saving wall file: {e}")

    def reload(self) -> None:
        """Forces a reload from disk, bypassing the mtime shortcut."""
        with self._lock:
            self.mtime = 0
            self.load()

    def get_current(self) -> dict:
        """Returns the most recent association"""
        with self._lock:
            self.load()
            if not self.history:
                return {"wallpaper": None, "color": None}
            last = self.history[-1]
            return {"wallpaper": last.get("wallpaper"), "color": last.get("color")}

    def get_history(self) -> list:
        with self._lock:
            self.load()
            return [dict(entry) for entry in self.history]

    def get_for_wallpaper(self, wallpaper: Optional[str]) -> Optional[str]:
        """Returns the manual color for a wallpaper, if any (O(1))."""
        with self._lock:
            self.load()
            return self._index.get(self._normalize_path(wallpaper))

    def add_wall(self, wallpaper: Optional[str], color: Optional[str]) -> None:
        """Adds or updates the wallpaper->color association"""
        with self._lock:
            self.load()
            entry = self._normalize_entry(wallpaper, color)

            if self.history:
                last = self.history[-1]
                if (
                    last.get("wallpaper") == entry["wallpaper"]
                    and last.get("color") == entry["color"]
                ):
                    return

            new_history = [
                e for e in self.history if e.get("wallpaper") != entry["wallpaper"]
            ]
            new_history.append(entry)

            if len(new_history) > self.max_entries:
                new_history = new_history[-self.max_entries :]

            self.history = new_history
            self._rebuild_index()
            self.save()

    def clear_history(self) -> None:
        with self._lock:
            self.history = []
            self._index = {}
            self.save()


# Global instances
CONFIG_MANAGER = DynamicConfig()
MANUAL_WALL = ManualWallpaper()
