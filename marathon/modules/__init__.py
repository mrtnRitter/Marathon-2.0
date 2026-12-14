"""Discover and validate Marathon module descriptors."""

# IMPORTS
from collections.abc import Callable, Iterable, Mapping, Sequence
from copy import deepcopy
from importlib import import_module
from pkgutil import iter_modules
from types import ModuleType
from typing import Any

from marathon.common.path_ref import PathRef, parse_path_ref


# CONFIG
required_keys = (
    "id", "name", "category", "icon", "description", "has_input", "outputs", "settings", "sort_order",
)
execution_values = ("worker", "engine", "none")


# EXCEPTIONS
class CatalogError(Exception):
    """Raised when a module catalog descriptor is invalid."""


# FUNC
def _load_modules() -> list[ModuleType]:
    """Import direct module packages and modules, excluding private names."""
    return [
        import_module(f"{__name__}.{module_info.name}")
        for module_info in iter_modules(__path__)
        if not module_info.name.startswith("_")
    ]


def build_catalog(modules: Iterable[ModuleType]) -> list[dict[str, Any]]:
    """Validate module descriptors and return independent, sorted catalog specs."""
    specs = []
    seen_ids = set()
    for module in modules:
        if not hasattr(module, "MODULE"):
            continue
        descriptor = module.MODULE
        for key in required_keys:
            if key not in descriptor:
                raise CatalogError(f"Modul {module.__name__}: Schlüssel fehlt: {key}")
        type_id = descriptor["id"]
        if type_id in seen_ids:
            raise CatalogError(f"Modultyp-ID doppelt: {type_id}")
        seen_ids.add(type_id)
        execution = descriptor.get("execution", "none")
        if execution not in execution_values:
            raise CatalogError(f"Modul {module.__name__}: ungültige execution: {execution}")
        profiles = descriptor.get("profiles", [])
        if not isinstance(profiles, list) or any(
            not isinstance(profile, Mapping)
            or not isinstance(profile.get("kind"), str) or not profile["kind"]
            or not isinstance(profile.get("label"), str) or not profile["label"]
            or not isinstance(profile.get("fields"), list)
            or any(
                not isinstance(field, Mapping)
                or not isinstance(field.get("key"), str) or not field["key"]
                or not isinstance(field.get("label"), str) or not field["label"]
                or field.get("type") not in {"text", "number", "bool", "select"}
                for field in profile.get("fields", [])
            )
            for profile in profiles
        ):
            raise CatalogError(f"Modul {module.__name__}: ungültige profiles")
        profile_kinds = [profile["kind"] for profile in profiles]
        if len(set(profile_kinds)) != len(profile_kinds):
            raise CatalogError(f"Modul {module.__name__}: ungültige profiles")
        outputs_from = descriptor.get("outputs_from")
        if outputs_from is not None and (
            not isinstance(outputs_from, dict)
            or set(outputs_from) != {"setting", "label_key", "description"}
            or any(not isinstance(value, str) for value in outputs_from.values())
            or not any(
                isinstance(setting, Mapping)
                and setting.get("key") == outputs_from["setting"]
                and setting.get("type") == "rows"
                for setting in descriptor["settings"]
            )
        ):
            raise CatalogError(f"Modul {module.__name__}: ungültiges outputs_from")
        specs.append({
            **deepcopy({key: descriptor[key] for key in required_keys}),
            "execution": execution,
            "outputs_from": deepcopy(outputs_from),
            "profiles": deepcopy(profiles),
        })
    return sorted(specs, key=lambda spec: (spec["sort_order"], spec["id"]))


def module_outputs(
    outputs: Sequence[Mapping[str, Any]],
    outputs_from: Mapping[str, Any] | None,
    settings: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Return non-colliding row outputs followed by fixed outputs."""
    rows = settings.get(outputs_from["setting"]) if outputs_from is not None else None
    result: list[dict[str, Any]] = []
    fixed_ids = {
        output_id
        for output in outputs
        if isinstance(output_id := output.get("id"), str) and output_id
    }
    seen_ids: set[str] = set()

    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, Mapping):
                continue
            output_id = row.get("id")
            if not isinstance(output_id, str) or not output_id or output_id in fixed_ids or output_id in seen_ids:
                continue
            seen_ids.add(output_id)
            result.append({
                "id": output_id,
                "label": row.get(outputs_from["label_key"]) or output_id,
                "description": outputs_from["description"],
            })

    for output in outputs:
        output_id = output.get("id")
        if not isinstance(output_id, str) or not output_id or output_id in seen_ids:
            continue
        seen_ids.add(output_id)
        result.append(deepcopy(dict(output)))

    return result


def load_catalog() -> list[dict[str, Any]]:
    """Import direct child modules and return their validated catalog descriptors."""
    return build_catalog(_load_modules())


def catalog_module(type_id: str) -> ModuleType | None:
    """Return the imported module matching a module type id, if present."""
    return next(
        (
            module for module in _load_modules()
            if hasattr(module, "MODULE") and module.MODULE.get("id") == type_id
        ),
        None,
    )


def prepare_job_settings(type_id: str, settings: Mapping[str, Any]) -> dict[str, Any]:
    """Prepare settings for a worker job using its module-specific hook when available."""
    module = catalog_module(type_id)
    prepare = getattr(module, "prepare_job_settings", None) if module is not None else None
    return prepare(settings) if callable(prepare) else dict(settings)


def profile_kinds(type_id: str) -> dict[str, dict[str, Any]]:
    """Return the profile kinds and field forms declared by a module."""
    module = catalog_module(type_id)
    if module is None:
        return {}
    return {
        item["kind"]: deepcopy(item)
        for item in module.MODULE.get("profiles", [])
    }


def validate_module_profile(type_id: str, kind: str, values: Mapping[str, Any]) -> dict[str, str] | None:
    """Validate profile values with the selected module hook, or return None for an unknown kind."""
    module = catalog_module(type_id)
    if module is None or kind not in profile_kinds(type_id):
        return None
    validate = getattr(module, "validate_profile", None)
    return validate(kind, values) if callable(validate) else None


def profile_refs(type_id: str, settings: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Return unique, valid profile references in module setting and row order."""
    module = catalog_module(type_id)
    if module is None:
        return []
    refs: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    for setting in module.MODULE.get("settings", []):
        if not isinstance(setting, Mapping) or setting.get("type") != "rows":
            continue
        rows = settings.get(setting.get("key"))
        if not isinstance(rows, list):
            continue
        columns = [column.get("key") for column in setting.get("columns", [])
                   if isinstance(column, Mapping) and column.get("type") == "profile"]
        for row in rows:
            if not isinstance(row, Mapping):
                continue
            for column in columns:
                ref = row.get(column)
                if not isinstance(ref, Mapping):
                    continue
                profile_id, revision = ref.get("id"), ref.get("revision")
                if (not isinstance(profile_id, str) or not profile_id
                        or not isinstance(revision, int) or isinstance(revision, bool) or revision < 1):
                    continue
                key = (profile_id, revision)
                if key not in seen:
                    seen.add(key)
                    refs.append({"id": profile_id, "revision": revision})
    return refs


def validate_module_profile_refs(
    type_id: str,
    settings: Mapping[str, Any],
    lookup: Callable[[str], Mapping[str, Any] | None],
) -> dict[str, str]:
    """Validate a module's profile references with its optional module hook."""
    module = catalog_module(type_id)
    validate = getattr(module, "validate_profile_refs", None) if module is not None else None
    return validate(settings, lookup) if callable(validate) else {}


def module_path_refs(type_id: str, settings: Mapping[str, Any]) -> list[tuple[str, PathRef]]:
    """Return parseable path settings from a module descriptor in descriptor order."""
    module = catalog_module(type_id)
    if module is None:
        return []

    refs = []
    for spec in module.MODULE["settings"]:
        if spec.get("type") != "path":
            continue
        key = spec["key"]
        try:
            ref = parse_path_ref(settings.get(key, spec["default"]))
        except ValueError:
            continue
        refs.append((key, ref))
    return refs


def local_worker_ids(modules: Iterable[Mapping[str, Any]]) -> set[str]:
    """Return the selected worker IDs for all local module paths."""
    return {
        ref.worker_id
        for module in modules
        for _, ref in module_path_refs(module["type_id"], module["settings"])
        if ref.location == "local" and ref.worker_id is not None
    }
