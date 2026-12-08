"""Tests for structured local and network path settings."""

# IMPORTS
import pytest

from marathon.common.path_ref import PathRef, parse_path_ref, path_location, path_ref_dict, validate_path_ref
from marathon.modules.watchfolder.rules import validate_settings as validate_watch_settings


# TESTS

def test_parse_network_and_local_strings():
    assert parse_path_ref(r"  \\server\share\ingest  ") == PathRef(
        "network", None, r"\\server\share\ingest"
    )
    assert parse_path_ref(r"  D:\Ingest  ") == PathRef("local", None, r"D:\Ingest")
    assert path_location(r"  \\server\share") == "network"
    assert path_location(r"D:\Ingest") == "local"


def test_parse_local_mapping_and_path_ref_dict_round_trip():
    value = {"location": "local", "worker_id": "wrk_1", "path": r" D:\Ingest "}
    ref = PathRef("local", "wrk_1", r"D:\Ingest")
    assert parse_path_ref(value) == ref
    serialized = path_ref_dict(ref)
    assert serialized == {"location": "local", "worker_id": "wrk_1", "path": r"D:\Ingest"}
    assert parse_path_ref(serialized) == ref
    assert validate_path_ref(value) is None


def test_validate_local_string_requires_a_worker():
    assert validate_path_ref(r"D:\Ingest") == (
        "Kein Rechner gewählt – „Auf diesen Rechner umstellen“ oder einen Worker wählen"
    )


def test_parse_path_ref_rejects_unknown_key():
    with pytest.raises(ValueError, match=r"^Pfad: unbekannte Angabe: extra$"):
        parse_path_ref({"path": r"D:\Ingest", "extra": True})


@pytest.mark.parametrize("value", [42, {"path": 42}])
def test_parse_path_ref_requires_a_text_path(value):
    with pytest.raises(ValueError, match=r"^Pfad erwartet$"):
        parse_path_ref(value)


@pytest.mark.parametrize("worker_id", [42, ""])
def test_parse_path_ref_requires_a_nonempty_worker_id(worker_id):
    with pytest.raises(ValueError, match=r"^Rechner: Text erwartet$"):
        parse_path_ref({"path": r"D:\Ingest", "worker_id": worker_id})


@pytest.mark.parametrize(
    "value",
    [
        {"path": r"D:\Ingest", "location": "other"},
        {"path": r"D:\Ingest", "location": "network"},
    ],
)
def test_parse_path_ref_rejects_location_mismatch(value):
    with pytest.raises(ValueError, match=r"^Ort passt nicht zum Pfad$"):
        parse_path_ref(value)


def test_parse_path_ref_rejects_worker_for_network_path():
    with pytest.raises(ValueError, match=r"^Netzwerkpfade gehören zu keinem Rechner$"):
        parse_path_ref({"path": r"\\server\share", "worker_id": "wrk_1"})


def test_validate_path_ref_uses_existing_path_rules():
    assert validate_path_ref("relative") == (
        "Pfad muss absolut sein, z. B. D:\\Ingest oder \\\\server\\freigabe"
    )
    assert validate_path_ref(r"\\server\share") is None


def test_watchfolder_settings_accept_structured_and_network_paths():
    assert validate_watch_settings({"path": {"location": "local", "worker_id": "wrk_1", "path": r"D:\Ingest"}}) == {}
    assert validate_watch_settings({"path": r"D:\Ingest"}) == {
        "path": "Kein Rechner gewählt – „Auf diesen Rechner umstellen“ oder einen Worker wählen"
    }
    assert validate_watch_settings({"path": r"\\server\share"}) == {}
