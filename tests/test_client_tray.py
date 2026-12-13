import sys
import threading
import types
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from marathon.client import tray
from marathon.client.tray import TrayController, icon_active, status_text


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ({"message": "Anmeldung erforderlich", "connected": False}, "Anmeldung erforderlich"),
        ({"message": "", "connected": False}, "Keine Verbindung zum Server"),
        ({"connected": False}, "Keine Verbindung zum Server"),
        ({"connected": True, "status": None}, "Verbinde …"),
        ({"status": "idle", "approved": False}, "Wartet auf Freigabe"),
        ({"status": "stopped", "approved": True}, "Gestoppt"),
        ({"status": "stopping", "approved": True}, "Wird gestoppt"),
        ({"status": "draining", "approved": True}, "Keine neuen Jobs"),
        ({"status": "ready", "approved": True, "available": True}, "Bereit"),
        ({"status": "ready", "approved": True, "available": True, "running": 1}, "Bereit · 1 Job läuft"),
        ({"status": "ready", "approved": True, "available": True, "running": 3}, "Bereit · 3 Jobs laufen"),
        ({"status": "ready", "approved": True, "available": False, "reason": "CPU-Last zu hoch"}, "Nicht verfügbar · CPU-Last zu hoch"),
        ({"status": "ready", "approved": True, "available": False, "availability_reason": "Wartungsfenster"}, "Nicht verfügbar · Wartungsfenster"),
        ({"status": "ready", "approved": True, "available": False}, "Nicht verfügbar"),
    ],
)
def test_status_text_rules(state, expected):
    assert status_text(state) == expected


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ({"connected": True, "approved": True, "status": "ready", "available": True}, True),
        ({"status": "ready", "available": True}, False),
        ({"connected": False, "approved": True, "status": "ready", "available": True}, False),
        ({"connected": True, "approved": False, "status": "ready", "available": True}, False),
        ({"connected": True, "approved": True, "status": "stopped", "available": True}, False),
        ({"connected": True, "approved": True, "status": "ready", "available": False}, False),
    ],
)
def test_icon_active_rules(state, expected):
    assert icon_active(state) is expected


def test_icon_path_uses_meipass_when_frozen(monkeypatch, tmp_path):
    monkeypatch.setattr(tray.sys, "frozen", True, raising=False)
    monkeypatch.setattr(tray.sys, "_MEIPASS", str(tmp_path), raising=False)

    assert tray._get_icon_path() == tmp_path / "marathon" / "common" / "marathon.ico"


def test_icon_path_is_module_relative_when_not_frozen(monkeypatch, tmp_path):
    monkeypatch.setattr(tray.sys, "frozen", False, raising=False)
    monkeypatch.setattr(tray.sys, "_MEIPASS", str(tmp_path), raising=False)

    assert tray._get_icon_path() == Path(tray.__file__).resolve().parents[1] / "common" / "marathon.ico"


def test_make_image_active_uses_scaled_marathon_icon():
    controller = TrayController(lambda: None, lambda: None)
    controller.set_status({
        "connected": True, "approved": True, "status": "ready", "available": True,
    })

    actual = controller._make_image(Image, ImageDraw)
    with Image.open(tray._get_icon_path()) as source:
        expected = source.convert("RGBA").resize((64, 64))

    assert actual.size == (64, 64)
    assert actual.tobytes() == expected.tobytes()


def test_make_image_inactive_is_grayscale_with_reduced_alpha():
    controller = TrayController(lambda: None, lambda: None)
    controller.set_status({"connected": True, "approved": True, "status": "ready", "available": False})

    actual = controller._make_image(Image, ImageDraw)
    with Image.open(tray._get_icon_path()) as source:
        original = source.convert("RGBA").resize((64, 64))

    original_pixels = original.tobytes()
    actual_pixels = actual.tobytes()
    for offset in range(0, len(actual_pixels), 4):
        red, green, blue, alpha = actual_pixels[offset:offset + 4]
        assert red == green == blue
        assert alpha <= original_pixels[offset + 3] * 0.55 + 1


def test_missing_marathon_icon_falls_back_to_status_circle(monkeypatch, tmp_path, caplog):
    monkeypatch.setattr(tray, "_get_icon_path", lambda: tmp_path / "missing.ico")
    controller = TrayController(lambda: None, lambda: None)
    controller.set_status({"connected": False})

    first = controller._make_image(Image, ImageDraw)
    second = controller._make_image(Image, ImageDraw)

    assert first.getpixel((32, 32)) == (205, 48, 48, 255)
    assert second.getpixel((32, 32)) == (205, 48, 48, 255)
    assert sum("Unable to load worker tray icon" in record.message for record in caplog.records) == 1


class FakeMenu:
    SEPARATOR = object()

    def __init__(self, *items):
        self.items = items


class FakeMenuItem:
    def __init__(self, text, action=None, **kwargs):
        self.text = text
        self.action = action
        self.kwargs = kwargs


FakePystray = types.ModuleType("pystray")
FakePystray.Menu = FakeMenu
FakePystray.MenuItem = FakeMenuItem
FakePystray.Icon = object


class FakeIcon:
    def __init__(self, name, icon, title, menu):
        self.name = name
        self.icon = icon
        self.title = title
        self.menu = menu
        self.stopped = False
        self.run_called = False
        self.update_count = 0
        self.run_started = threading.Event()
        self.run_release = threading.Event()

    def run(self):
        self.run_called = True
        self.run_started.set()
        self.run_release.wait(5)

    def stop(self):
        self.stopped = True
        self.run_release.set()

    def update_menu(self):
        self.update_count += 1


def test_tray_menu_status_tooltip_and_quit(monkeypatch, tmp_path):
    monkeypatch.setattr(tray, "_get_icon_path", lambda: tmp_path / "missing.ico")
    import sys
    monkeypatch.setitem(sys.modules, "pystray", FakePystray)
    opened, quit_called = [], []
    quit_finished = threading.Event()
    icons = []
    icon_created = threading.Event()

    def factory(name, image, title, menu):
        icon = FakeIcon(name, image, title, menu)
        icons.append(icon)
        icon_created.set()
        return icon

    def on_quit():
        quit_called.append(True)
        quit_finished.set()

    controller = TrayController(
        lambda: opened.append(True), on_quit, factory, on_control=lambda _action: None
    )
    controller.set_status({"status": "ready", "approved": True, "available": True})
    run_thread = threading.Thread(target=controller.run)
    run_thread.start()
    assert icon_created.wait(1)
    icon = icons[0]
    assert icon.run_started.wait(1)
    assert icon.title == "Marathon-Worker – Bereit"
    assert icon.icon.size == (64, 64)
    assert icon.icon.getpixel((32, 32)) == (40, 155, 75, 255)
    assert icon.menu.items[0].text == "Worker-Einstellungen öffnen"
    assert icon.menu.items[0].kwargs["default"] is True
    assert icon.menu.items[1] is FakeMenu.SEPARATOR
    assert [item.text for item in icon.menu.items[2:5]] == ["Starten", "Keine neuen Jobs", "Jobs abbrechen"]
    assert icon.menu.items[5].text(icon.menu.items[5]) == "Status: Bereit"
    assert icon.menu.items[5].kwargs["enabled"] is False
    assert icon.menu.items[6] is FakeMenu.SEPARATOR
    assert icon.menu.items[7].text == "Beenden"

    controller.set_status({"connected": False})
    assert icon.title == "Marathon-Worker – Keine Verbindung zum Server"
    assert icon.menu.items[5].text(icon.menu.items[5]) == "Status: Keine Verbindung zum Server"
    assert icon.icon.getpixel((32, 32)) == (205, 48, 48, 255)

    for state, color in (
        ({"status": "ready", "approved": True, "available": False}, (232, 145, 35, 255)),
        ({"status": "draining", "approved": True}, (232, 145, 35, 255)),
        ({"status": "stopped", "approved": True}, (128, 128, 128, 255)),
        ({"status": "ready", "approved": False}, (128, 128, 128, 255)),
    ):
        controller.set_status(state)
        assert icon.icon.getpixel((32, 32)) == color

    icon.menu.items[7].action(icon, icon.menu.items[7])
    assert quit_finished.wait(1)
    assert quit_called == [True]
    assert icon.stopped
    previous_title = icon.title
    controller.set_status({"status": "ready", "approved": True, "available": True})
    assert icon.title == previous_title
    run_thread.join(1)
    assert not run_thread.is_alive()


def test_open_settings_uses_one_daemon_thread_and_ignores_duplicate_click(monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, "pystray", FakePystray)
    started = threading.Event()
    release = threading.Event()
    calls = []
    icon_box = []
    icon_created = threading.Event()

    def factory(name, image, title, menu):
        icon = FakeIcon(name, image, title, menu)
        icon_box.append(icon)
        icon_created.set()
        return icon

    def open_settings():
        calls.append(threading.current_thread())
        started.set()
        release.wait(2)

    controller = TrayController(open_settings, lambda: None, factory)
    run_thread = threading.Thread(target=controller.run)
    run_thread.start()
    assert icon_created.wait(1)
    assert icon_box[0].run_started.wait(1)
    item = icon_box[0].menu.items[0]
    item.action(icon_box[0], item)
    assert started.wait(1)
    item.action(icon_box[0], item)
    assert len(calls) == 1
    assert calls[0] is not threading.current_thread()
    assert calls[0].daemon
    release.set()
    calls[0].join(1)
    controller.stop()
    run_thread.join(1)
    assert not run_thread.is_alive()


def test_quit_action_returns_while_shutdown_callback_is_waiting():
    release = threading.Event()
    callback_started = threading.Event()
    callback_threads = []

    def on_quit():
        callback_threads.append(threading.current_thread())
        callback_started.set()
        release.wait(2)

    controller = TrayController(lambda: None, on_quit)
    action = threading.Thread(target=controller._quit, args=(None, None))
    action.start()
    try:
        action.join(0.1)
        assert not action.is_alive()
        assert callback_started.wait(1)
        assert callback_threads[0] is not action
        assert callback_threads[0].daemon
    finally:
        release.set()
        action.join(1)
        if callback_threads:
            callback_threads[0].join(1)


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ({}, (False, False, False)),
        ({"connected": False, "status": "ready", "approved": True}, (False, False, False)),
        ({"connected": True, "status": None, "approved": True}, (False, False, False)),
        ({"connected": True, "status": "stopped", "approved": True}, (True, False, False)),
        ({"connected": True, "status": "draining", "approved": True}, (True, False, True)),
        ({"connected": True, "status": "stopping", "approved": True}, (False, False, False)),
        ({"connected": True, "status": "ready", "approved": True}, (False, True, True)),
        ({"connected": True, "status": "stopped", "approved": False}, (False, False, False)),
    ],
)
def test_control_menu_enabled_rules(monkeypatch, tmp_path, state, expected):
    import sys
    monkeypatch.setattr(tray, "_get_icon_path", lambda: tmp_path / "missing.ico")
    monkeypatch.setitem(sys.modules, "pystray", FakePystray)
    icons = []
    created = threading.Event()

    def factory(name, image, title, menu):
        icon = FakeIcon(name, image, title, menu)
        icons.append(icon)
        created.set()
        return icon

    controller = TrayController(lambda: None, lambda: None, factory, on_control=lambda _action: None)
    controller.set_status(state)
    run_thread = threading.Thread(target=controller.run)
    run_thread.start()
    assert created.wait(1)
    icon = icons[0]
    assert icon.run_started.wait(1)
    items = {
        item.text: item for item in icon.menu.items
        if item is not FakeMenu.SEPARATOR and isinstance(item.text, str)
    }
    actual = tuple(items[label].kwargs["enabled"](items[label]) for label in ("Starten", "Keine neuen Jobs", "Jobs abbrechen"))
    assert actual == expected
    controller.stop()
    run_thread.join(1)
    assert not run_thread.is_alive()


@pytest.mark.parametrize(
    ("label", "action", "status"),
    [("Starten", "start", "stopped"), ("Keine neuen Jobs", "stop-drain", "ready"), ("Jobs abbrechen", "stop-now", "draining")],
)
def test_control_action_runs_in_one_daemon_thread_and_ignores_duplicate_click(
    monkeypatch, label, action, status
):
    import sys
    monkeypatch.setitem(sys.modules, "pystray", FakePystray)
    started = threading.Event()
    release = threading.Event()
    calls = []
    icons = []
    created = threading.Event()

    def factory(name, image, title, menu):
        icon = FakeIcon(name, image, title, menu)
        icons.append(icon)
        created.set()
        return icon

    def on_control(action):
        calls.append((action, threading.current_thread()))
        started.set()
        release.wait(2)

    controller = TrayController(lambda: None, lambda: None, factory, on_control=on_control)
    controller.set_status({
        "connected": True, "approved": True, "status": status, "available": True,
    })
    run_thread = threading.Thread(target=controller.run)
    run_thread.start()
    assert created.wait(1)
    icon = icons[0]
    assert icon.run_started.wait(1)
    item = next(
        item for item in icon.menu.items
        if item is not FakeMenu.SEPARATOR and item.text == label
    )
    item.action(icon, item)
    assert started.wait(1)
    item.action(icon, item)
    assert len(calls) == 1
    assert calls[0][0] == action
    assert calls[0][1] is not threading.current_thread()
    assert calls[0][1].daemon
    release.set()
    calls[0][1].join(1)
    controller.stop()
    run_thread.join(1)
    assert not run_thread.is_alive()
