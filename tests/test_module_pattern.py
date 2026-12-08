import re

import pytest

from marathon.modules._pattern import (
    PatternError,
    check_name_text,
    has_pattern,
    pattern_keys,
    render_pattern,
    static_base,
    validate_pattern,
)


def test_render_uses_metadata_name_extension_and_extra():
    rendered = render_pattern(
        "{title}_{name}.{ext}_{rendition}",
        {"title": "Winter", "name": "metadata-name", "ext": "wrong"},
        r"D:\source\clip.final.mov",
        {"rendition": "proxy"},
    )
    assert rendered == "Winter_clip.final.mov_proxy"


def test_render_priority_is_extra_then_file_fields_then_metadata():
    rendered = render_pattern(
        "{name}|{ext}|{same}",
        {"name": "meta-name", "ext": "meta-ext", "same": "metadata"},
        "/source/file.mov",
        {"name": "extra-name", "ext": "extra-ext", "same": "extra"},
    )
    assert rendered == "extra-name|extra-ext|extra"
    assert render_pattern("{name}.{ext}", {}, "/source/file.mov", {"name": "override"}) == "override.mov"


def test_escaped_braces_are_literal():
    assert pattern_keys("{{literal}}-{item}-{{again}}") == ["item"]
    assert render_pattern("{{literal}}-{item}-{{again}}", {"item": "value"}, None) == "{literal}-value-{again}"
    assert has_pattern("{{literal}}-{item}") is True
    assert has_pattern("{{literal}} and }}") is False


def test_pattern_keys_are_ordered_and_unique():
    assert pattern_keys("{first}-{second}-{first}") == ["first", "second"]


def test_render_accepts_strings_numbers_and_original_string_spacing():
    assert render_pattern("{text}|{integer}|{number}", {"text": "  value  ", "integer": 12, "number": 2.5}, None) == "  value  |12|2.5"


def test_render_treats_absent_and_invalid_values_as_missing():
    for metadata in ({}, {"value": "  "}, {"value": True}, {"value": None}, {"value": ["x"]}):
        with pytest.raises(PatternError, match="^Muster: Wert fehlt für „value“$"):
            render_pattern("{value}", metadata, None)


def test_empty_file_extension_is_missing():
    for file_path in (None, "/source/no_extension", "/source/trailing."):
        with pytest.raises(PatternError, match="^Muster: Wert fehlt für „ext“$"):
            render_pattern("{ext}", {}, file_path)


def test_render_sanitizes_only_inserted_values():
    rendered = render_pattern("fixed:/<>{value}", {"value": 'a<>:"/\\|?*\x01b'}, None)
    assert rendered == "fixed:/<>a__________b"


def test_pattern_syntax_errors_and_invalid_keys():
    errors = (
        ("abc{open", "Muster: ungültige Klammer an Stelle 4"),
        ("abc}tail", "Muster: ungültige Klammer an Stelle 4"),
        ("{outer{inner}}", "Muster: ungültige Klammer an Stelle 7"),
        ("{Upper}", "Muster: ungültiger Schlüssel „Upper“"),
    )
    for pattern, expected in errors:
        assert validate_pattern(pattern) == expected
        with pytest.raises(PatternError, match="^" + re.escape(expected) + "$"):
            pattern_keys(pattern)


def test_validate_pattern_returns_none_for_valid_patterns():
    assert validate_pattern("{{literal}}-{valid_2}") is None


def test_static_base_uses_last_separator_before_first_placeholder():
    assert static_base(r"\\srv\share\a\{x}\b") == r"\\srv\share\a"
    assert static_base(r"D:\a\{x}") == r"D:\a"
    assert static_base("/mnt/a/{x}_y") == "/mnt/a"
    assert static_base("/mnt/a/file") == "/mnt/a/file"
    assert static_base("dir/{{literal}}-{x}/tail") == "dir"


def test_check_name_text_checks_only_fixed_text_and_unescapes_braces():
    assert check_name_text("safe-{value}-also_safe") is None
    assert check_name_text("safe-{{literal}}") is None
    assert check_name_text("fixed?-{value}") == "Ungültiges Zeichen: ?"
    assert check_name_text("fixed\x01-{value}") == "Steuerzeichen nicht erlaubt"

