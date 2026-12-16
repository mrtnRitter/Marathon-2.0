"""Pure path translation helpers for worker-specific network shares."""

# IMPORTS
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import re


# CONFIG
auto_mount_root = "/mnt/marathon"
_SHARE_PATTERN = re.compile(r"^\\\\[^\\]+\\[^\\]+$")


# FUNC
@dataclass(frozen=True)
class PathMapping:
    """Map a network share to its mount path on a worker."""

    share: str
    local: str


def share_root(path: str) -> str | None:
    """Return the normalized UNC server and share, or None for other paths."""
    normalized_path = path.strip()
    if not normalized_path.startswith("\\\\"):
        return None

    parts = [part for part in re.split(r"[\\/]", normalized_path[2:]) if part]
    if len(parts) < 2:
        return None
    return f"\\\\{parts[0]}\\{parts[1]}"


def share_key(share: str) -> str:
    """Return the case-insensitive comparison key for a network share."""
    return share.casefold()


def uses_mappings(platform: str) -> bool:
    """Return whether the platform uses worker-specific path mappings."""
    return platform != "Windows"


def auto_mappings(worker_id: str, platform: str) -> list[PathMapping]:
    """Return the built-in mount mapping for the Linux server worker only."""
    if worker_id == "server-worker" and platform == "Linux":
        return [PathMapping("*", auto_mount_root)]
    return []


def to_worker_path(path: str, platform: str, mappings: Sequence[PathMapping]) -> str | None:
    """Translate a UNC path for a worker, or return None when unmapped."""
    share = share_root(path)
    if share is None or not uses_mappings(platform):
        return path

    normalized_path = path.strip()
    parts = [part for part in re.split(r"[\\/]", normalized_path[2:]) if part]
    rest = parts[2:]
    automatic = None
    for mapping in mappings:
        if mapping.share == "*":
            automatic = mapping
        elif share_key(mapping.share) == share_key(share):
            return mapping.local if not rest else mapping.local + "/" + "/".join(rest)
    if automatic is not None:
        return automatic.local + "/" + "/".join(parts)
    return None


def from_worker_path(path: str, platform: str, mappings: Sequence[PathMapping]) -> str:
    """Translate a mapped worker path back to UNC; leave other paths unchanged."""
    if not uses_mappings(platform):
        return path

    automatic = None
    for mapping in mappings:
        if mapping.share == "*":
            automatic = mapping
            continue
        if path == mapping.local:
            return mapping.share
        prefix = f"{mapping.local}/"
        if path.startswith(prefix):
            rest = path[len(prefix):].rstrip("/").replace("/", "\\")
            return mapping.share if not rest else mapping.share + "\\" + rest
    if automatic is not None:
        prefix = f"{automatic.local}/"
        if path.startswith(prefix):
            parts = path[len(prefix):].rstrip("/").split("/", 2)
            if len(parts) >= 2 and parts[0] and parts[1]:
                return "\\\\" + "\\".join(parts).replace("/", "\\")
    return path


def parse_mappings(raw: object) -> list[PathMapping]:
    """Validate and normalize worker path mappings in input order."""
    if not isinstance(raw, list):
        raise ValueError("Ungültige Zuordnung")
    if len(raw) > 100:
        raise ValueError("Höchstens 100 Zuordnungen")

    mappings: list[PathMapping] = []
    shares: set[str] = set()
    locals_seen: list[str] = []
    for item in raw:
        if not isinstance(item, Mapping) or set(item) != {"share", "local"}:
            raise ValueError("Ungültige Zuordnung")
        if not isinstance(item["share"], str) or not isinstance(item["local"], str):
            raise ValueError("Ungültige Zuordnung")

        original_share = item["share"].strip()
        share = original_share.replace("/", "\\").rstrip("\\")
        if not _SHARE_PATTERN.fullmatch(share):
            raise ValueError(f"Freigabe muss die Form \\\\server\\freigabe haben: {original_share}")

        original_local = item["local"].strip()
        local = original_local.rstrip("/")
        if not local or local == "/" or not local.startswith("/") or "\\" in local:
            raise ValueError(f"Pfad auf dem Worker muss absolut sein, z. B. /mnt/freigabe: {original_local}")

        key = share_key(share)
        if key in shares:
            raise ValueError(f"Freigabe doppelt: {share}")
        for previous in locals_seen:
            if (
                local == previous
                or local.startswith(previous + "/")
                or previous.startswith(local + "/")
            ):
                raise ValueError(f"Pfade auf dem Worker überschneiden sich: {local}")

        mappings.append(PathMapping(share, local))
        shares.add(key)
        locals_seen.append(local)
    return mappings
