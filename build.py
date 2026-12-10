"""Set up everything Marathon needs inside the project folder and build the web UI."""

# IMPORTS
import argparse
import hashlib
import json
import os
import platform
import secrets
import shutil
import ssl
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from collections.abc import Sequence
from pathlib import Path
from urllib.parse import quote

from marathon.common.version import app_version as release_version
from marathon.server.config import (
    ConfigError,
    caddy_dir,
    caddy_exe,
    caddy_root_cert,
    client_package_dir,
    data_dir,
    load_server_config,
    pg_bin_dir,
    pg_data_dir,
    pg_dir,
    pg_password_file,
)

# CONFIG
app_name = "marathon-build"
app_version = "2.0.0"

min_python = (3, 11, 4)
node_version = "24.22.2"
node_dist_url = f"https://nodejs.org/dist/v{node_version}"
pg_version = "18.6.0"
caddy_version = "2.11.9"
caddy_release_url = f"https://github.com/caddyserver/caddy/releases/download/v{caddy_version}"
caddy_packages = {
    ("linux", "x64"): ("linux_amd64.tar.gz", "5b8cb7faf8726a2028ad96a66e54e6e81e8f361bc6175e5d22bbd997cc5177fb"),
    ("win", "x64"): ("windows_amd64.zip", "ad93112d335ee687100c4c9f11bced16ca590377976b7fe7883882b9e797e472"),
}
command_timeout = 1800
pg_maven_url = "https://repo1.maven.org/maven2/io/zonky/test/postgres"
pg_packages = {
    ("linux", "x64"): ("linux-amd64", "008ee189eaa7ca2b58bd01dd950291e638b998392cf982297acd4779ec898ac1"),
    ("win", "x64"): ("windows-amd64", "b7ef2d03588e0439f0d0a2250f43905f7464f1e96ace47703ceaf79094198150"),
}
python_version = "3.13.18"
python_release = "20261201"
python_release_url = f"https://github.com/astral-sh/python-build-standalone/releases/download/{python_release}"
python_packages = {
    ("win", "x64"): (
        f"cpython-{python_version}+{python_release}-x86_64-pc-windows-msvc-install_only.tar.gz",
        "f8d22ea1ca7274e0f48910911c0082b5b0562b1dd254d1aafa56887a2b4eee10",
    ),
    ("linux", "x64"): (
        f"cpython-{python_version}+{python_release}-x86_64-unknown-linux-gnu-install_only.tar.gz",
        "74476ed07c13f985dec8d55715c71154c1b2e88c9bcd0ef3c3ed39e8e14fef0c",
    ),
}
target_keys = (("win", "x64"), ("linux", "x64"))

root_dir = Path(__file__).resolve().parent
venv_dir = root_dir / ".venv"
tools_dir = root_dir / ".tools"
node_dir = tools_dir / "node"
build_dir = root_dir / ".build"
download_dir = build_dir / "downloads"
installed_wheels_dir = build_dir / "wheels"
tray_dir = tools_dir / "tray"
requirements_file = root_dir / "requirements" / "server.txt"
test_requirements_file = root_dir / "requirements" / "test.txt"
server_config_file = root_dir / "config" / "marathon.toml"
ui_dir = root_dir / "ui"
ui_package_file = ui_dir / "package.json"
ui_lock_file = ui_dir / "package-lock.json"
ui_modules_dir = ui_dir / "node_modules"
client_venv_dir = build_dir / "client-venv"
client_build_dir = build_dir / "client"
prod_client_build_dir = build_dir / "prod-client"
client_runtime_build_dir = build_dir / "client-tools" / "marathon-runtime"
runtime_publish_dir = data_dir / "client-tools" / "marathon-runtime"
runtime_embed_dir = tools_dir / "python-embed"
client_requirements_file = root_dir / "requirements" / "client.txt"
client_build_requirements_file = root_dir / "requirements" / "client-build.txt"
runtime_requirements_file = root_dir / "requirements" / "runtime.txt"
static_dir = root_dir / "marathon" / "server" / "static"
signing_key_file = data_dir / "signing" / "package_ed25519.pem"
package_out_dir = data_dir / "packages" / "out"
update_build_dir = build_dir / "update"

required_files = (requirements_file, server_config_file, ui_package_file, ui_lock_file)
is_windows = os.name == "nt"
_offline = False

ui_cli_paths = {
    "typescript": Path("typescript/bin/tsc"),
    "vite": Path("vite/bin/vite.js"),
}


# FUNC: paths and environment (shared with run.py)
class BuildError(Exception):
    pass


def venv_python() -> Path:
    return venv_dir / ("Scripts/python.exe" if is_windows else "bin/python")


def node_exe() -> Path:
    return node_dir / ("node.exe" if is_windows else "bin/node")


def npm_cli() -> Path:
    return node_dir / ("node_modules" if is_windows else "lib/node_modules") / "npm" / "bin" / "npm-cli.js"


def node_env() -> dict[str, str]:
    # npm scripts call "node" via PATH, so the local node must come first
    return {**os.environ, "PATH": os.pathsep.join((str(node_exe().parent), os.environ.get("PATH", "")))}


def npm_command(*args: str) -> list[str]:
    return [str(node_exe()), str(npm_cli()), *args]


def ui_command(tool: str, *args: str) -> list[str]:
    """Run a UI tool directly with Node, without npm's Windows .cmd wrappers."""
    if tool not in ui_cli_paths:
        raise BuildError(f"Unbekanntes UI-Werkzeug: {tool}")
    cli_file = ui_modules_dir / ui_cli_paths[tool]
    if not cli_file.is_file():
        raise BuildError(f"UI-Werkzeug fehlt: {cli_file}. Zuerst python build.py ausführen.")
    return [str(node_exe()), str(cli_file), *args]


def run(
    command: list[str],
    cwd: Path = root_dir,
    env: dict[str, str] | None = None,
    timeout: int = command_timeout,
    capture_output: bool = False,
) -> subprocess.CompletedProcess:
    try:
        result = subprocess.run(
            command, cwd=cwd, env=env, shell=False, timeout=timeout,
            capture_output=capture_output, text=capture_output,
        )
    except subprocess.TimeoutExpired as error:
        raise BuildError(f"Befehl überschritt das Zeitlimit von {timeout} Sekunden: {command[0]}") from error
    except OSError as error:
        raise BuildError(f"Befehl konnte nicht gestartet werden: {command[0]} ({error})") from error
    if result.returncode:
        raise BuildError(f"Befehl fehlgeschlagen (Exit-Code {result.returncode}): {' '.join(command)}")
    return result


# FUNC: change detection
def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stamp_matches(name: str, value: str) -> bool:
    stamp = build_dir / f"{name}.stamp"
    return stamp.is_file() and stamp.read_text(encoding="utf-8") == value


def write_stamp(name: str, value: str) -> None:
    build_dir.mkdir(parents=True, exist_ok=True)
    (build_dir / f"{name}.stamp").write_text(value, encoding="utf-8")


# FUNC: checks
def check_python() -> None:
    if sys.version_info[:3] < min_python:
        raise BuildError(f"Python {'.'.join(map(str, min_python))} oder neuer nötig, gefunden: {platform.python_version()}")


def check_required_files() -> None:
    missing = [str(path.relative_to(root_dir)) for path in required_files if not path.is_file()]
    if missing:
        raise BuildError(f"Dateien fehlen im Repo: {', '.join(missing)}")


# FUNC: python environment
def setup_venv() -> None:
    if not venv_python().is_file():
        print("  lege .venv an")
        run([sys.executable, "-m", "venv", str(venv_dir)])
    requirements_hash = file_hash(requirements_file)
    if stamp_matches("requirements", requirements_hash):
        print("  Python-Pakete aktuell, übersprungen")
        return
    run([str(venv_python()), "-m", "pip", "install", "--disable-pip-version-check", "-q", "-r", str(requirements_file)])
    write_stamp("requirements", requirements_hash)


def setup_test_packages() -> None:
    requirements_hash = file_hash(test_requirements_file)
    if stamp_matches("test-requirements", requirements_hash):
        print("  Testpakete aktuell, übersprungen")
        return
    run([
        str(venv_python()), "-m", "pip", "install", "--disable-pip-version-check", "-q",
        "-r", str(test_requirements_file),
    ])
    write_stamp("test-requirements", requirements_hash)


# FUNC: node.js
def platform_key() -> tuple[str, str]:
    machine = platform.machine().lower()
    arch = {"amd64": "x64", "x86_64": "x64", "arm64": "arm64", "aarch64": "arm64"}.get(machine)
    system = {"win32": "win", "linux": "linux", "darwin": "darwin"}.get(sys.platform)
    if not system or not arch:
        raise BuildError(f"Unbekanntes System: {sys.platform}/{machine}")
    return system, arch


def node_archive_name() -> str:
    system, arch = platform_key()
    extension = "zip" if system == "win" else "tar.xz" if system == "linux" else "tar.gz"
    return f"node-v{node_version}-{system}-{arch}.{extension}"


def download(url: str, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.{secrets.token_hex(8)}.part")
    try:
        with urllib.request.urlopen(url, timeout=60) as response, temporary.open("wb") as file:
            shutil.copyfileobj(response, file)
        os.replace(temporary, target)
    except OSError as error:
        raise BuildError(f"Download fehlgeschlagen: {url} ({error})") from error
    finally:
        temporary.unlink(missing_ok=True)


def _fetch_archive(archive_name: str, expected_hash: str, url: str) -> Path:
    archive = download_dir / archive_name
    valid = False
    if archive.is_file():
        try:
            valid = file_hash(archive) == expected_hash
        except OSError:
            pass
    if valid:
        return archive
    if _offline:
        raise BuildError(f"{archive_name} fehlt im Installer")

    print(f"  lade {archive_name}")
    download(url, archive)
    try:
        valid = archive.is_file() and file_hash(archive) == expected_hash
    except OSError:
        valid = False
    if not valid:
        archive.unlink(missing_ok=True)
        raise BuildError(f"Prüfsumme von {archive_name} stimmt nicht, Download verworfen")
    return archive


def fetch_python_archive(key: tuple[str, str]) -> Path:
    """Fetch the pinned standalone Python archive for a target platform."""
    package = python_packages.get(key)
    if package is None:
        raise BuildError(f"Keine Python-Version für dieses System hinterlegt: {key}")
    archive_name, expected_hash = package
    url = f"{python_release_url}/{quote(archive_name, safe='')}"
    return _fetch_archive(archive_name, expected_hash, url)


def fetch_postgres_archive(key: tuple[str, str]) -> Path:
    """Fetch the pinned PostgreSQL archive for a target platform."""
    package = pg_packages.get(key)
    if package is None:
        machine = platform.machine().lower()
        raise BuildError(f"Keine PostgreSQL-Version für dieses System hinterlegt: {sys.platform}/{machine}")
    package_name, expected_hash = package
    artifact = f"embedded-postgres-binaries-{package_name}"
    archive_name = f"{artifact}-{pg_version}.jar"
    url = f"{pg_maven_url}/{artifact}/{pg_version}/{archive_name}"
    return _fetch_archive(archive_name, expected_hash, url)


def fetch_caddy_archive(key: tuple[str, str]) -> Path:
    """Fetch the pinned Caddy archive for a target platform."""
    package = caddy_packages.get(key)
    if package is None:
        raise BuildError(
            f"Keine Caddy-Version für dieses System hinterlegt: {sys.platform}/{platform.machine().lower()}"
        )
    suffix, expected_hash = package
    archive_name = f"caddy_{caddy_version}_{suffix}"
    return _fetch_archive(archive_name, expected_hash, f"{caddy_release_url}/{archive_name}")


def expected_node_hash(archive_name: str) -> str:
    sums_file = download_dir / f"node-v{node_version}-SHASUMS256.txt"
    download(f"{node_dist_url}/SHASUMS256.txt", sums_file)
    sums = dict(line.split()[::-1] for line in sums_file.read_text(encoding="utf-8").splitlines() if line.strip())
    if archive_name not in sums:
        raise BuildError(f"{archive_name} fehlt in SHASUMS256.txt von Node.js {node_version}")
    return sums[archive_name]


def extract(archive: Path, target: Path) -> None:
    if archive.name.endswith(".zip"):
        with zipfile.ZipFile(archive) as file:
            file.extractall(target)
        return
    with tarfile.open(archive) as file:
        # Python 3.11.4 is the minimum supported version with the data filter.
        file.extractall(target, filter="data")


def install_node() -> None:
    if node_exe().is_file() and npm_cli().is_file() and stamp_matches("node", node_version):
        print(f"  Node.js {node_version} vorhanden, übersprungen")
        return
    archive_name = node_archive_name()
    archive = download_dir / archive_name
    expected_hash = expected_node_hash(archive_name)
    if not archive.is_file() or file_hash(archive) != expected_hash:
        print(f"  lade {archive_name}")
        download(f"{node_dist_url}/{archive_name}", archive)
    if file_hash(archive) != expected_hash:
        archive.unlink()
        raise BuildError(f"Prüfsumme von {archive_name} stimmt nicht, Download verworfen")
    try:
        tools_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="node-unpack-", dir=tools_dir, ignore_cleanup_errors=True) as temporary_dir:
            unpack_dir = Path(temporary_dir)
            extract(archive, unpack_dir)
            roots = list(unpack_dir.iterdir())
            if len(roots) != 1 or not roots[0].is_dir():
                raise BuildError("Node.js-Archiv hat eine unerwartete Ordnerstruktur.")
            source_dir = roots[0]
            for required_file in (node_exe(), npm_cli()):
                if not (source_dir / required_file.relative_to(node_dir)).is_file():
                    raise BuildError(f"Node.js-Archiv ist unvollständig: {required_file.relative_to(node_dir)} fehlt.")
            # Windows may lock whole directories; copy files instead of renaming the extracted root.
            # A failed copy must never leave a valid installation stamp.
            write_stamp("node", "")
            shutil.copytree(source_dir, node_dir, dirs_exist_ok=True)
    except (OSError, shutil.Error, tarfile.TarError, zipfile.BadZipFile) as error:
        raise BuildError(
            "Node.js-Dateien konnten nicht eingerichtet werden. "
            "Beende laufende Marathon- und Node-Prozesse. "
            "Falls das Projekt in OneDrive liegt, pausiere dessen Synchronisierung vorübergehend "
            "und starte python build.py erneut. "
            f"Ursprünglicher Fehler: {error}"
        ) from error
    write_stamp("node", node_version)


def pg_tool(name: str) -> Path:
    return pg_bin_dir / f"{name}{'.exe' if is_windows else ''}"


def install_postgres() -> None:
    required_tools = ("initdb", "pg_ctl", "postgres")
    if all(pg_tool(name).is_file() for name in required_tools) and stamp_matches("postgres", pg_version):
        print(f"  PostgreSQL {pg_version} vorhanden, übersprungen")
        return
    write_stamp("postgres", "")
    archive = fetch_postgres_archive(platform_key())
    try:
        tools_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="postgres-unpack-", dir=tools_dir, ignore_cleanup_errors=True) as temporary_dir:
            unpack_dir = Path(temporary_dir)
            with zipfile.ZipFile(archive) as jar_file:
                txz_entries = [name for name in jar_file.namelist() if name.lower().endswith(".txz")]
                if len(txz_entries) != 1:
                    raise BuildError("PostgreSQL-Archiv muss genau einen .txz-Eintrag enthalten.")
                txz_file = unpack_dir / "postgres.txz"
                with jar_file.open(txz_entries[0]) as source, txz_file.open("wb") as target:
                    shutil.copyfileobj(source, target)
            with tarfile.open(txz_file, "r:xz") as tar_file:
                tar_file.extractall(unpack_dir, filter="data")
            txz_file.unlink()
            bin_names = tuple(f"{name}{'.exe' if is_windows else ''}" for name in required_tools)
            candidates = [
                path.parent.parent
                for path in unpack_dir.rglob(bin_names[0])
                if path.is_file() and path.parent.name == "bin"
                and all((path.parent / name).is_file() for name in bin_names)
            ]
            if not candidates:
                raise BuildError("PostgreSQL-Archiv ist unvollständig: initdb, pg_ctl oder postgres fehlt.")
            source_dir = candidates[0]
            write_stamp("postgres", "")
            shutil.copytree(source_dir, pg_dir, dirs_exist_ok=True)
        write_stamp("postgres", pg_version)
    except (OSError, shutil.Error, tarfile.TarError, zipfile.BadZipFile) as error:
        raise BuildError(
            "PostgreSQL-Dateien konnten nicht eingerichtet werden. "
            "Beende laufende PostgreSQL-Prozesse und starte python build.py erneut. "
            f"Ursprünglicher Fehler: {error}"
        ) from error


def install_caddy() -> None:
    if caddy_exe.is_file() and stamp_matches("caddy", caddy_version):
        print(f"  Caddy {caddy_version} vorhanden, übersprungen")
        return
    write_stamp("caddy", "")
    try:
        key = platform_key()
    except BuildError as error:
        raise BuildError(
            f"Keine Caddy-Version für dieses System hinterlegt: {sys.platform}/{platform.machine().lower()}"
        ) from error
    archive = fetch_caddy_archive(key)
    try:
        caddy_dir.mkdir(parents=True, exist_ok=True)
        if archive.name.endswith(".zip"):
            with zipfile.ZipFile(archive) as package_file:
                member = next(
                    (item for item in package_file.infolist() if item.filename == caddy_exe.name and not item.is_dir()),
                    None,
                )
                if member is None:
                    raise BuildError(f"Caddy-Archiv ist unvollständig: {caddy_exe.name} fehlt.")
                with package_file.open(member) as source, caddy_exe.open("wb") as binary:
                    shutil.copyfileobj(source, binary)
        else:
            with tarfile.open(archive, "r:gz") as package_file:
                member = next(
                    (item for item in package_file.getmembers() if item.name == caddy_exe.name and item.isfile()),
                    None,
                )
                source = package_file.extractfile(member) if member is not None else None
                if source is None:
                    raise BuildError(f"Caddy-Archiv ist unvollständig: {caddy_exe.name} fehlt.")
                with source, caddy_exe.open("wb") as binary:
                    shutil.copyfileobj(source, binary)
        if not is_windows:
            caddy_exe.chmod(0o755)
        write_stamp("caddy", caddy_version)
    except (OSError, tarfile.TarError, zipfile.BadZipFile) as error:
        raise BuildError(
            "Caddy konnte nicht eingerichtet werden. Beende laufende Marathon-Prozesse und starte "
            f"python build.py erneut. Ursprünglicher Fehler: {error}"
        ) from error


def init_database() -> None:
    try:
        config = load_server_config()
    except ConfigError as error:
        raise BuildError(str(error)) from error
    pg_version_file = pg_data_dir / "PG_VERSION"
    if pg_version_file.is_file():
        if not pg_password_file.is_file():
            raise BuildError(
                "Passwortdatei für die vorhandene Datenbank fehlt. "
                "Lösche .data/postgres (löscht alle Daten) und führe python build.py erneut aus."
            )
        print("  Datenordner (.data/postgres) vorhanden, übersprungen")
        return
    if pg_data_dir.exists() and any(pg_data_dir.iterdir()):
        raise BuildError(".data/postgres ist nicht leer und enthält keine PG_VERSION. Lösche den Ordner und führe python build.py erneut aus.")
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        pg_password_file.write_text(secrets.token_urlsafe(32), encoding="utf-8")
        if os.name != "nt":
            pg_password_file.chmod(0o600)
        run([
            str(pg_tool("initdb")),
            "-D", str(pg_data_dir),
            "-U", config.database.user,
            "-E", "UTF8",
            "--locale=C",
            "--auth=scram-sha-256",
            f"--pwfile={pg_password_file}",
            "--no-instructions",
        ])
    except BaseException as error:
        try:
            if pg_data_dir.exists():
                shutil.rmtree(pg_data_dir)
            pg_password_file.unlink(missing_ok=True)
        except OSError as cleanup_error:
            raise BuildError(f"PostgreSQL-Initialisierung fehlgeschlagen; Bereinigung nicht vollständig: {cleanup_error}") from error
        if isinstance(error, (BuildError, KeyboardInterrupt, SystemExit)):
            raise
        raise BuildError(f"PostgreSQL-Datenordner konnte nicht initialisiert werden: {error}") from error


# FUNC: web ui
def install_ui_dependencies() -> None:
    lock_hash = file_hash(ui_lock_file)
    if ui_modules_dir.is_dir() and stamp_matches("ui-dependencies", lock_hash):
        print("  UI-Bibliotheken aktuell, übersprungen")
        return
    run(npm_command("ci", "--no-audit", "--no-fund"), cwd=ui_dir, env=node_env())
    write_stamp("ui-dependencies", lock_hash)


def build_ui() -> None:
    # Arguments stay separate: spaces and & in the repo path must never reach cmd.exe.
    for command in (ui_command("typescript", "-p", "tsconfig.json"), ui_command("vite", "build")):
        run(command, cwd=ui_dir, env=node_env())
    if not (static_dir / "index.html").is_file():
        raise BuildError(f"UI-Build hat keine index.html in {static_dir} erzeugt")


# FUNC: worker runtime
def _runtime_python_version() -> tuple[str, str, str]:
    major, minor, patch = sys.version_info[:3]
    return f"{major}.{minor}.{patch}", f"{major}.{minor}", f"{major}{minor}"


def _runtime_embed_archive() -> Path:
    version, _, _ = _runtime_python_version()
    archive_name = f"python-{version}-embed-amd64.zip"
    archive_path = runtime_embed_dir / archive_name
    valid = False
    if archive_path.is_file():
        try:
            with zipfile.ZipFile(archive_path) as archive:
                _, _, version_tag = _runtime_python_version()
                valid = (
                    f"python{version_tag}.zip" in archive.namelist()
                    and "python.exe" in archive.namelist()
                    and archive.testzip() is None
                )
        except (OSError, zipfile.BadZipFile):
            pass
    if valid:
        return archive_path
    archive_path.unlink(missing_ok=True)
    url = f"https://www.python.org/ftp/python/{version}/{archive_name}"
    download(url, archive_path)
    try:
        with zipfile.ZipFile(archive_path) as archive:
            _, _, version_tag = _runtime_python_version()
            valid = (
                f"python{version_tag}.zip" in archive.namelist()
                and "python.exe" in archive.namelist()
                and archive.testzip() is None
            )
    except (OSError, zipfile.BadZipFile) as error:
        archive_path.unlink(missing_ok=True)
        raise BuildError(f"Eingebettetes Python-Archiv ist beschädigt: {archive_path}") from error
    if not valid:
        archive_path.unlink(missing_ok=True)
        raise BuildError(f"Eingebettetes Python-Archiv ist beschädigt: {archive_path}")
    return archive_path


def _ignore_runtime_cache(directory: str, names: list[str]) -> set[str]:
    return {name for name in names if name == "__pycache__" or name.endswith(".pyc")}


def _copy_runtime_code(target_dir: Path) -> None:
    source = root_dir / "marathon"
    target = target_dir / "marathon"
    target.mkdir(parents=True)
    shutil.copy2(source / "__init__.py", target / "__init__.py")
    for name in ("common", "modules"):
        shutil.copytree(source / name, target / name, ignore=_ignore_runtime_cache)
    worker_source = source / "worker"
    worker_target = target / "worker"
    worker_target.mkdir()
    for name in ("__init__.py", "module_host.py"):
        shutil.copy2(worker_source / name, worker_target / name)


def _remove_runtime_path(path: Path) -> None:
    if path.is_symlink() or (path.exists() and not path.is_dir()):
        path.unlink()
    elif path.exists():
        shutil.rmtree(path)


def _replace_runtime_directory(source_dir: Path, target_dir: Path) -> None:
    target_dir.parent.mkdir(parents=True, exist_ok=True)
    backup_dir = target_dir.with_name(f".{target_dir.name}.old-{secrets.token_hex(8)}")
    moved_previous = False
    try:
        if target_dir.exists() or target_dir.is_symlink():
            os.replace(target_dir, backup_dir)
            moved_previous = True
        os.replace(source_dir, target_dir)
    except BaseException:
        if moved_previous and (backup_dir.exists() or backup_dir.is_symlink()) and not (target_dir.exists() or target_dir.is_symlink()):
            os.replace(backup_dir, target_dir)
        raise
    if moved_previous:
        _remove_runtime_path(backup_dir)


def build_runtime(target_dir: Path) -> None:
    """Build the embedded Windows runtime at target_dir without exposing partial output."""
    if not is_windows:
        raise BuildError("Die Marathon-Laufzeit lässt sich nur unter Windows bauen.")
    if not runtime_requirements_file.is_file():
        raise BuildError(f"Dateien fehlen im Repo: {runtime_requirements_file.relative_to(root_dir)}")

    target_dir = Path(target_dir)
    target_dir.parent.mkdir(parents=True, exist_ok=True)
    temporary_dir = Path(tempfile.mkdtemp(prefix=f".{target_dir.name}.build-", dir=target_dir.parent))
    try:
        python_dir = temporary_dir / "python"
        python_dir.mkdir()
        with zipfile.ZipFile(_runtime_embed_archive()) as archive:
            archive.extractall(python_dir)
        _, python_version, version_tag = _runtime_python_version()
        python_path_file = python_dir / f"python{version_tag}._pth"
        python_path_file.write_text(
            f"python{version_tag}.zip\n.\nLib/site-packages\n..\n", encoding="utf-8", newline="\n",
        )
        site_packages = python_dir / "Lib" / "site-packages"
        site_packages.mkdir(parents=True, exist_ok=True)
        run([
            sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--timeout", "60",
            "--target", str(site_packages), "--only-binary=:all:", "--platform", "win_amd64",
            "--python-version", python_version, "-r", str(runtime_requirements_file),
        ], timeout=command_timeout)
        _copy_runtime_code(temporary_dir)
        (temporary_dir / "runtime.json").write_text(
            json.dumps({"version": release_version}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8", newline="\n",
        )
        _replace_runtime_directory(temporary_dir, target_dir)
    finally:
        _remove_runtime_path(temporary_dir)


def publish_runtime(source_dir: Path) -> None:
    """Replace the installed runtime using a complete sibling directory."""
    target_dir = runtime_publish_dir
    target_dir.parent.mkdir(parents=True, exist_ok=True)
    temporary_dir = target_dir.with_name(f".{target_dir.name}.publish-{secrets.token_hex(8)}")
    try:
        shutil.copytree(source_dir, temporary_dir, ignore=_ignore_runtime_cache)
        _replace_runtime_directory(temporary_dir, target_dir)
    finally:
        _remove_runtime_path(temporary_dir)


# FUNC: worker client
def client_venv_python() -> Path:
    return client_venv_dir / ("Scripts/python.exe" if is_windows else "bin/python")


def client_requirements_hash() -> str:
    digest = hashlib.sha256()
    for path in (client_requirements_file, client_build_requirements_file):
        digest.update(path.name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def client_build_hash(server_url: str, root_ca_pem: str, sign_command: list[str]) -> str:
    digest = hashlib.sha256()
    source_dirs = tuple(root_dir / "marathon" / name for name in ("client", "worker", "common", "modules"))
    source_files = sorted(
        (
            path for source_dir in source_dirs for path in source_dir.rglob("*")
            if path.is_file()
            and path.suffix != ".pyc"
            and "__pycache__" not in path.relative_to(source_dir).parts
        ),
        key=lambda path: path.relative_to(root_dir).as_posix(),
    )
    for path in source_files:
        digest.update(path.relative_to(root_dir).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    for value in (client_requirements_hash(), server_url, root_ca_pem, json.dumps(sign_command)):
        digest.update(value.encode("utf-8"))
        digest.update(b"\0")
    return digest.hexdigest()


def setup_client_venv() -> None:
    new_venv = not client_venv_python().is_file()
    if new_venv:
        print("  lege .build/client-venv an")
        run([sys.executable, "-m", "venv", str(client_venv_dir)])
    requirements_hash = client_requirements_hash()
    if not new_venv and stamp_matches("client-requirements", requirements_hash):
        print("  Client-Pakete aktuell, übersprungen")
        return
    run([
        str(client_venv_python()), "-m", "pip", "install", "--disable-pip-version-check", "-q",
        "-r", str(client_requirements_file), "-r", str(client_build_requirements_file),
    ])
    write_stamp("client-requirements", requirements_hash)


def client_proxy_settings(config) -> tuple[str, bool]:
    try:
        result = run([str(venv_python()), "-m", "marathon.server.db", "proxy-info"], capture_output=True)
        values = json.loads(result.stdout)
        public_url = values["public_url"]
        builtin = values["builtin"]
        if not isinstance(public_url, str) or type(builtin) is not bool:
            raise ValueError("Ungültige Proxy-Einstellungen")
        return public_url, builtin
    except (BuildError, AttributeError, KeyError, TypeError, ValueError) as error:
        print("  Server-Adresse aus config/marathon.toml (Datenbank nicht erreichbar)")
        return config.proxy.public_url, config.proxy.builtin


def root_ca_sha256(root_ca_pem: str) -> str:
    if not root_ca_pem:
        return ""
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(root_ca_pem)).hexdigest()


def write_client_version_info(path: Path) -> None:
    version = tuple(int(part) for part in release_version.split("."))
    version_tuple = (*version, 0)
    content = f'''VSVersionInfo(
  ffi=FixedFileInfo(filevers={version_tuple}, prodvers={version_tuple}, mask=0x3f, flags=0x0, OS=0x4, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'Marathon'),
      StringStruct('ProductName', 'Marathon-Worker'),
      StringStruct('FileDescription', 'Marathon-Worker'),
      StringStruct('FileVersion', '{release_version}'),
      StringStruct('ProductVersion', '{release_version}'),
      StringStruct('OriginalFilename', 'MarathonWorker.exe'),
    ])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])]),
  ],
)
'''
    path.write_text(content, encoding="utf-8", newline="\n")


def write_client_bootstrap(path: Path, server_url: str, root_ca_pem: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as output:
        json.dump(
            {"server_url": server_url, "root_ca_pem": root_ca_pem, "client_version": release_version},
            output, ensure_ascii=False, indent=2,
        )
        output.write("\n")


def client_manifest(exe_path: Path, server_url: str, root_ca_pem: str) -> dict[str, str]:
    return {
        "version": release_version,
        "sha256": file_hash(exe_path),
        "server_url": server_url,
        "root_ca_sha256": root_ca_sha256(root_ca_pem),
    }


def _publish_client_files(exe_path: Path, manifest: dict[str, str]) -> None:
    client_package_dir.mkdir(parents=True, exist_ok=True)
    target_exe = client_package_dir / "MarathonWorker.exe"
    temporary_exe = client_package_dir / ".MarathonWorker.exe.tmp"
    temporary_manifest = client_package_dir / ".client.json.tmp"
    try:
        shutil.copyfile(exe_path, temporary_exe)
        os.replace(temporary_exe, target_exe)
        with temporary_manifest.open("w", encoding="utf-8", newline="\n") as output:
            json.dump(manifest, output, ensure_ascii=False, indent=2)
            output.write("\n")
        os.replace(temporary_manifest, client_package_dir / "client.json")
    finally:
        temporary_exe.unlink(missing_ok=True)
        temporary_manifest.unlink(missing_ok=True)


def publish_client(exe_path: Path, server_url: str, root_ca_pem: str) -> None:
    _publish_client_files(exe_path, client_manifest(exe_path, server_url, root_ca_pem))


def _build_client_exe(
    server_url: str, root_ca_pem: str, sign_command: Sequence[str], work_dir: Path,
) -> Path:
    setup_client_venv()
    work_dir.mkdir(parents=True, exist_ok=True)
    bootstrap_path = work_dir / "client_bootstrap.json"
    version_info_path = work_dir / "version_info.txt"
    icon_path = root_dir / "marathon" / "common" / "marathon.ico"
    write_client_bootstrap(bootstrap_path, server_url, root_ca_pem)
    write_client_version_info(version_info_path)

    command = [
        str(client_venv_python()), "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--windowed",
        "--name", "MarathonWorker", "--distpath", str(work_dir / "dist"),
        "--workpath", str(work_dir / "work"), "--specpath", str(work_dir),
        "--icon", str(icon_path), "--add-data", f"{icon_path}{os.pathsep}marathon/common",
        "--add-data", f"{bootstrap_path}{os.pathsep}.", "--paths", str(root_dir),
        "--hidden-import", "pystray._win32",
        "--version-file", str(version_info_path), str(root_dir / "marathon" / "client" / "__main__.py"),
    ]
    run(command)
    exe_path = work_dir / "dist" / "MarathonWorker.exe"
    if not exe_path.is_file():
        raise BuildError(f"PyInstaller hat keine Exe in {exe_path} erzeugt")

    if sign_command:
        command = [part.replace("{file}", str(exe_path)) for part in sign_command]
        try:
            run(command)
        except BuildError as error:
            raise BuildError(f"Signieren fehlgeschlagen: {error}") from error
    else:
        print("  Hinweis: Worker-Client ist nicht signiert ([client_build] sign_command leer); Windows zeigt beim Start eine Warnung.")
    return exe_path


def prod_client_root_ca(config) -> str | None:
    prod_client = getattr(config, "prod_client", None)
    if prod_client is None or not prod_client.public_url:
        return None
    public_url = prod_client.public_url
    if not is_windows:
        raise BuildError(
            "Worker-Client für Prod lässt sich nur unter Windows bauen – "
            "[prod_client] public_url leeren oder unter Windows bauen"
        )
    root_ca_file = prod_client.root_ca_file
    if not root_ca_file:
        return ""
    path = Path(root_ca_file)
    if not path.is_absolute():
        path = root_dir / path
    if not path.is_file():
        raise BuildError(f"Stammzertifikat für Prod fehlt: {path} – in Prod mit marathon root-ca ausgeben")
    root_ca_pem = path.read_text(encoding="utf-8")
    if not root_ca_pem.strip():
        raise BuildError(f"Stammzertifikat für Prod ist ungültig: {path}")
    try:
        root_ca_sha256(root_ca_pem)
    except ValueError as error:
        raise BuildError(f"Stammzertifikat für Prod ist ungültig: {path}") from error
    return root_ca_pem


def build_prod_client(config, root_ca_pem: str, target_dir: Path) -> None:
    server_url = config.prod_client.public_url
    exe_path = _build_client_exe(
        server_url, root_ca_pem, config.client_build.sign_command, prod_client_build_dir,
    )
    target_dir.mkdir(parents=True, exist_ok=True)
    target_exe = target_dir / "MarathonWorker.exe"
    shutil.copyfile(exe_path, target_exe)
    manifest = client_manifest(target_exe, server_url, root_ca_pem)
    with (target_dir / "client.json").open("w", encoding="utf-8", newline="\n") as output:
        json.dump(manifest, output, ensure_ascii=False, indent=2)
        output.write("\n")
    print(f"  Worker-Client für {server_url} im Paket")


def build_client(*, strict: bool = False, include_runtime: bool = True) -> None:
    if not is_windows:
        if strict:
            raise BuildError("Der Worker-Client lässt sich nur unter Windows bauen.")
        print("  nur unter Windows, übersprungen")
        return

    required = (client_requirements_file, client_build_requirements_file)
    missing = [str(path.relative_to(root_dir)) for path in required if not path.is_file()]
    if missing:
        raise BuildError(f"Dateien fehlen im Repo: {', '.join(missing)}")
    try:
        config = load_server_config()
    except ConfigError as error:
        raise BuildError(str(error)) from error

    server_url, builtin = client_proxy_settings(config)
    if builtin:
        if not caddy_root_cert.is_file():
            message = f"Stammzertifikat fehlt ({caddy_root_cert}). Zuerst python run.py einmal starten."
            if strict:
                raise BuildError(message)
            print(message)
            return
        root_ca_pem = caddy_root_cert.read_text(encoding="utf-8")
    else:
        root_ca_pem = ""

    value = client_build_hash(server_url, root_ca_pem, config.client_build.sign_command)
    if (
        not strict
        and stamp_matches("client", value)
        and (client_package_dir / "MarathonWorker.exe").is_file()
        and (client_package_dir / "client.json").is_file()
    ):
        print("  Worker-Client aktuell, übersprungen")
        if include_runtime:
            build_runtime(client_runtime_build_dir)
            publish_runtime(client_runtime_build_dir)
        return

    exe_path = _build_client_exe(server_url, root_ca_pem, config.client_build.sign_command, client_build_dir)
    if include_runtime:
        build_runtime(client_runtime_build_dir)
        publish_runtime(client_runtime_build_dir)
    publish_client(exe_path, server_url, root_ca_pem)
    write_stamp("client", value)
    print("  Worker-Client bereit: .data/client/MarathonWorker.exe")


# FUNC: update packages
def package_key() -> None:
    """Create or display the Dev update-package signing key."""
    setup_venv()
    run([str(venv_python()), "-m", "marathon.packaging", "key", "--key", str(signing_key_file)])


def _update_package_files() -> list[str]:
    tracked = run(["git", "ls-files", "-z"], capture_output=True).stdout.split("\0")
    static_files = (
        path.relative_to(root_dir).as_posix()
        for path in static_dir.rglob("*")
        if path.is_file()
    )
    excluded_prefixes = (".data/", ".monarch/", ".venv/", ".tools/", ".build/", ".cert/")
    paths = set()
    for relative in (*tracked, *static_files):
        if not relative or relative.startswith(excluded_prefixes):
            continue
        parts = relative.split("/")
        if "__pycache__" in parts or relative.endswith(".pyc"):
            continue
        paths.add(relative)
    return sorted(paths)


def download_wheels(target_dir: Path, key: tuple[str, str]) -> None:
    """Download binary wheels for one supported Python 3.13 target."""
    if key == ("win", "x64"):
        platform_args = ["--platform", "win_amd64"]
        requirement_paths = (requirements_file, client_requirements_file, client_build_requirements_file)
    elif key == ("linux", "x64"):
        platform_args = [
            "--platform", "manylinux2014_x86_64",
            "--platform", "manylinux_2_17_x86_64",
            "--platform", "manylinux_2_28_x86_64",
        ]
        requirement_paths = (requirements_file,)
    else:
        raise BuildError(f"Keine Wheels für dieses System hinterlegt: {key}")

    target_dir.mkdir(parents=True, exist_ok=True)
    requirements = [argument for path in requirement_paths for argument in ("-r", str(path))]
    run([
        str(venv_python()), "-m", "pip", "download", "--disable-pip-version-check", "-q",
        "--only-binary=:all:", "--implementation", "cp", "--python-version", "3.13",
        "--abi", "cp313", "--abi", "abi3", "--abi", "none",
        *platform_args, "-d", str(target_dir), *requirements,
    ])


def update_package(*, no_runtime: bool = False) -> None:
    """Build and sign an update package, optionally omitting the worker runtime."""
    config = load_server_config()
    if config.instance.role == "prod":
        raise BuildError("Update-Pakete werden nur im Dev-Server gebaut")
    status = run(
        ["git", "status", "--porcelain", "--untracked-files=no"],
        capture_output=True,
    ).stdout
    if status.strip():
        raise BuildError("Nicht committete Änderungen – zuerst committen")
    commit = run(["git", "rev-parse", "HEAD"], capture_output=True).stdout.strip()
    root_ca_pem = prod_client_root_ca(config)

    setup_venv()
    build_ui()
    if update_build_dir.exists():
        shutil.rmtree(update_build_dir)
    wheels_dir = update_build_dir / "wheels"
    wheels_dir.mkdir(parents=True)
    for key in target_keys:
        download_wheels(wheels_dir, key)
    files_file = update_build_dir / "files.txt"
    files_file.write_text("\n".join(_update_package_files()) + "\n", encoding="utf-8")
    package_command = [
        str(venv_python()), "-m", "marathon.packaging", "build",
        "--version", release_version, "--commit", commit, "--root", str(root_dir),
        "--files", str(files_file), "--wheels", str(wheels_dir),
        "--key", str(signing_key_file), "--out", str(package_out_dir),
    ]
    if root_ca_pem is None:
        print("  Hinweis: Kein Worker-Client im Paket ([prod_client] public_url leer)")
    else:
        client_dir = update_build_dir / "client"
        build_prod_client(config, root_ca_pem, client_dir)
        package_command.extend(["--client", str(client_dir)])
        if not no_runtime:
            client_tools_dir = update_build_dir / "client-tools"
            build_runtime(client_tools_dir / "marathon-runtime")
            package_command.extend(["--client-tools", str(client_tools_dir)])
    if no_runtime:
        print("  Hinweis: Keine Laufzeit im Paket (--no-runtime)")
    run(package_command)



def prod_installer() -> None:
    """Build the offline Linux installer and, on Windows, its setup executable."""
    from marathon.prod import bundle, linux

    if load_server_config().instance.role == "prod":
        raise BuildError("Installer werden nur im Dev-Server gebaut")
    status = run(
        ["git", "status", "--porcelain", "--untracked-files=no"],
        capture_output=True,
    ).stdout
    if status.strip():
        raise BuildError("Nicht committete Änderungen – zuerst committen")
    run(["git", "rev-parse", "HEAD"], capture_output=True)

    setup_venv()
    build_ui()
    installer_dir = build_dir / "installer"
    if installer_dir.exists():
        shutil.rmtree(installer_dir)
    installer_dir.mkdir(parents=True)
    package_out_dir.mkdir(parents=True, exist_ok=True)
    outputs = []
    files = _update_package_files()

    linux_key = ("linux", "x64")
    linux_wheels = installer_dir / "linux" / "wheels"
    download_wheels(linux_wheels, linux_key)
    linux_archives = [fetch_postgres_archive(linux_key), fetch_caddy_archive(linux_key)]
    linux_python = fetch_python_archive(linux_key)
    linux_entries = bundle.payload_entries(root_dir, files, linux_wheels, linux_archives, linux_python)
    linux_output = package_out_dir / f"marathon-prod-{release_version}-linux-x64.run"
    bundle.write_linux_installer(linux_entries, linux_output, linux.installer_header())
    outputs.append(linux_output)

    if is_windows:
        windows_key = ("win", "x64")
        windows_wheels = installer_dir / "windows" / "wheels"
        download_wheels(windows_wheels, windows_key)
        windows_archives = [fetch_postgres_archive(windows_key), fetch_caddy_archive(windows_key)]
        windows_python = fetch_python_archive(windows_key)
        windows_entries = bundle.payload_entries(root_dir, files, windows_wheels, windows_archives, windows_python)
        windows_payload = installer_dir / "windows" / "payload.zip"
        bundle.write_windows_payload(windows_entries, windows_payload)
        setup_client_venv()
        windows_name = f"MarathonServer-Setup-{release_version}"
        windows_work = installer_dir / "windows" / "work"
        windows_dist = installer_dir / "windows" / "dist"
        command = bundle.pyinstaller_command(
            client_venv_python(), root_dir, windows_payload,
            root_dir / "marathon" / "common" / "marathon.ico", windows_work, windows_dist, windows_name,
        )
        run(command)
        exe_path = windows_dist / f"{windows_name}.exe"
        if not exe_path.is_file():
            raise BuildError(f"PyInstaller hat keine Exe in {exe_path} erzeugt")
        windows_output = package_out_dir / f"{windows_name}.exe"
        shutil.copyfile(exe_path, windows_output)
        outputs.append(windows_output)
    else:
        print("Windows-Installer nur unter Windows, übersprungen")

    for output in outputs:
        print(f"  {output.relative_to(root_dir).as_posix()}")


def install_packaged_client(client_dir: Path, config) -> bool:
    """Install a packaged worker client when its server settings match this server."""
    manifest_path = client_dir / "client.json"
    exe_path = client_dir / "MarathonWorker.exe"
    fields = ("version", "sha256", "server_url", "root_ca_sha256")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(manifest, dict) or any(not isinstance(manifest.get(field), str) for field in fields):
            raise BuildError("Worker-Client im Update-Paket ist beschädigt")
        if not exe_path.is_file() or file_hash(exe_path).casefold() != manifest["sha256"].casefold():
            raise BuildError("Worker-Client im Update-Paket ist beschädigt")
    except (OSError, UnicodeError, ValueError) as error:
        raise BuildError("Worker-Client im Update-Paket ist beschädigt") from error

    public_url, builtin = client_proxy_settings(config)
    server_url = manifest["server_url"]
    if server_url.rstrip("/").casefold() != public_url.rstrip("/").casefold():
        print(f"  Hinweis: Worker-Client im Paket ist für {server_url}, dieser Server ist {public_url} – nicht übernommen")
        return False

    if builtin:
        if not caddy_root_cert.is_file():
            print("  Hinweis: Stammzertifikat dieses Servers fehlt – Worker-Client nicht übernommen")
            return False
        try:
            server_root_ca_sha256 = root_ca_sha256(caddy_root_cert.read_text(encoding="utf-8"))
        except ValueError:
            server_root_ca_sha256 = None
        if server_root_ca_sha256 != manifest["root_ca_sha256"]:
            print("  Hinweis: Worker-Client im Paket hat ein anderes Stammzertifikat als dieser Server – nicht übernommen")
            return False

    _publish_client_files(exe_path, {field: manifest[field] for field in fields})
    print(f"  Worker-Client {manifest['version']} aus dem Update-Paket übernommen")
    return True


def _validate_packaged_runtime(runtime_dir: Path, package_manifest_path: Path) -> None:
    try:
        runtime_manifest_path = runtime_dir / "runtime.json"
        if (
            runtime_dir.is_symlink() or not runtime_dir.is_dir()
            or runtime_manifest_path.is_symlink() or not runtime_manifest_path.is_file()
            or package_manifest_path.is_symlink() or not package_manifest_path.is_file()
        ):
            raise ValueError("Manifest fehlt")
        package_manifest = json.loads(package_manifest_path.read_text(encoding="utf-8"))
        runtime_manifest = json.loads(runtime_manifest_path.read_text(encoding="utf-8"))
        package_version = package_manifest.get("version") if isinstance(package_manifest, dict) else None
        runtime_version = runtime_manifest.get("version") if isinstance(runtime_manifest, dict) else None
        if not isinstance(package_version, str) or runtime_version != package_version:
            raise ValueError("Versionsangabe passt nicht")
    except (OSError, UnicodeError, ValueError, TypeError) as error:
        raise BuildError("Laufzeit im Update-Paket ist beschädigt") from error


def update_finish(wheels_dir: Path) -> None:
    """Finish an installed update using only its supplied wheels."""
    if not wheels_dir.is_dir():
        raise BuildError(f"Wheels-Ordner fehlt: {wheels_dir}")
    runtime_dir = wheels_dir.parent / "client-tools" / "marathon-runtime"
    has_runtime = runtime_dir.exists() or runtime_dir.is_symlink()
    if has_runtime:
        _validate_packaged_runtime(runtime_dir, wheels_dir.parent / "manifest.json")
    os.environ["PIP_NO_INDEX"] = "1"
    os.environ["PIP_FIND_LINKS"] = str(wheels_dir)
    setup_venv()
    run([str(venv_python()), "-m", "marathon.server.db", "upgrade"])
    try:
        config = load_server_config()
    except ConfigError as error:
        raise BuildError(str(error)) from error
    client_dir = wheels_dir.parent / "client"
    has_client = client_dir.is_dir()
    if has_client and not has_runtime:
        print("  Hinweis: Keine Laufzeit im Paket; Worker-Clients erhalten sie mit dem nächsten Update")
    installed = has_client and install_packaged_client(client_dir, config)
    if has_runtime:
        publish_runtime(runtime_dir)
    if installed:
        return
    if is_windows:
        if has_client and not has_runtime:
            build_client(strict=True, include_runtime=False)
        else:
            build_client(strict=True)
    else:
        print("  Kein passender Worker-Client im Update-Paket, vorhandener bleibt")


def install_tray_libraries() -> None:
    """Install the pinned tray dependencies using only local wheels."""
    pins = {}
    for line in client_requirements_file.read_text(encoding="utf-8").splitlines():
        name, separator, version = line.partition("==")
        name = name.strip().casefold()
        version = version.strip()
        if separator and version and name in {"pystray", "pillow"}:
            pins[name] = version
    if "pystray" not in pins or "pillow" not in pins:
        raise BuildError("requirements/client.txt braucht Pins für pystray und Pillow")

    stamp_value = f"pystray=={pins['pystray']}\nPillow=={pins['pillow']}"
    if stamp_matches("tray-libraries", stamp_value):
        print("  Tray-Bibliotheken aktuell, übersprungen")
        return
    run([
        sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "-q",
        "--no-index", "--find-links", str(installed_wheels_dir), "--target", str(tray_dir),
        f"pystray=={pins['pystray']}", f"Pillow=={pins['pillow']}",
    ])
    write_stamp("tray-libraries", stamp_value)


def install() -> None:
    """Set up a production installation without accessing the network."""
    global _offline
    try:
        role = load_server_config().instance.role
    except ConfigError as error:
        raise BuildError(str(error)) from error
    if role != "prod":
        raise BuildError('--install ist nur für Prod (role = "prod")')
    if not installed_wheels_dir.is_dir():
        raise BuildError(f"Wheels-Ordner fehlt: {installed_wheels_dir}")

    os.environ["PIP_NO_INDEX"] = "1"
    os.environ["PIP_FIND_LINKS"] = str(installed_wheels_dir)
    previous_offline = _offline
    _offline = True
    install_steps = [
        ("Python-Umgebung (.venv)", setup_venv),
        (f"PostgreSQL {pg_version} (.tools/postgres)", install_postgres),
        (f"Caddy {caddy_version} (.tools/caddy)", install_caddy),
        ("Datenordner (.data/postgres)", init_database),
    ]
    if is_windows:
        install_steps.append(("Tray (.tools/tray)", install_tray_libraries))
    try:
        for number, (title, step) in enumerate(install_steps, 1):
            print(f"[{number}/{len(install_steps)}] {title}")
            step()
    finally:
        _offline = previous_offline


# MAIN
steps = (
    ("Python-Umgebung (.venv)", setup_venv),
    (f"Node.js {node_version} (.tools/node)", install_node),
    (f"PostgreSQL {pg_version} (.tools/postgres)", install_postgres),
    (f"Caddy {caddy_version} (.tools/caddy)", install_caddy),
    ("Datenordner (.data/postgres)", init_database),
    ("UI-Bibliotheken (ui/node_modules)", install_ui_dependencies),
    ("Oberfläche bauen (marathon/server/static)", build_ui),
    ("Worker-Client (.data/client)", build_client),
)


test_steps = (
    ("Python-Umgebung (.venv)", setup_venv),
    ("Testpakete (requirements/test.txt)", setup_test_packages),
    (f"Node.js {node_version} (.tools/node)", install_node),
    (f"PostgreSQL {pg_version} (.tools/postgres)", install_postgres),
    (f"Caddy {caddy_version} (.tools/caddy)", install_caddy),
    ("UI-Bibliotheken (ui/node_modules)", install_ui_dependencies),
)


def test_commands() -> list[str]:
    python_path = venv_python().relative_to(root_dir)
    node_path = node_exe().relative_to(root_dir)
    typescript_path = (ui_modules_dir / ui_cli_paths["typescript"]).relative_to(root_dir)
    return [
        f"{python_path} -m pytest -q -n auto",
        f'{node_path} --test "ui/tests/*.test.mjs"',
        f"{node_path} {typescript_path} -p ui/tsconfig.json",
    ]


def main() -> int:
    sys.stdout.reconfigure(line_buffering=True)
    parser = argparse.ArgumentParser(
        description="Installiert alles lokal im Projektordner, baut die Oberfläche und den Worker-Client.",
    )
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--client", action="store_true", help="Nur den Worker-Client bauen (nur Windows)")
    modes.add_argument("--install", action="store_true", help="Prod offline einrichten (Installer)")
    modes.add_argument(
        "--test", action="store_true",
        help="Nur die Testumgebung einrichten: Python-Umgebung mit Testpaketen, Node.js, PostgreSQL, Caddy, UI-Bibliotheken",
    )
    modes.add_argument("--package-key", action="store_true", help="Schlüssel für Update-Pakete anlegen")
    modes.add_argument("--update-package", action="store_true", help="Signiertes Update-Paket bauen (nur Dev)")
    modes.add_argument("--prod-installer", action="store_true", help="Prod-Installer für Windows und Linux bauen (nur Dev)")
    modes.add_argument("--update-finish", action="store_true", help="Update offline abschließen")
    parser.add_argument("--no-runtime", action="store_true", help="Update-Paket ohne Worker-Laufzeit bauen (nur mit --update-package)")
    parser.add_argument("--wheels", type=Path, help="Lokaler Wheels-Ordner für --update-finish")
    arguments = parser.parse_args()
    if arguments.wheels is not None and not arguments.update_finish:
        parser.error("--wheels ist nur zusammen mit --update-finish zulässig")
    if arguments.update_finish and arguments.wheels is None:
        parser.error("--wheels ist für --update-finish erforderlich")
    try:
        if arguments.no_runtime and not arguments.update_package:
            raise BuildError("--no-runtime gilt nur mit --update-package")
        check_python()
        if arguments.package_key:
            print("[1/1] Update-Schlüssel (.data/signing/package_ed25519.pem)")
            package_key()
        elif arguments.update_package:
            print("[1/1] Update-Paket (.data/packages/out)")
            if arguments.no_runtime:
                update_package(no_runtime=True)
            else:
                update_package()
        elif arguments.prod_installer:
            print("[1/1] Prod-Installer (.data/packages/out)")
            prod_installer()
        elif arguments.update_finish:
            print("[1/1] Update abschließen (offline)")
            update_finish(arguments.wheels)
        elif arguments.install:
            install()
        elif arguments.client:
            print("[1/1] Worker-Client (.data/client)")
            build_client(strict=True)
        elif arguments.test:
            check_required_files()
            if not test_requirements_file.is_file():
                missing = test_requirements_file.relative_to(root_dir)
                raise BuildError(f"Dateien fehlen im Repo: {missing}")
            for number, (title, step) in enumerate(test_steps, 1):
                print(f"[{number}/{len(test_steps)}] {title}")
                step()
            print("Fertig. Tests:")
            for command in test_commands():
                print(f"  {command}")
            return 0
        else:
            check_required_files()
            for number, (title, step) in enumerate(steps, 1):
                print(f"[{number}/{len(steps)}] {title}")
                step()
    except BuildError as error:
        print(f"Fehler: {error}", file=sys.stderr)
        return 1
    except Exception as error:
        build_error = BuildError(f"Build fehlgeschlagen: {error}")
        print(f"Fehler: {build_error}", file=sys.stderr)
        return 1
    print("Fertig. Starten mit: python run.py")
    return 0


# EXEC
if __name__ == "__main__":
    sys.exit(main())
