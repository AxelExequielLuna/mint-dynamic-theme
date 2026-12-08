# Configuration guide

Mint Dynamic Theme (MDT) stores its state in
`$XDG_CONFIG_HOME/mint-dynamic-theme/` (`~/.config/mint-dynamic-theme/` by
default):

| File | Purpose |
|---|---|
| `config.json` | Persistent settings, versioned with `schema_version: 3`. |
| `themes.json` | Optional user theme profiles. |
| `wallpaper.json` | Learned/manual wallpaper → color associations. |
| `errors.log` | Log file (`MDT_LOG_LEVEL` controls verbosity). |

Prefer `mdt config set` for `config.json`; values are validated and the running
daemon is reloaded through the IPC socket. `themes.json` is read directly and
watched by modification time.

## `themes.json` schema

```json
{
  "version": 1,
  "default_profile": "mint-y",
  "profiles": {
    "mint-y": {
      "name": "Mint-Y",
      "colors": {
        "Red": {
          "dark":  { "gtk": "Mint-Y-Dark-Red", "icon": "Mint-Y-Red", "desktop": "Mint-Y-Dark-Red" },
          "light": { "gtk": "Mint-Y-Red",      "icon": "Mint-Y-Red", "desktop": "Mint-Y-Red" }
        }
      }
    }
  }
}
```

- `default_profile` must exist in `profiles`; otherwise the built-in profile is
  used.
- Every color variant may include `gtk`, `icon` and `desktop`. Missing keys are
  skipped instead of aborting the whole change.
- A color missing from a profile falls back to `Green` when available.
- Invalid JSON, a non-object root or malformed profiles are ignored with a
  warning; MDT keeps running with the built-in `mint-y` data.
- Any profile you define is merged on top of the built-in profile names, so you
  only need to list the values you want to change.

### Built-in profiles

| Profile | GTK/desktop theme family | Notes |
|---|---|---|
| `mint-y` | `Mint-Y-*` | Historical default; full light/dark mappings. |
| `mint-x` | `Mint-X-*` | Classic Mint theme; it has no dark variants, so both modes use the light names. |
| `mint-l` | `Mint-L-*` | Uses `Mint-L-Dark-*` in dark mode and `Mint-L-*` in light mode. |

Colors that do not exist under the `Mint-X`/`Mint-L` names are mapped to the
closest available variant (`Cyan`→`Teal`, `Navy`→`Blue`, `Yellow`→`Sand` for
themes) and the icon theme is selected independently when needed.

### Example: custom profile

```json
{
  "version": 1,
  "default_profile": "my-mint",
  "profiles": {
    "my-mint": {
      "name": "My Mint",
      "colors": {
        "Blue": {
          "dark":  { "gtk": "Mint-Y-Dark-Blue", "icon": "Mint-Y-Blue", "desktop": "Mint-Y-Dark-Blue" },
          "light": { "gtk": "Mint-Y-Blue",      "icon": "Mint-Y-Blue", "desktop": "Mint-Y-Blue" }
        },
        "Green": {
          "dark":  { "gtk": "Mint-Y-Dark", "icon": "Mint-Y", "desktop": "Mint-Y-Dark" },
          "light": { "gtk": "Mint-Y",      "icon": "Mint-Y", "desktop": "Mint-Y" }
        }
      }
    }
  }
}
```

Activate it with:

```bash
mdt config set theme_profile my-mint
mdt preview --json
```

### Example: override one color in `mint-y`

Because profiles are merged by name, this keeps every built-in color and only
changes `Orange`:

```json
{
  "profiles": {
    "mint-y": {
      "colors": {
        "Orange": {
          "dark":  { "gtk": "Mint-Y-Dark-Orange", "icon": "Mint-Y-Orange", "desktop": "Mint-Y-Dark-Orange" },
          "light": { "gtk": "Mint-Y-Orange",      "icon": "Mint-Y-Orange", "desktop": "Mint-Y-Orange" }
        }
      }
    }
  }
}
```

## Light/dark and scheduling

```bash
mdt config set mode light       # always light
mdt config set mode dark        # always dark (default)
mdt config set mode auto        # follow the desktop color-scheme
mdt config set mode schedule    # use the schedule below
mdt config set schedule '{"light_start": "07:00", "dark_start": "19:00"}'
```

`schedule` uses `HH:MM` 24-hour times. The light interval runs from
`light_start` to `dark_start`; the dark interval covers the rest, including the
wrap around midnight. The daemon sleeps until the next boundary, rechecking at
least every five minutes to survive suspend/resume, and also reevaluates on
startup and whenever the wallpaper changes. Scheduled ticks do not query the
wallpaper unless the mode actually changed.

## Color extraction

```bash
mdt config set color_mode dominant   # default, maximum compatibility
mdt config set color_mode vibrant    # pick the most saturated palette entry
```

`vibrant` scores palette entries by saturation and closeness to mid lightness,
then falls back to the dominant color when nothing suitable is found.
`mdt preview --json` shows the RGB value used.

## Exclusions

```bash
mdt config set exclusions '["*/wallpapers/private/*", "login.jpg"]'
```

Patterns are matched against the full path and the file name with shell-style
globs. Excluded wallpapers are not read for color and do not update the learned
associations.

## Managing associations

```bash
mdt set Red                 # force red and remember this wallpaper
mdt set Red --once          # force red without remembering
mdt set Blue --gtk --icons  # only GTK and icon themes
mdt history                 # list stored associations
mdt clear-history           # remove them all
mdt config set learn_overrides off   # stop learning manual changes
```

## Language

```bash
mdt config set language es
mdt config set language en
mdt config set language system   # follow the system locale
```

The language is persisted in `config.json` and used by the CLI, tray and
notifications. On a fresh install `language` is empty, which means the UI
follows the system locale (`LANG` / `LC_ALL` / `LC_MESSAGES` / `LANGUAGE`)
instead of defaulting to English. The tray **Settings…** window exposes the
same choice as **System default** and changes the running tray immediately.
`MDT_LANG` still overrides both for one-off runs.

## Environment variables

| Variable | Effect |
|---|---|
| `MDT_CONFIG_DIR` | Use an alternate config directory (tests/portable setups). |
| `MDT_LANG` | UI language (`en`, `es`, …). |
| `MDT_LOG_LEVEL` | Log level (`DEBUG`, `INFO`, `WARNING`, `ERROR`). |
| `MDT_COLOR_QUALITY` | Maximum resize dimension for color extraction (100–1000). |
| `MDT_CACHE_SIZE` | Color cache entries (1–512). |

## Inspecting the daemon

```bash
mdt status --json
mdt doctor --json
mdt preview --json
```

`mdt status --json` exposes `version`, `pid`, `running`, `paused`, `wallpaper`,
`theme`, `mode`, `color_mode`, `profile`, `desktop` and `socket`.
