"""Windows production-server tray lifecycle."""

# IMPORTS
import os
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, TextIO

from marathon.server.config import data_dir, load_server_config

# CONFIG
HEALTH_INTERVAL_S = 5.0
SERVER_STOP_TIMEOUT_S = 180.0
CODE_TIMEOUT_S = 60.0
_STATUS_STARTING = "Startet …"
_STATUS_RUNNING = "Läuft"
_STATUS_UNREACHABLE = "Nicht erreichbar"
_STATUS_STOPPING = "Wird beendet …"
_STATUS_FINISHED = "Beendet – siehe Log"
_MUTEX_HANDLES: list[tuple[Any, Any]] = []


# FUNC
@dataclass
class TrayDeps:
    """Inject platform and UI operations used by the tray controller."""

    pystray: Any
    load_image: Callable[[Path], Any]
    message_box: Callable[[str, str], None]
    http_get: Callable[[str, float], int]
    open_url: Callable[[str], None]
    open_file: Callable[[Path], None]
    acquire_mutex: Callable[[str], bool]
    hide_console: Callable[[], None]
    run_code: Callable[[list[str], int], str]


def _windows_deps() -> TrayDeps:
    """Build Windows-only dependencies after the tray option is selected."""
    if os.name != "nt":
        raise RuntimeError("Tray-Abhängigkeiten sind nur unter Windows verfügbar")

    import ctypes
    import webbrowser
    from ctypes import wintypes

    import pystray
    from PIL import Image

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL
    user32.MessageBoxW.argtypes = (wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT)
    user32.MessageBoxW.restype = ctypes.c_int
    user32.GetConsoleWindow.restype = wintypes.HWND
    user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
    user32.ShowWindow.restype = wintypes.BOOL

    def acquire_mutex(name: str) -> bool:
        ctypes.set_last_error(0)
        handle = kernel32.CreateMutexW(None, True, name)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        if ctypes.get_last_error() == 183:
            kernel32.CloseHandle(handle)
            return False
        _MUTEX_HANDLES.append((kernel32, handle))
        return True

    def hide_console() -> None:
        kernel32.AllocConsole()
        window = user32.GetConsoleWindow()
        if window:
            user32.ShowWindow(window, 0)

    def message_box(title: str, text: str) -> None:
        user32.MessageBoxW(None, text, title, 0x40)

    def load_image(path: Path) -> Any:
        with Image.open(path) as image:
            return image.copy()

    def http_get(url: str, timeout: float) -> int:
        try:
            with urllib.request.urlopen(url, timeout=timeout) as response:
                return int(response.status)
        except urllib.error.HTTPError as error:
            return int(error.code)

    def open_file(path: Path) -> None:
        os.startfile(str(path))

    def run_code(command: list[str], timeout: int) -> str:
        result = subprocess.run(
            command,
            cwd=Path(__file__).resolve().parents[2],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout,
            check=False,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return "\n".join(part for part in (result.stdout, result.stderr) if part).strip()

    return TrayDeps(
        pystray=pystray,
        load_image=load_image,
        message_box=message_box,
        http_get=http_get,
        open_url=lambda url: webbrowser.open(url),
        open_file=open_file,
        acquire_mutex=acquire_mutex,
        hide_console=hide_console,
        run_code=run_code,
    )


def _daemon_thread(target: Callable[..., None], *, name: str, args: tuple[Any, ...] = ()) -> threading.Thread:
    thread = threading.Thread(target=target, args=args, name=name, daemon=True)
    thread.start()
    return thread


class TrayController:
    """Control the server, health status, and Windows tray menu."""

    def __init__(
        self,
        *,
        serve: Callable[..., int],
        code_command: Callable[[str], list[str]],
        root: Path,
        config: Any,
        deps: TrayDeps,
        log_file: Any,
        stop_timeout_s: float | None = None,
    ) -> None:
        self._serve = serve
        self._code_command = code_command
        self._root = root
        self._config = config
        self._deps = deps
        self._log_file = log_file
        self._stop_timeout_s = SERVER_STOP_TIMEOUT_S if stop_timeout_s is None else stop_timeout_s
        server = config.server
        host = server.host
        self._host = "127.0.0.1" if host in ("", "0.0.0.0", "::") else host
        self._health_url = f"http://{self._host}:{server.port}/api/v1/health"
        self._public_url = config.proxy.public_url
        self.stop_event = threading.Event()
        self.restart_event = threading.Event()
        self._serve_done = threading.Event()
        self._lock = threading.RLock()
        self._status = _STATUS_STARTING
        self._health_ready = False
        self._icon: Any | None = None
        self._server_thread: threading.Thread | None = None
        self._health_thread: threading.Thread | None = None
        self._stopping = False

    def status_text(self) -> str:
        """Return the current user-visible server state."""
        with self._lock:
            return self._status

    def _set_status(self, status: str) -> None:
        with self._lock:
            if self._status == _STATUS_FINISHED and status in (_STATUS_RUNNING, _STATUS_UNREACHABLE):
                return
            if self.stop_event.is_set() and status in (_STATUS_RUNNING, _STATUS_UNREACHABLE):
                return
            if self._status == status:
                return
            self._status = status
            icon = self._icon
        if icon is not None:
            def update_menu() -> None:
                try:
                    icon.update_menu()
                except Exception:
                    print("Tray-Menü konnte nicht aktualisiert werden", file=sys.stderr)

            _daemon_thread(update_menu, name="marathon-tray-menu-update")

    def _serve_main(self) -> None:
        try:
            self._serve(self.stop_event, self.restart_event)
        except Exception:
            traceback.print_exc(file=self._log_file)
        finally:
            self._serve_done.set()
            if not self.stop_event.is_set():
                self._set_status(_STATUS_FINISHED)

    def _health_main(self) -> None:
        while not self.stop_event.is_set() and not self._serve_done.is_set():
            try:
                status = self._deps.http_get(self._health_url, 2.0)
                reachable = status == 200
            except Exception:
                reachable = False
            if self._serve_done.is_set() or self.stop_event.is_set():
                return
            with self._lock:
                if self._serve_done.is_set() or self.stop_event.is_set():
                    return
                if not self._health_ready:
                    if not reachable:
                        next_status = None
                    else:
                        self._health_ready = True
                        next_status = _STATUS_RUNNING
                else:
                    next_status = _STATUS_RUNNING if reachable else _STATUS_UNREACHABLE
            if next_status is not None:
                self._set_status(next_status)
            if self.stop_event.wait(HEALTH_INTERVAL_S):
                return

    def _menu_action(self, callback: Callable[[], None], name: str) -> Callable[..., None]:
        def invoke(_icon: Any, _item: Any) -> None:
            _daemon_thread(callback, name=name)
        return invoke

    def _show_code(self, subcommand: str) -> None:
        try:
            output = self._deps.run_code(self._code_command(subcommand), int(CODE_TIMEOUT_S))
            self._deps.message_box("Marathon", output or "Kein Code ausgegeben.")
        except Exception:
            print("Fehler: Code konnte nicht erzeugt werden", file=sys.stderr)
            self._deps.message_box("Marathon", "Code konnte nicht erzeugt werden – siehe Log")

    def show_code(self, subcommand: str) -> None:
        """Generate and display one authentication code outside the menu thread."""
        if subcommand not in ("admin-code", "test-dummy-code"):
            raise ValueError("Unbekannter Code-Unterbefehl")
        _daemon_thread(lambda: self._show_code(subcommand), name=f"marathon-tray-{subcommand}")

    def request_restart(self) -> None:
        """Request a graceful server restart unless shutdown already began."""
        if not self.stop_event.is_set():
            self.restart_event.set()

    def request_stop(self) -> None:
        """Signal shutdown and wait for the service only on a bounded daemon thread."""
        with self._lock:
            if self._stopping:
                return
            self._stopping = True
        self.stop_event.set()
        self._set_status(_STATUS_STOPPING)
        _daemon_thread(self._finish_stop, name="marathon-tray-stop")

    def _finish_stop(self) -> None:
        server_thread = self._server_thread
        if server_thread is not None:
            server_thread.join(timeout=self._stop_timeout_s)
            if server_thread.is_alive():
                print("Server und Datenbank nach 180 s nicht beendet", file=self._log_file, flush=True)
        icon = self._icon
        if icon is not None:
            try:
                icon.stop()
            except Exception:
                print("Tray-Symbol konnte nicht beendet werden", file=sys.stderr)

    def _make_menu(self) -> Any:
        menu = self._deps.pystray.Menu
        item = self._deps.pystray.MenuItem
        return menu(
            item(lambda _item: f"Status: {self.status_text()}", None, enabled=False),
            item("Marathon öffnen", self._menu_action(lambda: self._deps.open_url(self._public_url), "marathon-tray-open")),
            item("Admin-Code anzeigen", self._menu_action(lambda: self.show_code("admin-code"), "marathon-tray-admin-code")),
            item("Test-Dummy-Code anzeigen", self._menu_action(lambda: self.show_code("test-dummy-code"), "marathon-tray-test-code")),
            item("Neu starten", self._menu_action(self.request_restart, "marathon-tray-restart")),
            item("Log öffnen", self._menu_action(lambda: self._deps.open_file(data_dir / "run.log"), "marathon-tray-log")),
            item("Beenden", self._menu_action(self.request_stop, "marathon-tray-quit")),
        )

    def start(self) -> None:
        """Start background workers and run pystray on the calling thread."""
        self._server_thread = threading.Thread(target=self._serve_main, name="marathon-server", daemon=True)
        self._health_thread = threading.Thread(target=self._health_main, name="marathon-health", daemon=True)
        image_path = self._root / "marathon" / "common" / "marathon.ico"
        icon = self._deps.pystray.Icon("Marathon", self._deps.load_image(image_path), "Marathon", self._make_menu())
        self._icon = icon
        self._server_thread.start()
        self._health_thread.start()
        try:
            icon.run()
        except Exception:
            self.request_stop()
            raise
        if not self._stopping:
            self.request_stop()
            if self._server_thread.is_alive():
                self._server_thread.join(timeout=self._stop_timeout_s)


def run_tray(
    *,
    serve: Callable[..., int],
    code_command: Callable[[str], list[str]],
    root: Path,
    set_child_output: Callable[[TextIO | None], None],
    deps: TrayDeps | None = None,
) -> int:
    """Run one Windows tray instance and direct service output to the rotating log."""
    deps = deps or _windows_deps()
    if not deps.acquire_mutex("Local\\MarathonServer"):
        deps.message_box("Marathon", "Marathon-Server läuft bereits")
        return 0

    original_stdout = sys.stdout
    original_stderr = sys.stderr
    log_file: TextIO | None = None
    log_path: Path | None = None
    try:
        deps.hide_console()
        data_dir.mkdir(parents=True, exist_ok=True)
        log_path = data_dir / "run.log"
        previous_log = data_dir / "run.log.1"
        if log_path.exists():
            previous_log.unlink(missing_ok=True)
            os.replace(log_path, previous_log)
        with log_path.open("w", encoding="utf-8", buffering=1) as log_file:
            sys.stdout = log_file
            sys.stderr = log_file
            try:
                set_child_output(log_file)
                config = load_server_config()
                controller = TrayController(
                    serve=serve,
                    code_command=code_command,
                    root=root,
                    config=config,
                    deps=deps,
                    log_file=log_file,
                )
                controller.start()
            finally:
                set_child_output(None)
    except Exception:
        if log_file is not None:
            try:
                if log_file.closed and log_path is not None:
                    with log_path.open("a", encoding="utf-8", buffering=1) as error_log:
                        traceback.print_exc(file=error_log)
                else:
                    traceback.print_exc(file=log_file)
                    log_file.flush()
            except Exception:
                pass
        elif original_stderr is not None:
            try:
                traceback.print_exc(file=original_stderr)
            except Exception:
                pass
        return 1
    finally:
        sys.stdout = original_stdout
        sys.stderr = original_stderr
    return 0


# EXEC
