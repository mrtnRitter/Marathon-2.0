"""Shared helpers for filename and path patterns."""

# IMPORTS
from collections.abc import Mapping
import posixpath
import re
from typing import Any

# CONFIG
_KEY_RE = re.compile(r"[a-z][a-z0-9_]{0,63}\Z")
_INVALID_VALUE_CHARS = frozenset('<>:"/\\|?*')
_INVALID_NAME_CHARS = _INVALID_VALUE_CHARS

# FUNC
class PatternError(ValueError):
    """A pattern contains invalid placeholder syntax or a missing value."""


def _tokenize(pattern: str) -> list[tuple[bool, str]]:
    """Return literal and placeholder tokens, decoding escaped braces."""
    tokens: list[tuple[bool, str]] = []
    literal: list[str] = []
    index = 0

    def flush_literal() -> None:
        if literal:
            tokens.append((False, "".join(literal)))
            literal.clear()

    while index < len(pattern):
        char = pattern[index]
        if char == "{" and pattern[index:index + 2] == "{{":
            literal.append("{")
            index += 2
            continue
        if char == "}" and pattern[index:index + 2] == "}}":
            literal.append("}")
            index += 2
            continue
        if char == "{":
            flush_literal()
            closing = pattern.find("}", index + 1)
            nested = pattern.find("{", index + 1)
            if nested != -1 and (closing == -1 or nested < closing):
                raise PatternError(f"Muster: ungültige Klammer an Stelle {nested + 1}")
            if closing == -1:
                raise PatternError(f"Muster: ungültige Klammer an Stelle {index + 1}")
            key = pattern[index + 1:closing]
            if _KEY_RE.fullmatch(key) is None:
                raise PatternError(f"Muster: ungültiger Schlüssel „{key}“")
            tokens.append((True, key))
            index = closing + 1
            continue
        if char == "}":
            raise PatternError(f"Muster: ungültige Klammer an Stelle {index + 1}")
        literal.append(char)
        index += 1

    flush_literal()
    return tokens


def has_pattern(text: str) -> bool:
    """Return whether text contains at least one valid placeholder."""
    return any(is_placeholder for is_placeholder, _ in _tokenize(text))


def pattern_keys(pattern: str) -> list[str]:
    """Return unique placeholder keys in their first-occurrence order."""
    keys: list[str] = []
    seen: set[str] = set()
    for is_placeholder, value in _tokenize(pattern):
        if is_placeholder and value not in seen:
            seen.add(value)
            keys.append(value)
    return keys


def validate_pattern(pattern: str) -> str | None:
    """Return the syntax error message, or None when the pattern is valid."""
    try:
        _tokenize(pattern)
    except PatternError as error:
        return str(error)
    return None


def _usable_value(value: Any) -> str | None:
    if isinstance(value, str):
        return value if value.strip() else None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return None


def _safe_value(value: str) -> str:
    return "".join("_" if ord(char) < 32 or char in _INVALID_VALUE_CHARS else char for char in value)


def render_pattern(
    pattern: str,
    metadata: Mapping[str, Any],
    file_path: str | None,
    extra: Mapping[str, str] | None = None,
) -> str:
    """Render a pattern using extra values, file fields, then metadata."""
    filename = posixpath.basename(file_path.replace("\\", "/")) if file_path is not None else ""
    name, extension = posixpath.splitext(filename)
    if not extension:
        name = filename
    extension = extension[1:] if extension else ""
    values = {"name": name if file_path is not None else None, "ext": extension or None}
    rendered: list[str] = []

    for is_placeholder, text in _tokenize(pattern):
        if not is_placeholder:
            rendered.append(text)
            continue
        if extra is not None and text in extra:
            value = extra[text]
        elif text in values:
            value = values[text]
        else:
            value = metadata.get(text)
        usable = _usable_value(value)
        if usable is None:
            raise PatternError(f"Muster: Wert fehlt für „{text}“")
        rendered.append(_safe_value(usable))

    return "".join(rendered)


def static_base(path: str) -> str:
    """Return the static directory prefix before the first placeholder."""
    tokens = _tokenize(path)
    if not any(is_placeholder for is_placeholder, _ in tokens):
        return path
    first_placeholder = next(index for index, token in enumerate(tokens) if token[0])
    prefix = "".join(value for is_placeholder, value in tokens[:first_placeholder] if not is_placeholder)
    separator = max(prefix.rfind("/"), prefix.rfind("\\"))
    return prefix[:separator] if separator >= 0 else ""


def check_name_text(pattern: str) -> str | None:
    """Return the first forbidden character error in the fixed pattern text."""
    try:
        tokens = _tokenize(pattern)
    except PatternError as error:
        return str(error)
    for is_placeholder, text in tokens:
        if is_placeholder:
            continue
        for char in text:
            if ord(char) < 32:
                return "Steuerzeichen nicht erlaubt"
            if char in _INVALID_NAME_CHARS:
                return f"Ungültiges Zeichen: {char}"
    return None
