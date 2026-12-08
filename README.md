# Mint Dynamic Theme Daemon (MDT)

A daemon that automatically changes your GTK, Icon, and Desktop theme based on your current wallpaper's dominant color.

## Features
- **Automatic Detection**: Extracts dominant color from current wallpaper.
- **Vibrant Palette (opt-in)**: `color_mode=vibrant` scores the palette by
  saturation and lightness while keeping `dominant` as the default.
- **Optimized**: Uses smart resizing to process 4K wallpapers instantly and a
  content-aware cache (`mtime` + size) that invalidates when an image changes.
- **Multi-DE Support**: Works on Cinnamon, MATE, and XFCE.
- **Manual Override**: Remember your preferred theme for specific wallpapers.
- **Learns Your Taste**: If you change the GTK/icon theme by hand, MDT can
  remember that wallpaper → color association (`learn_overrides`).
- **Profiles**: Built-in `mint-y`, `mint-x` and `mint-l` profiles plus user
  profiles via `themes.json` (custom GTK/icon/desktop names per color).
- **Light/Dark Modes**: `dark`, `light`, `auto` (follows the desktop preference)
  and `schedule` (configurable day/night hours).
- **Exclusions**: Skip color changes for wallpapers matching glob patterns.
- **Local Control Socket**: CLI, tray and daemon share state over a per-user
  Unix socket, with a safe direct fallback when the daemon is stopped.

## Installation

### Prerequisites
- Python 3.9+
- `colorthief` (automatically installed)
- `watchdog` (automatically installed)

### Recommended: install via the APT repository

The project ships a `.deb` package through public APT repositories hosted on
GitHub Pages. Pick the repo that matches your edition:

- **LMDE / Debian-based** → `axel-apt-debian`
  (`debian13` = LMDE 7 / Debian 13 `trixie`, `debian12` = LMDE 6 / Debian 12 `bookworm`).
- **Mint Ubuntu-based** → `axel-apt-ubuntu`
  (`ubuntu2404` = Mint 22.x / Ubuntu 24.04 `noble`, `ubuntu2204` = Mint 21.x / Ubuntu 22.04 `jammy`).

**Step by step:**

1. **Trust the signing key** (once):
   ```bash
   sudo install -d -m 0755 /etc/apt/keyrings
   curl -fsSL https://AxelExequielLuna.github.io/axel-apt-debian/key.gpg | sudo tee /etc/apt/keyrings/axel.gpg >/dev/null
   ```
2. **Add the repository.** LMDE / Debian-based (example: LMDE 7):
   ```bash
   echo "deb [signed-by=/etc/apt/keyrings/axel.gpg arch=amd64] https://AxelExequielLuna.github.io/axel-apt-debian debian13 main" | sudo tee /etc/apt/sources.list.d/axel.list
   ```
   - LMDE 6 → replace `debian13` with `debian12`.
   - Mint Ubuntu-based (Mint 22.x):
     ```bash
     echo "deb [signed-by=/etc/apt/keyrings/axel.gpg arch=amd64] https://AxelExequielLuna.github.io/axel-apt-ubuntu ubuntu2404 main" | sudo tee /etc/apt/sources.list.d/axel.list
     ```
     Mint 21.x → replace `ubuntu2404` with `ubuntu2204`.
3. **Install.**
   ```bash
   sudo apt update
   sudo apt install mint-dynamic-theme
   ```
4. **Daemon:** the package enables the user service automatically for every
   account (starts at the next login). To start it in your current session:
   ```bash
   systemctl --user start mdt
   mdt status          # should print "running"
   ```
5. **Tray icon:** starts automatically on your next login. To start it now:
   ```bash
   mdt tray
   ```
6. **Sanity check:** `mdt about` prints the installed version.

**Upgrade:** `sudo apt update && sudo apt install --only-upgrade mint-dynamic-theme`
(conﬁg in `~/.config/mint-dynamic-theme/` is preserved).

**Uninstall:** `sudo apt remove mint-dynamic-theme` keeps that conﬁg;
`sudo apt purge mint-dynamic-theme` deletes it.

### Alternative: install a `.deb` manually

Every release also uploads the prebuilt `.deb` files
(`mint-dynamic-theme_<ver>-1_<base>_all.deb`, one per base distribution) to the
[GitHub Releases](https://github.com/AxelExequielLuna/mint-dynamic-theme/releases)
page. They contain an isolated Python venv, the `/usr/bin/mdt` launcher, a
systemd user unit and the tray autostart. Install with:

```bash
sudo apt install ./mint-dynamic-theme_<ver>-1_<base>_all.deb
```

(`apt` resolves the GTK/XApp dependencies automatically; the package enables
the service for the next login, see steps 4–6 above.)
You can also build the `.deb` yourself — see *Build the .deb package* below.

### Alternative: install from source (pip)
1. Clone the repository:
   ```bash
   git clone <repo-url>
   cd MintAutoThemeDaemon
   ```

2. Install in user mode:
   If you have `pipx` installed (recommended for tools):
   ```bash
   pipx install .
   ```
   
   Or using standard pip (user level):
   ```bash
   pip3 install --user . --break-system-packages
   ```
   
   **To update the already installed version:**
   ```bash
   pip3 install --user --upgrade . --break-system-packages
   ```

   *Note: On recent Debian/Ubuntu/Mint versions, `--break-system-packages` is required to install outside a venv/apt, even for user installs. This is safe for user-level tools.*

3. Install Systemd Service (Optional but recommended for auto-start):
   The pip installer writes the unit automatically. To install it manually:
   ```bash
   mkdir -p ~/.config/systemd/user/
   sed 's|@MDT_EXEC@|%h/.local/bin/mdt start|' \
     packaging/files/mdt.service.in > ~/.config/systemd/user/mdt.service
   systemctl --user daemon-reload
   systemctl --user enable --now mdt.service
   ```

## Usage

Control the daemon using the `mdt` command:

- **Version**: `mdt --version` (prints the installed version)
- **Start**: `mdt start` (starts the daemon process)
- **Stop**: `mdt stop`
- **Status**: `mdt status [--json]`
- **Pause/Resume**: `mdt pause`, `mdt resume`, `mdt toggle`
- **List Themes**: `mdt list`
- **Manual Override**: `mdt set Red` (Forces 'Red' theme for current wallpaper and remembers it)
  - `mdt set Red --once` applies it without remembering the wallpaper.
  - `mdt set Red --gtk --icons` applies only the selected theme parts.
- **Preview**: `mdt preview [Color] [--json]` shows what would be applied.
- **Health Check**: `mdt doctor [--json]` verifies the environment and themes.
- **Configuration**: `mdt config get <key>` / `mdt config set <key> <value>`
- **History**: `mdt history` (lists the wallpaper→color associations in the history)
- **Notifications**: `mdt notify on|off`
- **Clear History**: `mdt clear-history`
- **About**: `mdt about`
- **Tray Icon**: `mdt tray` (native XApp tray icon; long-press/click opens the menu)
  - `mdt tray --test` starts it with demo data without saving settings.
  - `mdt tray --self-check` validates the tray headlessly before publishing.
  - The tray menu keeps the essentials; profile, mode, color extraction,
    language, notifications, autostart, schedule, exclusions and history live
    in **Settings…**.
- **Tray Autostart**: `mdt tray-autostart on|off`
- **Shell Completion**: `mdt completion bash|zsh`

> **Note:** `mdt start` runs the daemon in the **foreground** (blocking).
> The recommended deployment for auto-start is the systemd user service
> (see below). The tray icon (`mdt tray`) is an alternative way to run it.

## Configuration
Configuration is stored in `$XDG_CONFIG_HOME/mint-dynamic-theme/`
(i.e. `~/.config/mint-dynamic-theme/config.json` by default).
Logs are in the same directory at `errors.log`.
Set `MDT_LOG_LEVEL` (e.g. `DEBUG`, `INFO`) to change the log verbosity
(defaults to `ERROR`).

Read and write values with validation instead of editing JSON by hand:

```bash
mdt config get mode
mdt config set mode schedule
mdt config set color_mode vibrant
mdt config set theme_profile mint-y
mdt config set exclusions '["*/wallpapers/private/*", "login.jpg"]'
mdt config set schedule '{"light_start": "07:00", "dark_start": "19:00"}'
mdt config set apply '{"gtk": true, "icon": true, "desktop": true}'
mdt config set learn_overrides on
mdt config set language es
mdt config set language system   # follow the system locale again
```

Key reference:

| Key | Values | Default | Meaning |
|---|---|---|---|
| `notifications` | `true`/`false` | `true` | Desktop notifications. |
| `tray_autostart` | `true`/`false` | `false` (`.deb`: `true`) | Start the tray with the session. |
| `paused` | `true`/`false` | `false` | Stop monitoring wallpaper changes. |
| `color_mode` | `dominant`/`vibrant` | `dominant` | Color extraction strategy. |
| `theme_profile` | profile name | `mint-y` | Profile from `themes.json`. |
| `mode` | `dark`/`light`/`auto`/`schedule` | `dark` | Theme variant. |
| `language` | locale code (`en`, `es`, …) or `system` | system locale | UI language; `system` (empty) follows the locale. |
| `schedule` | `{light_start,dark_start}` | `07:00`/`19:00` | Used by `mode=schedule`. |
| `apply` | `{gtk,icon,desktop}` | all `true` | Theme parts to apply. |
| `exclusions` | list of glob patterns | `[]` | Wallpapers to ignore. |
| `learn_overrides` | `true`/`false` | `true` | Learn manual theme changes. |

Configuration is versioned (`schema_version: 3`). Existing 4.0.x/4.1.x files
are migrated in place without losing `notifications`, `tray_autostart` or
`paused`. If a 4.1.x file has `language: "en"` on a non-English system it is
treated as the old automatic default and cleared, so the UI follows the system
locale again.

### Theme profiles (`themes.json`)

Create `~/.config/mint-dynamic-theme/themes.json` to override theme names or
add profiles. The built-in `mint-y`, `mint-x` and `mint-l` profiles keep the
historical mappings, so a missing or invalid file never breaks the daemon. See
[`docs/guides/configuration.md`](docs/guides/configuration.md) for complete
examples, including light variants and user profiles.

### Scheduling, exclusions and learning

- `mode=auto` follows `org.gnome.desktop.interface color-scheme` when the
  desktop exposes it.
- `mode=schedule` sleeps until the next light/dark boundary and switches
  without blocking wallpaper monitoring. Scheduled ticks do not query the
  wallpaper unless the mode actually changed.
- `exclusions` accepts shell-style globs matched against the full path and the
  file name (for example `*/private/*` or `login.jpg`).
- When `learn_overrides=true`, changing the theme by hand records the current
  wallpaper → color association. MDT ignores the theme events it generated
  itself using a short grace window.

### IPC and status

When the daemon runs, the CLI and tray talk to it through
`$XDG_RUNTIME_DIR/mint-dynamic-theme/control.sock` (mode `0600`). If the socket
is unavailable everything keeps working in direct mode. `mdt status --json`
returns version, PID, wallpaper, current theme, mode, profile and pause state.

## Troubleshooting

- **Theme does not change on XFCE**: verify `xfconf-query -c xfce4-desktop -l`
  lists a `last-image` property and that `mdt doctor` reports `xfconf-query` as
  OK. The daemon also falls back to the XFCE cache directory.
- **Theme not installed**: `mdt doctor` lists missing themes. Install the
  matching `mint-y-*` theme or adjust your profile in `themes.json`.
- **Daemon not detected**: check `mdt status`, then
  `systemctl --user status mdt`. The unit uses `Restart=always`.
- **No notifications**: install `libnotify-bin` (`notify-send`) and confirm
  `mdt config get notifications` is `true`.
- **Tray missing**: `mdt tray` needs `gir1.2-xapp-1.0`; `mdt doctor` reports it
  as a warning when unavailable.
- **Config seems ignored**: `mdt config set` / `mdt config get` validate keys;
  an invalid `themes.json` is ignored with a warning in `errors.log`.
- **Reset everything**: stop the daemon, then move
  `~/.config/mint-dynamic-theme/` aside.

## Internationalization (i18n)

The tray menu and desktop notifications are translatable. The UI source strings
are English; translations live as JSON catalogs under
`src/mint_dynamic_theme/locales/<lang>/messages.json`.

The active language is resolved from (in order of precedence):

1. The `MDT_LANG` environment variable (e.g. `MDT_LANG=es`).
2. The language saved in `config.json` (an explicit user choice).
3. The `LC_ALL` / `LC_MESSAGES` / `LANG` / `LANGUAGE` system locale.
4. English as the fallback.

New installations leave `language` empty, so the UI follows the system locale
from the first run instead of defaulting to English.

To add a new language, copy `src/mint_dynamic_theme/locales/es/messages.json` to
`locales/<lang>/messages.json` and translate each value. Please also include a
`messages.json` for the base language (e.g. `fr`) if the regional variant
(e.g. `fr_CA`) is not provided.

### Keeping catalogs in sync (adding UI strings)

The `scripts/i18n_tools.py` helper keeps the catalogs in sync with the `_("...")`
strings used in the code. When you add a new UI string, run:

```bash
python3 scripts/i18n_tools.py update
```

This scans the package for `_("...")` / `translate("...")` calls, adds any new
key to every catalog (using the English source string as a safe placeholder so
the UI still works), removes stale keys and sorts the files. Existing
translations are never overwritten — translate only the new values. The
source-language catalog (`en`) is left untouched as it mirrors the code.

To detect drift (for example in CI), run the verification:

```bash
python3 scripts/i18n_tools.py check        # report only
python3 scripts/i18n_tools.py check --strict   # exit non-zero on any issue
```

Useful flags: `update --lang es` (one catalog), `update --all` (also populate
the `en` catalog), `update --no-remove` (keep orphan keys).

## Development
To run from source without installing (uses `src/` layout, so install the
package in editable mode once):
```bash
pip install -e .            # links src/mint_dynamic_theme into site-packages
python3 -m mint_dynamic_theme.cli start
```
Alternatively, without installing, put `src` on the import path:
```bash
PYTHONPATH=src python3 -m mint_dynamic_theme.cli start
```

### Build the .deb package
Requires Docker (`podman` can be adapted). From the repo root:
```bash
python3 scripts/build/build_deb.py                              # build every out-of-date target
python3 scripts/build/build_deb.py --targets debian:13 --force  # rebuild one target
python3 scripts/build/build_deb.py --check                      # show what would be rebuilt
```
The version is read from `src/mint_dynamic_theme/__init__.py`. On a version bump
the script regenerates `requirements.lock`, `packaging/debian/changelog`, the
`.deb` for every target and `dist/deb/SHA256SUMS-<ver>.txt`. Artifacts land in
`dist/deb/` (ignored by git).

**Packaging limitation:** the package still declares `Architecture: all`
because the release assets are published per distribution base and consumed by
matching repositories. The bundled venv includes compiled dependencies
(Pillow), so always install the asset built for your base (`ubuntu-24.04`,
`ubuntu-22.04`, `debian-12`, `debian-13`) instead of copying one across
distributions. A future release may switch to `Architecture: amd64` and rebuild
the asset naming accordingly.

## License

Mint Dynamic Theme is free software released under the **GNU Affero General
Public License v3.0 or later (AGPL-3.0-or-later)**. See [`LICENSE`](LICENSE)
for the full text.

## Acknowledgements

This project was developed with the assistance of LLM-based coding agents. AI-generated code was reviewed, tested, modified, and integrated by a human.
