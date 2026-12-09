"""Discover and validate Marathon module descriptors."""

# IMPORTS
from collections.abc import Iterable, Mapping, Sequence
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
