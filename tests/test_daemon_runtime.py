from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Literal

import pytest

from sds200.audio import AudioChunk, AudioChunkHandler, AudioStream
from sds200.audio_sinks import (
    AudioFanoutSession,
    PcmSinkRouter,
    PcmSinkStatistics,
)
from sds200.daemon_runtime import (
    DaemonRuntime,
    DaemonRuntimeState,
    DaemonRuntimeTransition,
)
from sds200.exceptions import CommandRejectedError, CommandTimeoutError
from sds200.radio import SDSScanner
from sds200.state import RadioStateSnapshot
from sds200.waterfall_session import WaterfallSessionState

from .fakes import FakeAudioTransport, FakeTransport


class FakeRadioState:
    @property
    def snapshot(self) -> RadioStateSnapshot:
        return RadioStateSnapshot(
            system="Metro",
            department="Dispatch",
            channel="Primary",
        )


class FakeScanner:
    def __init__(
        self,
        order: list[str],
        *,
        fail_at: Literal["connect", "model", "firmware", "psi"] | None = None,
        supports_bounded_reconnect: bool = True,
        psi_start_failures: int = 0,
        psi_start_failure: Literal["timeout", "rejected"] = "timeout",
    ) -> None:
        self.order = order
        self.fail_at = fail_at
        self._supports_bounded_reconnect = supports_bounded_reconnect
        self.psi_start_failures = psi_start_failures
        self.psi_start_failure = psi_start_failure
        self._connected = False
        self._psi_active = False
        self._psi_callbacks: list[Callable[[object], None]] = []
        self.state = FakeRadioState()
        self.close_calls = 0

    @property
    def endpoint(self) -> str:
        return "fake://scanner"

    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def psi_active(self) -> bool:
        return self._psi_active

    @property
    def supports_bounded_reconnect(self) -> bool:
        return self._supports_bounded_reconnect

    def on_psi(
        self,
        callback: Callable[[object], None],
    ) -> Callable[[], None]:
        self._psi_callbacks.append(callback)

        def unsubscribe() -> None:
            if callback in self._psi_callbacks:
                self._psi_callbacks.remove(callback)

        return unsubscribe

    def _emit_psi(self) -> None:
        for callback in tuple(self._psi_callbacks):
            callback(object())

    def connect(self) -> None:
        self.order.append("scanner.connect")
        if self.fail_at == "connect":
            raise RuntimeError("secret scanner connection detail")
        self._connected = True

    def get_model(self, *, timeout: float = 2.0) -> str:
        assert timeout == 2.0
        self.order.append("scanner.model")
        if self.fail_at == "model":
            raise RuntimeError("secret scanner model detail")
        return "SDS200"

    def get_firmware(self, *, timeout: float = 2.0) -> str:
        assert timeout == 2.0
        self.order.append("scanner.firmware")
        if self.fail_at == "firmware":
            raise RuntimeError("secret scanner firmware detail")
        return "Version 1.26.01"

    def start_scanner_info_push(
        self,
        interval_ms: int = 500,
        *,
        timeout: float = 3.0,
    ) -> object:
        assert interval_ms == 500
        assert timeout == 3.0
        self.order.append("psi.start")
        if self.fail_at == "psi":
            raise RuntimeError("secret PSI startup detail")
        if self.psi_start_failures > 0:
            self.psi_start_failures -= 1
            if self.psi_start_failure == "rejected":
                raise CommandRejectedError("secret PSI startup rejection")
            raise CommandTimeoutError("secret PSI startup timeout")
        self._psi_active = True
        self._emit_psi()
        return object()

    def reconnect(self, *, timeout: float = 2.0) -> None:
        assert 0 < timeout <= 2.0
        self.order.append("scanner.reconnect")
        self._connected = True
        self._psi_active = True
        self._emit_psi()

    def stop_scanner_info_push(self) -> None:
        self.order.append("psi.stop")
        self._psi_active = False

    def close(self) -> None:
        self.order.append("scanner.close")
        self.close_calls += 1
        self._psi_active = False
        self._connected = False


class FakeWaterfallSession:
    def __init__(self, *, fail_recovery: bool = False) -> None:
        self.state = WaterfallSessionState.INTERRUPTED
        self.fail_recovery = fail_recovery
        self.recover_calls: list[float | None] = []
        self.poll_calls = 0

    def recover(self, *, timeout: float | None = None) -> None:
        self.recover_calls.append(timeout)
        if self.fail_recovery:
            self.state = WaterfallSessionState.FAILED
            raise RuntimeError("waterfall recovery failed")
        self.state = WaterfallSessionState.RUNNING

    def poll(self) -> bool:
        self.poll_calls += 1
        return True


class BlockingWaterfallState:
    def __init__(self) -> None:
        self.state_read_started = threading.Event()
        self.release_state_read = threading.Event()

    @property
    def state(self) -> WaterfallSessionState:
        self.state_read_started.set()
        assert self.release_state_read.wait(timeout=1.0)
        return WaterfallSessionState.IDLE

    def recover(self, *, timeout: float | None = None) -> None:
        raise AssertionError(f"unexpected recovery timeout={timeout}")

    def poll(self) -> bool:
        raise AssertionError("unexpected waterfall poll")


class TrackingAudioTransport(FakeAudioTransport):
    def __init__(
        self,
        order: list[str],
        *,
        fail_start: bool = False,
        fail_stop: bool = False,
    ) -> None:
        super().__init__()
        self.order = order
        self.fail_start = fail_start
        self.fail_stop = fail_stop
        self.stop_calls = 0

    def start(self, handler: AudioChunkHandler) -> None:
        self.order.append("audio.start")
        if self.fail_start:
            raise RuntimeError("secret audio startup detail")
        super().start(handler)

    def stop(self) -> None:
        self.order.append("audio.stop")
        self.stop_calls += 1
        super().stop()
        if self.fail_stop:
            raise RuntimeError("secret audio shutdown detail")


class TrackingRouter(PcmSinkRouter):
    def __init__(self, order: list[str]) -> None:
        super().__init__()
        self.order = order
        self.stop_calls = 0

    def start(self) -> None:
        self.order.append("router.start")
        super().start()

    def stop(self) -> None:
        self.order.append("router.stop")
        self.stop_calls += 1
        super().stop()


class CollectingSink:
    def __init__(self, name: str) -> None:
        self._name = name
        self._running = False
        self._condition = threading.Condition()
        self.received: list[bytes] = []

    @property
    def name(self) -> str:
        return self._name

    @property
    def running(self) -> bool:
        return self._running

    @property
    def statistics(self) -> PcmSinkStatistics:
        with self._condition:
            written = sum(len(data) for data in self.received)
        return PcmSinkStatistics(
            bytes_submitted=written,
            bytes_written=written,
        )

    def start(self) -> None:
        self._running = True

    def submit_pcm(self, data: bytes) -> None:
        assert self._running
        with self._condition:
            self.received.append(data)
            self._condition.notify_all()

    def wait_for_received(self, count: int) -> bool:
        with self._condition:
            return self._condition.wait_for(
                lambda: len(self.received) >= count,
                timeout=1.0,
            )

    def stop(self) -> None:
        self._running = False


class FailingStartSink(CollectingSink):
    def start(self) -> None:
        raise RuntimeError("secret destination startup detail")


def make_runtime(
    *,
    scanner_fail_at: Literal["connect", "psi"] | None = None,
    audio_fail_start: bool = False,
    audio_fail_stop: bool = False,
) -> tuple[
    DaemonRuntime,
    FakeScanner,
    TrackingAudioTransport,
    TrackingRouter,
    list[str],
]:
    order: list[str] = []
    scanner = FakeScanner(order, fail_at=scanner_fail_at)
    transport = TrackingAudioTransport(
        order,
        fail_start=audio_fail_start,
        fail_stop=audio_fail_stop,
    )
    router = TrackingRouter(order)
    audio = AudioFanoutSession(AudioStream(transport), (router,))
    runtime = DaemonRuntime(scanner, audio, router)
    return runtime, scanner, transport, router, order


def test_private_runtime_psi_snapshot_keeps_one_observation_during_state_change() -> None:
    requested = threading.Event()
    resume = threading.Event()

    class DelayedEndpointTransport(FakeTransport):
        block_endpoint = False

        @property
        def endpoint(self) -> str:
            if self.block_endpoint and not requested.is_set():
                requested.set()
                assert resume.wait(timeout=2)
            return super().endpoint

    transport = DelayedEndpointTransport()
    scanner = SDSScanner.from_transport(transport)
    router = PcmSinkRouter()
    audio = AudioFanoutSession(AudioStream(FakeAudioTransport()), (router,))
    runtime = DaemonRuntime(scanner, audio, router, psi_interval_ms=600)

    with scanner, ThreadPoolExecutor(max_workers=1) as pool:
        scanner._reset_psi_activity(500)
        before = scanner._psi_activity_snapshot()
        transport.block_endpoint = True
        pending = pool.submit(runtime._capture_snapshot, include_psi_activity=True)
        try:
            assert requested.wait(timeout=2)
            transport.feed_line("PSI,<XML>,")
            transport.feed_line("<ScannerInfo><ConvFrequency/></ScannerInfo>")
            assert scanner.psi_active
        finally:
            resume.set()
        snapshot, activity = pending.result(timeout=2)
        assert activity == before
        assert snapshot.psi_active is False
        assert snapshot.psi_interval_ms == 600
        assert snapshot.psi_active is activity.active
        fresh, current = runtime._capture_snapshot(include_psi_activity=True)
        assert current is not None and current.revision == before.revision + 1
        assert fresh.psi_active is current.active is True
        assert fresh.as_dict() == runtime.snapshot().as_dict()
        assert {"revision", "generation", "activity"}.isdisjoint(fresh.as_dict())


def test_private_runtime_psi_snapshot_avoids_scanner_and_daemon_control_locks() -> None:
    scanner = SDSScanner.from_transport(FakeTransport())
    router = PcmSinkRouter()
    audio = AudioFanoutSession(AudioStream(FakeAudioTransport()), (router,))
    runtime = DaemonRuntime(scanner, audio, router)

    with (
        scanner,
        ThreadPoolExecutor(max_workers=1) as pool,
        scanner._command_lock,
        runtime._control_lock,
    ):
        captured = pool.submit(runtime._capture_snapshot, include_psi_activity=True)
        snapshot, activity = captured.result(timeout=2)
        assert activity is not None
        assert snapshot.psi_active is activity.active is False


def test_private_runtime_psi_snapshot_leaves_legacy_scanner_without_a_revision() -> None:
    runtime, scanner, *_ = make_runtime()
    runtime.start()
    try:
        snapshot, activity = runtime._capture_snapshot(include_psi_activity=True)
        assert snapshot.psi_active is scanner.psi_active is True
        assert snapshot.as_dict() == runtime.snapshot().as_dict()
        assert activity is None
    finally:
        runtime.stop()


def test_runtime_psi_timeout_remains_strict_by_default() -> None:
    order: list[str] = []
    scanner = FakeScanner(order, psi_start_failures=1)
    transport = TrackingAudioTransport(order)
    router = TrackingRouter(order)
    audio = AudioFanoutSession(AudioStream(transport), (router,))
    runtime = DaemonRuntime(scanner, audio, router)

    with pytest.raises(CommandTimeoutError, match="secret"):
        runtime.start()

    snapshot = runtime.snapshot()
    assert snapshot.state is DaemonRuntimeState.FAILED
    assert not snapshot.scanner_connected
    assert not snapshot.psi_active
    assert scanner.close_calls == 1

    runtime.stop()


def test_runtime_strict_start_recovers_post_start_inactive_psi_with_cooldown() -> None:
    now = [100.0]
    order: list[str] = []
    scanner = FakeScanner(order)
    transport = TrackingAudioTransport(order)
    router = TrackingRouter(order)
    audio = AudioFanoutSession(AudioStream(transport), (router,))
    runtime = DaemonRuntime(
        scanner,
        audio,
        router,
        psi_recover_after=5.0,
        psi_recovery_cooldown=60.0,
        clock=lambda: now[0],
    )

    runtime.start()
    assert not runtime.allow_degraded_psi_startup
    assert order.count("psi.start") == 1

    scanner._psi_active = False
    scanner.psi_start_failures = 1

    now[0] = 104.9
    runtime.poll()
    assert order.count("psi.start") == 1

    now[0] = 105.1
    runtime.poll()
    assert order.count("psi.start") == 2

    failed = runtime.snapshot()
    assert failed.state is DaemonRuntimeState.RUNNING
    assert failed.scanner_connected
    assert not failed.psi_active
    assert failed.audio.running
    assert failed.router.running

    now[0] = 164.9
    runtime.poll()
    assert order.count("psi.start") == 2

    now[0] = 165.2
    runtime.poll()
    assert order.count("psi.start") == 3

    recovered = runtime.snapshot()
    assert recovered.state is DaemonRuntimeState.RUNNING
    assert recovered.scanner_connected
    assert recovered.psi_active
    assert recovered.audio.running
    assert recovered.router.running
    assert "scanner.reconnect" not in order

    runtime.stop()


@pytest.mark.parametrize("failure", ["timeout", "rejected"])
def test_runtime_allows_degraded_psi_startup_and_recovers(
    failure: Literal["timeout", "rejected"],
) -> None:
    now = [100.0]
    order: list[str] = []
    scanner = FakeScanner(
        order,
        supports_bounded_reconnect=False,
        psi_start_failures=2,
        psi_start_failure=failure,
    )
    transport = TrackingAudioTransport(order)
    router = TrackingRouter(order)
    audio = AudioFanoutSession(AudioStream(transport), (router,))
    runtime = DaemonRuntime(
        scanner,
        audio,
        router,
        allow_degraded_psi_startup=True,
        psi_recover_after=10.0,
        psi_recovery_cooldown=60.0,
        clock=lambda: now[0],
    )

    runtime.start()

    degraded = runtime.snapshot()
    assert degraded.state is DaemonRuntimeState.RUNNING
    assert degraded.scanner_connected
    assert not degraded.psi_active
    assert degraded.audio.running
    assert degraded.router.running
    assert order.count("psi.start") == 1

    now[0] = 109.9
    runtime.poll()
    assert order.count("psi.start") == 1

    now[0] = 110.1
    runtime.poll()
    assert order.count("psi.start") == 2
    assert not runtime.snapshot().psi_active

    now[0] = 119.9
    runtime.poll()
    assert order.count("psi.start") == 2

    now[0] = 120.2
    runtime.poll()
    assert order.count("psi.start") == 3

    recovered = runtime.snapshot()
    assert recovered.state is DaemonRuntimeState.RUNNING
    assert recovered.scanner_connected
    assert recovered.psi_active
    assert recovered.audio.running
    assert recovered.router.running
    assert "scanner.reconnect" not in order
    assert "psi.stop" not in order

    runtime.stop()


def test_runtime_degraded_psi_startup_does_not_hide_programming_error() -> None:
    order: list[str] = []
    scanner = FakeScanner(order, fail_at="psi")
    transport = TrackingAudioTransport(order)
    router = TrackingRouter(order)
    audio = AudioFanoutSession(AudioStream(transport), (router,))
    runtime = DaemonRuntime(
        scanner,
        audio,
        router,
        allow_degraded_psi_startup=True,
    )

    with pytest.raises(RuntimeError, match="secret PSI startup detail"):
        runtime.start()

    snapshot = runtime.snapshot()
    assert snapshot.state is DaemonRuntimeState.FAILED
    assert not snapshot.scanner_connected
    assert not snapshot.psi_active
    assert scanner.close_calls == 1

    runtime.stop()


def test_runtime_recovers_sustained_silent_psi_with_cooldown() -> None:
    now = [100.0]
    order: list[str] = []
    scanner = FakeScanner(order)
    transport = TrackingAudioTransport(order)
    router = TrackingRouter(order)
    audio = AudioFanoutSession(AudioStream(transport), (router,))
    runtime = DaemonRuntime(
        scanner,
        audio,
        router,
        psi_recover_after=5.0,
        psi_recovery_cooldown=60.0,
        clock=lambda: now[0],
    )

    runtime.start()

    now[0] = 104.9
    runtime.poll()
    assert order.count("scanner.reconnect") == 0

    now[0] = 105.1
    runtime.poll()
    assert order.count("scanner.reconnect") == 1

    now[0] = 164.9
    runtime.poll()
    assert order.count("scanner.reconnect") == 1

    now[0] = 165.2
    runtime.poll()
    assert order.count("scanner.reconnect") == 2

    runtime.stop()


def test_runtime_recovers_interrupted_waterfall_independently_of_psi_policy() -> None:
    order: list[str] = []
    scanner = FakeScanner(order)
    waterfall = FakeWaterfallSession()
    scanner.waterfall_session = waterfall  # type: ignore[attr-defined]
    transport = TrackingAudioTransport(order)
    router = TrackingRouter(order)
    audio = AudioFanoutSession(AudioStream(transport), (router,))
    runtime = DaemonRuntime(
        scanner,
        audio,
        router,
        psi_auto_recover=False,
    )

    runtime.start()
    runtime.poll()

    assert waterfall.recover_calls == [3.0]
    assert waterfall.state is WaterfallSessionState.RUNNING

    runtime.poll()
    assert waterfall.recover_calls == [3.0]
    runtime.stop()


def test_runtime_records_failed_waterfall_recovery_without_retry_loop() -> None:
    order: list[str] = []
    scanner = FakeScanner(order)
    waterfall = FakeWaterfallSession(fail_recovery=True)
    scanner.waterfall_session = waterfall  # type: ignore[attr-defined]
    transport = TrackingAudioTransport(order)
    router = TrackingRouter(order)
    audio = AudioFanoutSession(AudioStream(transport), (router,))
    runtime = DaemonRuntime(scanner, audio, router)

    runtime.start()
    runtime.poll()
    runtime.poll()

    assert waterfall.recover_calls == [3.0]
    assert waterfall.state is WaterfallSessionState.FAILED
    assert runtime.snapshot().state is DaemonRuntimeState.RUNNING
    runtime.stop()


def test_runtime_poll_does_not_hold_state_while_reading_waterfall_state() -> None:
    order: list[str] = []
    scanner = FakeScanner(order)
    waterfall = BlockingWaterfallState()
    scanner.waterfall_session = waterfall  # type: ignore[attr-defined]
    transport = TrackingAudioTransport(order)
    router = TrackingRouter(order)
    audio = AudioFanoutSession(AudioStream(transport), (router,))
    runtime = DaemonRuntime(scanner, audio, router)
    runtime.start()

    poll = threading.Thread(target=runtime.poll)
    poll.start()
    assert waterfall.state_read_started.wait(timeout=1.0)

    psi_observed = threading.Event()

    def observe_psi() -> None:
        runtime._observe_psi(object())  # type: ignore[arg-type]
        psi_observed.set()

    receive = threading.Thread(target=observe_psi)
    receive.start()
    assert psi_observed.wait(timeout=0.5)

    waterfall.release_state_read.set()
    poll.join(timeout=1.0)
    receive.join(timeout=1.0)
    assert not poll.is_alive()
    assert not receive.is_alive()
    runtime.stop()



def test_runtime_refreshes_stale_psi_without_bounded_reconnect() -> None:
    now = [100.0]
    order: list[str] = []
    scanner = FakeScanner(
        order,
        supports_bounded_reconnect=False,
    )
    transport = TrackingAudioTransport(order)
    router = TrackingRouter(order)
    audio = AudioFanoutSession(AudioStream(transport), (router,))
    runtime = DaemonRuntime(
        scanner,
        audio,
        router,
        psi_recover_after=5.0,
        psi_recovery_cooldown=60.0,
        clock=lambda: now[0],
    )

    runtime.start()
    assert order.count("psi.start") == 1

    now[0] = 105.1
    runtime.poll()

    assert "scanner.reconnect" not in order
    assert order.count("psi.stop") == 1
    assert order.count("psi.start") == 2

    now[0] = 106.0
    runtime.poll()

    assert order.count("psi.stop") == 1
    assert order.count("psi.start") == 2

    runtime.stop()



def test_runtime_can_disable_automatic_psi_recovery() -> None:
    now = [100.0]
    order: list[str] = []
    scanner = FakeScanner(order)
    transport = TrackingAudioTransport(order)
    router = TrackingRouter(order)
    audio = AudioFanoutSession(AudioStream(transport), (router,))
    runtime = DaemonRuntime(
        scanner,
        audio,
        router,
        psi_auto_recover=False,
        psi_recover_after=1.0,
        clock=lambda: now[0],
    )

    runtime.start()
    now[0] = 1000.0
    runtime.poll()
    runtime.stop()

    assert "scanner.reconnect" not in order


def test_runtime_owns_startup_and_reverse_order_shutdown() -> None:
    runtime, scanner, transport, router, order = make_runtime()
    transitions: list[DaemonRuntimeTransition] = []
    runtime.on_transition(transitions.append)

    runtime.start()

    assert order == [
        "scanner.connect",
        "scanner.model",
        "scanner.firmware",
        "psi.start",
        "router.start",
        "audio.start",
    ]
    running = runtime.snapshot()
    assert running.state is DaemonRuntimeState.RUNNING
    assert running.scanner_model == "SDS200"
    assert running.scanner_firmware == "Version 1.26.01"
    assert running.scanner_connected
    assert running.psi_active
    assert running.audio.running
    assert running.router.running
    assert running.radio_state.channel == "Primary"

    runtime.stop()

    assert order == [
        "scanner.connect",
        "scanner.model",
        "scanner.firmware",
        "psi.start",
        "router.start",
        "audio.start",
        "audio.stop",
        "router.stop",
        "psi.stop",
        "scanner.close",
    ]
    stopped = runtime.snapshot()
    assert stopped.state is DaemonRuntimeState.STOPPED
    assert not stopped.active
    assert not stopped.scanner_connected
    assert not stopped.psi_active
    assert not stopped.audio.running
    assert not stopped.router.running
    assert scanner.close_calls == 1
    assert transport.stop_calls == 1
    assert router.stop_calls == 1
    assert [transition.sequence for transition in transitions] == [1, 2, 3, 4]
    assert [transition.state for transition in transitions] == [
        DaemonRuntimeState.STARTING,
        DaemonRuntimeState.RUNNING,
        DaemonRuntimeState.STOPPING,
        DaemonRuntimeState.STOPPED,
    ]

    payload = stopped.as_dict()
    from sds200 import __version__

    assert payload["application_version"] == __version__
    assert payload["state"] == "stopped"
    assert payload["scanner_model"] == "SDS200"
    assert payload["scanner_firmware"] == "Version 1.26.01"
    assert payload["radio_state"]["channel"] == "Primary"
    assert payload["audio"]["endpoint"] == "audio://scanner"
    assert json.loads(json.dumps(payload))["state"] == "stopped"


@pytest.mark.parametrize(
    ("failure", "expected_model", "expected_firmware"),
    [
        ("model", None, "Version 1.26.01"),
        ("firmware", "SDS200", None),
    ],
)
def test_runtime_identity_probe_failure_is_nonfatal(
    failure: str,
    expected_model: str | None,
    expected_firmware: str | None,
) -> None:
    runtime, _, _, _, _ = make_runtime(scanner_fail_at=failure)

    runtime.start()
    snapshot = runtime.snapshot()

    assert snapshot.state is DaemonRuntimeState.RUNNING
    assert snapshot.scanner_model == expected_model
    assert snapshot.scanner_firmware == expected_firmware

    runtime.stop()


@pytest.mark.parametrize("failure", ["connect", "psi", "audio"])
def test_runtime_cleans_up_partial_start_and_redacts_failure(
    failure: str,
) -> None:
    runtime, scanner, transport, router, _ = make_runtime(
        scanner_fail_at=(
            failure
            if failure in {"connect", "psi"}
            else None
        ),
        audio_fail_start=failure == "audio",
    )
    transitions: list[DaemonRuntimeTransition] = []
    runtime.on_transition(transitions.append)

    with pytest.raises(RuntimeError, match="secret"):
        runtime.start()

    snapshot = runtime.snapshot()
    assert snapshot.state is DaemonRuntimeState.FAILED
    assert snapshot.last_error == "RuntimeError"
    assert snapshot.last_failure_at is not None
    assert not snapshot.scanner_connected
    assert not snapshot.psi_active
    assert not snapshot.audio.running
    assert not snapshot.router.running
    assert scanner.close_calls == 1
    assert [transition.state for transition in transitions] == [
        DaemonRuntimeState.STARTING,
        DaemonRuntimeState.FAILED,
    ]
    assert "secret" not in repr(snapshot)
    assert "secret" not in repr(transitions[-1])

    runtime.stop()


def test_runtime_routes_dynamic_sinks_through_one_audio_stream() -> None:
    runtime, _, transport, _, _ = make_runtime()
    first = CollectingSink("first")
    second = CollectingSink("second")

    runtime.attach_sink(first)
    runtime.start()
    transport.feed(AudioChunk(b"\xff\x7f"))
    assert first.wait_for_received(1)

    runtime.attach_sink(second)
    transport.feed(AudioChunk(b"\x00"))
    assert first.wait_for_received(2)

    runtime.detach_sink(first)
    transport.feed(AudioChunk(b"\x01\x02"))
    runtime.stop()

    assert [len(data) for data in first.received] == [4, 2]
    assert [len(data) for data in second.received] == [2, 4]
    assert not first.running
    assert not second.running
    assert runtime.snapshot().audio.packets == 3


@pytest.mark.parametrize("operation", ["attach", "detach"])
def test_dynamic_sink_lifecycle_keeps_scanner_control_and_audio_available(
    operation: Literal["attach", "detach"],
) -> None:
    entered = threading.Event()
    release = threading.Event()

    class BlockingSink(CollectingSink):
        def start(self) -> None:
            if operation == "attach":
                entered.set()
                assert release.wait(timeout=5.0)
            super().start()

        def stop(self) -> None:
            if operation == "detach":
                entered.set()
                assert release.wait(timeout=5.0)
            super().stop()

    runtime, scanner, transport, _, order = make_runtime()
    healthy = CollectingSink("healthy")
    blocked = BlockingSink("blocked")
    errors: list[Exception] = []

    def change_sink() -> None:
        try:
            if operation == "attach":
                runtime.attach_sink(blocked)
            else:
                runtime.detach_sink(blocked, raise_on_failure=True)
        except Exception as error:
            errors.append(error)

    runtime.attach_sink(healthy)
    if operation == "detach":
        runtime.attach_sink(blocked)
    worker = threading.Thread(target=change_sink, daemon=True)
    with runtime:
        worker.start()
        try:
            assert entered.wait(timeout=1.0)
            transport.feed(AudioChunk(b"\xff\x80"))
            assert healthy.wait_for_received(1)
            result = runtime.reconnect(timeout=0.5)
            assert result.snapshot.scanner_connected
            assert result.snapshot.psi_active
            assert scanner.close_calls == 0
            assert transport.stop_calls == 0
            assert order.count("audio.start") == 1
            assert worker.is_alive()
        finally:
            release.set()
            worker.join(timeout=2.0)
        assert not worker.is_alive()
        assert errors == []
        assert blocked.running is (operation == "attach")


def test_runtime_stop_allows_sink_attach_from_synchronous_scanner_listener(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime, scanner, transport, router, _ = make_runtime()
    sink = CollectingSink("listener")
    listening = threading.Event()
    stop_waiting = threading.Event()
    lifecycle_lock = runtime._lifecycle_lock
    errors: list[Exception] = []

    class ObservedControlLock:
        def acquire(self, blocking: bool = True, timeout: float = -1) -> bool:
            if blocking and threading.current_thread() is stopping:
                stop_waiting.set()
            return lifecycle_lock.acquire(blocking=blocking, timeout=timeout)

        def release(self) -> None:
            lifecycle_lock.release()

        def __enter__(self) -> None:
            self.acquire()

        def __exit__(self, *_: object) -> None:
            self.release()

    def listener(_info: object) -> None:
        listening.set()
        assert stop_waiting.wait(timeout=2)
        runtime.attach_sink(sink)
        assert sink.running

    def run(action: Callable[[], object]) -> None:
        try:
            action()
        except Exception as error:
            errors.append(error)

    reconnecting = threading.Thread(
        target=run, args=(lambda: runtime.reconnect(timeout=2),), daemon=True,
    )
    stopping = threading.Thread(target=run, args=(runtime.stop,), daemon=True)
    monkeypatch.setattr(runtime, "_lifecycle_lock", ObservedControlLock())
    runtime.start()
    scanner.on_psi(listener)
    reconnecting.start()
    assert listening.wait(timeout=2)
    stopping.start()
    reconnecting.join(timeout=2)
    stopping.join(timeout=2)

    assert not reconnecting.is_alive()
    assert not stopping.is_alive()
    assert not errors
    assert transport.stop_calls == router.stop_calls == 1
    assert not sink.running
    assert runtime.snapshot().state is DaemonRuntimeState.STOPPED


def test_destination_start_failure_does_not_stop_runtime() -> None:
    runtime, _, transport, _, _ = make_runtime()
    healthy = CollectingSink("healthy")
    failing = FailingStartSink("failing")
    runtime.attach_sink(healthy)
    runtime.start()

    with pytest.raises(RuntimeError, match="secret destination"):
        runtime.attach_sink(failing)

    assert runtime.running
    transport.feed(AudioChunk(b"\xff"))
    assert healthy.wait_for_received(1)

    snapshot = runtime.snapshot()
    failed = next(
        subscriber
        for subscriber in snapshot.router.subscribers
        if subscriber.name == "failing"
    )
    assert failed.last_error == "RuntimeError"
    assert "secret" not in repr(failed)

    runtime.stop()


def test_preattached_destination_failure_isolated_during_start() -> None:
    runtime, _, transport, _, _ = make_runtime()
    healthy = CollectingSink("healthy")
    failing = FailingStartSink("failing")
    runtime.attach_sink(healthy)
    runtime.attach_sink(failing)

    runtime.start()

    assert runtime.running
    transport.feed(AudioChunk(b"\xff"))
    assert healthy.wait_for_received(1)

    snapshot = runtime.snapshot()
    failed = next(
        subscriber
        for subscriber in snapshot.router.subscribers
        if subscriber.name == "failing"
    )
    assert failed.state == "failed"
    assert not failed.attached
    assert failed.last_error == "RuntimeError"
    assert "secret" not in repr(failed)

    runtime.stop()


def test_runtime_stop_is_idempotent_and_serialized() -> None:
    runtime, scanner, transport, router, _ = make_runtime()
    runtime.start()
    errors: list[BaseException] = []

    def stop_runtime() -> None:
        try:
            runtime.stop()
        except BaseException as error:
            errors.append(error)

    threads = [
        threading.Thread(target=stop_runtime),
        threading.Thread(target=stop_runtime),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=2.0)

    assert all(not thread.is_alive() for thread in threads)
    assert not errors
    assert scanner.close_calls == 1
    assert transport.stop_calls == 1
    assert router.stop_calls == 1
    assert runtime.snapshot().state is DaemonRuntimeState.STOPPED

    runtime.stop()
    assert scanner.close_calls == 1


@pytest.mark.parametrize("blocked_property", ["statistics", "running"])
def test_runtime_stop_ignores_blocked_sink_telemetry(
    blocked_property: str,
) -> None:
    class BlockingTelemetrySink(CollectingSink):
        def __init__(self) -> None:
            super().__init__("blocking-telemetry")
            self.block_telemetry = False
            self.telemetry_started = threading.Event()
            self.telemetry_release = threading.Event()

        def _wait_if_blocked(self, property_name: str) -> None:
            if self.block_telemetry and blocked_property == property_name:
                self.telemetry_started.set()
                assert self.telemetry_release.wait(timeout=5.0)

        @property
        def running(self) -> bool:
            self._wait_if_blocked("running")
            return super().running

        @property
        def statistics(self) -> PcmSinkStatistics:
            self._wait_if_blocked("statistics")
            return super().statistics

    order: list[str] = []
    stop_timeout = 0.05
    scanner = FakeScanner(order)
    transport = TrackingAudioTransport(order)
    router = PcmSinkRouter(stop_timeout=stop_timeout)
    audio = AudioFanoutSession(
        AudioStream(transport),
        (router,),
        stop_timeout=stop_timeout,
    )
    runtime = DaemonRuntime(scanner, audio, router)
    blocked = BlockingTelemetrySink()
    runtime.attach_sink(blocked)
    runtime.start()
    blocked.block_telemetry = True
    snapshot_thread = threading.Thread(target=runtime.snapshot, daemon=True)
    snapshot_thread.start()
    assert blocked.telemetry_started.wait(timeout=1.0)

    started = time.monotonic()
    try:
        runtime.stop()
        elapsed = time.monotonic() - started
        assert elapsed < stop_timeout * 4
        assert not runtime.running
    finally:
        blocked.telemetry_release.set()
        snapshot_thread.join(timeout=1.0)
    assert not snapshot_thread.is_alive()
    assert not blocked.running


def test_runtime_reports_shutdown_failure_after_full_cleanup() -> None:
    runtime, scanner, _, router, order = make_runtime(audio_fail_stop=True)
    runtime.start()

    with pytest.raises(RuntimeError, match="secret audio shutdown"):
        runtime.stop()

    snapshot = runtime.snapshot()
    assert snapshot.state is DaemonRuntimeState.FAILED
    assert snapshot.last_error == "RuntimeError"
    assert scanner.close_calls == 1
    assert router.stop_calls == 1
    assert order[-3:] == [
        "router.stop",
        "psi.stop",
        "scanner.close",
    ]
    assert "secret" not in repr(snapshot)


def test_runtime_transitions_use_ordered_aware_timestamps() -> None:
    initial = datetime(2026, 8, 4, tzinfo=UTC)
    timestamps = iter(
        initial + timedelta(seconds=offset)
        for offset in range(5)
    )
    order: list[str] = []
    scanner = FakeScanner(order)
    transport = TrackingAudioTransport(order)
    router = TrackingRouter(order)
    audio = AudioFanoutSession(AudioStream(transport), (router,))
    runtime = DaemonRuntime(
        scanner,
        audio,
        router,
        now=lambda: next(timestamps),
    )
    transitions: list[DaemonRuntimeTransition] = []
    runtime.on_transition(transitions.append)

    runtime.start()
    runtime.stop()

    assert [transition.observed_at for transition in transitions] == [
        initial + timedelta(seconds=1),
        initial + timedelta(seconds=2),
        initial + timedelta(seconds=3),
        initial + timedelta(seconds=4),
    ]
    assert all(
        transition.observed_at.utcoffset() is not None
        for transition in transitions
    )
    assert runtime.snapshot().state_changed_at == (
        initial + timedelta(seconds=4)
    )


def test_runtime_can_only_be_started_once_after_shutdown() -> None:
    runtime, _, _, _, _ = make_runtime()

    runtime.start()
    runtime.start()
    runtime.stop()

    with pytest.raises(RuntimeError, match="only be started once"):
        runtime.start()


def test_runtime_requires_router_to_be_in_audio_fanout() -> None:
    order: list[str] = []
    scanner = FakeScanner(order)
    router = TrackingRouter(order)
    other_router = TrackingRouter(order)
    audio = AudioFanoutSession(
        AudioStream(TrackingAudioTransport(order)),
        (other_router,),
    )

    with pytest.raises(ValueError, match="must include"):
        DaemonRuntime(scanner, audio, router)


def test_runtime_transition_listener_failure_is_isolated() -> None:
    runtime, _, _, _, _ = make_runtime()
    observed: list[DaemonRuntimeTransition] = []

    def fail_listener(transition: DaemonRuntimeTransition) -> None:
        del transition
        raise RuntimeError("listener failed")

    runtime.on_transition(fail_listener)
    runtime.on_transition(observed.append)

    runtime.start()
    runtime.stop()

    assert [transition.state for transition in observed] == [
        DaemonRuntimeState.STARTING,
        DaemonRuntimeState.RUNNING,
        DaemonRuntimeState.STOPPING,
        DaemonRuntimeState.STOPPED,
    ]
