"""Read, validate, and safely update the local Prod-client configuration."""

# IMPORTS
import json
import os
import tempfile
import tomllib
from pathlib import Path

from marathon.server.config import (
    load_server_config,
    local_config_file,
    normalize_public_url,
)


# CONFIG


# EXCEPTIONS
class ProdClientError(Exception):
    """A local Prod-client configuration could not be saved safely."""


# FUNC
def read_prod_client(config_file: Path) -> dict[str, str]:
    """Return the effective Prod-client values for a server configuration."""
    prod_client = load_server_config(config_file).prod_client
    return {"public_url": prod_client.public_url, "root_ca_file": prod_client.root_ca_file}


def validate_prod_client(payload: object, project_dir: Path) -> dict[str, str]:
    """Validate and normalize a Prod-client request body."""
    if (
        not isinstance(payload, dict)
        or set(payload) != {"public_url", "root_ca_file"}
        or not isinstance(payload["public_url"], str)
        or not isinstance(payload["root_ca_file"], str)
    ):
        raise ValueError("Ungültige Angaben")

    public_url = payload["public_url"].strip()
    if public_url:
        public_url = normalize_public_url(public_url)

    root_ca_file = payload["root_ca_file"].strip()
    if root_ca_file and not (project_dir / root_ca_file).is_file():
        raise ValueError(
            f"Stammzertifikat für Prod fehlt: {root_ca_file} – in Prod mit marathon root-ca ausgeben"
        )
    return {"public_url": public_url, "root_ca_file": root_ca_file}


def replace_prod_client_block(text: str, public_url: str, root_ca_file: str) -> str:
    """Replace or append only the ``[prod_client]`` TOML section."""
    block = (
        "[prod_client]\n"
        f"public_url = {json.dumps(public_url, ensure_ascii=False)}\n"
        f"root_ca_file = {json.dumps(root_ca_file, ensure_ascii=False)}\n"
    )
    lines = text.splitlines(keepends=True)
    section_start = next(
        (index for index, line in enumerate(lines) if line.strip() == "[prod_client]"),
        None,
    )
    if section_start is not None:
        section_end = next(
            (
                index
                for index in range(section_start + 1, len(lines))
                if lines[index].lstrip().startswith("[")
            ),
            len(lines),
        )
        return "".join(lines[:section_start]) + block + "".join(lines[section_end:])

    if not text:
        return block
    if text.endswith(("\n\n", "\r\n\r\n")):
        return text + block
    separator = "\n" if text.endswith(("\n", "\r")) else "\n\n"
    return text + separator + block


def _write_temporary_file(directory: Path, content: bytes) -> Path:
    """Write bytes to a temporary file beside the destination."""
    with tempfile.NamedTemporaryFile(dir=directory, prefix=".marathon-local-", delete=False) as file:
        file.write(content)
        return Path(file.name)


def write_prod_client(
    config_file: Path,
    public_url: str,
    root_ca_file: str,
) -> dict[str, str]:
    """Atomically update the local Prod-client section and verify the result."""
    local_file = local_config_file(config_file)
    previous_exists = False
    previous_content = b""
    new_temp: Path | None = None
    backup_temp: Path | None = None
    committed = False

    try:
        previous_exists = local_file.is_file()
        previous_content = local_file.read_bytes() if previous_exists else b""
        old_text = previous_content.decode("utf-8") if previous_exists else ""
        new_text = replace_prod_client_block(old_text, public_url, root_ca_file)
        tomllib.loads(new_text)

        new_temp = _write_temporary_file(local_file.parent, new_text.encode("utf-8"))
        if previous_exists:
            backup_temp = _write_temporary_file(local_file.parent, previous_content)
        os.replace(new_temp, local_file)
        new_temp = None
        committed = True

        result = read_prod_client(config_file)
        expected = {"public_url": public_url, "root_ca_file": root_ca_file}
        if result != expected:
            raise ValueError("Gespeicherte Prod-Client-Konfiguration stimmt nicht überein")
        return result
    except Exception as error:
        if committed:
            try:
                if previous_exists and backup_temp is not None:
                    os.replace(backup_temp, local_file)
                    backup_temp = None
                else:
                    local_file.unlink(missing_ok=True)
            except Exception:
                try:
                    if previous_exists:
                        local_file.write_bytes(previous_content)
                    else:
                        local_file.unlink(missing_ok=True)
                except Exception:
                    pass
        raise ProdClientError("Konfiguration konnte nicht gespeichert werden") from error
    finally:
        for temporary in (new_temp, backup_temp):
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
