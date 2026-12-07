import json
import logging
import os
import subprocess
from functools import lru_cache
from typing import Dict, Iterable, List, Optional

from .config import CONFIG_MANAGER, CONFIG_PATHS
from .i18n import _
from .schedule import resolve_mode

log = logging.getLogger("mint-dynamic-theme")

THEME_MAPPING = {
    "Green": {"gtk": "Mint-Y-Dark", "icon": "Mint-Y", "desktop": "Mint-Y-Dark"},
    "Aqua": {"gtk": "Mint-Y-Dark-Aqua", "icon": "Mint-Y-Aqua", "desktop": "Mint-Y-Dark-Aqua"},
    "Blue": {"gtk": "Mint-Y-Dark-Blue", "icon": "Mint-Y-Blue", "desktop": "Mint-Y-Dark-Blue"},
    "Brown": {"gtk": "Mint-Y-Dark-Brown", "icon": "Mint-Y-Brown", "desktop": "Mint-Y-Dark-Brown"},
    "Grey": {"gtk": "Mint-Y-Dark-Grey", "icon": "Mint-Y-Grey", "desktop": "Mint-Y-Dark-Grey"},
    "Orange": {"gtk": "Mint-Y-Dark-Orange", "icon": "Mint-Y-Orange", "desktop": "Mint-Y-Dark-Orange"},
    "Pink": {"gtk": "Mint-Y-Dark-Pink", "icon": "Mint-Y-Pink", "desktop": "Mint-Y-Dark-Pink"},
    "Purple": {"gtk": "Mint-Y-Dark-Purple", "icon": "Mint-Y-Purple", "desktop": "Mint-Y-Dark-Purple"},
    "Red": {"gtk": "Mint-Y-Dark-Red", "icon": "Mint-Y-Red", "desktop": "Mint-Y-Dark-Red"},
    "Sand": {"gtk": "Mint-Y-Dark-Sand", "icon": "Mint-Y-Sand", "desktop": "Mint-Y-Dark-Sand"},
    "Teal": {"gtk": "Mint-Y-Dark-Teal", "icon": "Mint-Y-Teal", "desktop": "Mint-Y-Dark-Teal"},
    "Cyan": {"gtk": "Mint-Y-Dark-Teal", "icon": "Mint-Y-Cyan", "desktop": "Mint-Y-Dark-Teal"},
    "Navy": {"gtk": "Mint-Y-Dark-Teal", "icon": "Mint-Y-Navy", "desktop": "Mint-Y-Dark-Teal"},
    "Yellow": {"gtk": "Mint-Y-Dark-Sand", "icon": "Mint-Y-Sand", "desktop": "Mint-Y-Dark-Sand"},
}


def _light_variant(name: str) -> str:
    return name.replace("-Dark", "", 1)


def _theme_color_suffix(color: str) -> str:
    """Colour names that Mint-X/Mint-L do not ship as standalone themes."""
    return {"Cyan": "Teal", "Navy": "Blue", "Yellow": "Sand"}.get(color, color)


def _icon_color_suffix(color: str) -> str:
    """Mint-X/Mint-L icons exist for Yellow, but not for Cyan/Navy."""
    return {"Cyan": "Teal", "Navy": "Blue"}.get(color, color)


def _mint_x_names(color: str) -> Dict[str, str]:
    suffix = _theme_color_suffix(color)
    icon_suffix = _icon_color_suffix(color)
    if color == "Green":
        return {"gtk": "Mint-X", "icon": "Mint-X", "desktop": "Mint-X"}
    return {
        "gtk": f"Mint-X-{suffix}",
        "icon": f"Mint-X-{icon_suffix}",
        "desktop": f"Mint-X-{suffix}",
    }


def _mint_l_names(color: str, dark: bool) -> Dict[str, str]:
    suffix = _theme_color_suffix(color)
    icon_suffix = _icon_color_suffix(color)
    prefix = "Mint-L-Dark" if dark else "Mint-L"
    if color == "Green":
        return {"gtk": prefix, "icon": "Mint-L", "desktop": prefix}
    return {
        "gtk": f"{prefix}-{suffix}",
        "icon": f"Mint-L-{icon_suffix}",
        "desktop": f"{prefix}-{suffix}",
    }


def _default_profiles() -> dict:
    colors = {}
    for color, dark_names in THEME_MAPPING.items():
        light_names = {
            "gtk": _light_variant(dark_names["gtk"]),
            "icon": dark_names["icon"],
            "desktop": _light_variant(dark_names["desktop"]),
        }
        colors[color] = {"dark": dict(dark_names), "light": light_names}

    mint_x = {
        color: {"dark": _mint_x_names(color), "light": _mint_x_names(color)}
        for color in THEME_MAPPING
    }
    mint_l = {
        color: {
            "dark": _mint_l_names(color, dark=True),
            "light": _mint_l_names(color, dark=False),
        }
        for color in THEME_MAPPING
    }
    return {
        "version": 1,
        "default_profile": "mint-y",
        "profiles": {
            "mint-y": {
                "name": "Mint-Y",
                "colors": colors,
            },
            "mint-x": {
                "name": "Mint-X",
                "colors": mint_x,
            },
            "mint-l": {
                "name": "Mint-L",
                "colors": mint_l,
            },
        },
    }


class ThemeResolver:
    """Resolves ``(color, profile, mode)`` to concrete theme names.

    The built-in Mint-Y profile keeps the historical behaviour. A user file at
    ``~/.config/mint-dynamic-theme/themes.json`` may add profiles or override
    the default one.
    """

    def __init__(self, path: Optional[str] = None):
        self.path = path or str(CONFIG_PATHS["themes_file"])
        self._mtime: float = 0
        self._data: Optional[dict] = None

    def _default(self) -> dict:
        return _default_profiles()

    def load(self) -> dict:
        try:
            mtime = os.path.getmtime(self.path)
        except OSError:
            mtime = 0

        if self._data is not None and mtime and mtime <= self._mtime:
            return self._data

        data = self._default()
        if mtime:
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    user = json.load(f)
                if not isinstance(user, dict):
                    raise ValueError("themes.json must contain an object")
                profiles = user.get("profiles")
                if isinstance(profiles, dict):
                    for name, profile in profiles.items():
                        if (
                            isinstance(name, str)
                            and isinstance(profile, dict)
                            and isinstance(profile.get("colors"), dict)
                        ):
                            data["profiles"][name] = profile
                default = user.get("default_profile")
                if isinstance(default, str) and default in data["profiles"]:
                    data["default_profile"] = default
            except (OSError, ValueError, json.JSONDecodeError) as e:
                log.warning("Invalid themes.json (%s); using built-in profiles", e)

        self._mtime = mtime
        self._data = data
        return data

    def profiles(self) -> List[str]:
        return sorted(self.load()["profiles"])

    def default_profile(self) -> str:
        return self.load().get("default_profile", "mint-y")

    def resolve(
        self,
        color: str,
        profile: Optional[str] = None,
        mode: str = "dark",
        fallback: Optional[str] = "Green",
    ) -> Dict[str, str]:
        data = self.load()
        profile_name = profile or data.get("default_profile", "mint-y")
        profile_data = data["profiles"].get(profile_name)
        if not isinstance(profile_data, dict):
            log.warning("Unknown theme profile %r; using default", profile_name)
            profile_name = data.get("default_profile", "mint-y")
            profile_data = data["profiles"].get(profile_name, {})

        colors = profile_data.get("colors", {})
        entry = colors.get(color)
        if entry is None and fallback:
            log.warning(
                "Color %r is not defined in profile %s; using %s",
                color,
                profile_name,
                fallback,
            )
            entry = colors.get(fallback)

        if not isinstance(entry, dict):
            return {}

        variant = entry.get(mode)
        if not isinstance(variant, dict):
            variant = entry.get("dark") or entry.get("light")
        if not isinstance(variant, dict):
            return {}

        return {
            kind: str(variant[kind])
            for kind in ("gtk", "icon", "desktop")
            if isinstance(variant.get(kind), str)
        }

    def color_for_theme(
        self,
        theme_name: str,
        profile: Optional[str] = None,
        mode: Optional[str] = None,
    ) -> Optional[str]:
        data = self.load()
        profile_name = profile or data.get("default_profile", "mint-y")
        profile_data = data["profiles"].get(profile_name, {})
        colors = profile_data.get("colors", {})
        target = theme_name.lower()
        for color, entry in colors.items():
            if not isinstance(entry, dict):
                continue
            variants = [entry.get(mode)] if mode else []
            variants.extend([entry.get("dark"), entry.get("light")])
            for variant in variants:
                if isinstance(variant, dict):
                    for name in variant.values():
                        if isinstance(name, str) and name.lower() == target:
                            return color
        return None


THEME_RESOLVER = ThemeResolver()


def _theme_roots(theme_type: str) -> list:
    """Returns every directory where a theme of this type may live."""
    share_name = "icons" if theme_type == "icon" else "themes"
    legacy_name = ".icons" if theme_type == "icon" else ".themes"

    roots = []
    data_home = os.getenv("XDG_DATA_HOME", os.path.expanduser("~/.local/share"))
    roots.append(os.path.join(data_home, share_name))
    roots.append(os.path.expanduser(f"~/{legacy_name}"))

    data_dirs = os.getenv("XDG_DATA_DIRS", "/usr/local/share:/usr/share")
    for base in data_dirs.split(":"):
        if base:
            roots.append(os.path.join(base, share_name))

    # Preserve order while removing duplicates.
    seen = set()
    unique = []
    for root in roots:
        if root not in seen:
            seen.add(root)
            unique.append(root)
    return unique


class ThemeService:
    @staticmethod
    @lru_cache(maxsize=128)
    def theme_exists(theme_type: str, theme_name: str) -> bool:
        if not theme_name or os.path.basename(theme_name) != theme_name:
            return False
        return any(
            os.path.isdir(os.path.join(root, theme_name))
            for root in _theme_roots(theme_type)
        )

    @staticmethod
    def clear_cache() -> None:
        """Forget cached theme lookups, e.g. after installing a new theme."""
        ThemeService.theme_exists.cache_clear()

    @staticmethod
    def get_themes_for_color(
        color_name: str,
        profile: Optional[str] = None,
        mode: Optional[str] = None,
        fallback: Optional[str] = "Green",
    ) -> Dict[str, str]:
        resolved_mode = mode or str(CONFIG_MANAGER.get("mode", "dark"))
        if resolved_mode not in ("dark", "light"):
            try:
                resolved_mode = resolve_mode(
                    CONFIG_MANAGER.get_mode(), CONFIG_MANAGER.get_schedule()
                )
            except Exception:
                resolved_mode = "dark"
        return THEME_RESOLVER.resolve(
            color_name, profile=profile, mode=resolved_mode, fallback=fallback
        )

    @staticmethod
    def available_colors(profile: Optional[str] = None) -> list:
        data = THEME_RESOLVER.load()
        profile_name = profile or data.get("default_profile", "mint-y")
        profile_data = data["profiles"].get(profile_name, {})
        colors = profile_data.get("colors", {})
        return sorted(colors or THEME_MAPPING.keys())

    @staticmethod
    def available_profiles() -> list:
        return THEME_RESOLVER.profiles()

    @staticmethod
    def color_for_theme(
        theme_name: str, profile: Optional[str] = None, mode: Optional[str] = None
    ) -> Optional[str]:
        return THEME_RESOLVER.color_for_theme(theme_name, profile=profile, mode=mode)

    @staticmethod
    def apply_theme_set(
        desktop,
        color_name: str,
        kinds: Optional[Iterable[str]] = None,
        notify: bool = True,
        profile: Optional[str] = None,
        mode: Optional[str] = None,
    ) -> Dict[str, str]:
        """Applies the themes for a color and returns the applied mapping.

        ``kinds`` may restrict the operation to ``gtk``, ``icon`` and/or
        ``desktop``. Missing themes are skipped with a warning.
        """
        selected = set(kinds) if kinds is not None else None
        themes = ThemeService.get_themes_for_color(
            color_name, profile=profile, mode=mode
        )
        applied: Dict[str, str] = {}
        changed = False

        for kind, name in themes.items():
            if selected is not None and kind not in selected:
                continue
            if not ThemeService.theme_exists(kind, name):
                log.warning("Theme %s for %s is not installed; skipping", name, kind)
                continue

            # Avoid writing to dconf/xfconf when the desktop already uses the
            # target theme. Re-applying the same values is the main source of
            # unnecessary writes during reloads and startup.
            try:
                current = desktop.get_theme(kind)
            except Exception:
                current = None
            if current == name:
                applied[kind] = name
                continue

            if desktop.apply_theme(kind, name):
                applied[kind] = name
                changed = True

        # Only notify when something was actually applied; a no-op reload
        # should be silent.
        if changed and notify:
            ThemeService.notify_change(color_name)

        return applied

    @staticmethod
    def notify_change(color: str):
        if CONFIG_MANAGER.get_notifications():
            try:
                subprocess.run(
                    ["notify-send", _("Dynamic Theme"), _("Theme applied: {color}").format(color=color)],
                    check=False,
                    timeout=5,
                    capture_output=True,
                )
            except Exception as e:
                log.error(f"Error sending notification: {e}")
