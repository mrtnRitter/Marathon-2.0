"""Tests for the delete-file worker module."""

# IMPORTS
import os
import threading

import pytest

from marathon.modules import delete_file
from marathon.modules._job import JobStopped, ModuleJob


# FUNC
def _path_ref(path):
    return {"location": "local", "worker_id": "worker-1", "path": str(path)}


def _job(target, allowed_root, *, source="Datei oder Ordner des Assets", metadata=None, metadata_key=""):
    settings = {
        "allowed_root": _path_ref(allowed_root),
        "source": source,
        "metadata_key": metadata_key,
    }
    return ModuleJob(
        asset_path=str(target), settings=settings, stop=threading.Event(), metadata=metadata or {},
    )


# TESTS
def test_delete_file_below_allowed_root(tmp_path):
    root = tmp_path / "allowed"
    root.mkdir()
    target = root / "master.mov"
    target.write_text("master", encoding="utf-8")

    result = delete_file.run(_job(target, root))

    assert result.output == "success"
    assert result.log == (f"Gelöscht: {target}",)
    assert not target.exists()


def test_delete_directory_recursively_logs_deleted_file_count(tmp_path):
    root = tmp_path / "allowed"
    target = root / "render"
    (target / "nested").mkdir(parents=True)
    (target / "one.mov").write_text("1", encoding="utf-8")
    (target / "nested" / "two.mov").write_text("2", encoding="utf-8")

    result = delete_file.run(_job(target, root))

    assert result.output == "success"
    assert result.log == (f"Gelöscht: {target} (2 Dateien)",)
    assert not target.exists()


def test_delete_path_from_metadata(tmp_path):
    root = tmp_path / "allowed"
    root.mkdir()
    target = root / "master.mov"
    target.write_text("master", encoding="utf-8")

    result = delete_file.run(_job(
        root / "asset.mov", root, source="Pfad aus Metadatum", metadata_key="restore_master",
        metadata={"restore_master": str(target)},
    ))

    assert result.output == "success"
    assert result.log == (f"Gelöscht: {target}",)
    assert not target.exists()


def test_metadata_path_missing_or_empty_is_reported(tmp_path):
    root = tmp_path / "allowed"
    root.mkdir()
    job = _job(root / "asset.mov", root, source="Pfad aus Metadatum", metadata_key="restore_master")

    result = delete_file.run(job)

    assert result.output == "error"
    assert result.log == ("Metadatum fehlt: restore_master",)


def test_target_equal_to_allowed_root_is_rejected(tmp_path):
    root = tmp_path / "allowed"
    root.mkdir()

    result = delete_file.run(_job(root, root))

    assert result.output == "error"
    assert result.log == (f"Außerhalb des erlaubten Bereichs: {root}",)
    assert root.is_dir()


@pytest.mark.parametrize("relative_target", ["outside", "allowed/../outside"])
def test_target_outside_allowed_root_is_rejected_even_with_parent_segments(tmp_path, relative_target):
    root = tmp_path / "allowed"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.write_text("keep", encoding="utf-8")
    target = tmp_path / relative_target

    result = delete_file.run(_job(target, root))

    assert result.output == "error"
    assert result.log[0].startswith("Außerhalb des erlaubten Bereichs: ")
    assert outside.read_text(encoding="utf-8") == "keep"


def test_missing_allowed_root_is_reported(tmp_path):
    root = tmp_path / "missing-root"
    target = root / "target.mov"

    result = delete_file.run(_job(target, root))

    assert result.output == "error"
    assert result.log == (f"Erlaubter Bereich nicht gefunden: {root}",)


@pytest.mark.parametrize("link_kind", ["target", "intermediate"])
def test_symlink_in_target_path_is_rejected_without_touching_link_target(tmp_path, link_kind):
    root = tmp_path / "allowed"
    root.mkdir()
    external = tmp_path / "external"
    external.mkdir()
    protected = external / "master.mov"
    protected.write_text("keep", encoding="utf-8")
    if link_kind == "target":
        link = root / "master.mov"
        link.symlink_to(protected)
        target = link
    else:
        link = root / "alias"
        link.symlink_to(external, target_is_directory=True)
        target = link / "master.mov"

    result = delete_file.run(_job(target, root))

    assert result.output == "error"
    assert result.log == (f"Pfad enthält eine Verknüpfung: {link}",)
    assert protected.read_text(encoding="utf-8") == "keep"
    assert link.is_symlink()


def test_symlink_inside_deleted_directory_is_removed_without_following_it(tmp_path):
    root = tmp_path / "allowed"
    target_dir = root / "render"
    target_dir.mkdir(parents=True)
    external = tmp_path / "external.mov"
    external.write_text("keep", encoding="utf-8")
    link = target_dir / "external.mov"
    link.symlink_to(external)
    (target_dir / "inside.mov").write_text("delete", encoding="utf-8")

    result = delete_file.run(_job(target_dir, root))

    assert result.output == "success"
    assert result.log == (f"Gelöscht: {target_dir} (1 Dateien)",)
    assert not target_dir.exists()
    assert external.read_text(encoding="utf-8") == "keep"


def test_missing_target_is_reported(tmp_path):
    root = tmp_path / "allowed"
    root.mkdir()
    target = root / "missing.mov"

    result = delete_file.run(_job(target, root))

    assert result.output == "error"
    assert result.log == (f"Nicht gefunden: {target}",)


def test_stop_before_directory_entry_raises_and_keeps_entry(tmp_path, monkeypatch):
    root = tmp_path / "allowed"
    target_dir = root / "render"
    target_dir.mkdir(parents=True)
    entry = target_dir / "inside.mov"
    entry.write_text("keep", encoding="utf-8")
    calls = 0

    def stop_on_entry(_stop):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise JobStopped

    monkeypatch.setattr(delete_file, "check_stop", stop_on_entry)

    with pytest.raises(JobStopped):
        delete_file.run(_job(target_dir, root))

    assert entry.read_text(encoding="utf-8") == "keep"
    assert target_dir.is_dir()


def test_validate_settings_accepts_valid_values(tmp_path):
    root = tmp_path / "allowed"

    assert delete_file.validate_settings({
        "allowed_root": _path_ref(root),
        "source": "Datei oder Ordner des Assets",
        "metadata_key": "",
    }) == {}


@pytest.mark.parametrize(("settings", "expected_key", "expected_error"), [
    ({"allowed_root": "relative", "source": "Datei oder Ordner des Assets"}, "allowed_root", None),
    ({"allowed_root": "/tmp/root", "source": "falsch"}, "source", "Ungültige Auswahl"),
    ({"allowed_root": "/tmp/root", "source": "Pfad aus Metadatum"}, "metadata_key", "Schlüssel fehlt oder ist ungültig"),
    ({"allowed_root": "/tmp/root", "source": "Pfad aus Metadatum", "metadata_key": "Bad-Key"}, "metadata_key", "Schlüssel fehlt oder ist ungültig"),
])
def test_validate_settings_reports_invalid_fields(settings, expected_key, expected_error):
    errors = delete_file.validate_settings(settings)

    assert expected_key in errors
    if expected_error is not None:
        assert errors[expected_key] == expected_error


def test_module_descriptor_matches_collect_delete_contract():
    assert delete_file.MODULE["id"] == "delete_file"
    assert delete_file.MODULE["name"] == "Löschen"
    assert delete_file.MODULE["category"] == "Dateien"
    assert delete_file.MODULE["icon"] == "trash"
    assert delete_file.MODULE["execution"] == "worker"
    assert delete_file.MODULE["has_input"] is True
    assert delete_file.MODULE["sort_order"] == 55
    assert delete_file.MODULE["description"] == (
        "Löscht die Datei oder den Ordner des Assets oder einen Pfad aus einem Metadatum – "
        "nur unterhalb des erlaubten Bereichs."
    )
    assert delete_file.MODULE["outputs"] == [
        {"id": "success", "label": "Erfolg", "description": "Gelöscht"},
        {"id": "error", "label": "Fehler", "description": "Nicht gelöscht"},
    ]
    assert [setting["key"] for setting in delete_file.MODULE["settings"]] == [
        "allowed_root", "source", "metadata_key",
    ]


def test_non_absolute_target_is_rejected(tmp_path):
    root = tmp_path / "allowed"
    root.mkdir()

    result = delete_file.run(_job("relative.mov", root))

    assert result.output == "error"
    assert result.log == ("Pfad ist nicht absolut: relative.mov",)


def test_allowed_root_symlink_is_rejected(tmp_path):
    real_root = tmp_path / "real"
    real_root.mkdir()
    root_link = tmp_path / "allowed"
    root_link.symlink_to(real_root, target_is_directory=True)
    real_target = real_root / "master.mov"
    real_target.write_text("keep", encoding="utf-8")
    target = root_link / "master.mov"

    result = delete_file.run(_job(target, root_link))

    assert result.output == "error"
    assert result.log == (f"Erlaubter Bereich nicht gefunden: {root_link}",)
    assert real_target.read_text(encoding="utf-8") == "keep"
