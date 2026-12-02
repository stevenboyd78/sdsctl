"""Regression tests for scheduler-independent supplemental fixture time."""

import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest

from ._supplemental_fixture_clock import (
    compressed_scheduler_time,
    install_compressed_scheduler_time,
    read_fixture_clock,
)


def test_disposable_child_can_install_compressed_scheduler_time():
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]); import time; "
        "from tests._supplemental_fixture_clock import install_compressed_scheduler_time; "
        "install_compressed_scheduler_time(); began = time.monotonic(); "
        "time.sleep(0.01); ended = time.monotonic(); "
        "assert began < ended < began + 0.001"
    )
    subprocess.run(
        [sys.executable, "-I", "-B", "-c", code, str(Path(__file__).resolve().parents[1])],
        check=True,
    )
    assert install_compressed_scheduler_time.__module__ == "tests._supplemental_fixture_clock"


def test_compressed_time_hides_external_pause_and_restores_sources(monkeypatch):
    wall = [100.0]
    stable = object()
    direct = object()
    witnessed = object()
    clock = SimpleNamespace(read=lambda: direct)
    witness = SimpleNamespace(_last=stable, read=lambda: witnessed)
    monkeypatch.setattr(time, "monotonic", lambda: wall[0])

    with compressed_scheduler_time(
        monkeypatch,
        clock_module=clock,
        witness=witness,
    ):
        began = time.monotonic()
        wall[0] += 3.0  # Synthetic shared-runner pause; not a production timeout change.
        ended = time.monotonic()
        assert began < ended < began + 0.001
        assert clock.read() is stable and witness.read() is stable

    assert time.monotonic() == 103.0
    assert clock.read() is direct and witness.read() is witnessed


def test_fixture_clock_retries_only_complete_rejected_raw_samples():
    class UnconfirmedClock(ValueError):
        pass

    expected = object()
    calls = []

    def read():
        calls.append(None)
        if len(calls) < 3:
            raise UnconfirmedClock("descheduled")
        return expected

    clock = SimpleNamespace(read=read, UnconfirmedClock=UnconfirmedClock)
    assert read_fixture_clock(clock) is expected
    assert calls == [None, None, None]


def test_fixture_clock_preserves_final_rejection():
    class UnconfirmedClock(ValueError):
        pass

    errors = [UnconfirmedClock(str(index)) for index in range(10)]

    def read():
        raise errors.pop(0)

    clock = SimpleNamespace(read=read, UnconfirmedClock=UnconfirmedClock)
    with pytest.raises(UnconfirmedClock, match="9"):
        read_fixture_clock(clock)
    assert errors == []


def test_module_scoped_time_keeps_peer_process_clock_real(monkeypatch):
    wall = [200.0]
    policy = SimpleNamespace(time=time)
    peer = SimpleNamespace(time=time)
    monkeypatch.setattr(time, "monotonic", lambda: wall[0])

    with compressed_scheduler_time(monkeypatch, time_modules=(policy,)):
        began = policy.time.monotonic()
        wall[0] += 3.0
        ended = policy.time.monotonic()
        assert began < ended < began + 0.001
        assert time.monotonic() == peer.time.monotonic() == 203.0

    assert policy.time is time and policy.time.monotonic() == 203.0


def test_ordered_clock_windows_preserve_offset_without_spending_wall_time(monkeypatch):
    @dataclass(frozen=True)
    class Window:
        before_ns: int
        boottime_ns: int
        after_ns: int

    stable = Window(100, 1_000, 104)
    clock = SimpleNamespace(read=lambda: None)
    witness = SimpleNamespace(_last=stable, read=lambda: None)

    with compressed_scheduler_time(
        monkeypatch,
        clock_module=clock,
        witness=witness,
        ordered_clock=True,
    ):
        first, second = clock.read(), witness.read()
        assert stable.after_ns <= first.before_ns
        assert first.after_ns <= second.before_ns
        assert first.boottime_ns - first.before_ns == stable.boottime_ns - stable.before_ns
        assert second.boottime_ns - second.after_ns == stable.boottime_ns - stable.after_ns


@pytest.mark.parametrize(
    "clock,witness",
    [(SimpleNamespace(read=lambda: None), None), (None, object())],
)
def test_clock_and_witness_are_an_atomic_fixture_pair(monkeypatch, clock, witness):
    with (
        pytest.raises(AssertionError, match="supplied together"),
        compressed_scheduler_time(
            monkeypatch,
            clock_module=clock,
            witness=witness,
        ),
    ):
        pass


def test_ordered_clock_requires_atomic_clock_pair(monkeypatch):
    with (
        pytest.raises(AssertionError, match="ordered clock requires"),
        compressed_scheduler_time(monkeypatch, ordered_clock=True),
    ):
        pass
