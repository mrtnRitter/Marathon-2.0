"""Tests for the offline production setup questions and handoff."""

# IMPORTS
import base64
import importlib
import io
import sys
import tarfile
import zipfile
from pathlib import Path
from types import ModuleType

import pytest

setup = importlib.import_module("marathon.prod.setup")


# STATIC
PUBLIC_URL = "https://marathon.example"
TRUSTED_KEY = base64.b64encode(b"x" * 32).decode("ascii")
LOCAL_CONFIG = (
    '[instance]\nrole = "prod"\n\n'
    '[proxy]\npublic_url = "https://marathon.example"\n\n'
    f'[packages]\ntrusted_keys = ["{TRUSTED_KEY}"]\n'
)


# FUNC
def _input_answers(*answers: str | BaseException):
    prompts: list[str] = []
    remaining = iter(answers)

    def input_fn(prompt: str) -> str:
        prompts.append(prompt)
        answer = next(remaining)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    return input_fn, prompts


def _payload_zip(path: Path, *, unsafe_name: str | None = None) -> Path:
    python_tar = io.BytesIO()
    with tarfile.open(fileobj=python_tar, mode="w:gz") as archive:
        contents = b"python executable"
        info = tarfile.TarInfo("python/python.exe")
        info.size = len(contents)
        archive.addfile(info, io.BytesIO(contents))
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(".build/python.tar.gz", python_tar.getvalue())
        if unsafe_name:
            archive.writestr(unsafe_name, "unsafe")
    return path


# TESTS
def test_ask_install_dir_retries_nonempty_folder_and_accepts_empty_default(tmp_path: Path) -> None:
    nonempty = tmp_path / "occupied"
    nonempty.mkdir()
    (nonempty / "other.txt").write_text("x", encoding="utf-8")
    empty = tmp_path / "empty"
    empty.mkdir()
    input_fn, prompts = _input_answers(str(nonempty), str(empty))
    messages: list[str] = []

    assert setup.ask_install_dir(input_fn, messages.append) == empty
    assert messages == [f"Ordner ist nicht leer: {nonempty}"]
    assert prompts == ["Installationsordner [C:\\Marathon]:"] * 2


def test_ask_install_dir_uses_default_and_aborts_existing_installation(tmp_path: Path) -> None:
    input_fn, _ = _input_answers("")
    assert setup.ask_install_dir(input_fn, lambda _: None) == Path(r"C:\Marathon")
    installed = tmp_path / "installed"
    installed.mkdir()
    (installed / "run.py").write_text("", encoding="utf-8")
    input_fn, _ = _input_answers(str(installed))
    with pytest.raises(setup.SetupAbort, match="Marathon ist bereits installiert"):
        setup.ask_install_dir(input_fn, lambda _: None)


def test_ask_public_url_retries_invalid_input() -> None:
    input_fn, prompts = _input_answers("http://bad.example", PUBLIC_URL)
    messages: list[str] = []
    assert setup.ask_public_url(input_fn, messages.append) == PUBLIC_URL
    assert messages == ["Öffentliche Adresse: nur https://-Adresse ohne Pfad, z. B. https://laptop-martin-r"]
    assert prompts == ["Öffentliche Adresse (z. B. https://marathon.firma.de):"] * 2


def test_ask_trusted_key_retries_empty_and_invalid_values() -> None:
    input_fn, prompts = _input_answers("", "not-a-key", TRUSTED_KEY)
    messages: list[str] = []
    assert setup.ask_trusted_key(input_fn, messages.append) == TRUSTED_KEY
    assert messages == ["ungültiger Schlüssel an Position 1", "ungültiger Schlüssel an Position 1"]
    assert prompts == ["Update-Schlüssel aus Dev (python build.py --package-key):"] * 3


@pytest.mark.parametrize(("answer", "expected"), [("J", True), ("ja", True), ("Nein", False), ("y", False), (" j ", False), ("", False)])
def test_confirm_prints_summary_and_accepts_only_j_or_ja(answer: str, expected: bool) -> None:
    lines = ["Öffentliche Adresse: https://marathon.example"]
    input_fn, prompts = _input_answers(answer)
    messages: list[str] = []
    assert setup.confirm(lines, input_fn, messages.append) is expected
    assert messages == lines
    assert prompts == ["Installation starten? [j/N] "]


def test_local_config_text_matches_specification_exactly() -> None:
    assert setup.local_config_text(PUBLIC_URL, TRUSTED_KEY) == LOCAL_CONFIG


def test_write_local_config_writes_utf8_with_lf(tmp_path: Path) -> None:
    setup.write_local_config(tmp_path, PUBLIC_URL, TRUSTED_KEY)
    path = tmp_path / "config" / "marathon.local.toml"
    assert path.read_bytes() == LOCAL_CONFIG.encode("utf-8")
    assert b"\r\n" not in path.read_bytes()


def test_linux_main_confirms_writes_config_and_hands_off(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "source"
    source.mkdir()
    root = tmp_path / "root"
    monkeypatch.setattr(setup, "_is_windows", lambda: False)
    calls: list[tuple[Path, Path]] = []

    def install(source_dir: Path, *, root: Path) -> int:
        calls.append((source_dir, root))
        assert (source_dir / "config" / "marathon.local.toml").read_text(encoding="utf-8") == LOCAL_CONFIG
        return 7

    monkeypatch.setattr(setup.linux, "install", install)
    input_fn, prompts = _input_answers(PUBLIC_URL, TRUSTED_KEY, "JA")
    messages: list[str] = []
    assert setup.main(["--source", str(source), "--root", str(root)], input_fn, messages.append) == 7
    assert calls == [(source, root)]
    assert messages[:3] == [f"Installationsordner: {root}", f"Öffentliche Adresse: {PUBLIC_URL}", f"Update-Schlüssel: {TRUSTED_KEY}"]
    assert prompts[-1] == "Installation starten? [j/N] "


def test_linux_main_no_and_eof_leave_source_unchanged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "source"
    source.mkdir()
    root = tmp_path / "root"
    monkeypatch.setattr(setup, "_is_windows", lambda: False)
    monkeypatch.setattr(setup.linux, "install", lambda *_args, **_kwargs: pytest.fail("install must not run"))
    input_fn, _ = _input_answers(PUBLIC_URL, TRUSTED_KEY, "n")
    messages: list[str] = []
    assert setup.main(["--source", str(source), "--root", str(root)], input_fn, messages.append) == 1
    assert messages[-1] == "Abgebrochen, nichts geändert"
    assert not (source / "config").exists()

    input_fn, _ = _input_answers(EOFError())
    messages = []
    assert setup.main(["--source", str(source), "--root", str(root)], input_fn, messages.append) == 1
    assert messages == ["Abgebrochen, nichts geändert"]
    assert not (source / "config").exists()


def test_linux_main_existing_root_reports_installed_without_questions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "source"
    source.mkdir()
    root = tmp_path / "root"
    root.mkdir()
    monkeypatch.setattr(setup, "_is_windows", lambda: False)
    input_fn, prompts = _input_answers()
    messages: list[str] = []
    assert setup.main(["--source", str(source), "--root", str(root)], input_fn, messages.append) == 1
    assert messages == [setup.linux.already_installed_text.format(root=root)]
    assert prompts == []


def test_windows_main_unpacks_configures_installs_and_waits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    payload = _payload_zip(tmp_path / "payload.zip")
    target = tmp_path / "install"
    monkeypatch.setattr(setup, "_is_windows", lambda: True)
    calls: list[tuple[Path, str, bool]] = []
    windows = ModuleType("marathon.prod.windows")
    windows.install = lambda path, url, *, remove_target_on_failure: calls.append((path, url, remove_target_on_failure)) or 0
    monkeypatch.setitem(sys.modules, "marathon.prod.windows", windows)
    input_fn, prompts = _input_answers(str(target), PUBLIC_URL, TRUSTED_KEY, "ja", "")
    messages: list[str] = []

    assert setup.main(["--payload", str(payload)], input_fn, messages.append) == 0
    assert calls == [(target, PUBLIC_URL, True)]
    assert (target / ".tools" / "python" / "python.exe").read_bytes() == b"python executable"
    assert (target / "config" / "marathon.local.toml").read_text(encoding="utf-8") == LOCAL_CONFIG
    assert prompts[-1] == "Enter zum Schließen"


def test_windows_main_rejects_unsafe_zip_and_removes_target(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    payload = _payload_zip(tmp_path / "unsafe.zip", unsafe_name="../escape.txt")
    target = tmp_path / "install"
    monkeypatch.setattr(setup, "_is_windows", lambda: True)
    windows = ModuleType("marathon.prod.windows")
    windows.install = lambda *_args, **_kwargs: pytest.fail("install must not run")
    monkeypatch.setitem(sys.modules, "marathon.prod.windows", windows)
    input_fn, prompts = _input_answers(str(target), PUBLIC_URL, TRUSTED_KEY, "j", "")
    messages: list[str] = []

    assert setup.main(["--payload", str(payload)], input_fn, messages.append) == 1
    assert not target.exists()
    assert messages[-1].startswith("Installation fehlgeschlagen:")
    assert prompts[-1] == "Enter zum Schließen"


def test_windows_main_existing_installation_aborts_and_still_waits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "installed"
    target.mkdir()
    run_file = target / "run.py"
    run_file.write_text("keep", encoding="utf-8")
    monkeypatch.setattr(setup, "_is_windows", lambda: True)
    input_fn, prompts = _input_answers(str(target), "")
    messages: list[str] = []

    assert setup.main(["--payload", "unused.zip"], input_fn, messages.append) == 1
    assert run_file.read_text(encoding="utf-8") == "keep"
    assert messages == [setup.linux.already_installed_text.format(root=target)]
    assert prompts[-1] == "Enter zum Schließen"


def test_windows_main_eof_aborts_and_ignores_eof_at_close(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(setup, "_is_windows", lambda: True)
    input_fn, prompts = _input_answers(EOFError(), EOFError())
    messages: list[str] = []
    assert setup.main(["--payload", "unused.zip"], input_fn, messages.append) == 1
    assert messages == ["Abgebrochen, nichts geändert"]
    assert prompts[-1] == "Enter zum Schließen"


def test_windows_install_failure_does_not_retry_installer_rollback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    payload = _payload_zip(tmp_path / "payload.zip")
    target = tmp_path / "install"
    monkeypatch.setattr(setup, "_is_windows", lambda: True)
    real_rmtree = setup.shutil.rmtree
    rollback_attempts: list[Path] = []

    def rmtree(path: Path) -> None:
        rollback_attempts.append(path)
        if len(rollback_attempts) == 1:
            raise OSError("installer rollback failed")
        real_rmtree(path)

    monkeypatch.setattr(setup.shutil, "rmtree", rmtree)
    windows = ModuleType("marathon.prod.windows")

    def install(path: Path, _url: str, *, remove_target_on_failure: bool) -> int:
        assert remove_target_on_failure
        setup.shutil.rmtree(path)
        raise RuntimeError("installer failed")

    windows.install = install
    monkeypatch.setitem(sys.modules, "marathon.prod.windows", windows)
    input_fn, _ = _input_answers(str(target), PUBLIC_URL, TRUSTED_KEY, "j", "")

    assert setup.main(["--payload", str(payload)], input_fn, lambda _: None) == 1
    assert rollback_attempts == [target]
    assert target.exists()
