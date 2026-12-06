"""Start the Marathon server: python -m marathon.server"""

# IMPORTS
import sys
from typing import Any, Callable

from fastapi import FastAPI
import uvicorn

from marathon.server import watcher
from marathon.server.app import create_app
from marathon.server.config import ConfigError, load_server_config
from marathon.server.scheduler import tick_interval_s
from marathon.server.ui import default_static_dir
from marathon.server.updates import update_exit_code
from marathon.server.restore_prepare import restore_exit_code


restart_exit_code = 75


# FUNC
def _begin_shutdown(app: FastAPI) -> None:
    """Signal pending worker polls and close live streams."""
    app.state.shutdown_event.set()
    try:
        app.state.live_hub.close_streams()
    except Exception:
        pass


def serve(app: FastAPI, host: str, port: int) -> None:
    """Run Uvicorn while signaling shutdown as soon as it starts."""
    config = uvicorn.Config(
        app,
        host=host,
        port=port,
        log_level="warning",
        timeout_graceful_shutdown=5,
    )
    app.state.restart_requested = False
    app.state.update_requested = False
    app.state.restore_requested = False
    server = _LiveServer(config, lambda: _begin_shutdown(app))

    def request_restart() -> None:
        app.state.restart_requested = True
        _begin_shutdown(app)
        server.should_exit = True

    def request_update() -> None:
        app.state.update_requested = True
        _begin_shutdown(app)
        server.should_exit = True

    def request_restore() -> None:
        app.state.restore_requested = True
        _begin_shutdown(app)
        server.should_exit = True

    app.state.request_restart = request_restart
    app.state.request_update = request_update
    app.state.request_restore = request_restore
    server.run()


class _LiveServer(uvicorn.Server):
    def __init__(self, config: uvicorn.Config, on_exit: Callable[[], None]) -> None:
        super().__init__(config)
        self._on_exit = on_exit

    def handle_exit(self, sig: int, frame: Any) -> None:
        try:
            self._on_exit()
        except Exception:
            pass
        super().handle_exit(sig, frame)


# MAIN
def main() -> int:
    """Load configuration and start the database-backed server."""
    try:
        config = load_server_config()
    except ConfigError as error:
        print(f"Fehler: {error}", file=sys.stderr)
        return 1
    if not (default_static_dir / "index.html").is_file():
        print("Fehler: Oberfläche ist nicht gebaut. Zuerst python build.py ausführen.", file=sys.stderr)
        return 1
    app = create_app(
        scheduler_interval_s=tick_interval_s,
        sync_catalog=True,
        watch_interval_s=watcher.tick_interval_s,
        engine_config=config.engine,
        run_engine=True,
        run_live=True,
        server_worker=config.server_worker,
        worker_client=config.worker_client,
        edit_lock=config.edit_lock,
        instance_role=config.instance.role,
        trusted_keys=config.packages.trusted_keys,
        load_proxy=True,
        listen=(config.host, config.port),
        run_backup=True,
        recover_restore=True,
        prod_root_ca_file=getattr(getattr(config, "prod_client", None), "root_ca_file", ""),
    )
    app.state.restart_requested = False
    app.state.update_requested = False
    app.state.restore_requested = False
    serve(app, config.host, config.port)
    if app.state.update_requested:
        return update_exit_code
    if app.state.restore_requested:
        return restore_exit_code
    return restart_exit_code if app.state.restart_requested else 0


# EXEC
if __name__ == "__main__":
    sys.exit(main())
