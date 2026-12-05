# Testing Instructions

Since the environment is managed externally and we are avoiding `venv` for the final install, you can run tests using the built-in `unittest` framework directly from the source directory.

## Prerequisite
Ensure dependencies are installed:
```bash
pip3 install colorthief watchdog Pillow --break-system-packages
# OR if you prefer to test without installing to system:
# pip3 install --user colorthief watchdog Pillow
```

## Running Unit Tests
Run the following command from the project root:

```bash
python3 -m unittest discover tests
```

Expected Output:
```
................................................................
----------------------------------------------------------------------
Ran N tests

OK
```

Test suites:
- `test_config.py` — `ManualWallpaper`, `DynamicConfig`
- `test_core.py` — `ColorService`, `ThemeService`, Cinnamon/XFCE apply
- `test_core_extra.py` — content-aware cache, theme lookup roots, manual
  wallpaper index, env clamping
- `test_daemon.py` — Desktop detection, daemon `_process` (apply, pause, manual
  override, same-wallpaper)
- `test_desktop.py` — `GSettingsDesktop` wallpaper/apply/monitor
- `test_xfce.py` — `xfconf` wallpaper/monitor parsing and daemon supervision
- `test_ipc.py` — Unix socket roundtrip, fallback and daemon commands
- `test_cli.py` — subcommand parsing, `status --json`, `doctor`, `preview`,
  `config`, `completion`
- `test_profiles.py` — profile resolution, light/dark variants, scheduling,
  exclusions, config migration and vibrant palette
- `test_learning_tray.py` — manual override learning, grace window, tray status
  helpers and XFCE theme monitor
- `test_utils.py` — PID file manager, daemon status detection

## Static checks

```bash
ruff check .
mypy src/mint_dynamic_theme
python3 scripts/i18n_tools.py check --strict
python3 scripts/build/build_deb.py --check
```

CI runs the same steps on Python 3.10–3.13; mypy is blocking since 4.1.0.

## i18n verification

The translation catalogs can drift from the `_("...")` strings in the code.
Run the check to make sure they are in sync (add `--strict` to fail with a
non-zero exit code, useful for CI):

```bash
python3 scripts/i18n_tools.py check --strict
```

When you add a new UI string, resync the catalogs:

```bash
python3 scripts/i18n_tools.py update
```

## Manual Verification Steps
> The package uses the `src/` layout. To run the CLI manually without
> installing, export the source path first:
> ```bash
> export PYTHONPATH=src
> ```

1.  **Start Daemon**:
    ```bash
    python3 -m mint_dynamic_theme.cli start
    ```
2.  **Change Wallpaper**: Change your desktop wallpaper to a distinctly red image.
3.  **Verify**: Check if your theme changes to Red.
4.  **CLI Check**:
    ```bash
    python3 -m mint_dynamic_theme.cli --version
    python3 -m mint_dynamic_theme.cli history
    python3 -m mint_dynamic_theme.cli status --json
    python3 -m mint_dynamic_theme.cli doctor
    python3 -m mint_dynamic_theme.cli preview --json
    python3 -m mint_dynamic_theme.cli config get paused
    python3 -m mint_dynamic_theme.cli about
    ```
5.  **Profiles and modes**:
    ```bash
    python3 -m mint_dynamic_theme.cli config set theme_profile mint-y
    python3 -m mint_dynamic_theme.cli config set mode light
    python3 -m mint_dynamic_theme.cli preview --json   # light variants
    python3 -m mint_dynamic_theme.cli config set mode dark
    python3 -m mint_dynamic_theme.cli config set mode schedule
    python3 -m mint_dynamic_theme.cli config set schedule '{"light_start":"07:00","dark_start":"19:00"}'
    ```
6.  **Exclusions and learning**:
    ```bash
    python3 -m mint_dynamic_theme.cli config set exclusions '["*/private/*"]'
    python3 -m mint_dynamic_theme.cli config set learn_overrides on
    ```
    Change the GTK theme manually while the wallpaper stays the same and confirm
    the daemon logs a learned association (`mdt history`).
7.  **IPC path**:
    Start the daemon (`python3 -m mint_dynamic_theme.cli start`), then in
    another terminal run `status --json`, `pause`, `toggle` and `set Red`: they
    must use the socket. Stop the daemon and repeat; the direct fallback must
    still work.

