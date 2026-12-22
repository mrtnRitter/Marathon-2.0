"""Check the layout fixture used by the UI setting order tests."""

# IMPORTS
import json
from pathlib import Path

from marathon.modules import load_catalog


# CONFIG
fixture_path = Path(__file__).resolve().parents[1] / 'ui/tests/fixtures/module_setting_layouts.json'


# FUNC
def _catalog_layouts() -> dict[str, list[dict[str, str | None]]]:
    return {
        module['id']: [{'key': setting['key'], 'layout': setting.get('layout')} for setting in module['settings']]
        for module in sorted(load_catalog(), key=lambda item: item['id'])
    }


def test_module_setting_layouts_match_catalog() -> None:
    """Keep the fixture in module ID order and each setting list in schema order."""
    fixture = json.loads(fixture_path.read_text(encoding='utf-8'))
    assert list(fixture.items()) == list(_catalog_layouts().items()), (
        'ui/tests/fixtures/module_setting_layouts.json veraltet – aus dem Katalog neu erzeugen'
    )
