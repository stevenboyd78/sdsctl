from __future__ import annotations

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest

from sds200 import (
    AudioFanoutSnapshot,
    DaemonEventKind,
    DaemonEventStream,
    DaemonEventSubscriptionClosed,
    DaemonRuntime,
    RadioStateSnapshot,
    ScannerInfo,
    StateChange,
)
from sds200.audio import AudioStream
from sds200.audio_sinks import AudioFanoutSession, PcmSinkRouter
from sds200.radio import SDSScanner

from .fakes import FakeAudioTransport, FakeTransport


class CallbackSource:
    def __init__(self) -> None:
        self.callbacks: list[Callable[[object], None]] = []

    def subscribe(
        self,
        callback: Callable[[object], None],
    ) -> Callable[[], None]:
        self.callbacks.append(callback)

        def unsubscribe() -> None:
            if callback in self.callbacks:
                self.callbacks.remove(callback)

        return unsubscribe

    def emit(self, value: object) -> None:
        for callback in tuple(self.callbacks):
            callback(value)


class FakeRadioState:
    def __init__(self) -> None:
        self.snapshot = RadioStateSnapshot()


class FakeScanner:
    def __init__(self) -> None:
        self.endpoint = "udp://192.0.2.25:50536"
        self.state = FakeRadioState()
        self.connections = CallbackSource()
        self.psi = CallbackSource()
        self.state_changes = CallbackSource()

    def on_connection(
        self,
        callback: Callable[[bool], None],
    ) -> Callable[[], None]:
        return self.connections.subscribe(callback)  # type: ignore[arg-type]

    def on_psi(
        self,
        callback: Callable[[ScannerInfo], None],
    ) -> Callable[[], None]:
        return self.psi.subscribe(callback)  # type: ignore[arg-type]

    def on_state_change(
        self,
        callback: Callable[[StateChange], None],
    ) -> Callable[[], None]:
        return self.state_changes.subscribe(callback)  # type: ignore[arg-type]


class FakeAudio:
    def __init__(self) -> None:
        self.states = CallbackSource()

    def on_state(
        self,
        callback: Callable[[AudioFanoutSnapshot], None],
    ) -> Callable[[], None]:
        return self.states.subscribe(callback)  # type: ignore[arg-type]


class FakeRouter:
    def __init__(self) -> None:
        self.transitions = CallbackSource()

    def on_transition(
        self,
        callback: Callable[[object], None],
    ) -> Callable[[], None]:
        return self.transitions.subscribe(callback)


@dataclass(frozen=True)
class FakeRecord:
    observed_at: datetime
    payload: dict[str, object]

    def as_dict(self) -> dict[str, object]:
        return dict(self.payload)


class FakeRuntime:
    def __init__(self) -> None:
        self.scanner = FakeScanner()
        self.audio = FakeAudio()
        self.router = FakeRouter()
        self.transitions = CallbackSource()
        self.snapshot_payload: dict[str, object] = {
            "state": "idle",
            "scanner_endpoint": self.scanner.endpoint,
        }

    def snapshot(self) -> FakeRuntime:
        return self

    def as_dict(self) -> dict[str, object]:
        return dict(self.snapshot_payload)

    def on_transition(
        self,
        callback: Callable[[object], None],
    ) -> Callable[[], None]:
        return self.transitions.subscribe(callback)


@dataclass(frozen=True)
class FakeRecordingSnapshot:
    payload: dict[str, object]

    def as_dict(self) -> dict[str, object]:
        return dict(self.payload)


class FakeRecordingManager:
    def __init__(self) -> None:
        self.states = CallbackSource()
        self.snapshot_payload: dict[str, object] = {
            "status": "idle",
            "active": False,
            "recording": None,
        }

    def snapshot(self) -> FakeRecordingSnapshot:
        return FakeRecordingSnapshot(self.snapshot_payload)

    def on_state(
        self,
        callback: Callable[[FakeRecordingSnapshot], None],
    ) -> Callable[[], None]:
        return self.states.subscribe(callback)  # type: ignore[arg-type]

    def emit(self, payload: dict[str, object]) -> None:
        self.snapshot_payload = dict(payload)
        self.states.emit(FakeRecordingSnapshot(self.snapshot_payload))


def make_psi_runtime() -> tuple[DaemonRuntime, SDSScanner, FakeTransport]:
    transport = FakeTransport()
    scanner = SDSScanner.from_transport(transport)
    router = PcmSinkRouter()
    audio = AudioFanoutSession(AudioStream(FakeAudioTransport()), (router,))
    return DaemonRuntime(scanner, audio, router), scanner, transport


def confirm_psi(transport: FakeTransport) -> None:
    transport.feed_line("PSI,<XML>,")
    transport.feed_line('<ScannerInfo><ConvFrequency Name="Fixture channel"/></ScannerInfo>')


def test_psi_subscription_pairs_its_cursor_and_sample_during_confirmation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime, scanner, transport = make_psi_runtime()
    fixed_time = datetime(2026, 12, 10, tzinfo=UTC)
    captured, resume, confirmed = (threading.Event() for _ in range(3))
    capture = runtime._capture_snapshot

    def pause_capture(*, include_psi_activity: bool = False):
        result = capture(include_psi_activity=include_psi_activity)
        if include_psi_activity:
            captured.set()
            assert resume.wait(timeout=2)
        return result

    monkeypatch.setattr(runtime, "_capture_snapshot", pause_capture)
    scanner.on_state_change(lambda _change: confirmed.set())
    with scanner, ThreadPoolExecutor(max_workers=2) as pool:
        scanner._reset_psi_activity(500)
        prior = scanner._psi_activity_snapshot()
        stream = DaemonEventStream(
            runtime, recording_manager=FakeRecordingManager(), now=lambda: fixed_time,
        )
        try:
            stream._publish(DaemonEventKind.AUDIO_STATE, {"running": False})
            public_subscription = stream.subscribe()
            expected = public_subscription.get(timeout=0)
            public_subscription.close()

            registering = pool.submit(stream._subscribe_with_psi_activity)
            try:
                assert captured.wait(timeout=2)
                unexpectedly_unlocked = stream._publisher._lock.acquire(blocking=False)
                if unexpectedly_unlocked:
                    stream._publisher._lock.release()
                assert not unexpectedly_unlocked
                confirming = pool.submit(confirm_psi, transport)
                assert confirmed.wait(timeout=2)
                assert scanner.psi_active
            finally:
                resume.set()

            subscription, activity = registering.result(timeout=2)
            confirming.result(timeout=2)
            snapshot = subscription.get(timeout=0)
            assert activity is not None and activity == prior
            assert snapshot.payload["psi_active"] is activity.active is False
            assert snapshot.sequence == expected.sequence == 1
            assert snapshot.to_json_line() == expected.to_json_line()
            assert snapshot.payload["recording"] == {
                "status": "idle", "active": False, "recording": None,
            }
            changes = [subscription.get(timeout=0) for _ in range(2)]
            assert [event.sequence for event in changes] == [2, 3]
            assert [event.kind for event in changes] == [
                DaemonEventKind.RADIO_STATE, DaemonEventKind.PSI_STATE,
            ]
            assert stream.sequence == 3
        finally:
            stream.close()


def test_psi_subscription_refreshes_watermark_after_gap_and_at_unchanged_cursor() -> None:
    runtime, scanner, transport = make_psi_runtime()
    fixed_time = datetime(2026, 12, 10, tzinfo=UTC)
    with scanner:
        scanner._reset_psi_activity(500)
        stream = DaemonEventStream(runtime, queue_capacity=2, now=lambda: fixed_time)
        try:
            first, before = stream._subscribe_with_psi_activity()
            confirm_psi(transport)
            confirm_psi(transport)

            first_snapshot = first.get(timeout=0)
            assert before is not None and not before.active
            assert first_snapshot.sequence == 0 and first_snapshot.payload["psi_active"] is False
            assert first.get(timeout=0).sequence == 3
            assert first.dropped_events == 2
            first.close()

            resumed, after_gap = stream._subscribe_with_psi_activity()
            try:
                snapshot = resumed.get(timeout=0)
                assert after_gap is not None and after_gap.active
                assert after_gap.revision == before.revision + 1
                assert snapshot.sequence == 3 and snapshot.payload["psi_active"] is True
            finally:
                resumed.close()

            scanner.stop_scanner_info_push()
            renewed, after_stop = stream._subscribe_with_psi_activity()
            changed = renewed.get(timeout=0)
            assert after_stop is not None and not after_stop.active
            assert after_stop.revision == after_gap.revision + 1
            assert after_stop.generation > after_gap.generation
            assert changed.sequence == snapshot.sequence == 3
            assert changed.payload["psi_active"] is False
            assert changed.to_json_line() == stream.subscribe().get(timeout=0).to_json_line()
        finally:
            stream.close()


def test_private_psi_wait_observes_cleanup_without_an_event_or_control_locks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime, scanner, transport = make_psi_runtime()
    parked = threading.Event()
    condition_wait = scanner._psi_activity_changed.wait

    def mark_wait(timeout: float | None = None) -> bool:
        parked.set()
        return condition_wait(timeout)

    monkeypatch.setattr(scanner._psi_activity_changed, "wait", mark_wait)
    with scanner, ThreadPoolExecutor(max_workers=1) as pool:
        scanner._reset_psi_activity(500)
        confirm_psi(transport)
        stream = DaemonEventStream(runtime)
        try:
            subscription, active = stream._subscribe_with_psi_activity()
            snapshot = subscription.get(timeout=0)
            assert active is not None and active.active
            assert snapshot.payload["psi_active"] is True

            with runtime._control_lock, scanner._command_lock:
                observer = pool.submit(
                    stream._wait_for_psi_activity_change, active.revision, timeout=2,
                )
                assert parked.wait(timeout=2)
                scanner.stop_scanner_info_push()
                inactive = observer.result(timeout=2)

            assert inactive is not None and not inactive.active
            assert inactive.revision == active.revision + 1
            assert stream.sequence == snapshot.sequence
        finally:
            stream.close()


def test_stream_starts_each_subscription_with_runtime_snapshot() -> None:
    runtime = FakeRuntime()
    stream = DaemonEventStream(runtime)
    assert stream._wait_for_psi_activity_change(0, timeout=0.01) is None

    first = stream.subscribe()
    first_snapshot = first.get(timeout=0)

    runtime.snapshot_payload["state"] = "running"
    second = stream.subscribe()
    second_snapshot = second.get(timeout=0)

    assert first_snapshot.sequence == 0
    assert first_snapshot.kind == DaemonEventKind.SNAPSHOT
    assert first_snapshot.payload == {
        "state": "idle",
        "scanner_endpoint": runtime.scanner.endpoint,
    }
    assert second_snapshot.sequence == 0
    assert second_snapshot.payload == {
        "state": "running",
        "scanner_endpoint": runtime.scanner.endpoint,
    }


def test_stream_with_recording_manager_augments_snapshot_and_forwards_state() -> None:
    runtime = FakeRuntime()
    manager = FakeRecordingManager()
    stream = DaemonEventStream(
        runtime,
        recording_manager=manager,
    )
    subscription = stream.subscribe()

    initial = subscription.get(timeout=0)
    assert initial.kind == DaemonEventKind.SNAPSHOT
    assert initial.payload == {
        "state": "idle",
        "scanner_endpoint": runtime.scanner.endpoint,
        "recording": {
            "status": "idle",
            "active": False,
            "recording": None,
        },
    }
    assert len(manager.states.callbacks) == 1

    manager.emit(
        {
            "status": "recording",
            "active": True,
            "recording": "sds200-20260807-145300.wav",
        }
    )
    event = subscription.get(timeout=0)

    assert event.sequence == 1
    assert event.kind == DaemonEventKind.RECORDING_STATE
    assert event.payload == {
        "status": "recording",
        "active": True,
        "recording": "sds200-20260807-145300.wav",
    }

    stream.close()
    assert manager.states.callbacks == []


def test_stream_without_recording_manager_preserves_legacy_snapshot() -> None:
    runtime = FakeRuntime()
    stream = DaemonEventStream(runtime)
    subscription = stream.subscribe()

    snapshot = subscription.get(timeout=0)

    assert "recording" not in snapshot.payload
    stream.close()


def test_stream_maps_all_sources_into_one_ordered_event_sequence() -> None:
    initial = datetime(2026, 8, 4, 23, 30, tzinfo=UTC)
    generated = iter(
        initial + timedelta(seconds=offset)
        for offset in range(4)
    )
    runtime = FakeRuntime()
    stream = DaemonEventStream(runtime, now=lambda: next(generated))
    subscription = stream.subscribe()
    subscription.get(timeout=0)

    runtime_transition_at = initial + timedelta(minutes=1)
    runtime.transitions.emit(
        FakeRecord(
            runtime_transition_at,
            {"state": "starting"},
        )
    )

    runtime.scanner.connections.emit(True)

    previous = RadioStateSnapshot()
    current = RadioStateSnapshot(
        mode="Trunk Scan",
        channel="Example Channel",
        signal=5,
    )
    runtime.scanner.state.snapshot = current
    runtime.scanner.state_changes.emit(
        StateChange(
            previous=previous,
            current=current,
            fields=frozenset({"mode", "channel", "signal"}),
        )
    )

    psi_at = initial + timedelta(minutes=2)
    runtime.scanner.psi.emit(
        ScannerInfo(
            command="PSI",
            mode="Trunk Scan",
            screen="trunk_scan",
            nodes={},
            raw_xml="<ScannerInfo />",
            received_at=psi_at,
        )
    )

    runtime.audio.states.emit(
        AudioFanoutSnapshot(
            endpoint="rtsp://192.0.2.25/au:scanner.au",
            running=True,
            packets=3,
            samples=480,
            sinks=(),
        )
    )

    destination_at = initial + timedelta(minutes=3)
    runtime.router.transitions.emit(
        FakeRecord(
            destination_at,
            {
                "state": "active",
                "health": "healthy",
                "snapshot": {"subscriber_id": "playback:1"},
            },
        )
    )

    events = [subscription.get(timeout=0) for _ in range(6)]

    assert [event.sequence for event in events] == list(range(1, 7))
    assert [event.kind for event in events] == [
        DaemonEventKind.DAEMON_TRANSITION,
        DaemonEventKind.SCANNER_CONNECTION,
        DaemonEventKind.RADIO_STATE,
        DaemonEventKind.PSI_STATE,
        DaemonEventKind.AUDIO_STATE,
        DaemonEventKind.DESTINATION_HEALTH,
    ]
    assert [event.observed_at for event in events] == [
        runtime_transition_at,
        initial + timedelta(seconds=1),
        initial + timedelta(seconds=2),
        psi_at,
        initial + timedelta(seconds=3),
        destination_at,
    ]

    assert events[0].payload == {"state": "starting"}
    assert events[1].payload == {
        "endpoint": runtime.scanner.endpoint,
        "connected": True,
    }
    assert events[2].payload == {
        "fields": ("channel", "mode", "signal"),
        "previous": {
            "mode": None,
            "screen": None,
            "screen_kind": None,
            "favorites_list": None,
            "system": None,
            "department": None,
            "site": None,
            "system_index": None,
            "system_hold": None,
            "department_index": None,
            "department_hold": None,
            "site_index": None,
            "site_hold": None,
            "channel": None,
            "channel_index": None,
            "channel_number": None,
            "channel_kind": None,
            "channel_hold": None,
            "frequency": None,
            "modulation": None,
            "sub_audio_detected": None,
            "tone_out_tone_a": None,
            "tone_out_tone_b": None,
            "weather_mode": None,
            "weather_same": None,
            "service_type": None,
            "talkgroup_id": None,
            "unit_id": None,
            "volume": None,
            "squelch": None,
            "signal": None,
            "rssi": None,
            "battery": None,
            "p25_status": None,
            "mute": None,
            "recording": None,
        },
        "current": {
            "mode": "Trunk Scan",
            "screen": None,
            "screen_kind": None,
            "favorites_list": None,
            "system": None,
            "department": None,
            "site": None,
            "system_index": None,
            "system_hold": None,
            "department_index": None,
            "department_hold": None,
            "site_index": None,
            "site_hold": None,
            "channel": "Example Channel",
            "channel_index": None,
            "channel_number": None,
            "channel_kind": None,
            "channel_hold": None,
            "frequency": None,
            "modulation": None,
            "sub_audio_detected": None,
            "tone_out_tone_a": None,
            "tone_out_tone_b": None,
            "weather_mode": None,
            "weather_same": None,
            "service_type": None,
            "talkgroup_id": None,
            "unit_id": None,
            "volume": None,
            "squelch": None,
            "signal": 5,
            "rssi": None,
            "battery": None,
            "p25_status": None,
            "mute": None,
            "recording": None,
        },
    }
    assert events[3].payload == {
        "command": "PSI",
        "received_at": psi_at.isoformat(),
        "state": events[2].payload["current"],
    }
    assert events[4].payload == {
        "endpoint": "rtsp://192.0.2.25/au:scanner.au",
        "running": True,
        "packets": 3,
        "samples": 480,
        "sinks": (),
    }
    assert events[5].payload == {
        "state": "active",
        "health": "healthy",
        "snapshot": {"subscriber_id": "playback:1"},
    }


def test_stream_close_unsubscribes_sources_and_closes_subscriptions() -> None:
    runtime = FakeRuntime()
    stream = DaemonEventStream(runtime)
    subscription = stream.subscribe()
    subscription.get(timeout=0)

    assert len(runtime.transitions.callbacks) == 1
    assert len(runtime.scanner.connections.callbacks) == 1
    assert len(runtime.scanner.psi.callbacks) == 1
    assert len(runtime.scanner.state_changes.callbacks) == 1
    assert len(runtime.audio.states.callbacks) == 1
    assert len(runtime.router.transitions.callbacks) == 1

    stream.close()
    stream.close()

    assert runtime.transitions.callbacks == []
    assert runtime.scanner.connections.callbacks == []
    assert runtime.scanner.psi.callbacks == []
    assert runtime.scanner.state_changes.callbacks == []
    assert runtime.audio.states.callbacks == []
    assert runtime.router.transitions.callbacks == []
    assert stream.closed
    assert stream.subscriber_count == 0

    with pytest.raises(DaemonEventSubscriptionClosed):
        subscription.get(timeout=0)

    runtime.scanner.connections.emit(True)
    assert stream.sequence == 0
