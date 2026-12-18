"""Evaluate and validate the shared profile form field contract."""

# IMPORTS
from collections.abc import Mapping, Sequence
from copy import deepcopy
from math import isfinite
from typing import Any


# FUNC
def get_value(values: Mapping[str, Any], key: str) -> tuple[bool, Any]:
    """Read a dotted path, distinguishing a missing key from a stored None."""
    current: Any = values
    for part in key.split("."):
        if not isinstance(current, Mapping) or part not in current:
            return False, None
        current = current[part]
    return True, current


def visible_fields(fields: Sequence[Mapping[str, Any]], values: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Return visible fields in descriptor order, using defaults only for missing condition values."""
    by_key = {field["key"]: field for field in fields}
    visibility: dict[str, bool] = {}

    def is_visible(key: str) -> bool:
        if key not in visibility:
            # Dependencies that lead back to this field cannot make it visible.
            visibility[key] = False
            visibility[key] = all(
                matches(source, allowed) for source, allowed in by_key.get(key, {}).get("visible_if", {}).items()
            )
        return visibility[key]

    def matches(source: str, allowed: list[Any]) -> bool:
        if not is_visible(source):
            return False
        present, value = get_value(values, source)
        source_field = by_key.get(source, {})
        if not present or (not source_field.get("required") and _is_empty(value)):
            if "default" not in source_field:
                return False
            value = source_field["default"]
        return value in allowed

    return [field for field in fields if is_visible(field["key"])]


def _copy_values(values: Mapping[str, Any]) -> dict[str, Any]:
    return {key: _copy_values(value) if isinstance(value, Mapping) else deepcopy(value) for key, value in values.items()}


def _discard_path(values: dict[str, Any], path: list[str]) -> bool:
    key, *remaining = path
    if key not in values:
        return False
    if remaining:
        child = values[key]
        if not isinstance(child, dict) or not _discard_path(child, remaining):
            return False
        if child:
            return True
    del values[key]
    return True


def _is_empty(value: Any) -> bool:
    return value is None or value == ""


def prune_values(fields: Sequence[Mapping[str, Any]], values: Mapping[str, Any]) -> dict[str, Any]:
    """Copy profile values without hidden, info, or empty optional fields and remove emptied parents."""
    visible_keys = {field["key"] for field in visible_fields(fields, values)}
    result = _copy_values(values)
    for field in fields:
        key = field["key"]
        present, value = get_value(values, key)
        if present and (key not in visible_keys or field["type"] == "info" or (
            not field.get("required") and _is_empty(value)
        )):
            _discard_path(result, key.split("."))
    return result


def _valid_number(value: Any, field: Mapping[str, Any]) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return (
        (isinstance(value, int) or isfinite(value))
        and ("min" not in field or value >= field["min"])
        and ("max" not in field or value <= field["max"])
    )


def field_errors(fields: Sequence[Mapping[str, Any]], values: Mapping[str, Any]) -> dict[str, str]:
    """Return validation errors for visible inputs in descriptor order."""
    errors: dict[str, str] = {}
    for field in visible_fields(fields, values):
        key, field_type = field["key"], field["type"]
        if field_type == "info":
            continue
        present, value = get_value(values, key)
        if not present or _is_empty(value):
            if field.get("required"):
                errors[key] = "Pflichtfeld"
        elif field_type == "number" and not _valid_number(value, field):
            errors[key] = "Ungültige Zahl"
        elif field_type == "select" and value not in field.get("options", []):
            errors[key] = "Ungültige Auswahl"
        elif (field_type == "bool" and not isinstance(value, bool)) or (field_type == "text" and not isinstance(value, str)):
            errors[key] = "Ungültiger Wert"
    return errors
