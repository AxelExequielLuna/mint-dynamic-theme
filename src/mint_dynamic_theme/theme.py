import logging
import os
import subprocess
from functools import lru_cache
from typing import Dict, Iterable, Optional

from .config import CONFIG_MANAGER
from .i18n import _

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
    def get_themes_for_color(
        color_name: str, fallback: Optional[str] = "Green"
    ) -> Dict[str, str]:
        themes = THEME_MAPPING.get(color_name)
        if themes is not None:
            return dict(themes)

        if fallback and fallback in THEME_MAPPING:
            log.warning(
                "Unknown theme color %r; falling back to %s", color_name, fallback
            )
            return dict(THEME_MAPPING[fallback])

        log.warning("Unknown theme color %r and no fallback available", color_name)
        return {}

    @staticmethod
    def available_colors() -> list:
        return sorted(THEME_MAPPING)

    @staticmethod
    def apply_theme_set(
        desktop,
        color_name: str,
        kinds: Optional[Iterable[str]] = None,
        notify: bool = True,
    ) -> Dict[str, str]:
        """Applies the themes for a color and returns the applied mapping.

        ``kinds`` may restrict the operation to ``gtk``, ``icon`` and/or
        ``desktop``. Missing themes are skipped with a warning.
        """
        selected = set(kinds) if kinds else None
        themes = ThemeService.get_themes_for_color(color_name)
        applied: Dict[str, str] = {}

        for kind, name in themes.items():
            if selected is not None and kind not in selected:
                continue
            if not ThemeService.theme_exists(kind, name):
                log.warning("Theme %s for %s is not installed; skipping", name, kind)
                continue
            if desktop.apply_theme(kind, name):
                applied[kind] = name

        if applied and notify:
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
