"""Keep connected Microsoft 365 accounts alive in the background."""

# IMPORTS
import logging
from collections.abc import Callable
from threading import Event, Lock, Thread

from sqlalchemy.engine import Engine

from marathon.server import microsoft365
from marathon.server.config import Microsoft365Config
from marathon.server.db import settings_writes

# CONFIG
_logger = logging.getLogger("marathon.server.microsoft365_keeper")


# MAIN
class Microsoft365Keeper:
    """Periodically refresh a connected Microsoft 365 account token."""

    def __init__(
        self,
        get_engine: Callable[[], Engine],
        *,
        first_delay_s: float = 300.0,
        interval_s: float = 86400.0,
        refresh: Callable[[Microsoft365Config], None] | None = None,
    ) -> None:
        self._get_engine = get_engine
        self._first_delay_s = first_delay_s
        self._interval_s = interval_s
        self._refresh = refresh
        self._stop_event = Event()
        self._lock = Lock()
        self._thread: Thread | None = None

    def start(self) -> None:
        """Start the daemon thread once, or restart it after it has stopped."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = Thread(
                target=self._run,
                name="marathon-microsoft365-keeper",
                daemon=True,
            )
            self._thread.start()

    def stop(self, timeout_s: float = 2.0) -> bool:
        """Request shutdown and wait at most ``timeout_s`` for the thread."""
        with self._lock:
            thread = self._thread
            if thread is None or not thread.is_alive():
                return True
            self._stop_event.set()
        thread.join(timeout_s)
        return not thread.is_alive()

    def run_once(self) -> None:
        """Renew the token if a Microsoft 365 account is configured and connected."""
        try:
            with self._get_engine().connect() as connection:
                config = settings_writes.get_microsoft365_config(connection)
            if not config.configured or not config.account or not microsoft365.refresh_token_is_set():
                return
            if self._refresh is None:
                microsoft365.refresh_now(config, timeout_s=10.0)
            else:
                self._refresh(config)
        except microsoft365.Microsoft365Error as error:
            _logger.warning("Microsoft 365-Erneuerung fehlgeschlagen: %s", str(error))
        except Exception as error:
            _logger.warning(
                "Microsoft 365-Erneuerung fehlgeschlagen (%s)", type(error).__name__
            )

    def _run(self) -> None:
        if self._stop_event.wait(self._first_delay_s):
            return
        while not self._stop_event.is_set():
            self.run_once()
            if self._stop_event.wait(self._interval_s):
                return
