"""Small local IPC layer used by the CLI, the tray and the daemon.

The daemon listens on a per-user Unix socket and exposes a JSON-lines
request/response protocol. Clients fall back to the previous file/direct
behaviour when the socket is not available, so the CLI keeps working with the
daemon stopped.
"""

import json
import logging
import os
import socket
import threading
from typing import Any, Callable, Dict, Optional

from .config import CONFIG_DIR

log = logging.getLogger("mint-dynamic-theme")

DEFAULT_TIMEOUT = 2.0
SOCKET_NAME = "control.sock"


class IpcError(RuntimeError):
    pass


def socket_path() -> str:
    runtime_dir = os.getenv("XDG_RUNTIME_DIR")
    base = os.path.join(runtime_dir, "mint-dynamic-theme") if runtime_dir else CONFIG_DIR
    return os.path.join(base, SOCKET_NAME)


class IpcServer:
    def __init__(
        self,
        handler: Callable[[Dict[str, Any]], Any],
        path: Optional[str] = None,
    ):
        self.handler = handler
        self.path = path or socket_path()
        self._sock: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()

    def start(self) -> "IpcServer":
        base = os.path.dirname(self.path)
        if not os.path.isdir(base):
            os.makedirs(base, mode=0o700, exist_ok=True)
        try:
            os.unlink(self.path)
        except FileNotFoundError:
            pass

        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.bind(self.path)
        os.chmod(self.path, 0o600)
        sock.listen(5)
        sock.settimeout(0.5)
        self._sock = sock
        self._thread = threading.Thread(
            target=self._serve, name="mdt-ipc", daemon=True
        )
        self._thread.start()
        log.info("IPC server listening on %s", self.path)
        return self

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept() if self._sock else (None, None)
            except socket.timeout:
                continue
            except OSError:
                break
            if conn is None:
                continue

            with conn:
                conn.settimeout(5)
                try:
                    stream = conn.makefile("r", encoding="utf-8")
                    line = stream.readline()
                    if not line:
                        continue
                    request = json.loads(line)
                    response = {"ok": True, "data": self.handler(request)}
                except Exception as e:
                    response = {"ok": False, "error": str(e)}
                try:
                    conn.sendall((json.dumps(response) + "\n").encode("utf-8"))
                except OSError:
                    pass

    def stop(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=2)
        self._thread = None
        try:
            os.unlink(self.path)
        except OSError:
            pass


def request(
    command: str,
    timeout: float = DEFAULT_TIMEOUT,
    path: Optional[str] = None,
    **params: Any,
) -> Any:
    """Sends a command to the daemon and returns its data payload."""
    target = path or socket_path()
    payload = json.dumps({"command": command, "params": params}).encode("utf-8") + b"\n"

    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        try:
            sock.connect(target)
        except OSError as e:
            raise IpcError(str(e)) from e
        sock.sendall(payload)

        chunks = []
        while True:
            chunk = sock.recv(65536)
            if not chunk:
                break
            chunks.append(chunk)
            if chunk.endswith(b"\n"):
                break

    raw = b"".join(chunks)
    if not raw:
        raise IpcError("empty response from daemon")
    try:
        response = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as e:
        raise IpcError(f"invalid response: {e}") from e

    if not response.get("ok"):
        raise IpcError(response.get("error", "unknown daemon error"))
    return response.get("data")


def try_request(command: str, timeout: float = DEFAULT_TIMEOUT, **params: Any) -> Any:
    """Like :func:`request` but returns ``None`` when the daemon is offline."""
    try:
        return request(command, timeout=timeout, **params)
    except (IpcError, OSError):
        return None


def is_available(path: Optional[str] = None) -> bool:
    target = path or socket_path()
    if not os.path.exists(target):
        return False
    try:
        request("status", timeout=0.5)
        return True
    except (IpcError, OSError):
        return False
