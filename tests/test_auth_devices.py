from types import MappingProxyType

import pytest

from marathon.server.auth.devices import clean_client_hints, device_label


WINDOWS_CHROME = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36"
)


@pytest.mark.parametrize("value", [None, [], "hints", 1])
def test_clean_client_hints_rejects_non_mapping(value):
    assert clean_client_hints(value) is None


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ({}, {"brands": [], "platform": "", "platform_version": ""}),
        (
            {"brands": ["Google Chrome"], "platform": "Windows", "platform_version": "15.0.0"},
            {"brands": ["Google Chrome"], "platform": "Windows", "platform_version": "15.0.0"},
        ),
        ({"brands": "Google Chrome"}, {"brands": [], "platform": "", "platform_version": ""}),
        ({"brands": ["A"] * 11}, {"brands": [], "platform": "", "platform_version": ""}),
        ({"brands": ["A", 1]}, {"brands": [], "platform": "", "platform_version": ""}),
        ({"platform": "P" * 101}, {"brands": [], "platform": "", "platform_version": ""}),
        ({"platform_version": "V" * 101}, {"brands": [], "platform": "", "platform_version": ""}),
        (
            {"brands": ["B" * 101], "platform": 1, "platform_version": None},
            {"brands": [], "platform": "", "platform_version": ""},
        ),
    ],
)
def test_clean_client_hints_normalizes_fields(value, expected):
    assert clean_client_hints(value) == expected


def test_clean_client_hints_accepts_read_only_mapping():
    mapped = MappingProxyType({"brands": ["Google Chrome"], "platform": "Windows"})
    assert clean_client_hints(mapped) == {
        "brands": ["Google Chrome"], "platform": "Windows", "platform_version": ""
    }


def test_device_label_uses_user_agent_without_hints():
    assert device_label(WINDOWS_CHROME, None) == "Chrome · Windows"


def test_device_label_uses_brand_and_windows_client_hints():
    hints = {
        "brands": ["Not)A;Brand", "Chromium", "Google Chrome"],
        "platform": "Windows",
        "platform_version": "15.0.0",
    }
    assert device_label(WINDOWS_CHROME, hints) == "Chrome · Windows 11"


@pytest.mark.parametrize(
    ("brands", "expected_browser"),
    [
        (["Chromium", "Not A(Brand"], "Chromium"),
        (["Comet", "Chromium"], "Comet"),
    ],
)
def test_device_label_prefers_non_chromium_brand(brands, expected_browser):
    hints = {"brands": brands, "platform": "Windows", "platform_version": "15.0.0"}
    assert device_label("", hints) == f"{expected_browser} · Windows 11"


@pytest.mark.parametrize(
    ("version", "expected_system"),
    [("10.0.0", "Windows 10"), ("0.3.0", "Windows"), ("x", "Windows")],
)
def test_device_label_maps_windows_major_version(version, expected_system):
    hints = {"platform": "Windows", "platform_version": version}
    assert device_label("", hints) == f"Unbekannter Browser · {expected_system}"


@pytest.mark.parametrize(
    ("user_agent", "hints", "expected"),
    [
        ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) Edg/120.0", None, "Edge · Windows"),
        ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) Firefox/120.0", None, "Firefox · Windows"),
        (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Version/17.0 Safari/605.1.15",
            None,
            "Safari · macOS",
        ),
        (
            "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Version/17.0 Mobile Safari/604.1",
            None,
            "Safari · iOS",
        ),
        (
            "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/120.0 Mobile Safari/537.36",
            None,
            "Chrome · Android",
        ),
        ("Mozilla/5.0 (X11; CrOS x86_64 15662.0.0) AppleWebKit/537.36 Chrome/120.0 Safari/537.36", None, "Chrome · ChromeOS"),
        ("Chrome/120.0", {"platform": "Chrome OS"}, "Chrome · ChromeOS"),
    ],
)
def test_device_label_detects_browser_and_system(user_agent, hints, expected):
    assert device_label(user_agent, hints) == expected


@pytest.mark.parametrize("user_agent", ["", None])
def test_device_label_unknown_without_user_agent_or_hints(user_agent):
    assert device_label(user_agent, None) == "Unbekannter Browser · Unbekanntes System"


def test_device_label_truncates_long_brand():
    result = device_label("", {"brands": ["B" * 100], "platform": "Linux"})
    assert len(result) <= 80
    assert result.endswith("…")
