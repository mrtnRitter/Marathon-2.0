# IMPORTS
from urllib.parse import urlsplit


# CONFIG
local_bridge_port = 47125


# FUNC
def origin_of(url: str) -> str:
    """Return the normalized HTTP(S) origin of a URL."""
    if not isinstance(url, str) or not url or url != url.strip():
        raise ValueError("Invalid URL")

    try:
        parsed = urlsplit(url)
        scheme = parsed.scheme.lower()
        host = parsed.hostname
        port = parsed.port
    except ValueError as error:
        raise ValueError("Invalid URL") from error

    if scheme not in {"http", "https"} or not parsed.netloc or not host:
        raise ValueError("Invalid URL")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Invalid URL")
    if parsed.netloc.endswith(":") or any(character.isspace() or ord(character) < 32 for character in parsed.netloc):
        raise ValueError("Invalid URL")

    host = host.lower()
    if ":" in host:
        host = f"[{host}]"
    default_port = 443 if scheme == "https" else 80
    port_suffix = f":{port}" if port is not None and port != default_port else ""
    return f"{scheme}://{host}{port_suffix}"
