import fnmatch
import logging
import os
from contextlib import contextmanager
from logging.handlers import RotatingFileHandler
from typing import Iterable, Optional

from .config import CONFIG_PATHS, MAX_LOG_SIZE


class RotatingFileHandlerSafe(RotatingFileHandler):
    """Size-limited log handler that keeps the file open between records.

    The previous implementation opened and closed the file for every log
    line, which is wasteful when ``MDT_LOG_LEVEL`` is set to INFO or DEBUG.
    """

    def __init__(self, filename, max_bytes=MAX_LOG_SIZE):
        super().__init__(
            filename,
            maxBytes=max_bytes,
            backupCount=1,
            encoding="utf-8",
            delay=True,
        )

    def emit(self, record):
        try:
            folder = os.path.dirname(self.baseFilename)
            if folder and not os.path.isdir(folder):
                os.makedirs(folder, mode=0o700, exist_ok=True)
            super().emit(record)
        except Exception:
            self.handleError(record)


def setup_logging():
    level_name = os.getenv("MDT_LOG_LEVEL", "ERROR").upper()
    level = getattr(logging, level_name, logging.ERROR)
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[RotatingFileHandlerSafe(CONFIG_PATHS["log_file"])],
    )
    return logging.getLogger("mint-dynamic-theme")


@contextmanager
def pid_file_manager(pid_path: str):
    """Context manager for safely managing the PID file."""
    log = logging.getLogger("mint-dynamic-theme")
    try:
        folder = os.path.dirname(pid_path)
        if folder and not os.path.isdir(folder):
            os.makedirs(folder, mode=0o700, exist_ok=True)
        fd = os.open(pid_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(str(os.getpid()))
        try:
            os.chmod(pid_path, 0o600)
        except OSError:
            pass
        yield pid_path
    finally:
        try:
            if os.path.exists(pid_path):
                os.remove(pid_path)
        except OSError as e:
            log.error(f"Error removing PID file: {e}")


def is_excluded(wallpaper: Optional[str], patterns: Optional[Iterable[str]]) -> bool:
    """Returns whether a wallpaper matches any exclusion glob."""
    if not wallpaper or not patterns:
        return False

    basename = os.path.basename(wallpaper)
    for pattern in patterns:
        if not isinstance(pattern, str) or not pattern:
            continue
        expanded = os.path.expanduser(pattern)
        if (
            fnmatch.fnmatch(wallpaper, pattern)
            or fnmatch.fnmatch(wallpaper, expanded)
            or fnmatch.fnmatch(basename, pattern)
        ):
            return True
    return False


def is_pid_running(pid: int) -> bool:
    """Checks whether a PID is currently running."""
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # Exists but without permissions
    except Exception:
        return False


def is_mdt_process(pid: int) -> bool:
    """Checks whether the PID really corresponds to the mdt daemon.

    The process cmdline is compared and the ``start`` subcommand is required,
    so a recycled PID (an unrelated process) or the tray itself
    (``mdt tray``) are not mistaken for the daemon.
    """
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            raw = f.read().decode(errors="replace")
    except (OSError, ValueError):
        return False
    argv = raw.split("\x00")
    args = [a for a in argv if a]
    if not args:
        return False
    base0 = os.path.basename(args[0])
    if not (base0 == "mdt" or base0.startswith("python")):
        return False
    rest = args[1:]
    mdt_marker = base0 == "mdt" or any(
        os.path.basename(a) == "mdt" or "mint_dynamic_theme" in a for a in rest
    )
    return mdt_marker and "start" in rest


def _pid_candidates() -> list:
    """PID files to inspect, newest location first, without duplicates."""
    candidates = []
    for key in ("pid_file", "legacy_pid_file"):
        path = CONFIG_PATHS.get(key)
        if path and path not in candidates:
            candidates.append(path)
    return candidates


def get_daemon_status() -> dict:
    last: dict = {"status": "stopped"}
    for pid_file in _pid_candidates():
        if not os.path.exists(pid_file):
            continue
        try:
            with open(pid_file, "r") as f:
                content = f.read().strip()
            if not content:
                last = {"status": "stopped", "pid": None}
                continue
            pid = int(content)

            status = "running" if is_pid_running(pid) else "dead"
            if status == "running":
                if not is_mdt_process(pid):
                    # Recycled PID: there is a process running with that PID
                    # but it is NOT the mdt daemon. Treat as dead/stale.
                    last = {"status": "dead", "pid": pid, "stale": True}
                    continue
            last = {"status": status, "pid": pid}
            if status == "running":
                return last
        except Exception as e:
            return {"status": "error", "error": str(e)}
    return last
