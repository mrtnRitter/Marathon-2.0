# IMPORTS
import logging
import sys
import threading
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any


# CONFIG
_APP_NAME = "Marathon-Worker"
def _get_icon_path() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "marathon" / "common" / "marathon.ico"
    return Path(__file__).resolve().parents[1] / "common" / "marathon.ico"


# INIT
main_log = logging.getLogger(__name__)


# FUNC
def status_text(state: Mapping[str, Any]) -> str:
    """Format the worker state for the tray menu and tooltip."""
    message = state.get("message")
    if message:
        return str(message)
    if state.get("connected") is False:
        return "Keine Verbindung zum Server"
    status = state.get("status")
    if status is None:
        return "Verbinde …"
    if state.get("approved") is False:
        return "Wartet auf Freigabe"
    if status == "stopped":
        return "Gestoppt"
    if status == "stopping":
        return "Wird gestoppt"
    if status == "draining":
        return "Keine neuen Jobs"
    if status == "ready" and not state.get("available"):
        reason = str(state.get("reason") or state.get("availability_reason") or "").strip()
        return f"Nicht verfügbar · {reason}" if reason else "Nicht verfügbar"
    if status == "ready":
        running = int(state.get("running") or 0)
        if running > 0:
            noun = "Job läuft" if running == 1 else "Jobs laufen"
            return f"Bereit · {running} {noun}"
        return "Bereit"
    return "Verbinde …"


def icon_active(state: Mapping[str, Any]) -> bool:
    """Return whether the worker state qualifies for the active tray symbol."""
    return (
        state.get("connected") is True
        and state.get("approved") is True
        and state.get("status") == "ready"
        and bool(state.get("available"))
    )


def _status_color(state: Mapping[str, Any]) -> tuple[int, int, int]:
    if state.get("connected") is False:
        return (205, 48, 48)
    status = state.get("status")
    if status == "stopped" or state.get("approved") is False:
        return (128, 128, 128)
    if status in ("stopping", "draining"):
        return (232, 145, 35)
    if status == "ready":
        return (40, 155, 75) if state.get("available") else (232, 145, 35)
    return (128, 128, 128)


class TrayController:
    """Manage the worker tray icon and its thread-safe status updates."""

    def __init__(
        self,
        on_open_settings: Callable[[], None],
        on_quit: Callable[[], None],
        icon_factory: Callable[..., Any] | None = None,
        *,
        on_link_browser: Callable[[], None] | None = None,
        on_control: Callable[[str], None] | None = None,
    ) -> None:
        """Create a tray controller without importing optional UI dependencies."""
        self._on_open_settings = on_open_settings
        self._on_quit = on_quit
        self._on_link_browser = on_link_browser
        self._on_control = on_control
        self._icon_factory = icon_factory
        self._lock = threading.RLock()
        self._status: dict[str, Any] = {}
        self._icon: Any | None = None
        self._image_modules: tuple[Any, Any] | None = None
        self._base_image: Any | None = None
        self._image_load_attempted = False
        self._stopped = False
        self._run_started = False
        self._settings_running = False
        self._link_running = False
        self._control_running: set[str] = set()
        self._quit_running = False

    def _tooltip(self) -> str:
        return f"{_APP_NAME} – {status_text(self._status)}"

    def _make_image(self, image_module: Any, draw_module: Any) -> Any:
        if not self._image_load_attempted:
            self._image_load_attempted = True
            icon_path = _get_icon_path()
            try:
                with image_module.open(icon_path) as source:
                    self._base_image = source.convert("RGBA").resize((64, 64))
            except (OSError, ValueError) as error:
                main_log.warning(
                    "Unable to load worker tray icon %s; using status circle: %s", icon_path, error,
                )

        if self._base_image is not None:
            if icon_active(self._status):
                return self._base_image.copy()
            luminance, alpha = self._base_image.convert("LA").split()
            faded_alpha = alpha.point(lambda value: round(value * 0.55))
            return image_module.merge("LA", (luminance, faded_alpha)).convert("RGBA")

        image = image_module.new("RGBA", (64, 64), (0, 0, 0, 0))
        draw_module.Draw(image).ellipse((6, 6, 58, 58), fill=_status_color(self._status))
        return image

    def _open_settings(self, _icon: Any, _item: Any) -> None:
        with self._lock:
            if self._stopped or self._settings_running:
                return
            self._settings_running = True

        def invoke() -> None:
            try:
                self._on_open_settings()
            except Exception:
                main_log.exception("Unable to open worker settings")
            finally:
                with self._lock:
                    self._settings_running = False

        thread = threading.Thread(target=invoke, name="marathon-worker-settings", daemon=True)
        try:
            thread.start()
        except RuntimeError:
            with self._lock:
                self._settings_running = False
            main_log.exception("Unable to start worker settings action")

    def _link_browser(self, _icon: Any, _item: Any) -> None:
        with self._lock:
            if self._stopped or self._link_running or self._on_link_browser is None:
                return
            self._link_running = True

        def invoke() -> None:
            try:
                self._on_link_browser()
            except Exception:
                main_log.exception("Unable to connect browser to worker")
            finally:
                with self._lock:
                    self._link_running = False

        thread = threading.Thread(target=invoke, name="marathon-worker-link", daemon=True)
        try:
            thread.start()
        except RuntimeError:
            with self._lock:
                self._link_running = False
            main_log.exception("Unable to start browser link action")

    def _control_enabled(self, action: str) -> bool:
        with self._lock:
            if self._stopped or self._on_control is None or self._status.get("connected") is not True:
                return False
            status = self._status.get("status")
            if action == "start":
                return self._status.get("approved") is True and status in ("stopped", "draining")
            if action == "stop-drain":
                return status == "ready"
            if action == "stop-now":
                return status in ("ready", "draining")
            return False

    def _control_action(self, action: str, _icon: Any, _item: Any) -> None:
        with self._lock:
            if not self._control_enabled(action) or action in self._control_running:
                return
            self._control_running.add(action)

        def invoke() -> None:
            try:
                self._on_control(action)
            except Exception:
                main_log.exception("Worker-Aktion fehlgeschlagen: %s", action)
            finally:
                with self._lock:
                    self._control_running.discard(action)

        thread = threading.Thread(
            target=invoke, name=f"marathon-worker-control-{action}", daemon=True
        )
        try:
            thread.start()
        except RuntimeError:
            with self._lock:
                self._control_running.discard(action)
            main_log.exception("Worker-Aktion konnte nicht gestartet werden: %s", action)

    def _quit(self, _icon: Any, _item: Any) -> None:
        with self._lock:
            if self._stopped or self._quit_running:
                return
            self._quit_running = True
            self._stopped = True
            icon = self._icon

        if icon is not None:
            try:
                icon.stop()
            except Exception:
                main_log.exception("Unable to stop tray icon")

        def invoke() -> None:
            try:
                self._on_quit()
            except Exception:
                main_log.exception("Unable to stop worker")
            finally:
                with self._lock:
                    self._quit_running = False

        thread = threading.Thread(target=invoke, name="marathon-worker-quit", daemon=True)
        try:
            thread.start()
        except RuntimeError:
            with self._lock:
                self._quit_running = False
            main_log.exception("Unable to start worker shutdown action")

    def run(self) -> None:
        """Run the tray icon on the calling thread until it is stopped."""
        import pystray
        from PIL import Image, ImageDraw

        with self._lock:
            if self._stopped or self._run_started:
                return
            self._run_started = True
            image_modules = (Image, ImageDraw)
            image = self._make_image(*image_modules)
            menu_items = [
                pystray.MenuItem("Worker-Einstellungen öffnen", self._open_settings, default=True),
            ]
            if self._on_link_browser is not None:
                menu_items.append(
                    pystray.MenuItem("Mit diesem Browser verbinden", self._link_browser)
                )
            menu_items.append(pystray.Menu.SEPARATOR)
            if self._on_control is not None:
                menu_items.extend([
                    pystray.MenuItem(
                        "Starten", lambda icon, item: self._control_action("start", icon, item),
                        enabled=lambda _item: self._control_enabled("start"),
                    ),
                    pystray.MenuItem(
                        "Keine neuen Jobs", lambda icon, item: self._control_action("stop-drain", icon, item),
                        enabled=lambda _item: self._control_enabled("stop-drain"),
                    ),
                    pystray.MenuItem(
                        "Jobs abbrechen", lambda icon, item: self._control_action("stop-now", icon, item),
                        enabled=lambda _item: self._control_enabled("stop-now"),
                    ),
                ])
            menu_items.extend([
                pystray.MenuItem(
                    lambda _item: f"Status: {status_text(self._status)}",
                    None,
                    enabled=False,
                ),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Beenden", self._quit),
            ])
            menu = pystray.Menu(*menu_items)
            factory = self._icon_factory if self._icon_factory is not None else pystray.Icon
            icon = factory(_APP_NAME, image, self._tooltip(), menu)
            self._icon = icon
            self._image_modules = image_modules

        try:
            icon.run()
        finally:
            with self._lock:
                self._run_started = False
                self._stopped = True

    def set_status(self, state: Mapping[str, Any]) -> None:
        """Store a status and refresh a running icon unless it has been stopped."""
        with self._lock:
            if self._stopped:
                return
            self._status = dict(state)
            if self._icon is None or self._image_modules is None:
                return
            self._icon.title = self._tooltip()
            self._icon.icon = self._make_image(*self._image_modules)
            self._icon.update_menu()

    def stop(self) -> None:
        """Stop the icon and ignore any subsequent status updates."""
        with self._lock:
            if self._stopped:
                return
            self._stopped = True
            icon = self._icon
        if icon is not None:
            icon.stop()
