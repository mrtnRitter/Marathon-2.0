"""Shared job contracts for executable Marathon modules."""

# IMPORTS
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
import threading
from typing import Any


# FUNC
class JobStopped(Exception):
    """Raised when the job's stop event is set."""


class RetryableError(Exception):
    """Raised when a module failure should be retried by the engine."""


class ToolMissing(Exception):
    """Raised when a module requests an unavailable auxiliary program."""


@dataclass(frozen=True)
class ModuleJob:
    """Input passed to a module for one asset."""

    asset_path: str
    settings: Mapping[str, Any]
    stop: threading.Event
    tool_path: Callable[[str], Path] | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)
    on_progress: Callable[..., None] | None = None

    def tool(self, name: str) -> Path:
        if self.tool_path is None:
            raise ToolMissing(f"Zusatzprogramm fehlt: {name}")
        return self.tool_path(name)

    def report_progress(
        self,
        done: float,
        rate: float | None = None,
        unit: str | None = None,
        eta_s: float | None = None,
    ) -> None:
        """Report bounded completion and optional throughput without affecting the job."""
        if self.on_progress is None:
            return
        try:
            value = min(1.0, max(0.0, float(done)))
            self.on_progress(value, rate, unit, eta_s)
        except Exception:
            return


@dataclass(frozen=True)
class SpawnedAsset:
    """A new asset created by a module and routed to an output."""

    path: str
    output: str
    log: tuple[str, ...] = ()
    metadata: Mapping[str, Any] | None = None


@dataclass(frozen=True)
class ModuleResult:
    """Result of running a module for one asset.

    output None = asset ends here as done without routing; asset_path None = file path unchanged
    """

    output: str | None
    log: tuple[str, ...] = ()
    asset_path: str | None = None
    spawned: tuple[SpawnedAsset, ...] = ()
    metadata: Mapping[str, Any] | None = None
    report: Mapping[str, Any] | None = None


def check_stop(stop: threading.Event) -> None:
    """Raise JobStopped when the stop event is set."""
    if stop.is_set():
        raise JobStopped
