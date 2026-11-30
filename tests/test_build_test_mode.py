import sys
from pathlib import Path

import pytest

import build


def test_test_steps_are_exactly_the_test_setup():
    assert [step for _, step in build.test_steps] == [
        build.setup_venv,
        build.setup_test_packages,
        build.install_node,
        build.install_postgres,
        build.install_caddy,
        build.install_ui_dependencies,
    ]


def test_test_mode_runs_test_steps_and_prints_commands(monkeypatch, capsys):
    calls = []
    test_steps = tuple((f"Testschritt {index}", lambda index=index: calls.append(index)) for index in range(1, 7))
    monkeypatch.setattr(sys, "argv", ["build.py", "--test"])
    monkeypatch.setattr(build, "check_python", lambda: None)
    monkeypatch.setattr(build, "check_required_files", lambda: None)
    monkeypatch.setattr(build, "test_steps", test_steps)
    monkeypatch.setattr(build, "steps", (("Unerwarteter Build", lambda: pytest.fail("normal steps ausgeführt")),))

    assert build.main() == 0

    output = capsys.readouterr().out
    assert calls == [1, 2, 3, 4, 5, 6]
    assert "Fertig. Tests:" in output
    for command in build.test_commands():
        assert f"  {command}" in output


def test_test_and_client_are_exclusive(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["build.py", "--test", "--client"])

    with pytest.raises(SystemExit) as error:
        build.main()

    assert error.value.code == 2


def test_test_commands():
    commands = build.test_commands()

    assert len(commands) == 3
    assert commands[0].endswith("-m pytest -q -n auto")
    assert all(not Path(token.strip("\" ")).is_absolute() for command in commands for token in command.split())


def test_test_packages_install_then_skip(tmp_path, monkeypatch, capsys):
    requirements_file = tmp_path / "requirements" / "test.txt"
    requirements_file.parent.mkdir()
    requirements_file.write_text("httpx==1.2.3\n", encoding="utf-8")
    monkeypatch.setattr(build, "build_dir", tmp_path / ".build")
    monkeypatch.setattr(build, "test_requirements_file", requirements_file)
    commands = []
    monkeypatch.setattr(build, "run", lambda command, **kwargs: commands.append(command))

    build.setup_test_packages()
    assert len(commands) == 1
    assert "-m" in commands[0] and "pip" in commands[0] and "install" in commands[0]
    assert str(requirements_file) in commands[0]
    assert build.stamp_matches("test-requirements", build.file_hash(requirements_file))

    build.setup_test_packages()
    assert len(commands) == 1
    assert "Testpakete aktuell, übersprungen" in capsys.readouterr().out

    requirements_file.write_text("httpx==1.2.4\n", encoding="utf-8")
    build.setup_test_packages()
    assert len(commands) == 2
    assert build.stamp_matches("test-requirements", build.file_hash(requirements_file))
