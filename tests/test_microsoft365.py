import base64
import hashlib
import io
import json
import os
import threading
from socket import timeout as SocketTimeout
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

import pytest

from marathon.server import config as server_config
from marathon.server.config import MailSettings, Microsoft365Config, SmtpConfig
from marathon.server import microsoft365


TENANT_ID = "firma.onmicrosoft.com"
CLIENT_ID = "client-id"
ACCOUNT = "user@example.com"
SECRET = "client-secret-value"
REFRESH_TOKEN = "refresh-token-value"
ACCESS_TOKEN = "access-token-value"


def _id_token(account=ACCOUNT):
    payload = base64.urlsafe_b64encode(json.dumps({"preferred_username": account}).encode()).decode().rstrip("=")
    return f"header.{payload}.signature"


def _response(*, account=ACCOUNT, refresh_token=REFRESH_TOKEN, access_token=ACCESS_TOKEN):
    return 200, json.dumps({
        "access_token": access_token,
        "refresh_token": refresh_token,
        "expires_in": 3600,
        "id_token": _id_token(account),
    }).encode()


class FakeTransport:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, method, url, headers, body, timeout_s):
        self.calls.append((method, url, headers, body, timeout_s))
        return self.responses.pop(0)


@pytest.fixture
def setup_microsoft365(tmp_path, monkeypatch):
    monkeypatch.setattr(server_config, "microsoft365_file", tmp_path / ".data" / "microsoft365.json", raising=False)
    microsoft365.clear_connection()
    microsoft365.set_last_error(None)
    microsoft365.write_client_secret(SECRET)
    path = server_config.microsoft365_file
    value = json.loads(path.read_text(encoding="utf-8"))
    value["refresh_token"] = REFRESH_TOKEN
    path.write_text(json.dumps(value), encoding="utf-8")
    yield path
    microsoft365.clear_connection()
    microsoft365.set_last_error(None)


def _config(account=ACCOUNT):
    return Microsoft365Config(tenant_id=TENANT_ID, client_id=CLIENT_ID, account=account)


def _form_call(call):
    return parse_qs(call[3].decode())


def test_config_mail_settings_defaults_and_configured_property():
    assert server_config.mail_methods == ("smtp", "microsoft365")
    assert server_config.microsoft365_file == server_config.data_dir / "microsoft365.json"
    assert SmtpConfig().configured is False
    assert Microsoft365Config().configured is False
    assert MailSettings().configured is False
    assert MailSettings(method="microsoft365", microsoft365=_config()).configured is True
    assert MailSettings(method="smtp", smtp=SmtpConfig(host="smtp", from_address="a@b.test")).configured is True


def test_authorize_url_uses_exact_parameters_and_escaped_tenant():
    config = Microsoft365Config(tenant_id="org / id", client_id=CLIENT_ID)

    url = microsoft365.authorize_url(config, "https://app.test/callback", "state-1", "challenge-1")

    parsed = urlsplit(url)
    assert parsed.netloc == "login.microsoftonline.com"
    assert parsed.path == "/org%20%2F%20id/oauth2/v2.0/authorize"
    assert parse_qs(parsed.query) == {
        "client_id": [CLIENT_ID], "response_type": ["code"],
        "redirect_uri": ["https://app.test/callback"], "response_mode": ["query"],
        "scope": [microsoft365.graph_scope], "state": ["state-1"],
        "code_challenge": ["challenge-1"], "code_challenge_method": ["S256"],
        "prompt": ["select_account"],
    }


def test_new_pkce_matches_rfc7636_example(monkeypatch):
    verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    monkeypatch.setattr(microsoft365.secrets, "token_urlsafe", lambda _: verifier)

    returned_verifier, challenge = microsoft365.new_pkce()

    expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).decode().rstrip("=")
    assert returned_verifier == verifier
    assert challenge == expected == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"


def test_exchange_code_persists_tokens_and_normalizes_account(setup_microsoft365):
    path = setup_microsoft365
    transport = FakeTransport(_response(account="  USER@Example.COM "))

    account = microsoft365.exchange_code(_config(account=""), "auth-code", "https://app.test/callback", "verifier", transport=transport)

    assert account == "user@example.com"
    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored == {"client_secret": SECRET, "refresh_token": REFRESH_TOKEN}
    method, url, headers, body, timeout = transport.calls[0]
    assert method == "POST"
    assert url.endswith("/firma.onmicrosoft.com/oauth2/v2.0/token")
    assert headers == {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"}
    assert _form_call(transport.calls[0]) == {
        "grant_type": ["authorization_code"], "client_id": [CLIENT_ID], "client_secret": [SECRET],
        "code": ["auth-code"], "redirect_uri": ["https://app.test/callback"],
        "code_verifier": ["verifier"], "scope": [microsoft365.graph_scope],
    }
    assert 0 < timeout <= microsoft365.request_timeout_s
    assert microsoft365.access_token(_config()) == ACCESS_TOKEN
    assert microsoft365.last_error() is None


def test_exchange_code_uses_email_when_preferred_username_missing(setup_microsoft365):
    token = base64.urlsafe_b64encode(json.dumps({"preferred_username": "  ", "email": " USER@Example.COM "}).encode()).decode().rstrip("=")
    transport = FakeTransport((200, json.dumps({"access_token": "a", "refresh_token": "r", "id_token": f"h.{token}.s"}).encode()))

    assert microsoft365.exchange_code(_config(account=""), "code", "redirect", "verifier", transport=transport) == "user@example.com"


def test_exchange_code_missing_identity_raises_safe_error(setup_microsoft365):
    token = base64.urlsafe_b64encode(b"{}").decode().rstrip("=")
    transport = FakeTransport((200, json.dumps({"access_token": "a", "refresh_token": "r", "id_token": f"h.{token}.s"}).encode()))

    with pytest.raises(microsoft365.Microsoft365Error, match="^Microsoft 365: Konto konnte nicht ermittelt werden$"):
        microsoft365.exchange_code(_config(account=""), "secret-code", "redirect", "secret-verifier", transport=transport)


def test_access_token_cache_hit_force_refresh_and_rotation(setup_microsoft365):
    transport = FakeTransport(
        _response(), _response(refresh_token="rotated-refresh", access_token="new-access"),
        _response(refresh_token="rotated-again", access_token="after-rotation"),
    )
    microsoft365.refresh_now(_config(), transport=transport)
    assert len(transport.calls) == 1
    assert microsoft365.access_token(_config(), transport=transport) == ACCESS_TOKEN
    assert len(transport.calls) == 1

    assert microsoft365.access_token(_config(), transport=transport, force_refresh=True) == "new-access"
    assert len(transport.calls) == 2
    assert json.loads(setup_microsoft365.read_text(encoding="utf-8"))["refresh_token"] == "rotated-refresh"
    assert _form_call(transport.calls[1])["refresh_token"] == [REFRESH_TOKEN]
    assert microsoft365.access_token(_config(), transport=transport, force_refresh=True) == "after-rotation"
    assert _form_call(transport.calls[2])["refresh_token"] == ["rotated-refresh"]
    assert microsoft365.last_error() is None


def test_refresh_now_does_not_return_token(setup_microsoft365):
    assert microsoft365.refresh_now(_config(), transport=FakeTransport(_response())) is None


@pytest.mark.parametrize(
    ("error_body", "status", "expected"),
    [
        ({"error": "invalid_grant"}, 400, "Microsoft 365: Verbindung abgelaufen – bitte unter Einstellungen → Mailversand neu verbinden"),
        ({"error": "invalid_client"}, 401, "Microsoft 365: Client-ID oder Client-Secret ungültig (Einstellungen → Mailversand)"),
        ({"error": "unauthorized_client"}, 401, "Microsoft 365: Client-ID oder Client-Secret ungültig (Einstellungen → Mailversand)"),
        ({"error": "server_error"}, 500, "Microsoft 365: Anmeldung fehlgeschlagen (server_error)"),
        ({"error": "interaction_required"}, 400, "Microsoft 365: Anmeldung fehlgeschlagen (interaction_required)"),
        ({"error_description": "private response"}, 503, "Microsoft 365: Anmeldung fehlgeschlagen (HTTP 503)"),
    ],
)
def test_token_error_mapping_and_last_error(setup_microsoft365, error_body, status, expected):
    transport = FakeTransport((status, json.dumps(error_body).encode()))

    with pytest.raises(microsoft365.Microsoft365Error) as error:
        microsoft365.access_token(_config(), transport=transport, force_refresh=True)

    assert str(error.value) == expected
    assert microsoft365.last_error() == expected
    assert all(value not in str(error.value) for value in (SECRET, REFRESH_TOKEN, ACCESS_TOKEN))


def test_missing_access_token_uses_http_status_message(setup_microsoft365):
    with pytest.raises(microsoft365.Microsoft365Error, match=r"^Microsoft 365: Anmeldung fehlgeschlagen \(HTTP 200\)$"):
        microsoft365.access_token(_config(), transport=FakeTransport((200, b'{"refresh_token":"new"}')), force_refresh=True)
    assert microsoft365.last_error() == "Microsoft 365: Anmeldung fehlgeschlagen (HTTP 200)"


def test_no_secret_and_not_connected_messages(setup_microsoft365):
    setup_microsoft365.write_text("{}", encoding="utf-8")
    with pytest.raises(microsoft365.Microsoft365Error, match=r"^Microsoft 365: Client-Secret fehlt \(Einstellungen → Mailversand\)$"):
        microsoft365.access_token(_config())
    assert microsoft365.last_error() == "Microsoft 365: Client-Secret fehlt (Einstellungen → Mailversand)"

    microsoft365.write_client_secret(SECRET)
    with pytest.raises(microsoft365.Microsoft365Error, match=r"^Microsoft 365: nicht verbunden \(Einstellungen → Mailversand\)$"):
        microsoft365.access_token(Microsoft365Config(tenant_id=TENANT_ID, client_id=CLIENT_ID, account=""))


def test_invalid_json_file_is_empty_and_secret_field_preserved(setup_microsoft365):
    setup_microsoft365.write_text("{invalid", encoding="utf-8")
    assert not microsoft365.client_secret_is_set()
    assert not microsoft365.refresh_token_is_set()

    microsoft365.write_client_secret(SECRET)
    microsoft365.exchange_code(_config(account=""), "code", "redirect", "verifier", transport=FakeTransport(_response(refresh_token="stored-refresh")))
    microsoft365.write_client_secret("new-secret")
    assert json.loads(setup_microsoft365.read_text(encoding="utf-8")) == {
        "client_secret": "new-secret", "refresh_token": "stored-refresh",
    }


def test_local_file_is_created_with_private_permissions(setup_microsoft365):
    if os.name != "posix":
        pytest.skip("POSIX file permissions only")
    assert setup_microsoft365.stat().st_mode & 0o777 == 0o600


def test_clear_connection_keeps_secret_and_clears_token_and_error(setup_microsoft365):
    microsoft365.access_token(_config(), transport=FakeTransport(_response()))
    microsoft365.set_last_error("previous error")

    microsoft365.clear_connection()

    assert json.loads(setup_microsoft365.read_text(encoding="utf-8")) == {"client_secret": SECRET}
    assert not microsoft365.refresh_token_is_set()
    assert microsoft365.last_error() is None
    with pytest.raises(microsoft365.Microsoft365Error, match="nicht verbunden"):
        microsoft365.access_token(_config())


def test_http_request_rejects_non_positive_timeout():
    with pytest.raises(microsoft365.Microsoft365Error, match="^Zeitlimit von 10 s überschritten$"):
        microsoft365.http_request("GET", "https://example.test", {}, None, 0)


def test_refresh_lock_wait_respects_timeout_and_releases(setup_microsoft365):
    started = threading.Event()
    release = threading.Event()

    def blocked_transport(method, url, headers, body, timeout_s):
        started.set()
        release.wait(timeout=2)
        return _response()

    first_result = []

    def refresh():
        try:
            first_result.append(microsoft365.access_token(_config(), transport=blocked_transport))
        except Exception as error:  # surfaced below as test failure
            first_result.append(error)

    thread = threading.Thread(target=refresh, daemon=True)
    thread.start()
    try:
        assert started.wait(timeout=1)
        with pytest.raises(microsoft365.Microsoft365Error, match="^Zeitlimit von 10 s überschritten$"):
            microsoft365.access_token(_config(), transport=FakeTransport(), timeout_s=0.03)
    finally:
        release.set()
        thread.join(timeout=1)
    assert not thread.is_alive()
    assert first_result == [ACCESS_TOKEN]
    assert microsoft365.access_token(_config()) == ACCESS_TOKEN


def test_set_last_error_and_success_clears_it(setup_microsoft365):
    microsoft365.set_last_error("old error")
    assert microsoft365.last_error() == "old error"

    microsoft365.access_token(_config(), transport=FakeTransport(_response()), force_refresh=True)

    assert microsoft365.last_error() is None


def test_http_request_returns_http_error_status_and_body(monkeypatch):
    def raise_http_error(request, **kwargs):
        raise HTTPError(request.full_url, 403, "forbidden", {}, io.BytesIO(b"denied"))

    monkeypatch.setattr(microsoft365, "urlopen", raise_http_error)

    assert microsoft365.http_request("GET", "https://example.test", {}, None, 1) == (403, b"denied")


def test_http_request_maps_network_timeout_and_unreachable(monkeypatch):
    def raise_timeout(request, **kwargs):
        raise URLError(SocketTimeout())

    monkeypatch.setattr(microsoft365, "urlopen", raise_timeout)
    with pytest.raises(microsoft365.Microsoft365Error, match=r"^Zeitlimit von 10 s überschritten$"):
        microsoft365.http_request("GET", "https://example.test", {}, None, 1)

    def raise_unreachable(request, **kwargs):
        raise URLError(OSError("private detail"))

    monkeypatch.setattr(microsoft365, "urlopen", raise_unreachable)
    with pytest.raises(microsoft365.Microsoft365Error, match=r"^Microsoft 365 nicht erreichbar \(OSError\)$") as error:
        microsoft365.http_request("GET", "https://example.test", {}, None, 1)
    assert "private detail" not in str(error.value)


def test_exchange_code_quotes_tenant_in_token_url(setup_microsoft365):
    transport = FakeTransport(_response())
    config = Microsoft365Config(tenant_id="org / id", client_id=CLIENT_ID)

    microsoft365.exchange_code(config, "code", "redirect", "verifier", transport=transport)

    assert urlsplit(transport.calls[0][1]).path == "/org%20%2F%20id/oauth2/v2.0/token"


def test_exchange_error_does_not_expose_code_or_verifier(setup_microsoft365):
    code = "private-authorization-code"
    verifier = "private-pkce-verifier"
    transport = FakeTransport((400, json.dumps({"error": code + "-" + verifier}).encode()))

    with pytest.raises(microsoft365.Microsoft365Error) as error:
        microsoft365.exchange_code(_config(account=""), code, "redirect", verifier, transport=transport)

    assert code not in str(error.value)
    assert verifier not in str(error.value)
    assert microsoft365.last_error() == str(error.value)


def test_rotated_token_file_write_cannot_hold_return_unbounded(setup_microsoft365, monkeypatch):
    started = threading.Event()
    release = threading.Event()
    second_done = threading.Event()
    original_write = microsoft365._write_data

    def blocked_write(values):
        started.set()
        release.wait(timeout=2)
        original_write(values)

    monkeypatch.setattr(microsoft365, "_write_data", blocked_write)
    transport = FakeTransport(_response(refresh_token="rotated-refresh"))
    result = []
    thread = threading.Thread(
        target=lambda: result.append(microsoft365.access_token(_config(), transport=transport, timeout_s=0.1)),
        daemon=True,
    )
    thread.start()
    try:
        assert started.wait(timeout=1)
        thread.join(timeout=0.6)
        assert not thread.is_alive()
        assert result == [ACCESS_TOKEN]

        later_result = []
        def write_secret():
            try:
                microsoft365._update_data_bounded("client_secret", "new-secret", 1.0)
            except BaseException as error:  # surfaced below as test failure
                later_result.append(error)
            else:
                later_result.append(None)
            finally:
                second_done.set()

        later_writer = threading.Thread(target=write_secret, daemon=True)
        later_writer.start()
        assert not second_done.wait(timeout=0.05)
    finally:
        release.set()
    assert second_done.wait(timeout=1)
    later_writer.join(timeout=1)
    assert not later_writer.is_alive()
    assert later_result == [None]
    assert json.loads(setup_microsoft365.read_text(encoding="utf-8")) == {
        "client_secret": "new-secret", "refresh_token": "rotated-refresh",
    }


def test_clear_connection_timeout_clears_cache_and_releases_writer(setup_microsoft365, monkeypatch):
    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    original_write = microsoft365._write_data
    microsoft365.access_token(_config(), transport=FakeTransport(_response()))
    microsoft365.set_last_error("previous error")

    def blocked_write(values):
        started.set()
        release.wait(timeout=2)
        original_write(values)
        finished.set()

    monkeypatch.setattr(microsoft365, "_write_data", blocked_write)
    monkeypatch.setattr(microsoft365, "request_timeout_s", 0.02)
    try:
        with pytest.raises(microsoft365.Microsoft365Error, match="Zeitlimit"):
            microsoft365.clear_connection()
        assert started.is_set()
        assert microsoft365._cached_token(_config()) is None
        assert microsoft365.last_error() is None
    finally:
        release.set()
    assert finished.wait(timeout=1)
    microsoft365._update_data_bounded("client_secret", "new-secret", 1.0)
    assert json.loads(setup_microsoft365.read_text(encoding="utf-8")) == {"client_secret": "new-secret"}


def test_safe_error_message_hides_stored_and_cached_credentials(setup_microsoft365):
    microsoft365._store_access_token(_config(), "private-access-token", 3600)

    message = microsoft365.safe_error_message(
        f"{SECRET} {REFRESH_TOKEN} private-access-token private-code private-verifier",
        ("private-code", "private-verifier"),
    )

    assert message == "[geschützt] [geschützt] [geschützt] [geschützt] [geschützt]"


def test_refresh_lock_is_released_after_token_error(setup_microsoft365):
    failed = FakeTransport((400, b'{"error":"invalid_grant"}'))
    with pytest.raises(microsoft365.Microsoft365Error, match="Verbindung abgelaufen"):
        microsoft365.access_token(_config(), transport=failed, force_refresh=True)

    assert microsoft365.access_token(_config(), transport=FakeTransport(_response()), force_refresh=True) == ACCESS_TOKEN
    assert microsoft365.last_error() is None
