# Mint Dynamic Theme Daemon (MDT)

A daemon that automatically changes your GTK, Icon, and Desktop theme based on your current wallpaper's dominant color.

## Features
- **Automatic Detection**: Extracts dominant color from current wallpaper.
- **Optimized**: Uses smart resizing to process 4K wallpapers instantly.
- **Multi-DE Support**: Works on Cinnamon, MATE, and XFCE.
- **Manual Override**: Remember your preferred theme for specific wallpapers.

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
   ```bash
   mkdir -p ~/.config/systemd/user/
   cp packaging/files/mdt.service ~/.config/systemd/user/
   # Ensure the ExecStart path in mdt.service points to valid `mdt` executable
   # usually ~/.local/bin/mdt
   nano ~/.config/systemd/user/mdt.service 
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
- **Tray Icon**: `mdt tray` (native XApp tray icon)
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

## Internationalization (i18n)

The tray menu and desktop notifications are translatable. The UI source strings
are English; translations live as JSON catalogs under
`src/mint_dynamic_theme/locales/<lang>/messages.json`.

The active language is resolved from (in order of precedence):

1. The `MDT_LANG` environment variable (e.g. `MDT_LANG=es`).
2. The `LC_ALL` / `LC_MESSAGES` / `LANG` locale variables.
3. English as the fallback.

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

## License

Mint Dynamic Theme is free software released under the **GNU Affero General
Public License v3.0 or later (AGPL-3.0-or-later)**. See [`LICENSE`](LICENSE)
for the full text.

## Acknowledgements

This project was developed with the assistance of LLM-based coding agents. AI-generated code was reviewed, tested, modified, and integrated by a human.
