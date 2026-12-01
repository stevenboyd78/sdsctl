"""Scheduler-independent clock bracket for broad synthetic compositions.

The supplemental direct deadline suites exercise the production wall-clock
limits.  Larger composition fixtures instead combine many real filesystem and
process checks while supplying synthetic phase boundaries.  A busy shared CI
worker must not turn those non-timing fixtures into accidental deadline tests.
"""

from __future__ import annotations

import math
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from typing import Any


class _CompressedTime:
    """Delegate every clock except one fixture-local monotonic view."""

    def __init__(self, monotonic: Any) -> None:
        self.monotonic = monotonic

    def __getattr__(self, name: str) -> Any:
        return getattr(time, name)


def _compressed_monotonic():
    current = time.monotonic()

    def monotonic() -> float:
        nonlocal current
        current = math.nextafter(current, math.inf)
        return current

    return monotonic


def _ordered_window_reader(stable: Any):
    """Return fresh ordered windows without spending shared-runner wall time."""
    current = stable

    def read() -> Any:
        nonlocal current
        step = max(1, current.after_ns - current.before_ns)
        current = replace(
            current,
            before_ns=current.before_ns + step,
            boottime_ns=current.boottime_ns + step,
            after_ns=current.after_ns + step,
        )
        return current

    return read


def install_compressed_scheduler_time() -> None:
    """Install the test clock in a disposable fixture child process."""
    time.monotonic = _compressed_monotonic()


@contextmanager
def compressed_scheduler_time(
    monkeypatch: Any,
    *,
    time_modules: tuple[Any, ...] = (),
    clock_module: Any | None = None,
    witness: Any | None = None,
    ordered_clock: bool = False,
) -> Iterator[None]:
    """Compress scheduler delay while preserving ordered synthetic timestamps.

    This test-only bracket does not change a production timeout or freshness
    limit.  Each visible monotonic read advances by one representable float.
    When a composition also uses the retained host clock, both its direct read
    and the witness read return the already-qualified last window.  No clock
    state survives the bracket, so later explicit expiry tests still advance
    and exercise the real guards.  ``ordered_clock`` supplies fresh windows
    with identical offset bounds when a composition compares two samples.
    ``time_modules`` limits the synthetic monotonic view to named policy
    modules when another fixture thread or child must retain the real process
    clock.
    """

    with monkeypatch.context() as patch:
        if time_modules:
            monotonic = _compressed_monotonic()
            for module in time_modules:
                patch.setattr(module, "time", _CompressedTime(monotonic))
        else:
            patch.setattr(time, "monotonic", _compressed_monotonic())
        if (clock_module is None) != (witness is None):
            raise AssertionError("clock module and witness must be supplied together")
        if ordered_clock and clock_module is None:
            raise AssertionError("ordered clock requires a clock module and witness")
        if clock_module is not None:
            stable = witness._last
            read = _ordered_window_reader(stable) if ordered_clock else lambda: stable
            patch.setattr(clock_module, "read", read)
            patch.setattr(witness, "read", read)
        yield
