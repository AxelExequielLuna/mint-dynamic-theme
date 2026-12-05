from . import __version__

APP_INFO = {
    "app": "Mint Dynamic Theme",
    "version": __version__,
    "author": "Axel Luna",
    "description": (
        "Dynamic theme switcher for Linux Mint "
        "(Cinnamon, MATE, XFCE) based on wallpaper color."
    ),
    "commands": [
        "start",
        "stop",
        "status",
        "list",
        "set",
        "history",
        "about",
        "notify",
        "clear-history",
        "tray",
        "tray-autostart",
        "pause",
        "resume",
        "toggle",
        "doctor",
        "preview",
        "config",
        "completion",
    ],
    "license": "AGPL-3.0-or-later",
    "homepage": "https://github.com/AxelExequielLuna/mint-dynamic-theme",
    "python_requires": ">=3.9",
}
