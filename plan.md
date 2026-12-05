# Plan de implementación — Mint Dynamic Theme 4.1.0

**Fecha:** 2026-12-05
**Rama base:** `master` (v4.0.5)
**Rama de trabajo:** `feat/4.1.0`
**Versión objetivo:** `4.1.0`
**Alcance:** aplicar el análisis completo de mejoras y nuevas funciones, excluyendo
adaptadores para escritorios que no sean los oficiales de Linux Mint.

**Fuera de alcance (explícito):** GNOME, Budgie, KDE/Plasma, Wayland genérico y
cualquier otro escritorio. Solo se mantienen Cinnamon, MATE y XFCE, que son los
que Linux Mint soporta oficialmente. Si Mint incorpora otro escritorio oficial,
se reevaluará en una versión futura.

---

## Convenciones del plan

- **Un commit por etapa**, con mensaje Conventional Commits.
- Se trabaja en `feat/4.1.0` para no dejar `master` en estados intermedios.
- Antes de cada commit: `python3 -m unittest discover tests` + i18n check.
- No se commitean artefactos (`dist/`, `__pycache__/`, `*.egg-info/`, `.venv/`).
- Cada etapa debe dejar el proyecto funcional y testeable.
- Al final: merge a `master`, tag `v4.1.0` y push del tag para disparar
  `.github/workflows/release-publish.yml` (build de `.deb` + publicación APT).

---

## Etapa 1 — Calidad, CI y coherencia de metadatos

**Objetivo:** dejar una red de seguridad automática antes de tocar lógica.

### Tareas

1. Crear `.github/workflows/ci.yml`:
   - Disparadores: `push` a `master`/`feat/**` y `pull_request`.
   - Matriz Python: 3.10, 3.11, 3.12, 3.13 (Ubuntu 22.04 ya trae 3.10).
   - Pasos: checkout, setup-python, instalar `requirements.lock`, `ruff`,
     `mypy`; ejecutar tests, `i18n_tools.py check --strict`, `ruff check` y
     `mypy`.
   - `mypy` puede empezar como `continue-on-error: true`; se vuelve bloqueante
     en la Etapa 8.
2. Añadir `pyproject.toml` solo con configuración de herramientas
   (`[tool.ruff]`, `[tool.mypy]`); no mover el empaquetado a `pyproject` en
   esta versión.
3. Fijar `python_requires=">=3.9"` en `setup.py` (Pillow 11.1 lo exige) y
   actualizar el README (hoy dice Python 3.6+).
4. Resolver la incoherencia de licencia:
   - `packaging/debian/copyright` y el diálogo “Acerca de” ya usan AGPL-3.0.
   - Actualizar `README.md`, `setup.py` y `metadata.py` a
     **AGPL-3.0-or-later**.
   - Añadir `LICENSE` con el texto de AGPL-3.0 si no existe.
5. Corregir `metadata.APP_INFO["commands"]` (falta `history`) y unificar el
   `usage`/ayuda de `cli.py` en inglés.
6. Verificar que la suite actual sigue en verde y que el check i18n pasa.

### Archivos principales

`.github/workflows/ci.yml`, `pyproject.toml`, `setup.py`, `README.md`,
`src/mint_dynamic_theme/metadata.py`, `src/mint_dynamic_theme/cli.py`, `LICENSE`.

### Criterios de aceptación

- CI ejecuta tests + lint + i18n en cada push.
- `python3 -m unittest discover tests` OK.
- `python3 scripts/i18n_tools.py check --strict` OK.
- Licencia coherente en todos los archivos.

### Commit

```bash
git commit -m "chore(ci): add quality gates and align metadata/licensing"
```

---

## Etapa 2 — Núcleo: caché de color, configuración y resolución de temas

**Objetivo:** corregir los fallos de correctitud del núcleo y reducir la
complejidad de `Daemon._process`.

### Tareas

1. **Caché de color por contenido** (`src/mint_dynamic_theme/color.py`):
   - Sustituir `@lru_cache` sobre la ruta por una clave
     `(ruta, mtime_ns, tamaño, resize_max)`.
   - Mantener `get_dominant_color(path)` como API pública.
   - Aplicar `COLOR_QUALITY`/`MDT_COLOR_QUALITY` y `CACHE_SIZE`/`MDT_CACHE_SIZE`
     de `config.py` (hoy se leen pero no se usan), con validación y valores por
     defecto seguros (300 px / 32 entradas).
   - Documentar que cambiar el contenido del mismo archivo invalida la caché.
   - Tests: mismo path con distinto `mtime`/tamaño devuelve color nuevo.

2. **Resolución de temas** (`src/mint_dynamic_theme/theme.py`):
   - `theme_exists` debe buscar en `/usr/share`, `~/.themes`, `~/.icons`,
     `~/.local/share/themes`, `~/.local/share/icons` y `XDG_DATA_DIRS`.
   - Cachear la verificación y loguear un warning cuando un tema no existe.
   - `get_themes_for_color` deja de caer silenciosamente a Green: acepta un
     fallback explícito y registra el color desconocido.
   - Extraer `ThemeService.apply_theme_set(desktop, color, kinds=None)` para
     centralizar el bucle de aplicación.

3. **Refactor de `Daemon`** (`src/mint_dynamic_theme/daemon.py`):
   - Extraer `_resolve_theme(wallpaper) -> (theme_name, is_manual)`.
   - Extraer `_apply_theme(theme_name)`.
   - Eliminar `manual`/`manual_wp` sin uso.
   - Usar `ManualWallpaper.get_for_wallpaper()` (índice dict O(1)) en lugar de
     recorrer el historial inverso por cada evento.

4. **`ManualWallpaper`** (`src/mint_dynamic_theme/config.py`):
   - Añadir índice `{wallpaper_normalizado: color}` para lecturas O(1).
   - Mantener el formato de archivo y la retrocompatibilidad.
   - Tests de deduplicación, normalización y actualización.

5. **Configuración sin efectos secundarios al importar**:
   - Mover `os.makedirs(CONFIG_DIR)` a una función `ensure_config_dir()`
     invocada por `load()`/`save()`.
   - Permitir `MDT_CONFIG_DIR` para tests y entornos aislados.

### Criterios de aceptación

- Tests nuevos de caché, `theme_exists`, override manual y refactor de daemon.
- `ManualWallpaper` deja de ser O(n) en el camino caliente.
- Sin cambios de comportamiento visible salvo invalidación correcta del caché.

### Commit

```bash
git commit -m "fix(core): content-aware color cache, robust theme lookup and process helpers"
```

---

## Etapa 3 — XFCE real y supervisión del daemon

**Objetivo:** que XFCE funcione con el modelo real de `xfconf` y que el daemon
se recupere solo si el monitor muere.

### Tareas

1. **Wallpaper XFCE** (`src/mint_dynamic_theme/desktop/xfce.py`):
   - Leer la imagen actual vía `xfconf-query -c xfce4-desktop -l` y seleccionar
     las propiedades terminadas en `last-image` (múltiples monitores/workspaces).
   - Fallback al escaneo de `~/.cache/xfce4/desktop` solo si `xfconf` no está
     disponible.
   - Validar que el path existe antes de devolverlo.
2. **Monitor XFCE**:
   - Usar `xfconf-query -c xfce4-desktop -m` (modo monitor) con lectura por
     líneas, igual que `gsettings monitor`.
   - Fallback a watchdog/polling de 5 s si `xfconf-query` no soporta `-m`.
   - `stop_monitoring()` debe terminar el proceso, hacer `wait` y limpiar el
     observer sin bloquear.
3. **Supervisión del daemon** (`src/mint_dynamic_theme/daemon.py`):
   - Envolver `monitor_changes()` en un bucle `while self.running`.
   - Si el monitor retorna o lanza excepción: log, backoff exponencial
     (1 s → 30 s) y reintento; ejecutar `_process()` al reconectar.
   - `stop()` debe cortar el bucle y el monitor.
4. **Systemd**:
   - `Restart=always` (no `on-failure`) en
     `packaging/files/mdt.service` y `packaging/debian/mdt.service`.
   - Añadir `RestartSec=5` donde falte y revisar que ambos servicios no se
     contradigan.
5. Tests:
   - Parseo de propiedades `xfconf` con salida simulada.
   - Monitor que retorna una vez y verifica que el daemon reintenta.
   - `stop()` detiene el bucle.

### Criterios de aceptación

- En XFCE el cambio de fondo se detecta vía `xfconf`, no por “archivo más
  reciente”.
- Si `gsettings monitor`/`xfconf monitor` muere, el daemon sigue vivo.
- Tests de XFCE y supervisión en verde.

### Commit

```bash
git commit -m "fix(desktop): use xfconf for XFCE and supervise monitor reconnection"
```

---

## Etapa 4 — IPC local y persistencia segura entre procesos

**Objetivo:** que CLI, tray y daemon compartan estado de forma fiable y sin
sobrescrituras.

### Tareas

1. Nuevo módulo `src/mint_dynamic_theme/ipc.py`:
   - Servidor Unix socket en
     `$XDG_RUNTIME_DIR/mint-dynamic-theme/control.sock` (fallback a
     `$XDG_CONFIG_HOME/mint-dynamic-theme/control.sock`).
   - Permisos `0o600`; protocolo JSON por líneas: request/response.
   - Comandos: `status`, `pause`, `resume`, `toggle`, `apply` (color,
     remember/once, kinds), `reload`, `stop`.
   - Respuesta de `status`: versión, PID, paused, wallpaper, color actual,
     tema aplicado, modo claro/oscuro, socket.
   - Hilo servidor dentro de `Daemon.run()`; cierre limpio en `stop()`.
2. Cliente en el mismo módulo:
   - `request(command, **params, timeout=2)`.
   - Si el socket no existe o falla: fallback al comportamiento actual
     (config/directo) sin romper la CLI.
3. Persistencia (`src/mint_dynamic_theme/config.py`):
   - `flock` (`fcntl.flock`) alrededor de lecturas/escrituras.
   - `fsync` del archivo temporal antes de `os.replace`.
   - Mantener atomicidad y permisos `0o600`.
4. Integrar:
   - `cli.py` y `tray.py` usan IPC para pausa/reanudación/forzar color cuando
     el daemon está activo.
   - El daemon es el único escritor de estado “vivo”; la config sigue siendo
     fuente de verdad persistente.
5. Tests:
   - Roundtrip cliente/servidor en socket temporal.
   - Fallback cuando no hay daemon.
   - Lock y escritura concurrente sin corrupción.

### Criterios de aceptación

- `mdt` y el tray reflejan el estado real del daemon sin condiciones de carrera.
- Si el daemon está apagado, todo sigue funcionando en modo directo.
- Tests de IPC y persistencia en verde.

### Commit

```bash
git commit -m "feat(ipc): add local control socket and safe cross-process persistence"
```

---

## Etapa 5 — UX de CLI

**Objetivo:** exponer el estado y el control que hoy solo existen en el tray o
en el código.

### Tareas

1. Nuevos subcomandos:
   - `mdt pause` / `mdt resume` / `mdt toggle`.
   - `mdt status [--json]`: estado, PID, wallpaper, color dominante, tema,
     modo y paused.
   - `mdt doctor [--json]`: DE detectado, `gsettings`/`xfconf`, temas
     instalados, socket IPC, servicio systemd, dependencias y versión.
   - `mdt preview [Color] [--json]`: calcula color/tema actual sin aplicar;
     con `Color` muestra qué se aplicaría.
   - `mdt config get <clave>` / `mdt config set <clave> <valor>` con validación
     (`notifications`, `tray_autostart`, `paused`, `color_mode`,
     `theme_profile`, `mode`, `schedule`, `exclusions`, `learn_overrides`).
   - `mdt completion bash|zsh`: scripts de autocompletado sin dependencias
     externas.
2. Ampliar `mdt set`:
   - `--once` (no recuerda la asociación).
   - `--gtk`, `--icons`, `--desktop` para aplicar solo partes.
3. Actualizar `README.md`, `TESTING.md`, `metadata.py` y `--help`.
4. i18n de los textos nuevos de tray/diálogos; la salida de CLI se mantiene en
   inglés para consistencia con los mensajes de error actuales.
5. Tests:
   - `main()` con `argv` simulado para cada subcomando.
   - `status --json` y `doctor` con IPC mockeado.
   - Validación de `config set` con claves/valores inválidos.

### Criterios de aceptación

- Todas las operaciones del tray tienen equivalente en CLI.
- `mdt status --json` es estable y consumible por scripts.
- `mdt doctor` detecta problemas típicos (sin servicio, sin temas, sin socket).

### Commit

```bash
git commit -m "feat(cli): add pause/resume, json status, doctor, preview and config commands"
```

---

## Etapa 6 — Perfiles de tema, claro/oscuro, paleta y programación

**Objetivo:** convertir el mapeo fijo de 14 colores en un sistema configurable
sin romper el comportamiento actual.

### Tareas

1. **Esquema `themes.json`** (built-in + override del usuario en
   `~/.config/mint-dynamic-theme/themes.json`):
   - `version`, `default_profile`, `profiles`, `colors`, `mode`
     (`dark`/`light`/`auto`/`schedule`), `schedule`, `apply` (gtk/icon/desktop),
     `exclusions`, `color_mode` (`dominant`/`vibrant`), `learn_overrides`.
   - Perfil `mint-y` con el mapeo actual como fallback exacto.
   - Validación con mensajes claros; si el JSON del usuario es inválido, usar el
     built-in y loguear el error (nunca romper el daemon).
2. **Migración de configuración**:
   - Subir `config.json` a un esquema versionado (`schema_version: 2`).
   - Migrar el archivo actual sin perder `notifications`, `tray_autostart` ni
     `paused`.
   - Tests de migración desde el formato v1.
3. **`ThemeService`**:
   - Resolver `(color, profile, mode)` a nombres gtk/icon/desktop.
   - Soportar variantes claras (`Mint-Y-<Color>` + `Mint-Y` / `Mint-Y-Dark`).
   - Aplicar solo las partes configuradas en `apply`.
   - Informar qué temas faltan sin abortar el resto.
4. **`ColorService`**:
   - `get_palette()` y `get_vibrant_color()` con puntuación por saturación y
     población del clúster.
   - `color_mode` configurable; por defecto `dominant` para no cambiar el tema
     de los usuarios existentes hasta validar el corpus.
5. **Programación día/noche**:
   - `ScheduleService.should_use_dark(now)` con horas configurables y clock
     inyectable para tests.
   - El daemon reevalúa al arrancar, al cambiar wallpaper y con un timer
     periódico (cada minuto) que no bloquea el monitor.
   - `stop()` detiene el timer.
6. **Exclusiones**:
   - Lista de patrones glob; si el wallpaper coincide, no se procesa.
   - Test de exclusión por nombre y por directorio.
7. **i18n**: traducir las nuevas etiquetas de UI (perfil, modo, horario,
   exclusiones).
8. Tests: resolución de perfiles, claro/oscuro, límites de horario,
   exclusiones, paleta vibrante y migración de config.

### Criterios de aceptación

- Sin `themes.json` de usuario, el comportamiento es idéntico a 4.0.5.
- Un perfil de usuario puede cambiar nombres de temas sin tocar código.
- `mode=schedule` cambia solo entre las horas configuradas.
- Tests de perfiles, schedule, exclusiones y migración en verde.

### Commit

```bash
git commit -m "feat(theme): configurable profiles, light/dark modes and scheduling"
```

---

## Etapa 7 — Aprendizaje de override manual y tray enriquecido

**Objetivo:** que el sistema aprenda cuando el usuario cambia el tema a mano y
que el tray deje de ser un menú mínimo.

### Tareas

1. **Aprendizaje de override**:
   - Nuevo monitor de temas en los adaptadores:
     - Cinnamon/MATE: `gsettings monitor` de `gtk-theme`, `icon-theme` y del
       tema de escritorio.
     - XFCE: `xfconf-query -c xsettings -m`.
   - Si el usuario cambia el tema con el wallpaper sin cambios:
     - Ignorar cambios generados por MDT (`_applying` + ventana de gracia de
       ~2 s).
     - Mapear tema → color con el perfil activo.
     - Guardar la asociación `wallpaper → color` si `learn_overrides=true`.
   - Test con monitores simulados y con el flag de auto-aplicación.
2. **Tray** (`src/mint_dynamic_theme/tray.py`):
   - Mostrar wallpaper actual (basename), color actual y tema aplicado.
   - Acción “Re-aplicar ahora”.
   - Submenú de perfil de tema y modo (claro/oscuro/auto/programado).
   - Abrir carpeta de configuración.
   - Pausa/reanudación y forzar color vía IPC con fallback directo.
   - Selector de idioma (recarga de etiquetas usando `i18n.translate(lang=...)`).
   - Mantener el comportamiento actual si Gtk/XApp no está disponible.
3. Tests:
   - Helpers puros de etiquetas/estado sin requerir GI.
   - Lógica de aprendizaje (sin GTK).

### Criterios de aceptación

- Cambiar el tema manualmente una vez hace que MDT lo recuerde para ese
  wallpaper.
- MDT no aprende sus propios cambios (sin bucles).
- El tray refleja perfil, modo, color y tema actuales.

### Commit

```bash
git commit -m "feat(tray): learn manual overrides and enrich tray controls"
```

---

## Etapa 8 — Documentación, empaquetado y release 4.1.0

**Objetivo:** cerrar la versión, dejar el paquete limpio y disparar el build
automático.

### Tareas

1. **Documentación**:
   - README: nuevos comandos, archivo `themes.json`, perfiles, claro/oscuro,
     programación, exclusiones, aprendizaje, IPC, troubleshooting, Python ≥3.9,
     licencia AGPL-3.0.
   - `TESTING.md`: nuevos tests y comandos de verificación.
   - `docs/guides/configuration.md` con ejemplos completos de `themes.json`.
   - `mdt.1` (man page) y actualización de `metadata.py`.
2. **Empaquetado**:
   - Unificar `packaging/files/mdt.service` y `packaging/debian/mdt.service`
     en una sola fuente.
   - Añadir icono propio (`packaging/files/mint-dynamic-theme.svg`) e
     instalarlo en `/usr/share/icons/hicolor/scalable/apps/`.
   - Instalar man page e icono desde `packaging/debian/install`.
   - Revisar `Architecture: all` frente al venv con Pillow compilado; si se
     cambia a `amd64`, actualizar `build_deb.py`, nombres de assets y README.
     Si no se cambia, documentar la limitación explícitamente.
   - Verificar que `mdt.service` de `.deb` usa `/usr/bin/mdt` y el de `pip`
     sigue funcionando con `~/.local/bin`.
3. **Versión y changelog**:
   - Subir `__version__` a `4.1.0` en
     `src/mint_dynamic_theme/__init__.py` (única fuente de verdad).
   - Dejar que `build_deb.py` regenere `packaging/debian/changelog` al hacer el
     build; revisar el resultado.
   - Actualizar `requirements.lock` solo si cambian dependencias.
4. **Calidad final**:
   - `python3 -m unittest discover tests`
   - `python3 scripts/i18n_tools.py check --strict`
   - `ruff check .`
   - `mypy src/mint_dynamic_theme` (bloqueante)
   - `python3 scripts/build/build_deb.py --check`
   - Opcional si hay Docker: build de un target (`debian:12` o `ubuntu:24.04`).
5. **Commit de release**:
   ```bash
   git commit -m "chore(release): prepare v4.1.0"
   ```
6. **Integración y publicación**:
   ```bash
   git checkout master
   git merge --no-ff feat/4.1.0 -m "merge: release 4.1.0"
   git push origin master
   git tag -a v4.1.0 -m "Mint Dynamic Theme 4.1.0"
   git push origin v4.1.0
   ```
7. **Verificación post-release**:
   - GitHub Actions `Release (build .debs + publish to APT repos)` en verde.
   - Release `v4.1.0` con 4 `.deb` + `SHA256SUMS-4.1.0.txt`.
   - `repository_dispatch` ejecutado en `axel-apt-debian` y `axel-apt-ubuntu`.
   - Smoke test en una VM Mint/LMDE:
     `sudo apt update && sudo apt install mint-dynamic-theme`,
     `mdt --version`, `mdt status`, `mdt doctor`, cambiar wallpaper y
     verificar tema + tray.

### Criterios de aceptación

- Todos los checks en verde y `mypy` bloqueante.
- Tag `v4.1.0` publicado y workflow de release completado.
- Paquetes disponibles en los repos APT para las 4 bases.

### Commit

```bash
git commit -m "chore(release): prepare v4.1.0"
```

---

## Resumen de etapas y commits

| Etapa | Tema | Commit |
|---|---|---|
| 1 | CI + metadatos/licencia | `chore(ci): add quality gates and align metadata/licensing` |
| 2 | Núcleo: caché, config, temas | `fix(core): content-aware color cache, robust theme lookup and process helpers` |
| 3 | XFCE + supervisión daemon | `fix(desktop): use xfconf for XFCE and supervise monitor reconnection` |
| 4 | IPC + persistencia segura | `feat(ipc): add local control socket and safe cross-process persistence` |
| 5 | UX de CLI | `feat(cli): add pause/resume, json status, doctor, preview and config commands` |
| 6 | Perfiles, claro/oscuro, paleta, schedule | `feat(theme): configurable profiles, light/dark modes and scheduling` |
| 7 | Aprendizaje override + tray | `feat(tray): learn manual overrides and enrich tray controls` |
| 8 | Docs, empaquetado y release | `chore(release): prepare v4.1.0` + merge/tag/push |

## Riesgos y mitigaciones

| Riesgo | Mitigación |
|---|---|
| Cambiar el color elegido al introducir paleta vibrante | `color_mode` configurable; por defecto `dominant`; corpus dorado de imágenes antes de cambiar el default |
| El aprendizaje manual entra en bucle con los cambios de MDT | Flag `_applying` + ventana de gracia + tests específicos |
| El socket IPC añade complejidad y fallos de arranque | Fallback directo si no hay socket; timeout corto; socket con permisos 0600 |
| XFCE con múltiples monitores/workspaces | Seleccionar la propiedad `last-image` existente y probar con salida simulada; fallback al cache dir |
| `themes.json` inválido rompe el daemon | Validación estricta y fallback al perfil built-in con log |
| `mypy` descubre demasiados errores | Introducirlo como no bloqueante en Etapa 1 y hacerlo bloqueante en Etapa 8 |
| El build `.deb` falla por dependencias | `build_deb.py --check` en cada etapa; build real en Etapa 8 |
| Cambiar `Architecture: all` rompe el naming de assets | Evaluar en Etapa 8; si se cambia, actualizar build script, workflow y README en el mismo commit |

## Notas de ejecución

- Este plan se versiona con el repositorio para dejar trazabilidad de la
  release.
- Mantener `master` limpio hasta la Etapa 8; todo el trabajo va en
  `feat/4.1.0`.
- Si una etapa se atasca, se puede cerrar con un commit parcial verificable y
  continuar en la siguiente, pero no se etiqueta hasta completar la Etapa 8.
