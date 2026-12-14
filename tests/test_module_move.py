"""Tests for the move-file module."""

# IMPORTS
import errno
import threading
from pathlib import Path

import pytest

from marathon.modules import load_catalog
from marathon.modules._job import JobStopped, ModuleJob
from marathon.modules.move import MODULE, run, validate_settings


# FUNC
def _local_target(path):
    return {"location": "local", "worker_id": "wrk_1", "path": str(path)}


def _job(asset_path: Path, target: Path, stop: threading.Event | None = None, *, name_pattern: str = "", metadata=None) -> ModuleJob:
    return ModuleJob(
        str(asset_path),
        {"target": _local_target(target), "name_pattern": name_pattern},
        stop or threading.Event(),
        metadata=metadata or {},
    )


def test_catalog_contains_move_module():
    spec = next(spec for spec in load_catalog() if spec["id"] == "move")

    assert spec == {key: MODULE[key] for key in spec if key not in {"outputs_from", "profiles"}} | {
        "outputs_from": None, "profiles": [],
    }
    assert spec["has_input"] is True
    assert [output["id"] for output in spec["outputs"]] == ["success", "error"]
    assert [setting["key"] for setting in spec["settings"]] == ["target", "name_pattern", "parallel"]
    assert spec["settings"][1] == {
        "key": "name_pattern",
        "label": "Dateiname",
        "type": "text",
        "default": "",
        "help": "Leer = Originalname, z. B. {identifier}__{title}.{ext}",
    }
    assert spec["settings"][-1] == {
        "key": "parallel",
        "label": "Parallele Verarbeitung",
        "type": "number",
        "default": 1,
        "min": 1,
        "max": 16,
        "help": "So viele Assets bearbeitet ein Job gleichzeitig, jedes in einem eigenen Strom",
    }


def test_validate_settings_requires_absolute_target(tmp_path):
    assert validate_settings({"target": _local_target(tmp_path)}) == {}
    assert validate_settings({}) == {"target": "Ordner fehlt"}

@pytest.mark.parametrize("parallel", [1, 16])
def test_validate_parallel_setting_accepts_bounds(tmp_path, parallel):
    assert validate_settings({"target": _local_target(tmp_path), "parallel": parallel}) == {}


@pytest.mark.parametrize("parallel", [0, 17, 2.5, True, "2"])
def test_validate_parallel_setting_rejects_invalid_values(tmp_path, parallel):
    assert validate_settings({"target": _local_target(tmp_path), "parallel": parallel}) == {
        "parallel": "Ganze Zahl von 1 bis 16",
    }


def test_run_invalid_parallel_raises_labeled_value_error(tmp_path):
    job = ModuleJob("source", {"target": _local_target(tmp_path), "parallel": 0}, threading.Event())
    with pytest.raises(ValueError, match="Parallele Verarbeitung: Ganze Zahl von 1 bis 16"):
        run(job)


def test_run_moves_file_on_same_filesystem(tmp_path):
    source = tmp_path / "source.txt"
    target_dir = tmp_path / "target"
    target_dir.mkdir()
    source.write_text("content", encoding="utf-8")
    target = target_dir / source.name

    result = run(_job(source, target_dir))

    assert result.output == "success"
    assert result.asset_path == str(target)
    assert result.log == (f"Verschoben nach {target}",)
    assert not source.exists()
    assert target.read_text(encoding="utf-8") == "content"


def test_run_copies_and_deletes_source_on_cross_device(tmp_path, monkeypatch):
    from marathon.modules import _files

    source = tmp_path / "source.txt"
    target_dir = tmp_path / "target"
    target_dir.mkdir()
    source.write_text("content", encoding="utf-8")
    target = target_dir / source.name

    def raise_cross_device(*args, **kwargs):
        raise OSError(errno.EXDEV, "cross")

    monkeypatch.setattr(_files.os, "rename", raise_cross_device)
    result = run(_job(source, target_dir))

    assert result.output == "success"
    assert result.asset_path == str(target)
    assert result.log == (
        f"Verschoben nach {target}",
        "Quelle und Ziel liegen nicht auf demselben Laufwerk: Datei wurde kopiert und die Quelle gelöscht (ohne Checksumme)",
    )
    assert not source.exists()
    assert target.read_text(encoding="utf-8") == "content"


def test_run_reports_name_conflict_without_changing_files(tmp_path):
    source = tmp_path / "source.txt"
    target_dir = tmp_path / "target"
    target_dir.mkdir()
    source.write_text("source", encoding="utf-8")
    target = target_dir / source.name
    target.write_text("target", encoding="utf-8")

    result = run(_job(source, target_dir))

    assert result.output == "error"
    assert result.log == (f"Datei existiert bereits: {target}",)
    assert result.asset_path is None
    assert source.read_text(encoding="utf-8") == "source"
    assert target.read_text(encoding="utf-8") == "target"


def test_run_reports_os_error_and_keeps_source(tmp_path, monkeypatch):
    from marathon.modules import _files

    source = tmp_path / "source.txt"
    target_dir = tmp_path / "target"
    target_dir.mkdir()
    source.write_text("content", encoding="utf-8")

    def raise_access_denied(*args, **kwargs):
        raise OSError(errno.EACCES, "denied")

    monkeypatch.setattr(_files.os, "rename", raise_access_denied)
    result = run(_job(source, target_dir))

    assert result.output == "error"
    assert result.log[0].startswith("Verschieben fehlgeschlagen:")
    assert result.asset_path is None
    assert source.read_text(encoding="utf-8") == "content"


def test_run_reports_missing_source(tmp_path):
    target_dir = tmp_path / "target"
    target_dir.mkdir()
    source = tmp_path / "missing.txt"

    result = run(_job(source, target_dir))

    assert result.output == "error"
    assert result.log == (f"Quelldatei nicht gefunden: {source}",)
    assert result.asset_path is None


def test_run_reports_missing_target_directory(tmp_path):
    source = tmp_path / "source.txt"
    source.write_text("content", encoding="utf-8")
    target_dir = tmp_path / "missing"

    result = run(_job(source, target_dir))

    assert result.output == "error"
    assert result.log == (f"Zielordner nicht gefunden: {target_dir}",)
    assert result.asset_path is None
    assert source.read_text(encoding="utf-8") == "content"


def test_run_raises_job_stopped_before_moving_source(tmp_path):
    source = tmp_path / "source.txt"
    target_dir = tmp_path / "target"
    target_dir.mkdir()
    source.write_text("content", encoding="utf-8")
    stop = threading.Event()
    stop.set()

    with pytest.raises(JobStopped):
        run(_job(source, target_dir, stop))

    assert source.read_text(encoding="utf-8") == "content"
    assert not (target_dir / source.name).exists()


def test_run_raises_value_error_for_invalid_target(tmp_path):
    source = tmp_path / "source.txt"
    source.write_text("content", encoding="utf-8")

    with pytest.raises(ValueError, match="Zielordner: Ordner fehlt"):
        run(ModuleJob(str(source), {"target": ""}, threading.Event()))

    assert source.read_text(encoding="utf-8") == "content"


def test_run_strips_whitespace_from_target_setting(tmp_path):
    source = tmp_path / "source.txt"
    target_dir = tmp_path / "target"
    target_dir.mkdir()
    source.write_text("content", encoding="utf-8")
    target = target_dir / source.name
    job = ModuleJob(str(source), {"target": _local_target(f"  {target_dir}  ")}, threading.Event())

    result = run(job)

    assert result.output == "success"
    assert result.asset_path == str(target)
    assert not source.exists()
    assert target.read_text(encoding="utf-8") == "content"


def test_run_creates_pattern_target_and_renders_filename(tmp_path):
    source = tmp_path / "source.mxf"
    base = tmp_path / "base"
    base.mkdir()
    source.write_bytes(b"content")

    result = run(_job(
        source,
        base / "{collection}",
        name_pattern="{identifier}__{title}.{ext}",
        metadata={"collection": "sports", "identifier": "id/42", "title": "clip: one"},
    ))
    target = base / "sports" / "id_42__clip_ one.mxf"

    assert result.output == "success"
    assert result.asset_path == str(target)
    assert target.read_bytes() == b"content"
    assert not source.exists()


def test_run_pattern_target_requires_static_base(tmp_path):
    source = tmp_path / "source.mxf"
    base = tmp_path / "missing"
    source.write_bytes(b"content")

    result = run(_job(source, base / "{collection}", metadata={"collection": "sports"}))

    assert result.output == "error"
    assert result.log == (f"Zielordner nicht gefunden: {base}",)
    assert source.exists()
    assert not base.exists()


def test_run_pattern_missing_metadata_returns_error(tmp_path):
    source = tmp_path / "source.mxf"
    target_dir = tmp_path / "target"
    target_dir.mkdir()
    source.write_bytes(b"content")

    result = run(_job(source, target_dir, name_pattern="{identifier}__{title}.{ext}", metadata={"identifier": "asset-1"}))

    assert result.output == "error"
    assert result.log == ('Muster: Wert fehlt für „title“',)
    assert source.exists()


def test_validate_settings_checks_target_and_filename_patterns(tmp_path):
    errors = validate_settings({
        "target": _local_target(tmp_path / "{collection"),
        "name_pattern": "bad/name",
    })

    assert errors["target"].startswith("Muster: ungültige Klammer")
    assert errors["name_pattern"] == "Ungültiges Zeichen: /"


def test_run_rejects_dot_filename_from_pattern(tmp_path):
    source = tmp_path / "source.mxf"
    target_dir = tmp_path / "target"
    target_dir.mkdir()
    source.write_bytes(b"content")

    result = run(_job(source, target_dir, name_pattern=".."))

    assert result.output == "error"
    assert result.log == ("Ungültiger Dateiname: ..",)
    assert source.exists()
    assert list(target_dir.iterdir()) == []

def test_run_rejects_pattern_target_outside_static_base(tmp_path):
    source = tmp_path / "source.mxf"
    source.write_text("source")
    base = tmp_path / "static"
    base.mkdir()
    target = str(base / "{name}" / ".." / ".." / "outside")

    result = run(_job(source, Path(target)))

    assert result.output == "error"
    assert "statischen" in result.log[0]
    assert source.exists()
    assert not (tmp_path / "outside" / source.name).exists()

