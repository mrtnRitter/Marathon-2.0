import base64
import hashlib
import json
import os
import re
import stat
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from marathon.packaging import (
    PackageError,
    build_package,
    check_compatibility,
    extract_package,
    load_or_create_signing_key,
    main,
    public_key_id,
    verify_package,
)

@pytest.fixture
def package_inputs(tmp_path):
    key_path = tmp_path / 'keys' / 'signing.pem'
    public_key = load_or_create_signing_key(key_path)
    app_path = tmp_path / 'source' / 'main.py'
    app_path.parent.mkdir()
    app_path.write_text('print("Marathon")\n', encoding='utf-8')
    wheel_path = tmp_path / 'wheels' / 'example-1.0-py3-none-any.whl'
    wheel_path.parent.mkdir()
    wheel_path.write_bytes(b'wheel bytes')
    out_dir = tmp_path / 'out'
    package_path = build_package(
        {'marathon/main.py': app_path},
        [wheel_path],
        '1.2.3',
        'a' * 40,
        key_path,
        out_dir,
        datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
    )
    return tmp_path, key_path, public_key, package_path


def _entries(package_path):
    with zipfile.ZipFile(package_path) as archive:
        return [(info, archive.read(info.filename)) for info in archive.infolist()]


def _write_package(path, entries):
    with zipfile.ZipFile(path, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        for info, data in entries:
            archive.writestr(info, data)
    return path


def _rewrite_signed_manifest(package_path, key_path, public_key, tmp_path, filename, changes):
    private_key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
    manifest = verify_package(package_path, [public_key])
    manifest.update(changes)
    manifest_bytes = json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False).encode('utf-8')
    signature = base64.b64encode(private_key.sign(manifest_bytes)).decode('ascii').encode('ascii')
    entries = _entries(package_path)
    entries[0] = (entries[0][0], manifest_bytes)
    entries[1] = (entries[1][0], signature)
    return _write_package(tmp_path / filename, entries)


def test_build_and_verify_round_trip(package_inputs):
    _, _, public_key, package_path = package_inputs
    manifest = verify_package(package_path, [public_key])

    assert manifest['format'] == 1
    assert manifest['kind'] == 'core'
    assert manifest['version'] == '1.2.3'
    assert manifest['commit'] == 'a' * 40
    assert manifest['created_at'] == '2026-01-02T03:04:05Z'
    assert manifest['key_id'] == public_key_id(public_key)
    assert manifest['python'] == '3.13'
    assert manifest['platforms'] == ['linux_x86_64', 'win_amd64']
    assert 'platform' not in manifest
    assert [item['path'] for item in manifest['files']] == [
        'app/marathon/main.py',
        'wheels/example-1.0-py3-none-any.whl',
    ]
    assert all(item['size'] >= 0 and len(item['sha256']) == 64 for item in manifest['files'])
    assert [info.filename for info, _ in _entries(package_path)] == [
        'manifest.json',
        'manifest.sig',
        'payload/app/marathon/main.py',
        'payload/wheels/example-1.0-py3-none-any.whl',
    ]


def test_public_key_id_uses_raw_key_bytes(package_inputs):
    _, _, public_key, _ = package_inputs

    assert public_key_id(public_key) == hashlib.sha256(base64.b64decode(public_key)).hexdigest()[:16]


def test_signing_key_is_created_once_and_private(package_inputs):
    _, key_path, public_key, _ = package_inputs
    before = key_path.read_bytes()

    assert load_or_create_signing_key(key_path) == public_key
    assert key_path.read_bytes() == before
    assert b'PRIVATE KEY' in before
    if os.name == "posix":
        assert stat.S_IMODE(key_path.stat().st_mode) == 0o600


def test_unreadable_signing_key_has_concrete_error(tmp_path):
    key_path = tmp_path / 'bad.pem'
    key_path.write_text('not a private key', encoding='ascii')

    with pytest.raises(PackageError, match='^Signierschlüssel kann nicht gelesen oder angelegt werden:'):
        load_or_create_signing_key(key_path)


def test_payload_byte_change_is_rejected(package_inputs, tmp_path):
    _, _, public_key, package_path = package_inputs
    entries = _entries(package_path)
    info, data = next((info, data) for info, data in entries if info.filename == 'payload/app/marathon/main.py')
    entries[entries.index((info, data))] = (info, data + b'!')
    changed_path = _write_package(tmp_path / 'changed.mpkg', entries)

    with pytest.raises(PackageError, match=r'^Paket ist beschädigt: app/marathon/main\.py$'):
        verify_package(changed_path, [public_key])


def test_signed_manifest_with_invalid_commit_is_rejected(package_inputs, tmp_path):
    _, key_path, public_key, package_path = package_inputs
    changed_path = _rewrite_signed_manifest(package_path, key_path, public_key, tmp_path, 'bad-commit.mpkg', {'commit': 'x'})

    with pytest.raises(PackageError, match='^Paket ist beschädigt$'):
        verify_package(changed_path, [public_key])


def test_signed_manifest_with_invalid_created_at_is_rejected(package_inputs, tmp_path):
    _, key_path, public_key, package_path = package_inputs
    changed_path = _rewrite_signed_manifest(package_path, key_path, public_key, tmp_path, 'bad-created-at.mpkg', {'created_at': '2026-01-02 03:04:05'})

    with pytest.raises(PackageError, match='^Paket ist beschädigt$'):
        verify_package(changed_path, [public_key])


def test_manifest_change_fails_signature(package_inputs, tmp_path):
    _, _, public_key, package_path = package_inputs
    entries = _entries(package_path)
    entries[0] = (entries[0][0], b' ' + entries[0][1])
    changed_path = _write_package(tmp_path / 'changed-manifest.mpkg', entries)

    with pytest.raises(PackageError, match='^Paket ist nicht von einem vertrauenswürdigen Dev-Server signiert$'):
        verify_package(changed_path, [public_key])


def test_untrusted_signing_key_is_rejected(package_inputs, tmp_path):
    _, _, _, package_path = package_inputs
    foreign = Ed25519PrivateKey.generate().public_key().public_bytes(
        serialization.Encoding.Raw,
        serialization.PublicFormat.Raw,
    )

    with pytest.raises(PackageError, match='^Paket ist nicht von einem vertrauenswürdigen Dev-Server signiert$'):
        verify_package(package_path, [base64.b64encode(foreign).decode('ascii')])


def test_additional_zip_entry_is_rejected(package_inputs, tmp_path):
    _, _, public_key, package_path = package_inputs
    entries = _entries(package_path)
    info = zipfile.ZipInfo('payload/extra.txt')
    changed_path = _write_package(tmp_path / 'extra.mpkg', [*entries, (info, b'extra')])

    with pytest.raises(PackageError, match=r'^Paket ist beschädigt: .+$'):
        verify_package(changed_path, [public_key])


def test_missing_zip_payload_is_rejected(package_inputs, tmp_path):
    _, _, public_key, package_path = package_inputs
    entries = [pair for pair in _entries(package_path) if pair[0].filename != 'payload/app/marathon/main.py']
    changed_path = _write_package(tmp_path / 'missing.mpkg', entries)

    with pytest.raises(PackageError, match=r'^Paket ist beschädigt: app/marathon/main\.py$'):
        verify_package(changed_path, [public_key])


def test_duplicate_zip_name_is_rejected(package_inputs, tmp_path):
    _, _, public_key, package_path = package_inputs
    entries = _entries(package_path)
    duplicate = next(pair for pair in entries if pair[0].filename == 'payload/app/marathon/main.py')
    with pytest.warns(UserWarning, match='Duplicate name'):
        changed_path = _write_package(tmp_path / 'duplicate.mpkg', [*entries, duplicate])

    with pytest.raises(PackageError, match=r'^Paket ist beschädigt: app/marathon/main\.py$'):
        verify_package(changed_path, [public_key])


def test_signed_manifest_with_traversal_path_is_rejected(package_inputs, tmp_path):
    _, key_path, public_key, package_path = package_inputs
    private_key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
    manifest = verify_package(package_path, [public_key])
    manifest['files'][0]['path'] = 'app/../x'
    manifest_bytes = json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False).encode('utf-8')
    signature = base64.b64encode(private_key.sign(manifest_bytes)).decode('ascii').encode('ascii')
    entries = [
        (zipfile.ZipInfo('manifest.json'), manifest_bytes),
        (zipfile.ZipInfo('manifest.sig'), signature),
        (zipfile.ZipInfo('payload/app/../x'), b'payload'),
    ]
    changed_path = _write_package(tmp_path / 'traversal.mpkg', entries)

    with pytest.raises(PackageError, match=r'^Paket ist beschädigt: app/\.\./x$'):
        verify_package(changed_path, [public_key])


def test_symlink_payload_entry_is_rejected(package_inputs, tmp_path):
    _, _, public_key, package_path = package_inputs
    entries = _entries(package_path)
    updated = []
    for info, data in entries:
        if info.filename == 'payload/app/marathon/main.py':
            info.external_attr = (0o120777 << 16) | 0o777
        updated.append((info, data))
    changed_path = _write_package(tmp_path / 'symlink.mpkg', updated)

    with pytest.raises(PackageError, match=r'^Paket ist beschädigt: app/marathon/main\.py$'):
        verify_package(changed_path, [public_key])


def test_python_and_platform_mismatch_is_rejected(package_inputs):
    _, _, public_key, package_path = package_inputs
    manifest = verify_package(package_path, [public_key])

    with pytest.raises(PackageError, match=r'^Paket passt nicht zu diesem Server: Python 0\.0 / linux_x86_64$'):
        check_compatibility(manifest, '1.0.0', python='0.0', platform='linux_x86_64')
    with pytest.raises(PackageError, match=r'^Paket passt nicht zu diesem Server: Python 3\.13 / other$'):
        check_compatibility(manifest, '1.0.0', python='3.13', platform='other')


@pytest.mark.parametrize('platform', ['linux_x86_64', 'win_amd64'])
def test_compatibility_accepts_each_package_platform(package_inputs, platform):
    _, _, public_key, package_path = package_inputs
    manifest = verify_package(package_path, [public_key])

    assert check_compatibility(manifest, '1.0.0', python='3.13', platform=platform) is None


def test_version_comparison_uses_integer_components(package_inputs):
    _, _, public_key, package_path = package_inputs
    manifest = verify_package(package_path, [public_key])
    manifest['version'] = '1.10.0'

    assert check_compatibility(manifest, '1.9.0', python=manifest['python'], platform=manifest['platforms'][0]) is None


def test_installed_version_must_be_older(package_inputs):
    _, _, public_key, package_path = package_inputs
    manifest = verify_package(package_path, [public_key])

    with pytest.raises(PackageError, match=r'^Version 1\.2\.3 ist nicht neuer als 1\.2\.3$'):
        check_compatibility(manifest, '1.2.3', python=manifest['python'], platform=manifest['platforms'][0])


@pytest.mark.parametrize(("version", "commit"), [("1.2", "a" * 40), ("1.2.3", "x" * 40)])
def test_build_rejects_invalid_version_or_commit(package_inputs, version, commit):
    tmp_path, key_path, _, _ = package_inputs
    app_path = tmp_path / 'source' / 'main.py'

    with pytest.raises(PackageError):
        build_package({'marathon/main.py': app_path}, [], version, commit, key_path, tmp_path / 'invalid')


def test_existing_package_version_is_rejected(package_inputs):
    tmp_path, key_path, _, _ = package_inputs
    app_path = tmp_path / 'source' / 'main.py'

    with pytest.raises(PackageError, match=r'^Paket für Version 1\.2\.3 existiert bereits – app_version erhöhen$'):
        build_package({'marathon/main.py': app_path}, [], '1.2.3', 'a' * 40, key_path, tmp_path / 'out')


def test_build_rejects_invalid_repo_path(package_inputs):
    tmp_path, key_path, _, _ = package_inputs
    app_path = tmp_path / 'source' / 'main.py'

    with pytest.raises(PackageError, match=r'Paket ist beschädigt: app/\.\./bad'):
        build_package({'../bad': app_path}, [], '1.2.4', 'a' * 40, key_path, tmp_path / 'out')


def test_extract_creates_layout_and_refuses_existing_target(package_inputs, tmp_path):
    _, _, public_key, package_path = package_inputs
    manifest = verify_package(package_path, [public_key])
    target_dir = tmp_path / 'staged'

    extract_package(package_path, manifest, target_dir)

    assert (target_dir / 'manifest.json').is_file()
    assert (target_dir / 'app' / 'marathon' / 'main.py').read_text(encoding='utf-8') == 'print("Marathon")\n'
    assert (target_dir / 'wheels' / 'example-1.0-py3-none-any.whl').read_bytes() == b'wheel bytes'
    assert not (target_dir / 'client').exists()
    with pytest.raises(PackageError, match='^Update-Ablage existiert bereits$'):
        extract_package(package_path, manifest, target_dir)


def test_cli_key_and_build(package_inputs, tmp_path, capsys):
    _, _, _, _ = package_inputs
    key_path = tmp_path / 'cli' / 'key.pem'
    assert main(['key', '--key', str(key_path)]) == 0
    key_output = capsys.readouterr().out
    assert key_output.startswith('Öffentlicher Schlüssel: ')
    assert 'In Prod unter [packages] trusted_keys in config/marathon.local.toml eintragen' in key_output

    root = tmp_path / 'repo'
    (root / 'marathon').mkdir(parents=True)
    (root / 'marathon' / 'module.py').write_text('value = 1\n', encoding='utf-8')
    files_list = tmp_path / 'files.txt'
    files_list.write_text('marathon/module.py\n', encoding='utf-8')
    wheels = tmp_path / 'wheel-input'
    wheels.mkdir()
    (wheels / 'demo.whl').write_bytes(b'wheel')
    out_dir = tmp_path / 'cli-out'
    client_dir = tmp_path / 'cli-client'
    client_dir.mkdir()
    (client_dir / 'MarathonWorker.exe').write_bytes(b'client exe')
    (client_dir / 'client.json').write_text('{}', encoding='utf-8')

    assert main([
        'build', '--version', '2.3.4', '--commit', 'b' * 40, '--root', str(root),
        '--files', str(files_list), '--wheels', str(wheels), '--key', str(key_path), '--out', str(out_dir),
        '--client', str(client_dir),
    ]) == 0
    assert capsys.readouterr().out.strip() == f'Update-Paket: {out_dir / "marathon-2.3.4.mpkg"}'
    cli_manifest = verify_package(out_dir / 'marathon-2.3.4.mpkg', [load_or_create_signing_key(key_path)])
    assert [item['path'] for item in cli_manifest['files'] if item['path'].startswith('client/')] == [
        'client/MarathonWorker.exe', 'client/client.json',
    ]


def test_client_files_are_verified_and_extracted(package_inputs, tmp_path):
    _, key_path, public_key, _ = package_inputs
    client_dir = tmp_path / 'client-input'
    client_dir.mkdir()
    exe = client_dir / 'MarathonWorker.exe'
    config = client_dir / 'client.json'
    exe.write_bytes(b'worker executable')
    config.write_text('{"version":"1.2.3"}\n', encoding='utf-8')
    package_path = build_package(
        {'marathon/main.py': tmp_path / 'source' / 'main.py'}, [], '1.2.4', 'b' * 40,
        key_path, tmp_path / 'client-package', client_files={exe.name: exe, config.name: config},
    )

    manifest = verify_package(package_path, [public_key])
    target = tmp_path / 'staged-client'
    extract_package(package_path, manifest, target)

    assert (target / 'client' / 'MarathonWorker.exe').read_bytes() == b'worker executable'
    assert (target / 'client' / 'client.json').read_text(encoding='utf-8') == '{"version":"1.2.3"}\n'


def test_build_rejects_incomplete_client_files(package_inputs, tmp_path):
    _, key_path, _, _ = package_inputs
    exe = tmp_path / 'MarathonWorker.exe'
    exe.write_bytes(b'worker executable')

    with pytest.raises(PackageError, match='^Worker-Client braucht MarathonWorker.exe und client.json$'):
        build_package({}, [], '1.2.4', 'b' * 40, key_path, tmp_path / 'bad-client', client_files={exe.name: exe})


def test_archive_rejects_unpaired_client_file(package_inputs, tmp_path):
    _, key_path, public_key, _ = package_inputs
    client_dir = tmp_path / 'client-input'
    client_dir.mkdir()
    exe = client_dir / 'MarathonWorker.exe'
    config = client_dir / 'client.json'
    exe.write_bytes(b'worker executable')
    config.write_text('{}', encoding='utf-8')
    package_path = build_package(
        {}, [], '1.2.4', 'b' * 40, key_path, tmp_path / 'paired-client',
        client_files={exe.name: exe, config.name: config},
    )
    entries = [pair for pair in _entries(package_path) if pair[0].filename != 'payload/client/client.json']
    broken_path = _write_package(tmp_path / 'unpaired.mpkg', entries)

    with pytest.raises(PackageError, match=r'^Paket ist beschädigt: client/client\.json$'):
        verify_package(broken_path, [public_key])


def test_archive_rejects_unknown_client_path(package_inputs, tmp_path):
    _, _, public_key, package_path = package_inputs
    entries = _entries(package_path)
    entries.append((zipfile.ZipInfo('payload/client/x'), b'unknown'))
    broken_path = _write_package(tmp_path / 'unknown-client.mpkg', entries)

    with pytest.raises(PackageError, match=r'^Paket ist beschädigt: client/x$'):
        verify_package(broken_path, [public_key])


@pytest.mark.parametrize('platforms', [[], [''], ['linux_x86_64', 1]])
def test_manifest_rejects_empty_or_invalid_platforms(package_inputs, tmp_path, platforms):
    _, key_path, public_key, package_path = package_inputs
    broken_path = _rewrite_signed_manifest(
        package_path, key_path, public_key, tmp_path, f'invalid-platforms-{len(platforms)}.mpkg',
        {'platforms': platforms},
    )

    with pytest.raises(PackageError, match='^Paket ist beschädigt$'):
        verify_package(broken_path, [public_key])


def test_old_platform_manifest_is_invalid(package_inputs, tmp_path):
    _, _, public_key, package_path = package_inputs
    entries = _entries(package_path)
    manifest = json.loads(entries[0][1])
    manifest.pop('platforms', None)
    manifest['platform'] = 'linux_x86_64'
    entries[0] = (entries[0][0], json.dumps(manifest).encode('utf-8'))
    broken_path = _write_package(tmp_path / 'old-platform.mpkg', entries)

    with pytest.raises(PackageError, match='^Paket ist beschädigt$'):
        verify_package(broken_path, [public_key])


def _build_package_with_runtime(tmp_path, package_inputs):
    source_root, key_path, public_key, _ = package_inputs
    client_dir = tmp_path / "client"
    client_dir.mkdir()
    client_exe = client_dir / "MarathonWorker.exe"
    client_manifest = client_dir / "client.json"
    client_exe.write_bytes(b"worker client")
    client_manifest.write_text("{}\n", encoding="utf-8")
    runtime_dir = tmp_path / "client-tools" / "marathon-runtime"
    (runtime_dir / "python").mkdir(parents=True)
    runtime_manifest = runtime_dir / "runtime.json"
    runtime_manifest.write_text('{"version":"1.2.4"}\n', encoding="utf-8")
    runtime_python = runtime_dir / "python" / "python.exe"
    runtime_python.write_bytes(b"embedded python")
    app_source = source_root / "marathon" / "main.py"
    app_source.parent.mkdir(parents=True)
    app_source.write_text("print('runtime package')\n", encoding="utf-8")
    files_path = tmp_path / "files.txt"
    files_path.write_text("marathon/main.py\n", encoding="utf-8")
    result = main([
        "build", "--version", "1.2.4", "--commit", "b" * 40,
        "--root", str(source_root), "--files", str(files_path),
        "--wheels", str(source_root / "wheels"), "--client", str(client_dir),
        "--client-tools", str(tmp_path / "client-tools"),
        "--key", str(key_path), "--out", str(tmp_path / "runtime-out"),
    ])
    assert result == 0
    package_path = tmp_path / "runtime-out" / "marathon-1.2.4.mpkg"
    return package_path, key_path, public_key


def _rewrite_signed_package_without(package_path, key_path, public_key, tmp_path, filename, removed_paths):
    private_key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
    manifest = verify_package(package_path, [public_key])
    manifest["files"] = [item for item in manifest["files"] if item["path"] not in removed_paths]
    manifest_bytes = json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False).encode("utf-8")
    signature = base64.b64encode(private_key.sign(manifest_bytes)).decode("ascii").encode("ascii")
    removed_entries = {f"payload/{path}" for path in removed_paths}
    entries = [(info, data) for info, data in _entries(package_path) if info.filename not in removed_entries]
    entries[0] = (entries[0][0], manifest_bytes)
    entries[1] = (entries[1][0], signature)
    return _write_package(tmp_path / filename, entries)


def test_client_package_contains_runtime_files(package_inputs, tmp_path):
    package_path, _, public_key = _build_package_with_runtime(tmp_path, package_inputs)

    manifest = verify_package(package_path, [public_key])
    paths = {item["path"] for item in manifest["files"]}

    assert "client/MarathonWorker.exe" in paths
    assert "client/client.json" in paths
    assert "client-tools/marathon-runtime/runtime.json" in paths
    assert "client-tools/marathon-runtime/python/python.exe" in paths
    staged = tmp_path / "staged-runtime-package"
    extract_package(package_path, manifest, staged)
    assert (staged / "client-tools" / "marathon-runtime" / "runtime.json").is_file()


@pytest.mark.parametrize(
    ("removed_paths", "expected_path"),
    [
        (("client/MarathonWorker.exe", "client/client.json"), "client-tools/marathon-runtime"),
        (("client-tools/marathon-runtime/runtime.json",), "client-tools/marathon-runtime/runtime.json"),
    ],
)
def test_client_tools_runtime_rejects_missing_client_or_runtime_manifest(
    package_inputs, tmp_path, removed_paths, expected_path,
):
    package_path, key_path, public_key = _build_package_with_runtime(tmp_path, package_inputs)
    invalid_package = _rewrite_signed_package_without(
        package_path, key_path, public_key, tmp_path, "invalid-runtime.mpkg", removed_paths,
    )

    with pytest.raises(PackageError, match="^" + re.escape(f"Paket ist beschädigt: {expected_path}") + "$"):
        verify_package(invalid_package, [public_key])
