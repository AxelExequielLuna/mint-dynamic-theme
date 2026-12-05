import os
import subprocess
import logging
import threading
from abc import ABC, abstractmethod
from typing import Optional
from urllib.parse import urlparse, unquote

log = logging.getLogger("mint-dynamic-theme")

class DesktopEnvironment(ABC):
    @abstractmethod
    def get_wallpaper(self) -> Optional[str]:
        """Returns the current wallpaper path."""
        pass

    @abstractmethod
    def apply_theme(self, theme_type: str, theme_name: str) -> bool:
        """Applies a specific theme setting."""
        pass

    @abstractmethod
    def monitor_changes(self, callback) -> None:
        """Starts monitoring for wallpaper changes. Should block or run a loop."""
        pass
    
    @abstractmethod
    def stop_monitoring(self) -> None:
        """Stops the monitoring process."""
        pass

    def get_theme(self, theme_type: str) -> Optional[str]:
        """Returns the currently configured theme name for a kind."""
        return None

    def monitor_theme_changes(self, callback) -> None:
        """Watches theme settings and calls ``callback(kind, value)``.

        The default implementation does nothing. Desktops that can report
        manual theme changes override it.
        """
        return None


class GSettingsDesktop(DesktopEnvironment):
    """Base for desktops using GSettings (Cinnamon, MATE)"""
    def __init__(self, schema, key, theme_schemas, theme_keys):
        self.schema = schema
        self.key = key
        self.theme_schemas = theme_schemas
        self.theme_keys = theme_keys
        self.proc = None
        self.theme_procs = []
        self.running = False
        
    def get_wallpaper(self) -> Optional[str]:
        try:
            result = subprocess.run(
                ["gsettings", "get", self.schema, self.key],
                capture_output=True, text=True, check=True
            )
            uri = result.stdout.strip().strip("'\"")
            if not uri or uri == "''":
                return None
            if uri.startswith("file://"):
                path = unquote(urlparse(uri).path)
                return path if os.path.exists(path) else None
            return None # Handle other URIs if needed or return None
        except Exception as e:
            log.error(f"Error getting wallpaper: {e}")
            return None

    def apply_theme(self, theme_type: str, theme_name: str) -> bool:
        if theme_type not in self.theme_schemas:
            return False
        try:
            subprocess.run(
                ["gsettings", "set", self.theme_schemas[theme_type], self.theme_keys[theme_type], theme_name],
                check=True, capture_output=True
            )
            return True
        except Exception as e:
            log.error(f"Error applying theme {theme_type}: {e}")
            return False

    def monitor_changes(self, callback) -> None:
        self.running = True
        try:
            self.proc = subprocess.Popen(
                ["gsettings", "monitor", self.schema, self.key],
                stdout=subprocess.PIPE,
                text=True,
            )

            stdout = self.proc.stdout
            if stdout is None:
                return
            for line in stdout:
                if not self.running:
                    break
                callback()
        except Exception as e:
            log.error(f"Monitor error: {e}")
        finally:
            self.stop_monitoring()

    def get_theme(self, theme_type: str) -> Optional[str]:
        schema = self.theme_schemas.get(theme_type)
        key = self.theme_keys.get(theme_type)
        if not schema or not key:
            return None
        try:
            result = subprocess.run(
                ["gsettings", "get", schema, key],
                capture_output=True,
                text=True,
                check=True,
            )
        except Exception as e:
            log.debug("Could not read theme %s: %s", theme_type, e)
            return None
        value = result.stdout.strip().strip("'\"")
        return value or None

    def monitor_theme_changes(self, callback) -> None:
        """Watches every gsettings schema used for themes."""
        schema_keys: dict = {}
        for kind, schema in self.theme_schemas.items():
            key = self.theme_keys.get(kind)
            if key:
                schema_keys.setdefault(schema, {})[key] = kind

        self.running = True
        threads = []

        def read_proc(proc, keys):
            stdout = proc.stdout
            if stdout is None:
                return
            try:
                for line in stdout:
                    if not self.running:
                        break
                    key, sep, raw = line.partition(":")
                    if not sep:
                        continue
                    kind = keys.get(key.strip())
                    if kind is None:
                        continue
                    value = raw.strip().strip("'\"")
                    if not value:
                        continue
                    try:
                        callback(kind, value)
                    except Exception as e:
                        log.error("Theme change callback failed: %s", e)
            finally:
                try:
                    proc.terminate()
                except Exception:
                    pass

        try:
            for schema, keys in schema_keys.items():
                proc = subprocess.Popen(
                    ["gsettings", "monitor", schema],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                )
                self.theme_procs.append(proc)
                thread = threading.Thread(
                    target=read_proc,
                    args=(proc, keys),
                    name=f"mdt-theme-{schema}",
                    daemon=True,
                )
                thread.start()
                threads.append(thread)

            for thread in threads:
                thread.join()
        finally:
            self._stop_theme_procs()

    def _stop_theme_procs(self) -> None:
        for proc in list(self.theme_procs):
            try:
                proc.terminate()
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                proc.kill()
            except Exception:
                pass
        self.theme_procs = []

    def stop_monitoring(self) -> None:
        self.running = False
        self._stop_theme_procs()
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.proc.kill()
            self.proc = None
