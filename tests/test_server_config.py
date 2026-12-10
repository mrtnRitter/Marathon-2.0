import pytest

from marathon.server import config as server_config

from marathon.server.config import (
    ConfigError,
    EditLockConfig,
    FileServerConfig,
    EngineConfig,
    ProxyConfig,
    ProdClientConfig,
    ServerWorkerConfig,
    WorkerClientConfig,
    ClientBuildConfig,
    check_proxy,
    load_server_config,
    normalize_file_servers,
    normalize_domains,
    normalize_email,
    normalize_public_url,
    normalize_trusted_proxies,
    email_error,
    public_url_error,
    trusted_proxies_error,
    trusted_proxies_required_error,
)


def test_defaults_without_sections(tmp_path):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text('host = "localhost"\nport = 9000\n', encoding="utf-8")

    config = load_server_config(config_file)

    assert config.engine == EngineConfig()
    assert config.edit_lock == EditLockConfig()
    assert config.server_worker == ServerWorkerConfig()
    assert config.worker_client == WorkerClientConfig()
    assert config.client_build == ClientBuildConfig()
    assert config.folder_dialog.servers == ()
    assert not hasattr(config.server_worker, "skills")


def test_repo_config_file_loads():
    config = load_server_config()

    assert config.engine.poll_timeout_s == 25.0
    assert config.engine.tick_interval_s == 0.5
    assert config.engine.scan_page_files == 5000
    assert config.engine.scan_heartbeat_timeout_s == 60
    assert config.server_worker.enabled is True
    assert config.prod_client == ProdClientConfig("", "")
    assert not hasattr(config.server_worker, "max_parallel")
    assert not hasattr(config.server_worker, "last" + "_choice")


@pytest.mark.parametrize(("page_files", "heartbeat_timeout_s"), [(1, 10), (50000, 600)])
def test_scan_config_accepts_boundaries(tmp_path, page_files, heartbeat_timeout_s):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text(
        f"[engine]\nscan_page_files = {page_files}\n"
        f"scan_heartbeat_timeout_s = {heartbeat_timeout_s}\n", encoding="utf-8"
    )

    config = load_server_config(config_file).engine

    assert config.scan_page_files == page_files
    assert config.scan_heartbeat_timeout_s == heartbeat_timeout_s


def test_repo_config_scan_comments_are_present_and_aligned():
    lines = server_config.default_config_file.read_text(encoding="utf-8").splitlines()

    assert "scan_page_files = 5000          # Dateien je Seite eines Watchfolder-Scans (1–50000)" in lines
    assert "scan_heartbeat_timeout_s = 60   # Ohne Seite oder Lebenszeichen bricht ein Watchfolder-Scan danach ab (10–600)" in lines


def test_engine_int_becomes_float(tmp_path):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text("[engine]\ntick_interval_s = 1\n", encoding="utf-8")

    value = load_server_config(config_file).engine.tick_interval_s

    assert value == 1.0
    assert isinstance(value, float)


def test_unknown_server_worker_setting_is_ignored(tmp_path):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text('[server_worker]\n' + 'last' + '_choice = ["transcode"]\n', encoding="utf-8")

    config = load_server_config(config_file)

    assert not hasattr(config.server_worker, "max_parallel")
    assert not hasattr(config.server_worker, "last" + "_choice")


@pytest.mark.parametrize(
    ("contents", "message_prefix"),
    [
        ("[engine]\npoll_timeout_s = 0\n", "[engine] poll_timeout_s"),
        ("[engine]\ntick_interval_s = true\n", "[engine] tick_interval_s"),
        ("[engine]\nmax_attempts = 2.5\n", "[engine] max_attempts"),
        ("[engine]\nscan_page_files = 0\n", "[engine] scan_page_files"),
        ("[engine]\nscan_page_files = 50001\n", "[engine] scan_page_files"),
        ("[engine]\nscan_page_files = 1.0\n", "[engine] scan_page_files"),
        ("[engine]\nscan_heartbeat_timeout_s = 9\n", "[engine] scan_heartbeat_timeout_s"),
        ("[engine]\nscan_heartbeat_timeout_s = 601\n", "[engine] scan_heartbeat_timeout_s"),
        ("[engine]\nscan_heartbeat_timeout_s = 10.0\n", "[engine] scan_heartbeat_timeout_s"),
        ('[server_worker]\nenabled = "yes"\n', "[server_worker] enabled"),
        ("engine = 5\n", "[engine] in"),
    ],
)
def test_invalid_values(tmp_path, contents, message_prefix):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text(contents, encoding="utf-8")

    with pytest.raises(ConfigError) as error:
        load_server_config(config_file)

    assert str(error.value).startswith(message_prefix)


def test_invalid_folder_dialog_server_address(tmp_path):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text("[folder_dialog]\nserver_address = 'a\\b'\n", encoding="utf-8")

    with pytest.raises(ConfigError) as error:
        load_server_config(config_file)

    assert str(error.value) == (
        f"[folder_dialog] server_address in {config_file} muss ein Rechnername oder eine IP-Adresse sein"
    )


def test_folder_dialog_servers_and_legacy_fallback(tmp_path):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text(
        '[folder_dialog]\nservers = []\nserver_address = "10.0.77.11"\n', encoding="utf-8"
    )

    assert load_server_config(config_file).folder_dialog.servers == (
        FileServerConfig("10.0.77.11", "10.0.77.11"),
    )


def test_folder_dialog_servers_from_toml_are_normalized_in_order(tmp_path):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text(
        '[[folder_dialog.servers]]\nname = " Filer "\naddress = " 10.0.77.11 "\n'
        '\n[[folder_dialog.servers]]\nname = "Backup"\naddress = "backup-host"\n',
        encoding="utf-8",
    )

    assert load_server_config(config_file).folder_dialog.servers == (
        FileServerConfig("Filer", "10.0.77.11"),
        FileServerConfig("Backup", "backup-host"),
    )


def test_invalid_folder_dialog_servers_include_source_file(tmp_path):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text('[folder_dialog]\nservers = "invalid"\n', encoding="utf-8")

    with pytest.raises(ConfigError) as error:
        load_server_config(config_file)

    assert str(error.value) == (
        f"[folder_dialog] servers in {config_file}: "
        "Dateiserver: Liste von Einträgen mit name und address erwartet"
    )


def test_normalize_file_servers_trims_and_preserves_order():
    assert normalize_file_servers([
        {"name": " Filer ", "address": " 10.0.77.11 "},
        {"name": "Backup", "address": "backup-host"},
    ]) == (
        FileServerConfig("Filer", "10.0.77.11"),
        FileServerConfig("Backup", "backup-host"),
    )


@pytest.mark.parametrize(
    ("values", "message"),
    [
        (None, "Dateiserver: Liste von Einträgen mit name und address erwartet"),
        ([None], "Dateiserver: Liste von Einträgen mit name und address erwartet"),
        ([{"name": "Filer"}], "Dateiserver: Liste von Einträgen mit name und address erwartet"),
        ([{"name": 1, "address": "host"}], "Dateiserver: Liste von Einträgen mit name und address erwartet"),
        ([{"name": "  ", "address": "host"}], "Dateiserver: Name fehlt"),
        ([{"name": "x" * 65, "address": "host"}], "Dateiserver: Name zu lang (max. 64 Zeichen)"),
        ([{"name": "Alpha", "address": "host"}, {"name": " alpha ", "address": "host"}], "Dateiserver: Name doppelt: alpha"),
        ([{"name": "Filer", "address": "a\\b"}], "Dateiserver Filer: nur Rechnername oder IP-Adresse, z. B. 10.0.77.11"),
        ([{"name": "Filer", "address": ""}], "Dateiserver Filer: nur Rechnername oder IP-Adresse, z. B. 10.0.77.11"),
    ],
)
def test_normalize_file_servers_rejects_invalid_values(values, message):
    with pytest.raises(ValueError) as error:
        normalize_file_servers(values)

    assert str(error.value) == message


def test_normalize_file_servers_checks_limit_before_entries():
    values = [{"name": "", "address": ""}] * 21

    with pytest.raises(ValueError) as error:
        normalize_file_servers(values)

    assert str(error.value) == "Dateiserver: höchstens 20 Einträge"


@pytest.mark.parametrize(
    "contents",
    [
        '[server_worker]\nskills = ["copy_file", "copy_file"]\n',
        '[server_worker]\nskills = "not a list"\n',
    ],
)
def test_server_worker_skills_are_ignored(tmp_path, contents):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text(contents, encoding="utf-8")

    config = load_server_config(config_file).server_worker

    assert config == ServerWorkerConfig()
    assert not hasattr(config, "skills")


@pytest.mark.parametrize("legacy_value", ["0", "64", '"ignored"'])
def test_legacy_server_worker_max_parallel_is_ignored(tmp_path, legacy_value):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text(f"[server_worker]\nmax_parallel = {legacy_value}\n", encoding="utf-8")

    config = load_server_config(config_file).server_worker
    assert config == ServerWorkerConfig()
    assert not hasattr(config, "max_parallel")


def test_proxy_defaults_without_section(tmp_path):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text('host = "localhost"\n', encoding="utf-8")

    config = load_server_config(config_file)

    assert config.proxy == ProxyConfig()
    assert ProxyConfig().public_url == "https://localhost"


def test_repo_config_proxy():
    assert load_server_config().proxy == ProxyConfig("https://laptop-martin-r", True, ())


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (" HTTPS://Laptop-Martin-R/ ", "https://laptop-martin-r"),
        ("https://host:443", "https://host"),
        ("https://host:8443", "https://host:8443"),
        ("https://10.0.77.11", "https://10.0.77.11"),
    ],
)
def test_normalize_public_url(value, expected):
    assert normalize_public_url(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "http://host", "https://host/path", "https://host?x=1", "https://host?", "https://host#a", "https://host#",
        "https://user@host", "https://host:0", "https://host:70000", "https://[::1]",
        "https://", "", 5,
    ],
)
def test_invalid_public_url(value):
    with pytest.raises(ValueError) as error:
        normalize_public_url(value)

    assert str(error.value) == public_url_error


def test_normalize_trusted_proxies():
    assert normalize_trusted_proxies([" 10.0.77.20 ", "10.0.77.20", "::1", "0:0::1"]) == (
        "10.0.77.20", "::1"
    )


@pytest.mark.parametrize("values", [["10.0.0.0/8"], ["host"], [""], "10.0.0.1", [5]])
def test_invalid_trusted_proxies(values):
    with pytest.raises(ValueError) as error:
        normalize_trusted_proxies(values)

    assert str(error.value) == trusted_proxies_error


def test_check_proxy():
    check_proxy(True, ())
    check_proxy(False, ("10.0.0.1",))

    with pytest.raises(ValueError) as error:
        check_proxy(False, ())

    assert str(error.value) == trusted_proxies_required_error


@pytest.mark.parametrize(
    ("contents", "message"),
    [
        ("proxy = 5\n", "table"),
        ('[proxy]\nbuiltin = "yes"\n', "builtin"),
        ('[proxy]\npublic_url = "http://x"\n', "public_url"),
        ('[proxy]\ntrusted_proxies = ["x"]\n', "trusted_proxies"),
        ("[proxy]\nbuiltin = false\n", "required"),
    ],
)
def test_invalid_proxy_section(tmp_path, contents, message):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text(contents, encoding="utf-8")
    expected = {
        "table": f"[proxy] in {config_file} muss eine Tabelle sein",
        "builtin": f"[proxy] builtin in {config_file} muss true oder false sein",
        "public_url": f"[proxy] public_url in {config_file}: {public_url_error}",
        "trusted_proxies": f"[proxy] trusted_proxies in {config_file}: {trusted_proxies_error}",
        "required": f"[proxy] trusted_proxies in {config_file}: {trusted_proxies_required_error}",
    }[message]

    with pytest.raises(ConfigError) as error:
        load_server_config(config_file)

    assert str(error.value) == expected


def test_proxy_section_normalized(tmp_path):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text(
        '[proxy]\npublic_url = "https://Host:443/"\nbuiltin = false\n'
        'trusted_proxies = ["10.0.0.1", "10.0.0.1"]\n',
        encoding="utf-8",
    )

    assert load_server_config(config_file).proxy == ProxyConfig("https://host", False, ("10.0.0.1",))


def test_auth_smtp_sections_ignored(tmp_path):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text('[auth]\nadmin_emails = ["kein-mail"]\n[smtp]\nhost = "x"\n', encoding="utf-8")

    config = load_server_config(config_file)

    assert not hasattr(config, "auth") and not hasattr(config, "smtp")


def test_normalize_helpers():
    assert normalize_email("  Max@Looks.FILM ") == "max@looks.film"
    with pytest.raises(ValueError) as error:
        normalize_email("max@looks")
    assert str(error.value) == email_error
    assert normalize_domains(["", " @Looks.Film "]) == ("looks.film",)
    with pytest.raises(ValueError):
        normalize_domains("looks.film")



def test_worker_client_and_build_config_valid_values(tmp_path):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text(
        "[worker_client]\nrequire_admin_approval = false\ncontrol_session_hours = 24\n\n"
        "[client_build]\nsign_command = [\"signtool\", \"sign\", \"{file}\"]\n",
        encoding="utf-8",
    )

    config = load_server_config(config_file)

    assert config.worker_client == WorkerClientConfig(False, 24)
    assert config.client_build == ClientBuildConfig(("signtool", "sign", "{file}"))


@pytest.mark.parametrize(
    ("contents", "message"),
    [
        ("worker_client = 1\n", "[worker_client] in {config_file} muss eine Tabelle sein"),
        (
            '[worker_client]\nrequire_admin_approval = "yes"\n',
            "[worker_client] require_admin_approval in {config_file} muss true oder false sein",
        ),
        (
            "client_build = 1\n",
            "[client_build] in {config_file} muss eine Tabelle sein",
        ),
        (
            '[client_build]\nsign_command = "signtool"\n',
            "[client_build] sign_command in {config_file} muss eine Liste von Texten sein",
        ),
        (
            '[client_build]\nsign_command = ["", "{file}"]\n',
            "[client_build] sign_command in {config_file} muss eine Liste von Texten sein",
        ),
        (
            '[client_build]\nsign_command = ["signtool"]\n',
            "[client_build] sign_command in {config_file} braucht den Platzhalter {file}",
        ),
    ],
)
def test_invalid_worker_client_and_build_config(tmp_path, contents, message):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text(contents, encoding="utf-8")

    with pytest.raises(ConfigError) as error:
        load_server_config(config_file)

    assert str(error.value) == message.replace("{config_file}", str(config_file))


@pytest.mark.parametrize("hours", [0, 169])
def test_invalid_control_session_hours(tmp_path, hours):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text(f"[worker_client]\ncontrol_session_hours = {hours}\n", encoding="utf-8")

    with pytest.raises(ConfigError) as error:
        load_server_config(config_file)

    assert str(error.value) == (
        f"[worker_client] control_session_hours in {config_file} muss eine ganze Zahl zwischen 1 und 168 sein"
    )


def test_edit_lock_config_values(tmp_path):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text("[edit_lock]\nttl_s = 300\n", encoding="utf-8")

    assert load_server_config(config_file).edit_lock == EditLockConfig(300)


@pytest.mark.parametrize("value", ["true", "30.0", "29", "3601"])
def test_invalid_edit_lock_ttl(tmp_path, value):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text(f"[edit_lock]\nttl_s = {value}\n", encoding="utf-8")

    with pytest.raises(ConfigError) as error:
        load_server_config(config_file)

    assert str(error.value) == (
        f"[edit_lock] ttl_s in {config_file} muss eine ganze Zahl zwischen 30 und 3600 sein"
    )



def test_instance_and_packages_defaults(tmp_path):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text('host = "localhost"\n', encoding="utf-8")

    config = load_server_config(config_file)

    assert config.instance.role == "dev"
    assert config.packages.trusted_keys == ()


def test_local_config_merges_engine_keys(tmp_path):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text("[engine]\ntick_interval_s = 1\npoll_timeout_s = 20\n", encoding="utf-8")
    (tmp_path / "marathon.local.toml").write_text(
        "[engine]\ntick_interval_s = 2\n", encoding="utf-8"
    )

    config = load_server_config(config_file)

    assert config.engine.tick_interval_s == 2.0
    assert config.engine.poll_timeout_s == 20.0


def test_local_config_sets_prod_role(tmp_path):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text("", encoding="utf-8")
    (tmp_path / "marathon.local.toml").write_text(
        '[instance]\nrole = "prod"\n', encoding="utf-8"
    )

    assert load_server_config(config_file).instance.role == "prod"


def test_invalid_local_instance_role_names_local_file(tmp_path):
    config_file = tmp_path / "marathon.toml"
    local_file = tmp_path / "marathon.local.toml"
    config_file.write_text("", encoding="utf-8")
    local_file.write_text('[instance]\nrole = "staging"\n', encoding="utf-8")

    with pytest.raises(ConfigError) as error:
        load_server_config(config_file)

    assert str(error.value) == f'[instance] role in {local_file} muss "dev" oder "prod" sein'


def test_invalid_main_instance_role_names_main_file(tmp_path):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text('[instance]\nrole = "staging"\n', encoding="utf-8")

    with pytest.raises(ConfigError) as error:
        load_server_config(config_file)

    assert str(error.value) == f'[instance] role in {config_file} muss "dev" oder "prod" sein'


def test_invalid_second_trusted_key_reports_position(tmp_path):
    import base64

    config_file = tmp_path / "marathon.toml"
    valid_key = base64.b64encode(b"x" * 32).decode("ascii")
    config_file.write_text(
        f'[packages]\ntrusted_keys = ["{valid_key}", "invalid"]\n', encoding="utf-8"
    )

    with pytest.raises(ConfigError) as error:
        load_server_config(config_file)

    assert str(error.value) == (
        f"[packages] trusted_keys in {config_file}: ungültiger Schlüssel an Position 2"
    )


def test_trusted_keys_must_be_a_list(tmp_path):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text('[packages]\ntrusted_keys = "invalid"\n', encoding="utf-8")

    with pytest.raises(ConfigError) as error:
        load_server_config(config_file)

    assert str(error.value) == f"[packages] trusted_keys in {config_file} muss eine Liste sein"


def test_invalid_local_toml_names_local_file(tmp_path):
    config_file = tmp_path / "marathon.toml"
    local_file = tmp_path / "marathon.local.toml"
    config_file.write_text("", encoding="utf-8")
    local_file.write_text("[instance\nrole = ", encoding="utf-8")

    with pytest.raises(ConfigError) as error:
        load_server_config(config_file)

    assert str(error.value).startswith(f"{local_file} ist kein gültiges TOML:")


def test_trusted_keys_are_trimmed_and_deduplicated(tmp_path):
    import base64

    config_file = tmp_path / "marathon.toml"
    key = base64.b64encode(b"k" * 32).decode("ascii")
    config_file.write_text(
        f'[packages]\ntrusted_keys = [" {key} ", "{key}"]\n', encoding="utf-8"
    )

    assert load_server_config(config_file).packages.trusted_keys == (key,)
    assert server_config.normalize_trusted_keys([f" {key} ", key]) == (key,)


@pytest.mark.parametrize(
    ("section", "main_value", "local_value", "source"),
    [
        ("instance", 'instance = 5\n', None, "main"),
        ("instance", '[instance]\nrole = "dev"\n', "instance = 5\n", "local"),
        ("packages", 'packages = 5\n', None, "main"),
        ("packages", '[packages]\ntrusted_keys = []\n', "packages = 5\n", "local"),
    ],
)
def test_instance_and_packages_sections_must_be_tables(tmp_path, section, main_value, local_value, source):
    config_file = tmp_path / "marathon.toml"
    local_file = tmp_path / "marathon.local.toml"
    config_file.write_text(main_value, encoding="utf-8")
    if local_value is not None:
        local_file.write_text(local_value, encoding="utf-8")
    source_file = local_file if source == "local" else config_file

    with pytest.raises(ConfigError) as error:
        load_server_config(config_file)

    assert str(error.value) == f"[{section}] in {source_file} muss eine Tabelle sein"



def test_prod_client_defaults_without_section(tmp_path):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text('host = "localhost"\n', encoding="utf-8")

    assert load_server_config(config_file).prod_client == ProdClientConfig("", "")


def test_prod_client_local_values_are_normalized(tmp_path):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text("", encoding="utf-8")
    local_file = tmp_path / "marathon.local.toml"
    local_file.write_text(
        '[prod_client]\npublic_url = " https://Prod.Firma.de:443/ "\nroot_ca_file = "  prod-root.crt  "\n',
        encoding="utf-8",
    )

    assert load_server_config(config_file).prod_client == ProdClientConfig(
        "https://prod.firma.de", "prod-root.crt"
    )


def test_invalid_prod_client_public_url_names_local_file(tmp_path):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text("", encoding="utf-8")
    local_file = tmp_path / "marathon.local.toml"
    local_file.write_text('[prod_client]\npublic_url = "http://prod.firma.de"\n', encoding="utf-8")

    with pytest.raises(ConfigError) as error:
        load_server_config(config_file)

    assert str(error.value) == f"[prod_client] public_url in {local_file}: {server_config.public_url_error}"


def test_invalid_prod_client_root_ca_file_type(tmp_path):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text("", encoding="utf-8")
    local_file = tmp_path / "marathon.local.toml"
    local_file.write_text("[prod_client]\nroot_ca_file = 5\n", encoding="utf-8")

    with pytest.raises(ConfigError) as error:
        load_server_config(config_file)

    assert str(error.value) == f"[prod_client] root_ca_file in {local_file} muss ein Text sein"


def test_prod_client_section_must_be_a_table(tmp_path):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text("prod_client = 5\n", encoding="utf-8")

    with pytest.raises(ConfigError) as error:
        load_server_config(config_file)

    assert str(error.value) == f"[prod_client] in {config_file} muss eine Tabelle sein"
