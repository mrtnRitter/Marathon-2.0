# IMPORTS
from collections.abc import Mapping
import unicodedata


# FUNC
def clean_client_hints(value: object) -> dict[str, object] | None:
    """Return supported, length-limited client hints in a stable shape."""
    if not isinstance(value, Mapping):
        return None

    cleaned: dict[str, object] = {"brands": [], "platform": "", "platform_version": ""}

    try:
        brands = value.get("brands")
        if isinstance(brands, list) and len(brands) <= 10 and all(
            isinstance(brand, str) and len(brand) <= 100 for brand in brands
        ):
            cleaned["brands"] = list(brands)
    except Exception:
        pass

    for field in ("platform", "platform_version"):
        try:
            text = value.get(field)
            if isinstance(text, str) and len(text) <= 100:
                cleaned[field] = text
        except Exception:
            pass

    return cleaned


def _browser_from_hints(hints: dict[str, object] | None) -> str | None:
    if hints is None:
        return None

    brands = hints["brands"]
    if not isinstance(brands, list):
        return None

    candidates = [
        brand for brand in brands
        if isinstance(brand, str)
        and brand
        and not ("not" in brand.casefold() and "brand" in brand.casefold())
    ]
    non_chromium = [brand for brand in candidates if brand.casefold() != "chromium"]
    if non_chromium:
        brand = non_chromium[0]
    elif candidates:
        brand = candidates[0]
    else:
        return None

    return {
        "google chrome": "Chrome",
        "microsoft edge": "Edge",
        "opera": "Opera",
        "brave": "Brave",
    }.get(brand.casefold(), brand)


def _browser_from_user_agent(user_agent: str) -> str:
    if "Edg/" in user_agent:
        return "Edge"
    if "OPR/" in user_agent:
        return "Opera"
    if "Firefox/" in user_agent:
        return "Firefox"
    if "Chrome/" in user_agent:
        return "Chrome"
    if "Safari/" in user_agent and "Version/" in user_agent:
        return "Safari"
    return "Unbekannter Browser"


def _system_from_hints(hints: dict[str, object] | None) -> str | None:
    if hints is None:
        return None

    platform = hints["platform"]
    if not isinstance(platform, str) or not platform:
        return None
    if platform == "Windows":
        version = hints["platform_version"]
        major_text = version.split(".", 1)[0] if isinstance(version, str) else ""
        major = int(major_text) if major_text.isascii() and major_text.isdigit() else None
        if major is not None and major >= 13:
            return "Windows 11"
        if major is not None and 1 <= major <= 12:
            return "Windows 10"
        return "Windows"
    if platform == "Chrome OS":
        return "ChromeOS"
    return platform


def _system_from_user_agent(user_agent: str) -> str:
    if "iPhone" in user_agent:
        return "iOS"
    if "iPad" in user_agent:
        return "iPadOS"
    if "Windows" in user_agent:
        return "Windows"
    if "Macintosh" in user_agent or "Mac OS X" in user_agent:
        return "macOS"
    if "Android" in user_agent:
        return "Android"
    if "CrOS" in user_agent:
        return "ChromeOS"
    if "Linux" in user_agent:
        return "Linux"
    return "Unbekanntes System"


def device_label(user_agent: str | None, hints: Mapping[str, object] | None) -> str:
    """Build a short browser and system label from a user agent and client hints."""
    ua = user_agent if isinstance(user_agent, str) else ""
    cleaned = clean_client_hints(hints)
    browser = _browser_from_hints(cleaned) or _browser_from_user_agent(ua)
    system = _system_from_hints(cleaned) or _system_from_user_agent(ua)
    label = f"{browser} · {system}"
    label = "".join(character for character in label if unicodedata.category(character) != "Cc")
    return f"{label[:79]}…" if len(label) > 80 else label
