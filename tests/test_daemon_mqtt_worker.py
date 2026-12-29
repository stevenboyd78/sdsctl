from __future__ import annotations

import json
import logging
import queue
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from sds200 import (
    DAEMON_API_PROTOCOL,
    DAEMON_API_VERSION,
    DaemonApiErrorCode,
    DaemonApiResponse,
    DaemonEventKind,
    DaemonEventPublisher,
    DaemonEventStream,
    DaemonMqttConfiguration,
    DaemonMqttHomeAssistantConfiguration,
    DaemonMqttWorker,
    ReconnectPolicy,
)
from sds200.audio import AudioStream
from sds200.audio_sinks import AudioFanoutSession, PcmSinkRouter
from sds200.daemon_mqtt_worker import DaemonMqttBrokerMessage
from sds200.daemon_runtime import DaemonRuntime
from sds200.radio import SDSScanner
from sds200.state import RadioState, snapshot_from_scanner_info
from sds200.xml_protocol import ScannerInfoParser

from .fakes import FakeAudioTransport, FakeTransport

SNAPSHOT: dict[str, object] = {
    "state": "running",
    "scanner_endpoint": "192.0.2.25:50536",
    "scanner_model": "SDS200",
    "scanner_firmware": "1.26.01",
    "scanner_connected": True,
    "psi_interval_ms": 500,
    "psi_active": True,
    "radio_state": {
        "system": "County",
        "department": "Dispatch",
        "channel": "Primary",
        "signal": 4,
        "rssi": -83.0,
    },
    "audio": {
        "running": True,
        "packets": 10,
    },
    "router": {
        "name": "daemon-pcm",
        "running": True,
        "subscribers": [],
    },
    "recording": {
        "status": "idle",
        "active": False,
    },
}


class FakeEventStream:
    def __init__(self) -> None:
        self.snapshot_payload = dict(SNAPSHOT)
        self.publisher = DaemonEventPublisher(
            lambda: self.snapshot_payload,
            queue_capacity=8,
        )

    def subscribe(self):
        return self.publisher.subscribe()

    def publish(
        self,
        kind: DaemonEventKind,
        payload: Mapping[str, object],
    ) -> None:
        self.publisher.publish(kind, payload)


@dataclass(frozen=True)
class Published:
    topic: str
    payload: bytes
    qos: int
    retain: bool


class FakeBrokerConnection:
    def __init__(
        self,
        *,
        connect_error: BaseException | None = None,
        publish_error_after: int | None = None,
    ) -> None:
        self.connect_error = connect_error
        self.publish_error_after = publish_error_after
        self.connected = False
        self.interrupted = False
        self.closed = False
        self.publications: list[Published] = []
        self.subscriptions: list[tuple[str, int]] = []
        self.inbound_messages: queue.Queue[DaemonMqttBrokerMessage] = (
            queue.Queue()
        )
        self.acknowledged: list[DaemonMqttBrokerMessage] = []

    def connect(self) -> None:
        if self.connect_error is not None:
            raise self.connect_error
        self.connected = True

    def publish(
        self,
        topic: str,
        payload: bytes,
        *,
        qos: int,
        retain: bool,
    ) -> None:
        if (
            self.publish_error_after is not None
            and len(self.publications) >= self.publish_error_after
        ):
            raise OSError("secret broker publish failure")
        self.publications.append(
            Published(topic, payload, qos, retain)
        )

    def subscribe(self, topic: str, *, qos: int) -> None:
        self.subscriptions.append((topic, qos))

    def receive(
        self,
        *,
        timeout: float,
    ) -> DaemonMqttBrokerMessage | None:
        try:
            return self.inbound_messages.get(timeout=timeout)
        except queue.Empty:
            return None

    def acknowledge(self, message: DaemonMqttBrokerMessage) -> None:
        self.acknowledged.append(message)

    def deliver(self, message: DaemonMqttBrokerMessage) -> None:
        self.inbound_messages.put(message)

    def check(self) -> None:
        return

    def interrupt(self) -> None:
        self.interrupted = True

    def close(self) -> None:
        self.closed = True


class FakeControlApi:
    def __init__(self) -> None:
        self.calls: list[object] = []

    def handle_control_payload(
        self,
        payload: object,
    ) -> DaemonApiResponse:
        self.calls.append(payload)
        assert isinstance(payload, Mapping)
        request_id = payload["request_id"]
        operation = payload["operation"]
        assert isinstance(request_id, str)
        assert isinstance(operation, str)
        return DaemonApiResponse.success(
            request_id,
            {"operation": operation},
        )


def command_payload(
    request_id: str,
    *,
    operation: str = "scanner.next",
) -> bytes:
    return json.dumps(
        {
            "protocol": DAEMON_API_PROTOCOL,
            "version": DAEMON_API_VERSION,
            "request_id": request_id,
            "operation": operation,
            "params": {"target": "SYS"},
        },
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")


def command_message(
    request_id: str,
    *,
    operation: str = "scanner.next",
    retain: bool = False,
    duplicate: bool = False,
    message_id: int = 1,
) -> DaemonMqttBrokerMessage:
    return DaemonMqttBrokerMessage(
        topic="sdsctl/commands",
        payload=command_payload(request_id, operation=operation),
        qos=1,
        retain=retain,
        duplicate=duplicate,
        message_id=message_id,
    )


def wait_until(
    predicate: Callable[[], bool],
    *,
    timeout: float = 2.0,
) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() >= deadline:
            raise AssertionError("condition was not reached before timeout")
        time.sleep(0.005)


def decode_json(publication: Published) -> Any:
    return json.loads(publication.payload)


def make_worker(
    stream: FakeEventStream,
    factory: Callable[
        [DaemonMqttConfiguration, str | None],
        FakeBrokerConnection,
    ],
    *,
    config: DaemonMqttConfiguration | None = None,
    control_api: FakeControlApi | None = None,
    configured_audio_outputs: Callable[[], int | None] | None = None,
    environ: Mapping[str, str] | None = None,
    max_command_bytes: int | None = None,
    command_cache_capacity: int | None = None,
    now: Callable[[], datetime] | None = None,
) -> DaemonMqttWorker:
    kwargs: dict[str, object] = {}
    if max_command_bytes is not None:
        kwargs["max_command_bytes"] = max_command_bytes
    if command_cache_capacity is not None:
        kwargs["command_cache_capacity"] = command_cache_capacity
    if now is not None:
        kwargs["now"] = now
    return DaemonMqttWorker(
        config or DaemonMqttConfiguration(host="mqtt.example.test"),
        stream,
        factory,
        control_api=control_api,
        configured_audio_outputs=configured_audio_outputs,
        environ=environ,
        event_poll_interval=0.01,
        stop_timeout=1.0,
        **kwargs,  # type: ignore[arg-type]
    )


def test_commands_require_explicit_control_api() -> None:
    stream = FakeEventStream()
    connection = FakeBrokerConnection()

    with pytest.raises(ValueError, match="require a daemon control API"):
        make_worker(
            stream,
            lambda config, password: connection,
            config=DaemonMqttConfiguration(
                host="mqtt.example.test",
                commands_enabled=True,
            ),
        )


def test_worker_executes_commands_after_initial_snapshot() -> None:
    stream = FakeEventStream()
    connection = FakeBrokerConnection()
    control_api = FakeControlApi()
    worker = make_worker(
        stream,
        lambda config, password: connection,
        config=DaemonMqttConfiguration(
            host="mqtt.example.test",
            commands_enabled=True,
        ),
        control_api=control_api,
    )

    worker.start()
    wait_until(lambda: connection.subscriptions == [("sdsctl/commands", 1)])
    assert len(connection.publications) >= 7

    message = command_message("mqtt-1", message_id=17)
    connection.deliver(message)
    wait_until(lambda: len(connection.acknowledged) == 1)

    responses = [
        item
        for item in connection.publications
        if item.topic == "sdsctl/responses"
    ]
    assert len(responses) == 1
    assert responses[0].retain is False
    assert decode_json(responses[0]) == {
        "ok": True,
        "protocol": DAEMON_API_PROTOCOL,
        "request_id": "mqtt-1",
        "result": {"operation": "scanner.next"},
        "version": DAEMON_API_VERSION,
    }
    assert control_api.calls == [json.loads(message.payload)]
    assert connection.acknowledged == [message]

    worker.stop()


def test_worker_rejects_retained_commands_without_dispatch() -> None:
    stream = FakeEventStream()
    connection = FakeBrokerConnection()
    control_api = FakeControlApi()
    worker = make_worker(
        stream,
        lambda config, password: connection,
        config=DaemonMqttConfiguration(
            host="mqtt.example.test",
            commands_enabled=True,
        ),
        control_api=control_api,
    )

    worker.start()
    wait_until(lambda: bool(connection.subscriptions))
    message = command_message(
        "mqtt-retained",
        retain=True,
        message_id=18,
    )
    connection.deliver(message)
    wait_until(lambda: connection.acknowledged == [message])

    response = next(
        decode_json(item)
        for item in connection.publications
        if item.topic == "sdsctl/responses"
    )
    assert response["request_id"] == "mqtt-retained"
    assert response["ok"] is False
    assert response["error"]["code"] == "invalid_request"
    assert "Retained MQTT" in response["error"]["message"]
    assert control_api.calls == []

    worker.stop()


def test_worker_replays_cached_response_for_duplicate_request() -> None:
    stream = FakeEventStream()
    connection = FakeBrokerConnection()
    control_api = FakeControlApi()
    worker = make_worker(
        stream,
        lambda config, password: connection,
        config=DaemonMqttConfiguration(
            host="mqtt.example.test",
            commands_enabled=True,
        ),
        control_api=control_api,
    )

    worker.start()
    wait_until(lambda: bool(connection.subscriptions))

    first = command_message("mqtt-duplicate", message_id=20)
    duplicate = command_message(
        "mqtt-duplicate",
        duplicate=True,
        message_id=21,
    )
    connection.deliver(first)
    wait_until(lambda: len(connection.acknowledged) == 1)
    connection.deliver(duplicate)
    wait_until(lambda: len(connection.acknowledged) == 2)

    responses = [
        item.payload
        for item in connection.publications
        if item.topic == "sdsctl/responses"
    ]
    assert len(responses) == 2
    assert responses[0] == responses[1]
    assert len(control_api.calls) == 1

    worker.stop()


def test_worker_replays_cached_response_after_response_publish_failure() -> None:
    class FailFirstResponseConnection(FakeBrokerConnection):
        def __init__(self) -> None:
            super().__init__()
            self.failed_response_publication = False

        def publish(
            self,
            topic: str,
            payload: bytes,
            *,
            qos: int,
            retain: bool,
        ) -> None:
            if (
                topic == "sdsctl/responses"
                and not self.failed_response_publication
            ):
                self.failed_response_publication = True
                raise OSError("broker response publish failure")
            super().publish(
                topic,
                payload,
                qos=qos,
                retain=retain,
            )

    stream = FakeEventStream()
    first = FailFirstResponseConnection()
    second = FakeBrokerConnection()
    control_api = FakeControlApi()
    connections: list[FakeBrokerConnection] = [first, second]

    def factory(
        config: DaemonMqttConfiguration,
        password: str | None,
    ) -> FakeBrokerConnection:
        del config, password
        return connections.pop(0)

    worker = make_worker(
        stream,
        factory,
        config=DaemonMqttConfiguration(
            host="mqtt.example.test",
            commands_enabled=True,
            reconnect_policy=ReconnectPolicy(
                initial_delay=0.01,
                multiplier=1.0,
                max_delay=0.01,
                max_attempts=2,
            ),
        ),
        control_api=control_api,
    )

    worker.start()
    wait_until(lambda: first.subscriptions == [("sdsctl/commands", 1)])

    first_message = command_message(
        "mqtt-publish-retry",
        message_id=50,
    )
    first.deliver(first_message)

    wait_until(lambda: first.failed_response_publication)
    wait_until(lambda: worker.snapshot().failures == 1)
    wait_until(lambda: second.subscriptions == [("sdsctl/commands", 1)])

    duplicate = command_message(
        "mqtt-publish-retry",
        duplicate=True,
        message_id=51,
    )
    second.deliver(duplicate)
    wait_until(lambda: second.acknowledged == [duplicate])

    responses = [
        item
        for item in second.publications
        if item.topic == "sdsctl/responses"
    ]
    assert len(responses) == 1
    assert decode_json(responses[0]) == {
        "ok": True,
        "protocol": DAEMON_API_PROTOCOL,
        "request_id": "mqtt-publish-retry",
        "result": {"operation": "scanner.next"},
        "version": DAEMON_API_VERSION,
    }
    assert len(control_api.calls) == 1
    assert first.acknowledged == []
    assert first.closed

    worker.stop()
    assert second.closed


def test_worker_rejects_request_id_reuse_with_different_command() -> None:
    stream = FakeEventStream()
    connection = FakeBrokerConnection()
    control_api = FakeControlApi()
    worker = make_worker(
        stream,
        lambda config, password: connection,
        config=DaemonMqttConfiguration(
            host="mqtt.example.test",
            commands_enabled=True,
        ),
        control_api=control_api,
    )

    worker.start()
    wait_until(lambda: bool(connection.subscriptions))

    connection.deliver(command_message("mqtt-reuse", message_id=30))
    wait_until(lambda: len(connection.acknowledged) == 1)
    connection.deliver(
        command_message(
            "mqtt-reuse",
            operation="scanner.previous",
            message_id=31,
        )
    )
    wait_until(lambda: len(connection.acknowledged) == 2)

    responses = [
        decode_json(item)
        for item in connection.publications
        if item.topic == "sdsctl/responses"
    ]
    assert len(responses) == 2
    assert responses[0]["ok"] is True
    assert responses[1]["ok"] is False
    assert responses[1]["error"]["code"] == "invalid_request"
    assert "reused" in responses[1]["error"]["message"]
    assert len(control_api.calls) == 1

    worker.stop()


def test_worker_bounds_and_rejects_invalid_command_payloads() -> None:
    stream = FakeEventStream()
    connection = FakeBrokerConnection()
    control_api = FakeControlApi()
    worker = make_worker(
        stream,
        lambda config, password: connection,
        config=DaemonMqttConfiguration(
            host="mqtt.example.test",
            commands_enabled=True,
        ),
        control_api=control_api,
        max_command_bytes=16,
    )

    worker.start()
    wait_until(lambda: bool(connection.subscriptions))

    invalid = DaemonMqttBrokerMessage(
        topic="sdsctl/commands",
        payload=b"{not-json",
        qos=1,
        retain=False,
        duplicate=False,
        message_id=40,
    )
    oversized = DaemonMqttBrokerMessage(
        topic="sdsctl/commands",
        payload=b"x" * 17,
        qos=1,
        retain=False,
        duplicate=False,
        message_id=41,
    )
    connection.deliver(invalid)
    wait_until(lambda: len(connection.acknowledged) == 1)
    connection.deliver(oversized)
    wait_until(lambda: len(connection.acknowledged) == 2)

    responses = [
        decode_json(item)
        for item in connection.publications
        if item.topic == "sdsctl/responses"
    ]
    assert [item["error"]["code"] for item in responses] == [
        "invalid_request",
        "request_too_large",
    ]
    assert all(item["request_id"] is None for item in responses)
    assert control_api.calls == []

    worker.stop()


def test_worker_publishes_availability_and_authoritative_snapshot_topics() -> None:
    stream = FakeEventStream()
    connection = FakeBrokerConnection()
    worker = make_worker(stream, lambda config, password: connection)

    worker.start()
    wait_until(lambda: len(connection.publications) >= 7)

    topics = [publication.topic for publication in connection.publications]
    assert topics[:7] == [
        "sdsctl/availability",
        "sdsctl/state/daemon",
        "sdsctl/state/scanner/info",
        "sdsctl/state/scanner/connection",
        "sdsctl/state/radio",
        "sdsctl/state/audio",
        "sdsctl/state/recording",
    ]
    assert all(publication.qos == 1 for publication in connection.publications)
    assert all(publication.retain for publication in connection.publications[:7])
    assert connection.publications[0].payload == b"online"

    daemon = decode_json(connection.publications[1])
    scanner_info = decode_json(connection.publications[2])
    scanner_connection = decode_json(connection.publications[3])
    radio = decode_json(connection.publications[4])
    assert daemon["state"] == "running"
    assert "radio_state" not in daemon
    assert scanner_info == {
        "psi_active": True,
        "psi_interval_ms": 500,
        "scanner_endpoint": "192.0.2.25:50536",
        "scanner_firmware": "1.26.01",
        "scanner_model": "SDS200",
    }
    assert scanner_connection == {
        "scanner_connected": True,
        "scanner_endpoint": "192.0.2.25:50536",
    }
    assert radio["channel"] == "Primary"

    worker.stop()

    assert connection.publications[-1] == Published(
        "sdsctl/availability",
        b"offline",
        1,
        True,
    )
    assert connection.closed
    snapshot = worker.snapshot()
    assert snapshot.state == "stopped"
    assert snapshot.connected is False
    assert snapshot.successful_connections == 1
    assert snapshot.retained_publications >= 8


def test_availability_remains_retained_when_state_retention_is_disabled() -> None:
    stream = FakeEventStream()
    connection = FakeBrokerConnection()
    worker = make_worker(
        stream,
        lambda config, password: connection,
        configured_audio_outputs=lambda: pytest.fail(
            "Configured audio outputs belong to the Home Assistant opt-in."
        ),
        config=DaemonMqttConfiguration(
            host="mqtt.example.test",
            retain=False,
        ),
    )

    worker.start()
    wait_until(lambda: len(connection.publications) >= 7)

    assert connection.publications[0] == Published(
        "sdsctl/availability",
        b"online",
        1,
        True,
    )
    assert all(
        not publication.retain
        for publication in connection.publications[1:7]
    )

    worker.stop()

    assert connection.publications[-1] == Published(
        "sdsctl/availability",
        b"offline",
        1,
        True,
    )
    assert worker.snapshot().retained_publications == 2


def test_psi_activity_does_not_inherit_retained_scanner_info_in_nonretaining_mode() -> None:
    info_topic = "sdsctl/state/scanner/info"
    availability_topic = "sdsctl/availability"
    retained: dict[str, bytes] = {}

    for retain, activity in ((True, True), (False, False)):
        stream = FakeEventStream()
        stream.snapshot_payload["psi_active"] = activity
        broker = FakeBrokerConnection()
        worker = make_worker(
            stream,
            lambda config, password, broker=broker: broker,
            config=DaemonMqttConfiguration(
                host="mqtt.example.test",
                retain=retain,
                home_assistant=DaemonMqttHomeAssistantConfiguration(enabled=True),
            ),
        )
        worker.start()
        try:
            wait_until(lambda broker=broker: any(
                item.topic.startswith("homeassistant/device/") for item in broker.publications
            ))
            snapshot = [item for item in broker.publications if item.topic == info_topic]
            current = snapshot[-1]
            assert json.loads(current.payload)["psi_active"] is activity
            assert current.retain is retain
            for packet in snapshot:
                if packet.retain and packet.payload:
                    retained[packet.topic] = packet.payload
                elif packet.retain:
                    retained.pop(packet.topic, None)
            if retain:
                assert json.loads(retained[info_topic])["psi_active"] is True
            else:
                assert info_topic not in retained
                online = Published(availability_topic, b"online", 1, True)
                clear = Published(info_topic, b"", 1, True)
                assert snapshot == [clear, current]
                assert broker.publications.index(clear) < broker.publications.index(online)
        finally:
            worker.stop()


def test_worker_refreshes_configured_audio_outputs_before_online_and_after_commit() -> None:
    stream = FakeEventStream()
    first = FakeBrokerConnection()
    second = FakeBrokerConnection()
    connections = iter((first, second))
    disconnect = threading.Event()
    count: int | None = None
    topic = "sdsctl/state/configured_audio_outputs"
    online = Published("sdsctl/availability", b"online", 1, True)

    def check_first() -> None:
        if disconnect.is_set():
            raise OSError("synthetic disconnect")

    first.check = check_first  # type: ignore[method-assign]
    worker = make_worker(
        stream,
        lambda config, password: next(connections),
        configured_audio_outputs=lambda: count,
        config=DaemonMqttConfiguration(
            host="mqtt.example.test",
            home_assistant=DaemonMqttHomeAssistantConfiguration(enabled=True),
            reconnect_policy=ReconnectPolicy(
                initial_delay=0.01, multiplier=1.0, max_delay=0.01, max_attempts=2,
            ),
        ),
    )
    worker.start()
    try:
        wait_until(lambda: len(first.publications) >= 2)
        assert first.publications[:2] == [
            Published(topic, b'{"count":null}', 1, True),
            online,
        ]
        count = 2
        active = Published(topic, b'{"count":2}', 1, True)
        wait_until(lambda: active in first.publications)
        stream.publish(
            DaemonEventKind.DESTINATION_HEALTH,
            {"snapshot": {"subscriber_id": "synthetic-transient", "health": "healthy"}},
        )
        wait_until(lambda: any(item.topic == "sdsctl/events" for item in first.publications))
        assert [item for item in first.publications if item.topic == topic] == [
            Published(topic, b'{"count":null}', 1, True),
            active,
        ]
        count = 0
        disconnect.set()
        wait_until(lambda: len(second.publications) >= 2)
        assert second.publications[:2] == [
            Published(topic, b'{"count":0}', 1, True),
            online,
        ]
        count = None
        wait_until(lambda: Published(topic, b'{"count":null}', 1, True) in second.publications)
    finally:
        worker.stop()


def test_configured_audio_outputs_clear_previous_retention_in_nonretaining_mode() -> None:
    connection = FakeBrokerConnection()
    topic = "sdsctl/state/configured_audio_outputs"
    worker = make_worker(
        FakeEventStream(),
        lambda config, password: connection,
        configured_audio_outputs=lambda: 1,
        config=DaemonMqttConfiguration(
            host="mqtt.example.test",
            retain=False,
            home_assistant=DaemonMqttHomeAssistantConfiguration(enabled=True),
        ),
    )
    worker.start()
    try:
        wait_until(lambda: len(connection.publications) >= 4)
        assert connection.publications[:4] == [
            Published(topic, b"", 1, True),
            Published(topic, b'{"count":1}', 1, False),
            Published("sdsctl/state/scanner/info", b"", 1, True),
            Published("sdsctl/availability", b"online", 1, True),
        ]
    finally:
        worker.stop()

    assert connection.publications[-1] == Published(
        "sdsctl/availability",
        b"offline",
        1,
        True,
    )
    assert worker.snapshot().retained_publications == 4


def test_worker_publishes_semantic_changes_but_skips_packet_rate_psi() -> None:
    stream = FakeEventStream()
    connection = FakeBrokerConnection()
    worker = make_worker(stream, lambda config, password: connection)
    worker.start()
    wait_until(lambda: len(connection.publications) >= 7)
    baseline = len(connection.publications)

    stream.publish(
        DaemonEventKind.PSI_STATE,
        {
            "command": "PSI",
            "received_at": "2026-08-08T20:00:00+00:00",
            "state": {"channel": "Primary"},
        },
    )
    stream.publish(
        DaemonEventKind.RADIO_STATE,
        {
            "fields": ["channel"],
            "previous": {"channel": "Primary"},
            "current": {"channel": "Secondary", "signal": 5},
        },
    )

    wait_until(lambda: worker.snapshot().psi_events_skipped == 1)
    wait_until(lambda: len(connection.publications) >= baseline + 2)

    new = connection.publications[baseline:]
    assert [item.topic for item in new] == [
        "sdsctl/state/radio",
        "sdsctl/events",
    ]
    assert decode_json(new[0]) == {
        "channel": "Secondary",
        "signal": 5,
    }
    event = decode_json(new[1])
    assert event["kind"] == "radio.state"
    assert new[0].retain is True
    assert new[1].retain is False
    assert worker.snapshot().event_publications == 1

    worker.stop()


def test_weather_mode_uses_last_reported_radio_state_and_connection_topics() -> None:
    fixtures = Path(__file__).parent / "fixtures" / "scanner_info"
    parser = ScannerInfoParser()
    weather = asdict(snapshot_from_scanner_info(parser.parse(
        "PSI", (fixtures / "synthetic-weather.xml").read_text(encoding="utf-8")
    )))
    unknown = asdict(snapshot_from_scanner_info(parser.parse(
        "PSI", (fixtures / "synthetic-unknown.xml").read_text(encoding="utf-8")
    )))
    stream = FakeEventStream()
    stream.snapshot_payload["radio_state"] = weather
    connection = FakeBrokerConnection()
    worker = make_worker(stream, lambda config, password: connection)
    radio_topic = "sdsctl/state/radio"
    connection_topic = "sdsctl/state/scanner/connection"

    def retained(topic: str) -> list[Published]:
        return [item for item in connection.publications if item.topic == topic and item.retain]

    worker.start()
    try:
        wait_until(lambda: bool(retained(radio_topic)))
        first_radio = retained(radio_topic)[0]
        assert decode_json(first_radio)["screen_kind"] == "weather"
        assert decode_json(first_radio)["weather_mode"] == "Monitor Weather"

        for expected_count, connected in enumerate((False, True), start=2):
            stream.publish(DaemonEventKind.SCANNER_CONNECTION, {"connected": connected})
            wait_until(lambda count=expected_count: len(retained(connection_topic)) == count)
            assert decode_json(retained(connection_topic)[-1])["scanner_connected"] is connected
            assert retained(radio_topic) == [first_radio]

        stream.publish(DaemonEventKind.RADIO_STATE, {
            "fields": ["screen_kind", "weather_mode"],
            "previous": weather,
            "current": unknown,
        })
        wait_until(lambda: len(retained(radio_topic)) == 2)
        reset = decode_json(retained(radio_topic)[-1])
        assert reset["screen_kind"] == "unknown"
        assert reset["weather_mode"] is None
    finally:
        worker.stop()


def test_close_call_screen_follows_ordered_scanner_reports_and_connection() -> None:
    fixtures = Path(__file__).parent / "fixtures" / "scanner_info"
    searching = (fixtures / "synthetic-close-call-searching.xml").read_text(encoding="utf-8")
    frequency = (fixtures / "synthetic-close-call-hold.xml").read_text(encoding="utf-8")
    hits = (fixtures / "synthetic-close-call-hits.xml").read_text(encoding="utf-8")
    scans = (fixtures / "synthetic-scan.xml").read_text(encoding="utf-8")
    parser = ScannerInfoParser()
    state = RadioState()
    state.update(parser.parse("GSI", searching))
    stream = FakeEventStream()
    stream.snapshot_payload["radio_state"] = asdict(state.snapshot)
    connection = FakeBrokerConnection()
    worker = make_worker(stream, lambda config, password: connection)
    radio_topic = "sdsctl/state/radio"
    connection_topic = "sdsctl/state/scanner/connection"

    def retained(topic: str) -> list[Published]:
        return [item for item in connection.publications if item.topic == topic and item.retain]

    worker.start()
    try:
        wait_until(lambda: bool(retained(radio_topic)))
        first_radio = retained(radio_topic)[0]
        assert decode_json(first_radio)["mode"] == "Close Call Only"
        assert decode_json(first_radio)["screen"] == "cc_searching"

        for expected_count, connected in enumerate((False, True), start=2):
            stream.publish(DaemonEventKind.SCANNER_CONNECTION, {"connected": connected})
            wait_until(lambda count=expected_count: len(retained(connection_topic)) == count)
            assert decode_json(retained(connection_topic)[-1])["scanner_connected"] is connected
            assert retained(radio_topic) == [first_radio]

        reports = (
            (frequency, "Close Call Only", "close_call"),
            (frequency.replace('Mode="Close Call Only"', 'Mode="Menu"'), "Menu", "close_call"),
            (hits, "Close Call", "cchits_with_scan"),
            (searching.replace(' V_Screen="cc_searching"', ""), "Close Call Only", None),
            (scans, "Trunk Scan", "trunk_scan"),
        )
        for expected_count, (xml, mode, screen) in enumerate(reports, start=2):
            change = state.update(parser.parse("PSI", xml))
            assert change is not None
            stream.publish(DaemonEventKind.RADIO_STATE, {
                "fields": sorted(change.fields),
                "previous": asdict(change.previous),
                "current": asdict(change.current),
            })
            wait_until(lambda count=expected_count: len(retained(radio_topic)) == count)
            payload = decode_json(retained(radio_topic)[-1])
            assert payload == asdict(change.current)
            assert payload["mode"] == mode
            assert payload["screen"] == screen
    finally:
        worker.stop()


def test_scanner_mute_retains_literal_updates_and_clears_missing_values() -> None:
    fixtures = Path(__file__).parent / "fixtures" / "scanner_info"
    scan_xml = (fixtures / "synthetic-scan.xml").read_text(encoding="utf-8")
    parser = ScannerInfoParser()
    initial = asdict(snapshot_from_scanner_info(parser.parse("GSI", scan_xml)))
    stream = FakeEventStream()
    stream.snapshot_payload["radio_state"] = initial
    connection = FakeBrokerConnection()
    worker = make_worker(stream, lambda config, password: connection)
    radio_topic = "sdsctl/state/radio"
    connection_topic = "sdsctl/state/scanner/connection"

    def retained(topic: str) -> list[Published]:
        return [item for item in connection.publications if item.topic == topic and item.retain]

    worker.start()
    try:
        wait_until(lambda: bool(retained(radio_topic)))
        first = retained(radio_topic)[0]
        assert decode_json(first)["mute"] == "Unmute"
        for expected_count, connected in enumerate((False, True), start=2):
            stream.publish(DaemonEventKind.SCANNER_CONNECTION, {"connected": connected})
            wait_until(lambda count=expected_count: len(retained(connection_topic)) == count)
            assert decode_json(retained(connection_topic)[-1])["scanner_connected"] is connected
            assert retained(radio_topic) == [first]

        previous = initial
        for expected_count, token in enumerate(("Mute", "future", None), start=2):
            attribute = f' Mute="{token}"' if token is not None else ""
            xml = scan_xml.replace(' Mute="Unmute"', attribute)
            current = asdict(snapshot_from_scanner_info(parser.parse("PSI", xml)))
            stream.publish(DaemonEventKind.RADIO_STATE, {
                "fields": ["mute"], "previous": previous, "current": current,
            })
            wait_until(lambda count=expected_count: len(retained(radio_topic)) == count)
            assert decode_json(retained(radio_topic)[-1])["mute"] == token
            previous = current
    finally:
        worker.stop()


def test_scanner_volume_retains_confirmed_zero_and_clears_missing_values() -> None:
    fixtures = Path(__file__).parent / "fixtures" / "scanner_info"
    scan_xml = (fixtures / "synthetic-scan.xml").read_text(encoding="utf-8")
    parser = ScannerInfoParser()
    radio = RadioState()
    radio.update(parser.parse("GSI", scan_xml))
    stream = FakeEventStream()
    stream.snapshot_payload["radio_state"] = asdict(radio.snapshot)
    connection = FakeBrokerConnection()
    worker = make_worker(stream, lambda config, password: connection)
    radio_topic = "sdsctl/state/radio"
    connection_topic = "sdsctl/state/scanner/connection"

    def retained(topic: str) -> list[Published]:
        return [item for item in connection.publications if item.topic == topic and item.retain]

    worker.start()
    try:
        wait_until(lambda: bool(retained(radio_topic)))
        assert decode_json(retained(radio_topic)[0])["volume"] == 8
        confirmed = radio.update_level("volume", 0)
        assert confirmed is not None
        stream.publish(DaemonEventKind.RADIO_STATE, {
            "fields": sorted(confirmed.fields),
            "previous": asdict(confirmed.previous), "current": asdict(confirmed.current),
        })
        wait_until(lambda: len(retained(radio_topic)) == 2)
        assert decode_json(retained(radio_topic)[-1])["volume"] == 0

        for expected_count, connected in enumerate((False, True), start=2):
            stream.publish(DaemonEventKind.SCANNER_CONNECTION, {"connected": connected})
            wait_until(lambda count=expected_count: len(retained(connection_topic)) == count)
            assert decode_json(retained(connection_topic)[-1])["scanner_connected"] is connected
            assert len(retained(radio_topic)) == 2

        missing = radio.update(parser.parse("PSI", scan_xml.replace(' VOL="8"', "")))
        assert missing is not None
        stream.publish(DaemonEventKind.RADIO_STATE, {
            "fields": sorted(missing.fields),
            "previous": asdict(missing.previous), "current": asdict(missing.current),
        })
        wait_until(lambda: len(retained(radio_topic)) == 3)
        assert decode_json(retained(radio_topic)[-1])["volume"] is None
    finally:
        worker.stop()


class PsiWorkerTransport(FakeTransport):
    supplies_psi = False

    def confirm_psi(self) -> None:
        self.feed_line("PSI,<XML>,")
        self.feed_line('<ScannerInfo><ConvFrequency Name="Fixture channel"/></ScannerInfo>')

    def write_command(self, command: str) -> None:
        super().write_command(command)
        if command == "MDL":
            self.feed_line("MDL,SDS200")
        elif command == "VER":
            self.feed_line("VER,Version 1.26.01")
        elif command == "PSI,500":
            if self.supplies_psi:
                self.confirm_psi()
        else:
            assert command == "PSI,0", command


def make_psi_worker_runtime(
    clock: Callable[[], float],
) -> tuple[DaemonRuntime, SDSScanner, PsiWorkerTransport]:
    transport = PsiWorkerTransport()
    scanner = SDSScanner.from_transport(transport, expected_model="SDS200")
    router = PcmSinkRouter()
    audio = AudioFanoutSession(AudioStream(FakeAudioTransport()), (router,))
    runtime = DaemonRuntime(
        scanner, audio, router,
        allow_degraded_psi_startup=True, psi_timeout=0.05, clock=clock,
    )
    return runtime, scanner, transport


SCANNER_INFO_TOPIC = "sdsctl/state/scanner/info"


def scanner_info_publications(broker: FakeBrokerConnection) -> list[Published]:
    return [
        item for item in broker.publications
        if item.topic == SCANNER_INFO_TOPIC and item.payload
    ]


def psi_values(broker: FakeBrokerConnection) -> list[bool]:
    return [decode_json(item)["psi_active"] for item in scanner_info_publications(broker)]


def psi_discovery_publications(broker: FakeBrokerConnection) -> list[Published]:
    return [
        item for item in broker.publications
        if item.topic.startswith("homeassistant/device/") and item.topic.endswith("/config")
    ]


@pytest.mark.parametrize("retain", [True, False])
def test_mqtt_scanner_info_tracks_psi_without_forwarding_duplicate_frames(
    retain: bool, monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = [0.0]
    runtime, scanner, transport = make_psi_worker_runtime(lambda: clock[0])

    def recover_with_synchronous_psi() -> None:
        transport.supplies_psi = True
        # FakeTransport receives the full reply inside write_command. Keep its
        # simulated command time fixed here and use real deadlines for no reply.
        with monkeypatch.context() as command_clock:
            command_clock.setattr("sds200.radio.monotonic", lambda: clock[0])
            runtime.poll()
        assert scanner.psi_active

    runtime.start()
    stream = DaemonEventStream(runtime)
    broker = FakeBrokerConnection()
    worker = DaemonMqttWorker(
        DaemonMqttConfiguration(
            host="mqtt.example.test", retain=retain,
            home_assistant=DaemonMqttHomeAssistantConfiguration(enabled=True),
        ),
        stream, lambda *_: broker, environ={}, event_poll_interval=0.01,
    )
    try:
        historical = runtime.snapshot().as_dict()
        audit = stream.subscribe()
        audit_cursor = audit.get(timeout=0).sequence
        worker.start()
        wait_until(lambda: psi_values(broker) == [False])
        wait_until(lambda: len(psi_discovery_publications(broker)) == 1)
        publication = psi_discovery_publications(broker)[0]
        sensor = decode_json(publication)["components"]["psi_active"]
        assert not publication.retain
        assert not sensor["enabled_by_default"]
        assert sensor["state_topic"] == SCANNER_INFO_TOPIC
        assert [item["topic"] for item in sensor["availability"]] == [
            "sdsctl/availability",
            "sdsctl/state/scanner/connection",
            SCANNER_INFO_TOPIC,
        ]
        initial = decode_json(scanner_info_publications(broker)[0])
        assert set(initial) == {
            "scanner_endpoint", "scanner_model", "scanner_firmware",
            "psi_interval_ms", "psi_active",
        }

        clock[0] = 11.0
        recover_with_synchronous_psi()
        wait_until(lambda: psi_values(broker) == [False, True])
        for _ in range(4):
            transport.confirm_psi()
        wait_until(lambda: worker.snapshot().psi_events_skipped == 5)
        assert psi_values(broker) == [False, True]

        stream._publish(DaemonEventKind.DAEMON_TRANSITION, {"snapshot": historical})
        wait_until(lambda: worker.snapshot().event_publications == 2)
        assert psi_values(broker) == [False, True]

        metadata_only = {**historical, "scanner_firmware": "fixture updated firmware"}
        stream._publish(DaemonEventKind.DAEMON_TRANSITION, {"snapshot": metadata_only})
        wait_until(lambda: len(scanner_info_publications(broker)) == 3)
        assert decode_json(scanner_info_publications(broker)[2]) == {
            **initial, "scanner_firmware": "fixture updated firmware", "psi_active": True,
        }
        assert psi_values(broker) == [False, True, True]

        old_cursor = stream.sequence
        clock[0] = 100.0
        transport.supplies_psi = False
        before_timeout = len(transport.writes)
        runtime.poll()
        assert scanner.connected and not scanner.psi_active
        assert transport.writes[before_timeout:] == ["PSI,0", "PSI,500", "PSI,0"]
        assert stream.sequence == old_cursor
        wait_until(lambda: psi_values(broker) == [False, True, True, False])

        clock[0] = 170.0
        recover_with_synchronous_psi()
        wait_until(lambda: psi_values(broker) == [False, True, True, False, True])
        transport.set_connected(False)
        wait_until(lambda: psi_values(broker) == [False, True, True, False, True, False])
        assert all(
            item.retain is retain and item.qos == worker.config.qos
            for item in scanner_info_publications(broker)
        )
        public_events = [audit.get(timeout=0) for _ in range(stream.sequence - audit_cursor)]
        broker_events = [item for item in broker.publications if item.topic == "sdsctl/events"]
        assert [decode_json(item)["kind"] for item in broker_events] == [
            "radio.state", "daemon.transition", "daemon.transition", "scanner.connection",
        ]
        assert [item.payload for item in broker_events] == [
            event.to_json_line().rstrip(b"\n") for event in public_events
            if event.kind != DaemonEventKind.PSI_STATE
        ]
        assert psi_discovery_publications(broker) == [publication]
        assert worker.snapshot().failures == 0
    finally:
        worker.stop()
        stream.close()
        runtime.stop()
    assert broker.publications[-1] == Published("sdsctl/availability", b"offline", 1, True)
    assert broker.closed and not worker.running


def test_mqtt_psi_publish_failure_reconnects_with_a_fresh_snapshot() -> None:
    runtime, scanner, transport = make_psi_worker_runtime(lambda: 0.0)
    transport.supplies_psi = True
    runtime.start()
    stream = DaemonEventStream(runtime)

    class RejectInactivePublication(FakeBrokerConnection):
        def publish(self, topic: str, payload: bytes, *, qos: int, retain: bool) -> None:
            if topic == SCANNER_INFO_TOPIC and not json.loads(payload)["psi_active"]:
                raise OSError("synthetic publish failure")
            super().publish(topic, payload, qos=qos, retain=retain)

    initial = RejectInactivePublication()
    reconnected = FakeBrokerConnection()
    brokers = iter((initial, reconnected))
    worker = DaemonMqttWorker(
        DaemonMqttConfiguration(
            host="mqtt.example.test",
            home_assistant=DaemonMqttHomeAssistantConfiguration(enabled=True),
            reconnect_policy=ReconnectPolicy(
                initial_delay=0.01, multiplier=1.0, max_delay=0.01, max_attempts=2,
            ),
        ),
        stream, lambda *_: next(brokers), environ={}, event_poll_interval=0.01,
    )
    try:
        worker.start()
        wait_until(lambda: psi_values(initial) == [True])
        wait_until(lambda: len(psi_discovery_publications(initial)) == 1)
        scanner.stop_scanner_info_push()
        wait_until(lambda: psi_values(reconnected) == [False])
        wait_until(lambda: len(psi_discovery_publications(reconnected)) == 1)
        assert psi_discovery_publications(initial) == psi_discovery_publications(reconnected)
        discovery = decode_json(psi_discovery_publications(reconnected)[0])
        assert discovery["components"]["psi_active"]["state_topic"] == SCANNER_INFO_TOPIC
        assert initial.closed and psi_values(initial) == [True]
        assert worker.snapshot().successful_connections == 2
        assert worker.snapshot().failures == 1
        availability = next(
            item for item in reconnected.publications if item.topic == "sdsctl/availability"
        )
        assert availability == Published("sdsctl/availability", b"online", 1, True)
    finally:
        worker.stop()
        stream.close()
        runtime.stop()
    assert reconnected.closed and not worker.running


def test_mqtt_psi_resynchronizes_a_sequence_gap_before_publishing_state() -> None:
    runtime, scanner, transport = make_psi_worker_runtime(lambda: 0.0)
    runtime.start()
    stream = DaemonEventStream(runtime, queue_capacity=2)
    pause, paused, release = (threading.Event() for _ in range(3))

    class PausedBroker(FakeBrokerConnection):
        def check(self) -> None:
            if pause.is_set():
                paused.set()
                assert release.wait(timeout=2)

    broker = PausedBroker()
    worker = DaemonMqttWorker(
        DaemonMqttConfiguration(host="mqtt.example.test"), stream,
        lambda *_: broker, environ={}, event_poll_interval=0.01,
    )
    try:
        worker.start()
        wait_until(lambda: psi_values(broker) == [False])
        pause.set()
        try:
            assert paused.wait(timeout=2)
            # Confirm without changing the daemon lifecycle, then overflow the
            # existing queue with PSI updates before the worker reads again.
            transport.supplies_psi = True
            scanner.start_scanner_info_push(timeout=1)
            for _ in range(4):
                transport.confirm_psi()
        finally:
            release.set()

        wait_until(lambda: worker.snapshot().resynchronizations == 1)
        wait_until(lambda: psi_values(broker) == [False, True])
        assert sum(item.topic == "sdsctl/state/daemon" for item in broker.publications) == 2
        assert [
            item.topic for item in broker.publications
            if item.topic == "sdsctl/events"
        ] == []
    finally:
        worker.stop()
        stream.close()
        runtime.stop()


def test_mqtt_psi_shutdown_wakes_the_existing_event_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime, _scanner, transport = make_psi_worker_runtime(lambda: 0.0)
    transport.supplies_psi = True
    runtime.start()
    parked = threading.Event()

    class ObservedEventStream(DaemonEventStream):
        def _subscribe_with_psi_activity(self):
            subscription, activity = super()._subscribe_with_psi_activity()
            wait = subscription._condition.wait

            def mark_wait(timeout: float | None = None) -> bool:
                parked.set()
                return wait(timeout)

            monkeypatch.setattr(subscription._condition, "wait", mark_wait)
            return subscription, activity

    stream = ObservedEventStream(runtime)
    broker = FakeBrokerConnection()
    worker = DaemonMqttWorker(
        DaemonMqttConfiguration(host="mqtt.example.test"), stream,
        lambda *_: broker, environ={}, event_poll_interval=2.0, stop_timeout=0.5,
    )
    try:
        worker.start()
        assert parked.wait(timeout=2)
        assert psi_values(broker) == [True]
    finally:
        worker.stop()
        stream.close()
        runtime.stop()
    assert broker.closed and not broker.interrupted and not worker.running
    assert broker.publications[-1] == Published("sdsctl/availability", b"offline", 1, True)


def test_scanner_connection_updates_do_not_replace_scanner_info_state() -> None:
    stream = FakeEventStream()
    connection = FakeBrokerConnection()
    worker = make_worker(stream, lambda config, password: connection)
    worker.start()
    wait_until(lambda: len(connection.publications) >= 7)
    baseline = len(connection.publications)

    stream.publish(
        DaemonEventKind.SCANNER_CONNECTION,
        {
            "endpoint": "192.0.2.25:50536",
            "connected": False,
        },
    )

    wait_until(lambda: len(connection.publications) >= baseline + 2)
    new = connection.publications[baseline:]
    assert [item.topic for item in new] == [
        "sdsctl/state/scanner/connection",
        "sdsctl/events",
    ]
    assert decode_json(new[0]) == {
        "scanner_connected": False,
        "scanner_endpoint": "192.0.2.25:50536",
    }
    assert all(
        item.topic != "sdsctl/state/scanner/info"
        for item in new
    )

    worker.stop()


def test_destination_health_uses_stable_encoded_per_destination_topic() -> None:
    stream = FakeEventStream()
    connection = FakeBrokerConnection()
    worker = make_worker(stream, lambda config, password: connection)
    worker.start()
    wait_until(lambda: len(connection.publications) >= 7)
    baseline = len(connection.publications)

    stream.publish(
        DaemonEventKind.DESTINATION_HEALTH,
        {
            "sequence": 1,
            "snapshot": {
                "subscriber_id": "feed/a+b",
                "name": "County Feed",
                "state": "running",
                "health": "healthy",
                "attached": True,
            },
        },
    )

    wait_until(lambda: len(connection.publications) >= baseline + 2)
    new = connection.publications[baseline:]
    assert [item.topic for item in new] == [
        "sdsctl/state/destinations/feed%2Fa%2Bb",
        "sdsctl/events",
    ]
    assert decode_json(new[0])["health"] == "healthy"
    assert new[0].retain is True

    worker.stop()


def test_worker_detects_broker_health_failure_without_semantic_event() -> None:
    stream = FakeEventStream()
    first = FakeBrokerConnection()
    second = FakeBrokerConnection()
    calls = 0

    def first_check() -> None:
        nonlocal calls
        calls += 1
        if calls >= 3:
            raise OSError("broker disconnected")

    first.check = first_check  # type: ignore[method-assign]
    connections = [first, second]

    def factory(
        config: DaemonMqttConfiguration,
        password: str | None,
    ) -> FakeBrokerConnection:
        del config, password
        return connections.pop(0)

    worker = make_worker(
        stream,
        factory,
        config=DaemonMqttConfiguration(
            host="mqtt.example.test",
            reconnect_policy=ReconnectPolicy(
                initial_delay=0.01,
                multiplier=1.0,
                max_delay=0.01,
                max_attempts=2,
            ),
        ),
    )
    worker.start()

    wait_until(lambda: worker.snapshot().successful_connections == 2)
    wait_until(lambda: len(second.publications) >= 7)

    snapshot = worker.snapshot()
    assert snapshot.connection_attempts == 2
    assert snapshot.failures == 1
    assert first.closed
    worker.stop()


def test_worker_reconnects_with_fresh_snapshot_after_broker_failure() -> None:
    stream = FakeEventStream()
    first = FakeBrokerConnection(connect_error=OSError("broker unavailable"))
    second = FakeBrokerConnection()
    connections = [first, second]

    def factory(
        config: DaemonMqttConfiguration,
        password: str | None,
    ) -> FakeBrokerConnection:
        del config, password
        return connections.pop(0)

    worker = make_worker(
        stream,
        factory,
        config=DaemonMqttConfiguration(
            host="mqtt.example.test",
            reconnect_policy=ReconnectPolicy(
                initial_delay=0.01,
                multiplier=1.0,
                max_delay=0.01,
                max_attempts=2,
            ),
        ),
    )
    worker.start()

    wait_until(lambda: worker.snapshot().successful_connections == 1)
    wait_until(lambda: len(second.publications) >= 7)

    snapshot = worker.snapshot()
    assert snapshot.connection_attempts == 2
    assert snapshot.failures == 1
    assert snapshot.retry_attempt == 0
    assert second.publications[1].topic == "sdsctl/state/daemon"

    worker.stop()
    assert first.closed
    assert second.closed


def test_worker_resynchronizes_sequence_gap_with_authoritative_snapshot() -> None:
    stream = FakeEventStream()
    connection = FakeBrokerConnection()
    worker = make_worker(stream, lambda config, password: connection)
    worker.start()
    wait_until(lambda: len(connection.publications) >= 7)

    # Fill the bounded worker subscription quickly enough to force a gap.
    for index in range(40):
        stream.publish(
            DaemonEventKind.RADIO_STATE,
            {
                "fields": ["channel"],
                "previous": {"channel": str(index)},
                "current": {"channel": str(index + 1)},
            },
        )

    wait_until(lambda: worker.snapshot().resynchronizations >= 1)
    wait_until(
        lambda: sum(
            item.topic == "sdsctl/state/daemon"
            for item in connection.publications
        )
        >= 2
    )

    worker.stop()


def test_initial_publish_failures_exhaust_bounded_retries() -> None:
    stream = FakeEventStream()
    connections: list[FakeBrokerConnection] = []

    def factory(
        config: DaemonMqttConfiguration,
        password: str | None,
    ) -> FakeBrokerConnection:
        del config, password
        connection = FakeBrokerConnection(publish_error_after=0)
        connections.append(connection)
        return connection

    worker = make_worker(
        stream,
        factory,
        config=DaemonMqttConfiguration(
            host="mqtt.example.test",
            reconnect_policy=ReconnectPolicy(
                initial_delay=0.01,
                multiplier=1.0,
                max_delay=0.01,
                max_attempts=1,
            ),
        ),
    )
    worker.start()
    wait_until(lambda: worker.snapshot().state == "failed")

    snapshot = worker.snapshot()
    assert snapshot.connection_attempts == 2
    assert snapshot.successful_connections == 2
    assert snapshot.failures == 2
    assert snapshot.retry_attempt == 2
    assert len(connections) == 2
    assert all(connection.closed for connection in connections)

    worker.stop()


def test_local_session_failure_publishes_offline_before_retry_close() -> None:
    class FailingEventStream(FakeEventStream):
        def subscribe(self):
            raise RuntimeError("local event subscription failure")

    stream = FailingEventStream()
    connections: list[FakeBrokerConnection] = []

    def factory(
        config: DaemonMqttConfiguration,
        password: str | None,
    ) -> FakeBrokerConnection:
        del config, password
        connection = FakeBrokerConnection()
        connections.append(connection)
        return connection

    worker = make_worker(
        stream,
        factory,
        config=DaemonMqttConfiguration(
            host="mqtt.example.test",
            reconnect_policy=ReconnectPolicy(
                initial_delay=0.01,
                multiplier=1.0,
                max_delay=0.01,
                max_attempts=1,
            ),
        ),
    )
    worker.start()
    wait_until(lambda: worker.snapshot().state == "failed")

    assert len(connections) == 2
    for connection in connections:
        assert connection.publications == [
            Published(
                "sdsctl/availability",
                b"online",
                1,
                True,
            ),
            Published(
                "sdsctl/availability",
                b"offline",
                1,
                True,
            ),
        ]
        assert connection.closed

    snapshot = worker.snapshot()
    assert snapshot.failures == 2
    assert snapshot.retained_publications == 4
    worker.stop()


def test_worker_redacts_resolved_password_from_failure_diagnostics() -> None:
    stream = FakeEventStream()
    secret = "resolved-production-password"

    def factory(
        config: DaemonMqttConfiguration,
        password: str | None,
    ) -> FakeBrokerConnection:
        del config
        assert password == secret
        return FakeBrokerConnection(
            connect_error=RuntimeError(f"bad password {secret}")
        )

    worker = make_worker(
        stream,
        factory,
        config=DaemonMqttConfiguration(
            host="mqtt.example.test",
            username="scanner",
            password_environment_variable="SDSCTL_MQTT_PASSWORD",
            reconnect_policy=ReconnectPolicy(
                initial_delay=0.01,
                multiplier=1.0,
                max_delay=0.01,
                max_attempts=1,
            ),
        ),
        environ={"SDSCTL_MQTT_PASSWORD": secret},
    )
    worker.start()
    wait_until(lambda: worker.snapshot().state == "failed")

    snapshot = worker.snapshot()
    assert snapshot.failures == 2
    assert snapshot.last_error is not None
    assert secret not in snapshot.last_error
    assert "<redacted>" in snapshot.last_error

    worker.stop()


def test_worker_missing_password_reference_fails_without_factory_call() -> None:
    stream = FakeEventStream()
    calls = 0

    def factory(
        config: DaemonMqttConfiguration,
        password: str | None,
    ) -> FakeBrokerConnection:
        nonlocal calls
        del config, password
        calls += 1
        return FakeBrokerConnection()

    worker = make_worker(
        stream,
        factory,
        config=DaemonMqttConfiguration(
            host="mqtt.example.test",
            username="scanner",
            password_environment_variable="SDSCTL_MQTT_PASSWORD",
            reconnect_policy=ReconnectPolicy(
                initial_delay=0.01,
                multiplier=1.0,
                max_delay=0.01,
                max_attempts=1,
            ),
        ),
        environ={},
    )
    worker.start()
    wait_until(lambda: worker.snapshot().state == "failed")

    snapshot = worker.snapshot()
    assert calls == 0
    assert snapshot.connection_attempts == 0
    assert snapshot.failures == 2
    assert "SDSCTL_MQTT_PASSWORD" in (snapshot.last_error or "")

    worker.stop()


def test_worker_stop_interrupts_long_connect_after_grace_period() -> None:
    stream = FakeEventStream()
    entered = threading.Event()
    release = threading.Event()

    class BlockingConnection(FakeBrokerConnection):
        def connect(self) -> None:
            entered.set()
            release.wait()

        def interrupt(self) -> None:
            super().interrupt()
            release.set()

    connection = BlockingConnection()
    worker = DaemonMqttWorker(
        DaemonMqttConfiguration(host="mqtt.example.test"),
        stream,
        lambda config, password: connection,
        event_poll_interval=0.01,
        stop_timeout=0.1,
    )
    worker.start()
    assert entered.wait(timeout=1.0)

    worker.stop()

    assert connection.interrupted
    assert connection.closed
    assert worker.snapshot().state == "stopped"


def test_worker_snapshot_is_json_compatible_and_uses_aware_times() -> None:
    stream = FakeEventStream()
    connection = FakeBrokerConnection()
    initial = datetime(2026, 8, 8, 20, 0, tzinfo=UTC)
    values = iter(
        initial + timedelta(milliseconds=index)
        for index in range(100)
    )
    worker = make_worker(
        stream,
        lambda config, password: connection,
        now=lambda: next(values),
    )
    worker.start()
    wait_until(lambda: worker.snapshot().successful_connections == 1)

    payload = worker.snapshot().as_dict()
    json.dumps(payload)
    assert payload["host"] == "mqtt.example.test"
    assert payload["state"] == "connected"
    assert str(payload["state_changed_at"]).endswith("+00:00")

    worker.stop()


def test_worker_rejects_invalid_construction_and_is_one_shot() -> None:
    stream = FakeEventStream()
    connection = FakeBrokerConnection()

    with pytest.raises(ValueError, match="poll interval.*finite"):
        DaemonMqttWorker(
            DaemonMqttConfiguration(host="mqtt.example.test"),
            stream,
            lambda config, password: connection,
            event_poll_interval=0,
        )
    with pytest.raises(TypeError, match="poll interval.*number"):
        DaemonMqttWorker(
            DaemonMqttConfiguration(host="mqtt.example.test"),
            stream,
            lambda config, password: connection,
            event_poll_interval=True,  # type: ignore[arg-type]
        )
    with pytest.raises(ValueError, match="stop timeout.*finite"):
        DaemonMqttWorker(
            DaemonMqttConfiguration(host="mqtt.example.test"),
            stream,
            lambda config, password: connection,
            stop_timeout=float("inf"),
        )

    worker = make_worker(stream, lambda config, password: connection)
    worker.start()
    worker.start()
    wait_until(lambda: worker.snapshot().successful_connections == 1)
    worker.stop()

    with pytest.raises(RuntimeError, match="only be started once"):
        worker.start()

def test_worker_publishes_discovery_and_republishes_on_home_assistant_birth() -> None:
    stream = FakeEventStream()
    connection = FakeBrokerConnection()
    worker = make_worker(
        stream,
        lambda config, password: connection,
        config=DaemonMqttConfiguration(
            host="mqtt.example.test",
            home_assistant=DaemonMqttHomeAssistantConfiguration(
                enabled=True,
            ),
        ),
    )

    worker.start()
    wait_until(
        lambda: connection.subscriptions == [("homeassistant/status", 0)]
    )
    wait_until(
        lambda: sum(
            item.topic.startswith("homeassistant/device/sds200_")
            and item.topic.endswith("/config")
            for item in connection.publications
        )
        == 1
    )
    first = next(
        item
        for item in connection.publications
        if item.topic.startswith("homeassistant/device/sds200_")
        and item.topic.endswith("/config")
    )
    assert first.qos == 1
    assert first.retain is False
    payload = decode_json(first)
    assert payload["availability"] == [
        {"topic": "sdsctl/availability"}
    ]
    assert "availability_topic" not in payload
    assert payload["availability_mode"] == "all"
    assert payload["components"]["channel"]["state_topic"] == (
        "sdsctl/state/radio"
    )

    birth = DaemonMqttBrokerMessage(
        topic="homeassistant/status",
        payload=b"online",
        qos=0,
        retain=False,
        duplicate=False,
        message_id=60,
    )
    connection.deliver(birth)
    wait_until(
        lambda: sum(
            item.topic == first.topic
            for item in connection.publications
        )
        == 2
    )
    assert connection.acknowledged == []

    worker.stop()


def test_worker_ignores_non_birth_home_assistant_status_payload() -> None:
    stream = FakeEventStream()
    connection = FakeBrokerConnection()
    worker = make_worker(
        stream,
        lambda config, password: connection,
        config=DaemonMqttConfiguration(
            host="mqtt.example.test",
            home_assistant=DaemonMqttHomeAssistantConfiguration(
                enabled=True,
            ),
        ),
    )

    worker.start()
    wait_until(lambda: bool(connection.subscriptions))
    wait_until(
        lambda: any(
            item.topic.startswith("homeassistant/device/sds200_")
            and item.topic.endswith("/config")
            for item in connection.publications
        )
    )
    discovery_topic = next(
        item.topic
        for item in connection.publications
        if item.topic.startswith("homeassistant/device/sds200_")
        and item.topic.endswith("/config")
    )
    baseline = sum(
        item.topic == discovery_topic
        for item in connection.publications
    )

    connection.deliver(
        DaemonMqttBrokerMessage(
            topic="homeassistant/status",
            payload=b"offline",
            qos=0,
            retain=False,
            duplicate=False,
            message_id=61,
        )
    )
    stream.publish(
        DaemonEventKind.RADIO_STATE,
        {
            "fields": ["channel"],
            "previous": {"channel": "Primary"},
            "current": {"channel": "Secondary"},
        },
    )
    wait_until(
        lambda: any(
            item.topic == "sdsctl/events"
            for item in connection.publications
        )
    )
    assert (
        sum(
            item.topic == discovery_topic
            for item in connection.publications
        )
        == baseline
    )

    worker.stop()

def test_home_assistant_discovery_republishes_after_broker_reconnect() -> None:
    stream = FakeEventStream()
    first = FakeBrokerConnection()
    second = FakeBrokerConnection()
    checks = 0

    def fail_after_initial_snapshot() -> None:
        nonlocal checks
        checks += 1
        if checks >= 3:
            raise OSError("broker disconnected")

    first.check = fail_after_initial_snapshot  # type: ignore[method-assign]
    connections = [first, second]

    def factory(
        config: DaemonMqttConfiguration,
        password: str | None,
    ) -> FakeBrokerConnection:
        del config, password
        return connections.pop(0)

    worker = make_worker(
        stream,
        factory,
        config=DaemonMqttConfiguration(
            host="mqtt.example.test",
            home_assistant=DaemonMqttHomeAssistantConfiguration(
                enabled=True,
            ),
            reconnect_policy=ReconnectPolicy(
                initial_delay=0.01,
                multiplier=1.0,
                max_delay=0.01,
                max_attempts=2,
            ),
        ),
    )

    worker.start()
    wait_until(lambda: worker.snapshot().successful_connections == 2)
    wait_until(
        lambda: second.subscriptions == [("homeassistant/status", 0)]
    )

    first_discovery = [
        item
        for item in first.publications
        if item.topic.startswith("homeassistant/device/sds200_")
        and item.topic.endswith("/config")
    ]
    second_discovery = [
        item
        for item in second.publications
        if item.topic.startswith("homeassistant/device/sds200_")
        and item.topic.endswith("/config")
    ]
    assert len(first_discovery) == 1
    assert len(second_discovery) == 1
    assert first_discovery[0].topic == second_discovery[0].topic
    assert first_discovery[0].payload == second_discovery[0].payload

    worker.stop()
    assert first.closed
    assert second.closed


def test_home_assistant_discovery_republishes_after_sequence_resynchronization() -> None:
    stream = FakeEventStream()
    connection = FakeBrokerConnection()
    worker = make_worker(
        stream,
        lambda config, password: connection,
        config=DaemonMqttConfiguration(
            host="mqtt.example.test",
            home_assistant=DaemonMqttHomeAssistantConfiguration(
                enabled=True,
            ),
        ),
    )

    worker.start()
    wait_until(
        lambda: sum(
            item.topic.startswith("homeassistant/device/sds200_")
            and item.topic.endswith("/config")
            for item in connection.publications
        )
        == 1
    )

    for index in range(40):
        stream.publish(
            DaemonEventKind.RADIO_STATE,
            {
                "fields": ["channel"],
                "previous": {"channel": str(index)},
                "current": {"channel": str(index + 1)},
            },
        )

    wait_until(lambda: worker.snapshot().resynchronizations >= 1)
    wait_until(
        lambda: sum(
            item.topic.startswith("homeassistant/device/sds200_")
            and item.topic.endswith("/config")
            for item in connection.publications
        )
        >= 2
    )

    worker.stop()


def test_home_assistant_birth_and_semantic_commands_share_connection() -> None:
    stream = FakeEventStream()
    connection = FakeBrokerConnection()
    control_api = FakeControlApi()
    worker = make_worker(
        stream,
        lambda config, password: connection,
        config=DaemonMqttConfiguration(
            host="mqtt.example.test",
            commands_enabled=True,
            home_assistant=DaemonMqttHomeAssistantConfiguration(
                enabled=True,
            ),
        ),
        control_api=control_api,
    )

    worker.start()
    wait_until(
        lambda: connection.subscriptions
        == [
            ("homeassistant/status", 0),
            ("sdsctl/commands", 1),
        ]
    )
    discovery_topic = next(
        item.topic
        for item in connection.publications
        if item.topic.startswith("homeassistant/device/sds200_")
        and item.topic.endswith("/config")
    )

    birth = DaemonMqttBrokerMessage(
        topic="homeassistant/status",
        payload=b"online",
        qos=0,
        retain=False,
        duplicate=False,
        message_id=70,
    )
    command = command_message("mqtt-ha-command", message_id=71)

    connection.deliver(birth)
    wait_until(
        lambda: sum(
            item.topic == discovery_topic
            for item in connection.publications
        )
        == 2
    )
    connection.deliver(command)
    wait_until(lambda: connection.acknowledged == [command])

    responses = [
        item
        for item in connection.publications
        if item.topic == "sdsctl/responses"
    ]
    assert len(responses) == 1
    assert decode_json(responses[0]) == {
        "ok": True,
        "protocol": DAEMON_API_PROTOCOL,
        "request_id": "mqtt-ha-command",
        "result": {"operation": "scanner.next"},
        "version": DAEMON_API_VERSION,
    }
    assert control_api.calls == [json.loads(command.payload)]
    assert birth not in connection.acknowledged

    worker.stop()


def home_assistant_control_message(
    topic: str,
    payload: bytes,
    *,
    qos: int = 0,
    retain: bool = False,
    duplicate: bool = False,
    message_id: int = 100,
) -> DaemonMqttBrokerMessage:
    return DaemonMqttBrokerMessage(
        topic=topic,
        payload=payload,
        qos=qos,
        retain=retain,
        duplicate=duplicate,
        message_id=message_id,
    )


def home_assistant_control_config() -> DaemonMqttConfiguration:
    return DaemonMqttConfiguration(
        host="mqtt.example.test",
        home_assistant=DaemonMqttHomeAssistantConfiguration(
            enabled=True,
            controls_enabled=True,
        ),
    )


def test_home_assistant_controls_require_explicit_control_api() -> None:
    stream = FakeEventStream()
    connection = FakeBrokerConnection()

    with pytest.raises(
        ValueError,
        match="require a daemon control API",
    ):
        make_worker(
            stream,
            lambda config, password: connection,
            config=home_assistant_control_config(),
        )


def test_home_assistant_control_adapter_dispatches_exact_semantic_requests() -> None:
    stream = FakeEventStream()
    connection = FakeBrokerConnection()
    control_api = FakeControlApi()
    worker = make_worker(
        stream,
        lambda config, password: connection,
        config=home_assistant_control_config(),
        control_api=control_api,
    )

    worker.start()
    wait_until(
        lambda: connection.subscriptions
        == [
            ("homeassistant/status", 0),
            (
                "sdsctl/home_assistant/control/hold/system",
                0,
            ),
            (
                "sdsctl/home_assistant/control/hold/department",
                0,
            ),
            (
                "sdsctl/home_assistant/control/hold/site",
                0,
            ),
            (
                "sdsctl/home_assistant/control/hold/channel",
                0,
            ),
            (
                "sdsctl/home_assistant/control/previous/channel",
                0,
            ),
            (
                "sdsctl/home_assistant/control/next/channel",
                0,
            ),
            (
                "sdsctl/home_assistant/control/reconnect",
                0,
            ),
        ]
    )

    messages = [
        home_assistant_control_message(
            "sdsctl/home_assistant/control/hold/system",
            b"ON",
            message_id=101,
        ),
        home_assistant_control_message(
            "sdsctl/home_assistant/control/hold/system",
            b"OFF",
            message_id=102,
        ),
        home_assistant_control_message(
            "sdsctl/home_assistant/control/reconnect",
            b"PRESS",
            message_id=103,
        ),
    ]

    for expected_calls, message in enumerate(messages, start=1):
        connection.deliver(message)
        wait_until(
            lambda expected_calls=expected_calls: (
                len(control_api.calls) == expected_calls
            )
        )

    assert control_api.calls == [
        {
            "protocol": DAEMON_API_PROTOCOL,
            "version": DAEMON_API_VERSION,
            "request_id": "home-assistant-control-1",
            "operation": "scanner.hold_state",
            "params": {
                "scope": "system",
                "held": True,
            },
        },
        {
            "protocol": DAEMON_API_PROTOCOL,
            "version": DAEMON_API_VERSION,
            "request_id": "home-assistant-control-2",
            "operation": "scanner.hold_state",
            "params": {
                "scope": "system",
                "held": False,
            },
        },
        {
            "protocol": DAEMON_API_PROTOCOL,
            "version": DAEMON_API_VERSION,
            "request_id": "home-assistant-control-3",
            "operation": "scanner.reconnect",
            "params": {},
        },
    ]
    assert connection.acknowledged == []
    assert all(
        publication.topic != "sdsctl/responses"
        for publication in connection.publications
    )
    assert (
        ("sdsctl/commands", 1)
        not in connection.subscriptions
    )

    worker.stop()


def test_home_assistant_control_adapter_rejects_unsafe_delivery_shapes() -> None:
    stream = FakeEventStream()
    connection = FakeBrokerConnection()
    control_api = FakeControlApi()
    worker = make_worker(
        stream,
        lambda config, password: connection,
        config=home_assistant_control_config(),
        control_api=control_api,
    )

    worker.start()
    wait_until(lambda: len(connection.subscriptions) == 8)

    unsafe = [
        home_assistant_control_message(
            "sdsctl/home_assistant/control/hold/channel",
            b"ON",
            retain=True,
            message_id=110,
        ),
        home_assistant_control_message(
            "sdsctl/home_assistant/control/hold/channel",
            b"ON",
            duplicate=True,
            message_id=111,
        ),
        home_assistant_control_message(
            "sdsctl/home_assistant/control/hold/channel",
            b"ON",
            qos=1,
            message_id=112,
        ),
        home_assistant_control_message(
            "sdsctl/home_assistant/control/hold/channel",
            b"INVALID",
            message_id=113,
        ),
    ]

    for message in unsafe:
        connection.deliver(message)

    valid = home_assistant_control_message(
        "sdsctl/home_assistant/control/reconnect",
        b"PRESS",
        message_id=114,
    )
    connection.deliver(valid)

    wait_until(lambda: len(control_api.calls) == 1)

    assert control_api.calls[0]["operation"] == "scanner.reconnect"
    assert worker.snapshot().failures == 0
    assert connection.acknowledged == []

    worker.stop()


def test_home_assistant_semantic_control_failure_does_not_fail_mqtt_worker(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class RejectingControlApi(FakeControlApi):
        def handle_control_payload(
            self,
            payload: object,
        ) -> DaemonApiResponse:
            self.calls.append(payload)
            assert isinstance(payload, Mapping)
            request_id = payload["request_id"]
            assert isinstance(request_id, str)
            return DaemonApiResponse.failure(
                request_id,
                DaemonApiErrorCode.CONTROL_UNAVAILABLE,
                "Scanner control unavailable.",
            )

    stream = FakeEventStream()
    connection = FakeBrokerConnection()
    control_api = RejectingControlApi()
    worker = make_worker(
        stream,
        lambda config, password: connection,
        config=home_assistant_control_config(),
        control_api=control_api,
    )

    caplog.set_level(logging.WARNING)
    worker.start()
    wait_until(lambda: len(connection.subscriptions) == 8)

    message = home_assistant_control_message(
        "sdsctl/home_assistant/control/hold/department",
        b"ON",
        message_id=120,
    )
    connection.deliver(message)

    wait_until(lambda: len(control_api.calls) == 1)
    wait_until(lambda: "control_unavailable" in caplog.text)

    snapshot = worker.snapshot()
    assert snapshot.connected is True
    assert snapshot.failures == 0
    assert "Home Assistant MQTT control rejected" in caplog.text
    assert "control_unavailable" in caplog.text
    assert connection.acknowledged == []
    assert all(
        publication.topic != "sdsctl/responses"
        for publication in connection.publications
    )

    worker.stop()

def test_home_assistant_navigation_uses_latest_ordered_radio_context(
    caplog: pytest.LogCaptureFixture,
) -> None:
    stream = FakeEventStream()
    stream.snapshot_payload["radio_state"] = {
        "system": "County",
        "department": "Dispatch",
        "channel": "Primary",
        "channel_kind": "TGID",
        "channel_index": 400,
        "signal": 4,
        "rssi": -83.0,
    }
    connection = FakeBrokerConnection()
    control_api = FakeControlApi()
    worker = make_worker(
        stream,
        lambda config, password: connection,
        config=home_assistant_control_config(),
        control_api=control_api,
    )

    caplog.set_level(logging.WARNING)
    worker.start()
    wait_until(lambda: len(connection.subscriptions) == 8)

    previous = home_assistant_control_message(
        "sdsctl/home_assistant/control/previous/channel",
        b"PRESS",
        message_id=130,
    )
    connection.deliver(previous)
    wait_until(lambda: len(control_api.calls) == 1)

    assert control_api.calls[-1] == {
        "protocol": DAEMON_API_PROTOCOL,
        "version": DAEMON_API_VERSION,
        "request_id": "home-assistant-control-1",
        "operation": "scanner.previous",
        "params": {
            "target": "TGID",
            "first": 400,
        },
    }

    stream.publish(
        DaemonEventKind.RADIO_STATE,
        {
            "fields": ["channel_kind", "channel_index"],
            "previous": {
                "channel_kind": "TGID",
                "channel_index": 400,
            },
            "current": {
                "channel_kind": "ConvFrequency",
                "channel_index": 500,
            },
        },
    )
    wait_until(
        lambda: any(
            item.topic == "sdsctl/state/radio"
            and decode_json(item).get("channel_index") == 500
            for item in connection.publications
        )
    )

    next_message = home_assistant_control_message(
        "sdsctl/home_assistant/control/next/channel",
        b"PRESS",
        message_id=131,
    )
    connection.deliver(next_message)
    wait_until(lambda: len(control_api.calls) == 2)

    assert control_api.calls[-1] == {
        "protocol": DAEMON_API_PROTOCOL,
        "version": DAEMON_API_VERSION,
        "request_id": "home-assistant-control-2",
        "operation": "scanner.next",
        "params": {
            "target": "CFREQ",
            "first": 500,
        },
    }

    stream.publish(
        DaemonEventKind.SCANNER_CONNECTION,
        {
            "endpoint": "192.0.2.25:50536",
            "connected": False,
        },
    )
    wait_until(
        lambda: any(
            item.topic == "sdsctl/state/scanner/connection"
            and decode_json(item).get("scanner_connected") is False
            for item in connection.publications
        )
    )

    caplog.clear()
    unavailable = home_assistant_control_message(
        "sdsctl/home_assistant/control/next/channel",
        b"PRESS",
        message_id=132,
    )
    connection.deliver(unavailable)
    wait_until(lambda: "unavailable state" in caplog.text)

    assert len(control_api.calls) == 2
    assert worker.snapshot().failures == 0
    assert connection.acknowledged == []

    worker.stop()


def test_home_assistant_navigation_rejects_non_navigable_snapshot_context(
    caplog: pytest.LogCaptureFixture,
) -> None:
    stream = FakeEventStream()
    stream.snapshot_payload["radio_state"] = {
        "channel_kind": "SrchFrequency",
        "channel_index": 600,
    }
    connection = FakeBrokerConnection()
    control_api = FakeControlApi()
    worker = make_worker(
        stream,
        lambda config, password: connection,
        config=home_assistant_control_config(),
        control_api=control_api,
    )

    caplog.set_level(logging.WARNING)
    worker.start()
    wait_until(lambda: len(connection.subscriptions) == 8)

    message = home_assistant_control_message(
        "sdsctl/home_assistant/control/previous/channel",
        b"PRESS",
        message_id=140,
    )
    connection.deliver(message)
    wait_until(lambda: "unavailable state" in caplog.text)

    assert control_api.calls == []
    assert worker.snapshot().failures == 0
    assert connection.acknowledged == []

    worker.stop()
