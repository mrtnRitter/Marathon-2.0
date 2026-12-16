import pytest

from marathon.common.worker_paths import (
    PathMapping,
    from_worker_path,
    parse_mappings,
    share_key,
    share_root,
    to_worker_path,
    uses_mappings,
)


def test_path_mapping_and_share_helpers():
    mapping = PathMapping(r"\\srv\media", "/mnt/media")

    assert mapping.share == r"\\srv\media"
    assert mapping.local == "/mnt/media"
    assert share_key(r"\\SRV\Media") == r"\\srv\media"
    assert share_root(r"\\srv/media/x") == r"\\srv\media"
    assert share_root(r"\\srv") is None
    assert share_root(" /data/x ") is None


def test_uses_mappings_for_non_windows_platforms():
    assert uses_mappings("Linux")
    assert uses_mappings("")
    assert not uses_mappings("Windows")


def test_to_worker_path_translates_unc_and_preserves_other_paths():
    mappings = [PathMapping(r"\\srv\media", "/mnt/media")]

    assert to_worker_path(r"\\SRV\Media\in\a.mxf", "Linux", mappings) == "/mnt/media/in/a.mxf"
    assert to_worker_path(r"\\srv\media", "Linux", mappings) == "/mnt/media"
    assert to_worker_path(r"\\srv\other\a", "Linux", mappings) is None
    assert to_worker_path(r"\\srv\media\a", "", mappings) == "/mnt/media/a"
    assert to_worker_path(r"\\srv\media\a", "Windows", mappings) == r"\\srv\media\a"
    assert to_worker_path("/data/a", "Linux", mappings) == "/data/a"


def test_from_worker_path_translates_only_mapping_root_and_descendants():
    mappings = [PathMapping(r"\\srv\media", "/mnt/media")]

    assert from_worker_path("/mnt/media/out/a.mxf", "Linux", mappings) == r"\\srv\media\out\a.mxf"
    assert from_worker_path("/mnt/media", "Linux", mappings) == r"\\srv\media"
    assert from_worker_path("/mnt/media/", "Linux", mappings) == r"\\srv\media"
    assert from_worker_path("/mnt/mediax/a", "Linux", mappings) == "/mnt/mediax/a"
    assert from_worker_path("/mnt/media/out/a.mxf", "Windows", mappings) == "/mnt/media/out/a.mxf"


def test_auto_mappings_applies_only_to_linux_server_worker():
    from marathon.common.worker_paths import auto_mappings, auto_mount_root

    assert auto_mount_root == "/mnt/marathon"
    assert auto_mappings("server-worker", "Linux") == [PathMapping("*", "/mnt/marathon")]
    assert auto_mappings("server-worker", "Windows") == []
    assert auto_mappings("server-worker", "") == []
    mappings = auto_mappings("worker-linux", "Linux")
    assert mappings == []
    assert to_worker_path(r"\\srv\media\in\a.mxf", "Linux", mappings) is None


def test_to_worker_path_uses_automatic_mapping_with_original_case():
    mappings = [PathMapping("*", "/mnt/marathon")]
    assert to_worker_path(r"\\srv\media\in\a.mxf", "Linux", mappings) == "/mnt/marathon/srv/media/in/a.mxf"
    assert to_worker_path(r"\\SRV/Media", "Linux", mappings) == "/mnt/marathon/SRV/Media"


def test_from_worker_path_uses_automatic_mapping_only_below_share_root():
    mappings = [PathMapping("*", "/mnt/marathon")]
    assert from_worker_path("/mnt/marathon/srv", "Linux", mappings) == "/mnt/marathon/srv"
    assert from_worker_path("/mnt/marathon", "Linux", mappings) == "/mnt/marathon"
    assert from_worker_path("/mnt/marathon-other/srv/media", "Linux", mappings) == "/mnt/marathon-other/srv/media"
    assert from_worker_path("/mnt/marathon/srv/media/out/a.mxf", "Linux", mappings) == r"\\srv\media\out\a.mxf"
    assert from_worker_path("/mnt/marathon/SRV/Media/", "Linux", mappings) == r"\\SRV\Media"


def test_stored_mappings_take_precedence_over_automatic_mapping():
    mappings = [
        PathMapping("*", "/mnt/marathon"),
        PathMapping(r"\\srv\media", "/data/media"),
        PathMapping(r"\\files\archive", "/mnt/marathon/srv/archive"),
    ]
    assert to_worker_path(r"\\SRV\Media\in\a.mxf", "Linux", mappings) == "/data/media/in/a.mxf"
    assert from_worker_path("/data/media/out/a.mxf", "Linux", mappings) == r"\\srv\media\out\a.mxf"
    assert from_worker_path("/mnt/marathon/srv/archive/a.mxf", "Linux", mappings) == r"\\files\archive\a.mxf"


def test_parse_mappings_normalizes_values_and_allows_non_overlapping_paths():
    assert parse_mappings([{"share": r" \\srv/media\ ", "local": " /mnt/media/ "}]) == [
        PathMapping(r"\\srv\media", "/mnt/media")
    ]
    assert parse_mappings([
        {"share": r"\\srv\a", "local": "/mnt/a"},
        {"share": r"\\srv\ab", "local": "/mnt/ab"},
    ]) == [
        PathMapping(r"\\srv\a", "/mnt/a"),
        PathMapping(r"\\srv\ab", "/mnt/ab"),
    ]


def test_parse_mappings_rejects_non_list():
    with pytest.raises(ValueError) as error:
        parse_mappings({})

    assert str(error.value) == "Ungültige Zuordnung"


def test_parse_mappings_rejects_more_than_100_entries():
    mappings = [{"share": rf"\\srv\share{i}", "local": f"/mnt/share{i}"} for i in range(101)]

    with pytest.raises(ValueError) as error:
        parse_mappings(mappings)

    assert str(error.value) == "Höchstens 100 Zuordnungen"


def test_parse_mappings_rejects_invalid_entry_shape_or_types():
    invalid_entries = [
        {"share": r"\\srv\media"},
        {"share": r"\\srv\media", "local": "/mnt/media", "extra": True},
        {"share": 1, "local": "/mnt/media"},
    ]

    for entry in invalid_entries:
        with pytest.raises(ValueError) as error:
            parse_mappings([entry])
        assert str(error.value) == "Ungültige Zuordnung"


def test_parse_mappings_rejects_invalid_share():
    for share in (" bad ", "*"):
        with pytest.raises(ValueError) as error:
            parse_mappings([{"share": share, "local": "/mnt/media"}])

        assert str(error.value) == rf"Freigabe muss die Form \\server\freigabe haben: {share.strip()}"


def test_parse_mappings_rejects_invalid_worker_path():
    with pytest.raises(ValueError) as error:
        parse_mappings([{"share": r"\\srv\media", "local": " relative "}])

    assert str(error.value) == "Pfad auf dem Worker muss absolut sein, z. B. /mnt/freigabe: relative"


def test_parse_mappings_rejects_duplicate_share_case_insensitively():
    with pytest.raises(ValueError) as error:
        parse_mappings([
            {"share": r"\\srv\media", "local": "/mnt/media"},
            {"share": r" \\SRV/media\ ", "local": "/mnt/other"},
        ])

    assert str(error.value) == r"Freigabe doppelt: \\SRV\media"


def test_parse_mappings_rejects_worker_path_overlap():
    with pytest.raises(ValueError) as error:
        parse_mappings([
            {"share": r"\\srv\a", "local": "/mnt/a"},
            {"share": r"\\srv\b", "local": "/mnt/a/b"},
        ])

    assert str(error.value) == "Pfade auf dem Worker überschneiden sich: /mnt/a/b"
