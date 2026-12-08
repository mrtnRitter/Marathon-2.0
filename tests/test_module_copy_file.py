"""Tests for the file-copy module."""

# IMPORTS
import hashlib
import threading

import pytest

import marathon.modules._files as files
from marathon.modules._job import JobStopped, ModuleJob
from marathon.modules.copy_file import MODULE, run, validate_settings


# FUNC
def _local_target(path):
    return {"location": "local", "worker_id": "wrk_1", "path": str(path)}


def _job(source, settings, stop=None, metadata=None):
    settings = dict(settings)
    if isinstance(settings.get("target"), str):
        settings["target"] = _local_target(settings["target"])
    return ModuleJob(str(source), settings, stop or threading.Event(), metadata=metadata or {})


def test_module_catalog_entry():
    assert MODULE["has_input"] is True
    assert [output["id"] for output in MODULE["outputs"]] == ["success", "original", "error"]
    assert MODULE["outputs"][0]["description"] == "Die Kopie läuft als neues Asset weiter"
    assert MODULE["outputs"][1] == {
        "id": "original",
        "label": "Original",
        "description": "Das bisherige Asset läuft weiter",
    }
    assert MODULE["description"] == (
        "Kopiert die Datei des Assets unter ihrem Originalnamen in den Zielordner. "
        "Die Kopie läuft als neues Asset über „Erfolg“ weiter, das bisherige Asset über „Original“."
    )
    assert [setting["key"] for setting in MODULE["settings"]] == ["target", "name_pattern", "checksum", "numbered", "parallel"]
    assert MODULE["settings"][1] == {
        "key": "name_pattern",
        "label": "Dateiname",
        "type": "text",
        "default": "",
        "help": "Leer = Originalname, z. B. {identifier}__{title}.{ext}",
    }
    assert MODULE["settings"][-1] == {
        "key": "parallel",
        "label": "Parallele Verarbeitung",
        "type": "number",
        "default": 1,
        "min": 1,
        "max": 16,
        "help": "So viele Assets bearbeitet ein Job gleichzeitig, jedes in einem eigenen Strom",
    }
    assert MODULE["settings"][2]["options"] == ["Keine", "MD5", "SHA-256"]


def test_validate_settings(tmp_path):
    assert validate_settings({"target": _local_target(tmp_path)}) == {}
    assert validate_settings({}) == {"target": "Ordner fehlt"}
    assert validate_settings({"target": _local_target(tmp_path), "checksum": "CRC"}) == {
        "checksum": "Ungültige Auswahl",
    }
    assert validate_settings({"target": _local_target(tmp_path), "numbered": "ja"}) == {
        "numbered": "Ja oder Nein erwartet",
    }

@pytest.mark.parametrize("parallel", [1, 16])
def test_validate_parallel_setting_accepts_bounds(tmp_path, parallel):
    assert validate_settings({"target": _local_target(tmp_path), "parallel": parallel}) == {}


@pytest.mark.parametrize("parallel", [0, 17, 2.5, True, "2"])
def test_validate_parallel_setting_rejects_invalid_values(tmp_path, parallel):
    assert validate_settings({"target": _local_target(tmp_path), "parallel": parallel}) == {
        "parallel": "Ganze Zahl von 1 bis 16",
    }


def test_run_invalid_parallel_raises_labeled_value_error(tmp_path):
    source = tmp_path / "a.mxf"
    with pytest.raises(ValueError, match="Parallele Verarbeitung: Ganze Zahl von 1 bis 16"):
        run(_job(source, {"target": _local_target(tmp_path), "parallel": 0}))


def test_run_copies_without_checksum(tmp_path):
    source = tmp_path / "a.mxf"
    target_dir = tmp_path / "target"
    target_dir.mkdir()
    data = b"file contents"
    source.write_bytes(data)

    result = run(_job(source, {"target": str(target_dir)}))
    target = target_dir / "a.mxf"

    assert result.output == "original"
    assert result.log == (f"Kopiert nach {target}",)
    assert len(result.spawned) == 1
    assert result.spawned[0].path == str(target)
    assert result.spawned[0].output == "success"
    assert result.spawned[0].log == (f"Kopie von {source}",)
    assert result.asset_path is None
    assert source.exists()
    assert target.read_bytes() == data


@pytest.mark.parametrize(("checksum", "algorithm"), [("MD5", "md5"), ("SHA-256", "sha256")])
def test_run_logs_checksum(tmp_path, checksum, algorithm):
    source = tmp_path / "a.mxf"
    target_dir = tmp_path / "target"
    target_dir.mkdir()
    data = b"file contents"
    source.write_bytes(data)

    result = run(_job(source, {"target": str(target_dir), "checksum": checksum}))

    assert result.log == (
        f"Kopiert nach {target_dir / source.name}",
        f"{checksum} geprüft: {getattr(hashlib, algorithm)(data).hexdigest()}",
    )


def test_run_conflict_without_numbering(tmp_path):
    source = tmp_path / "a.mxf"
    target_dir = tmp_path / "target"
    target_dir.mkdir()
    target = target_dir / source.name
    source.write_bytes(b"source")
    target.write_bytes(b"keep")

    result = run(_job(source, {"target": str(target_dir)}))

    assert result.output == "error"
    assert result.log == (f"Datei existiert bereits: {target}",)
    assert result.spawned == ()
    assert target.read_bytes() == b"keep"


def test_run_conflict_with_numbering(tmp_path):
    source = tmp_path / "a.mxf"
    target_dir = tmp_path / "target"
    target_dir.mkdir()
    source.write_bytes(b"source")
    (target_dir / source.name).write_bytes(b"keep")

    result = run(_job(source, {"target": str(target_dir), "numbered": True}))

    assert result.output == "original"
    assert result.spawned[0].path.endswith("a_1.mxf")


def test_run_checksum_mismatch_returns_error_and_removes_target(tmp_path, monkeypatch):
    source = tmp_path / "a.mxf"
    target_dir = tmp_path / "target"
    target_dir.mkdir()
    source.write_bytes(b"source")
    monkeypatch.setattr(files, "_file_digest", lambda path, algorithm, stop: "0")

    result = run(_job(source, {"target": str(target_dir), "checksum": "MD5"}))

    assert result.output == "error"
    assert result.log[0].startswith("Checksumme stimmt nicht")
    assert result.spawned == ()
    assert not (target_dir / source.name).exists()


def test_run_missing_source(tmp_path):
    source = tmp_path / "missing.mxf"
    target_dir = tmp_path / "target"
    target_dir.mkdir()

    result = run(_job(source, {"target": str(target_dir)}))

    assert result.output == "error"
    assert result.log == (f"Quelldatei nicht gefunden: {source}",)
    assert result.spawned == ()


def test_run_missing_target_directory(tmp_path):
    source = tmp_path / "a.mxf"
    target_dir = tmp_path / "missing"
    source.write_bytes(b"source")

    result = run(_job(source, {"target": str(target_dir)}))

    assert result.output == "error"
    assert result.log == (f"Zielordner nicht gefunden: {target_dir}",)
    assert result.spawned == ()


def test_run_respects_stop_before_copy(tmp_path):
    source = tmp_path / "a.mxf"
    target_dir = tmp_path / "target"
    target_dir.mkdir()
    source.write_bytes(b"source")
    stop = threading.Event()
    stop.set()

    with pytest.raises(JobStopped):
        run(_job(source, {"target": str(target_dir)}, stop))

    assert not (target_dir / source.name).exists()


def test_run_invalid_target_raises_labeled_value_error(tmp_path):
    source = tmp_path / "a.mxf"
    source.write_bytes(b"source")

    with pytest.raises(ValueError, match="Zielordner: Ordner fehlt"):
        run(_job(source, {"target": ""}))


def test_run_creates_pattern_target_and_renders_filename(tmp_path):
    source = tmp_path / "source.mxf"
    base = tmp_path / "base"
    base.mkdir()
    source.write_bytes(b"source")

    result = run(_job(
        source,
        {"target": str(base / "{collection}"), "name_pattern": "{identifier}__{title}.{ext}"},
        metadata={"collection": "sports", "identifier": "id/42", "title": "clip: one"},
    ))
    target = base / "sports" / "id_42__clip_ one.mxf"

    assert result.output == "original"
    assert result.spawned[0].path == str(target)
    assert target.read_bytes() == b"source"


def test_run_pattern_target_requires_static_base(tmp_path):
    source = tmp_path / "source.mxf"
    base = tmp_path / "missing"
    source.write_bytes(b"source")

    result = run(_job(source, {"target": str(base / "{collection}")} , metadata={"collection": "sports"}))

    assert result.output == "error"
    assert result.log == (f"Zielordner nicht gefunden: {base}",)
    assert not base.exists()


def test_run_pattern_missing_metadata_returns_error(tmp_path):
    source = tmp_path / "source.mxf"
    target_dir = tmp_path / "target"
    target_dir.mkdir()
    source.write_bytes(b"source")

    result = run(_job(source, {"target": str(target_dir), "name_pattern": "{identifier}__{title}.{ext}"}, metadata={"identifier": "asset-1"}))

    assert result.output == "error"
    assert result.log == ('Muster: Wert fehlt für „title“',)
    assert not (target_dir / source.name).exists()


def test_validate_settings_checks_target_and_filename_patterns(tmp_path):
    target = _local_target(tmp_path / "{collection")
    errors = validate_settings({"target": target, "name_pattern": "bad/name"})

    assert errors["target"].startswith("Muster: ungültige Klammer")
    assert errors["name_pattern"] == "Ungültiges Zeichen: /"


def test_run_rejects_dot_filename_from_pattern(tmp_path):
    source = tmp_path / "source.mxf"
    target_dir = tmp_path / "target"
    target_dir.mkdir()
    source.write_bytes(b"source")

    result = run(_job(source, {"target": str(target_dir), "name_pattern": ".."}))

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

    result = run(_job(source, {"target": target}))

    assert result.output == "error"
    assert "statischen" in result.log[0]
    assert source.exists()
    assert not (tmp_path / "outside" / source.name).exists()

