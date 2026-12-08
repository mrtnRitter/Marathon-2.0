"""Tests for the set-metadata module."""

# IMPORTS
from threading import Event

import pytest

from marathon.modules import catalog_module
from marathon.modules._job import ModuleJob


# TESTS

def test_descriptor_matches_metadata_contract():
    module = catalog_module("set_metadata")

    assert module is not None
    assert module.MODULE == {
        "execution": "engine",
        "id": "set_metadata",
        "name": "Metadaten setzen",
        "category": "Daten",
        "icon": "tag",
        "description": "Setzt Metadaten des Assets auf feste Werte oder Muster.",
        "has_input": True,
        "outputs": [
            {"id": "success", "label": "Erfolg", "description": "Metadaten sind gesetzt"},
            {"id": "error", "label": "Fehler", "description": "Ein Wert für das Muster fehlt"},
        ],
        "settings": [{
            "key": "entries",
            "label": "Einträge",
            "type": "rows",
            "default": [],
            "add_label": "Eintrag hinzufügen",
            "columns": [
                {"key": "key", "label": "Schlüssel", "type": "text"},
                {
                    "key": "value",
                    "label": "Wert",
                    "type": "text",
                    "help": "Fester Wert oder Muster, z. B. {collection}_{name}",
                },
            ],
        }],
        "sort_order": 65,
        "instant": True,
    }


@pytest.mark.parametrize(("entries", "error"), [
    ([], "Mindestens ein Eintrag"),
    ([{"key": "Bad-Key", "value": "x"}], "Eintrag 1: Schlüssel ungültig"),
    ([{"key": "path", "value": "x"}], "Eintrag 1: Schlüssel path ist reserviert"),
    ([{"key": "name", "value": "x"}], "Eintrag 1: Schlüssel name ist reserviert"),
    ([{"key": "ext", "value": "x"}], "Eintrag 1: Schlüssel ext ist reserviert"),
    ([{"key": "tag", "value": "x"}, {"key": "tag", "value": "y"}], "Eintrag 2: Schlüssel doppelt: tag"),
    ([{"key": "tag", "value": "{"}], "Eintrag 1: Muster: ungültige Klammer an Stelle 1"),
])
def test_validate_settings_reports_contract_errors(entries, error):
    module = catalog_module("set_metadata")

    assert module.validate_settings({"entries": entries}) == {"entries": error}


def test_validate_settings_accepts_valid_entries():
    module = catalog_module("set_metadata")

    assert module.validate_settings({"entries": [
        {"key": "collection", "value": "archive"},
        {"key": "label", "value": "{collection}_{name}.{ext}"},
    ]}) == {}


def test_run_sets_fixed_values_and_renders_patterns():
    module = catalog_module("set_metadata")
    job = ModuleJob(
        "/media/clip.mov",
        {"entries": [
            {"key": "collection", "value": "archive"},
            {"key": "label", "value": "{collection}_{name}.{ext}"},
        ]},
        Event(),
        metadata={"collection": "source"},
    )

    result = module.run(job)

    assert result.output == "success"
    assert result.metadata == {"collection": "archive", "label": "source_clip.mov"}


def test_run_returns_pattern_failure_without_partial_metadata():
    module = catalog_module("set_metadata")
    job = ModuleJob(
        "/media/clip.mov",
        {"entries": [
            {"key": "label", "value": "{missing}"},
            {"key": "other", "value": "would-be-set"},
        ]},
        Event(),
        metadata={},
    )

    result = module.run(job)

    assert result.output == "error"
    assert result.metadata is None
    assert result.log == ("Muster: Wert fehlt für „missing“",)
