"""Real radio/UDP framing on fake sockets, never a network scanner."""

import threading
from types import SimpleNamespace

import pytest

from sds200 import daemon_display_read_research as research
from sds200 import radio as radio_module
from sds200.daemon_display_read_research import (
    DisplayReadKind,
    DisplayReadRefused,
    DisplayReadResearchAttempt,
    DisplayReadResearchPolicy,
)
from sds200.exceptions import UnsupportedScannerFeatureError
from sds200.radio import SDS200

from .fakes import FakeDatagramSocket, FakeDatagramSocketFactory, FakeTransport
from .test_clock_reads import CAPTURED_FIELDS
from .test_daemon_display_read_research import FIRMWARE, STATES

TRANSPORT_TEST_TIMEOUT = 1.0


class ReplySocket(FakeDatagramSocket):
    def __init__(self, *, timeout=False, initial_psi=True):
        super().__init__()
        self.no_reply = timeout
        self.initial_psi = initial_psi
        self.clock_fields = ("0", "2026", "09", "17", "09", "45", "02", "1")
        self.receive_started = threading.Event()
        self.reply_published = threading.Event()
        self.expected_reply: str | None = None
        self.reply_queued = False

    def recv(self, size: int) -> bytes:
        self.receive_started.set()
        return super().recv(size)

    def feed_psi(self):
        self.feed(
            b'PSI,<XML>,<ScannerInfo Mode="Trunk Scan" V_Screen="trunk_scan">'
            b'<MonitorList Index="700" Q_Key="01"/><System Index="120" Q_Key="23"/>'
            b'<Site Index="240"/><Footer No="1" EOT="1"/></ScannerInfo>'
        )

    def send(self, data):
        size = super().send(data)
        if data == b"MDL\r":
            self.feed_reply(b"MDL,SDS200\r")
        elif data == b"VER\r":
            self.feed_reply(f"VER,{FIRMWARE}\r".encode())
        elif not self.no_reply:
            name = data.decode().split(",")[0].strip()
            fields = (
                self.clock_fields
                if name == "DTM"
                else STATES
                if name == "FQK"
                else ("1", "23", *STATES)
            )
            self.feed_reply((name + "," + ",".join(fields) + "\r").encode())
            self.reply_queued = True
        return size

    def feed_reply(self, reply: bytes) -> None:
        self.expected_reply = reply.split(b",", 1)[0].decode("ascii")
        self.reply_published.clear()
        self.feed(reply)
        if not self.reply_published.wait(TRANSPORT_TEST_TIMEOUT):
            pytest.fail(f"The UDP reader did not publish the synthetic {self.expected_reply} reply")


def _run_with_ordered_psi(probe, radio, socket, monkeypatch):
    native_subscribe = radio.on_psi
    native_publish = radio._publish
    initial_observed = threading.Event()
    now = 10.0

    def monotonic():
        return now

    def publish(command, response):
        native_publish(command, response)
        if command == socket.expected_reply:
            socket.reply_published.set()

    def subscribe(callback):
        if not socket.initial_psi:
            return native_subscribe(callback)

        def observe(info):
            callback(info)
            initial_observed.set()

        unsubscribe = native_subscribe(observe)
        # Deliver a real decoded PSI frame after subscription and before the
        # identity commands start their individual deadlines.
        socket.feed_psi()
        if not initial_observed.wait(TRANSPORT_TEST_TIMEOUT):
            unsubscribe()
            pytest.fail("The UDP reader did not publish the first synthetic PSI frame")
        return unsubscribe

    class ContinuityCondition(threading.Condition):
        def wait(self, timeout=None):
            nonlocal now
            # Once the selected reply is queued, the research condition is
            # next awaited after validation stamps its completion time.
            if socket.reply_queued:
                socket.reply_queued = False
                socket.feed_psi()
                socket.feed_psi()
            notified = super().wait(timeout)
            if not notified and timeout is not None:
                now += timeout
            return notified

    with monkeypatch.context() as fixture:
        fixture.setattr(radio, "on_psi", subscribe)
        fixture.setattr(radio, "_publish", publish)
        # Keep synthetic reply scheduling outside the policy and command clocks.
        # The real reader publishes each expected reply before send returns. A
        # missing reply still waits on the radio's real bounded response queue.
        fixture.setattr(research, "monotonic", monotonic)
        fixture.setattr(radio_module, "monotonic", monotonic)
        # Keep the UDP reader and other threading users on their real waits.
        fixture.setattr(
            research,
            "threading",
            SimpleNamespace(Lock=threading.Lock, Condition=ContinuityCondition),
        )
        return probe.run(radio, operator_ready=True, timeout=TRANSPORT_TEST_TIMEOUT)


@pytest.mark.parametrize(
    "kind,wire",
    [
        (DisplayReadKind.CLOCK, b"DTM\r"),
        (DisplayReadKind.FAVORITES, b"FQK\r"),
        (DisplayReadKind.SYSTEM, b"SQK,1\r"),
        (DisplayReadKind.DEPARTMENT, b"DQK,1,23\r"),
    ],
)
@pytest.mark.parametrize("timeout", [False, True])
def test_one_selected_get_uses_only_existing_udp_socket_and_never_retries(
    kind, wire, timeout, monkeypatch,
):
    socket = ReplySocket(timeout=timeout)
    factory = FakeDatagramSocketFactory(socket)
    radio = SDS200.network("192.0.2.10", reconnect=False, socket_factory=factory)
    with radio:
        assert socket.receive_started.wait(timeout=1)
        probe = DisplayReadResearchAttempt(DisplayReadResearchPolicy(FIRMWARE, kind))
        result = _run_with_ordered_psi(probe, radio, socket, monkeypatch)
        assert result.status == ("read_unconfirmed" if timeout else "reply_and_psi_observed"), (
            f"failure={result.failure!r}, reserved={result.read_reserved}, wire={socket.sent!r}"
        )
        assert result.response_validated is not timeout
        assert result.read_reserved
        assert result.failure == ("timeout" if timeout else None)
        assert result.normal_psi_after_response == (0 if timeout else 2)
        with pytest.raises(DisplayReadRefused, match="already attempted"):
            probe.run(radio, operator_ready=True, timeout=TRANSPORT_TEST_TIMEOUT)
        assert socket.sent == [b"MDL\r", b"VER\r", wire]
        assert len(factory.calls) == 1
        for event in ("psi", "packet", "connection"):
            assert len(radio.events._callbacks[event]) == 0
    assert socket.closed


@pytest.mark.parametrize("initial_psi", [False, True])
def test_pre_read_expiry_and_selected_timeout_without_periodic_psi_are_distinct(
    initial_psi, monkeypatch,
):
    socket = ReplySocket(timeout=True, initial_psi=initial_psi)
    factory = FakeDatagramSocketFactory(socket)
    with SDS200.network("192.0.2.10", reconnect=False, socket_factory=factory) as radio:
        assert socket.receive_started.wait(timeout=1)
        probe = DisplayReadResearchAttempt(
            DisplayReadResearchPolicy(FIRMWARE, DisplayReadKind.FAVORITES)
        )
        result = _run_with_ordered_psi(probe, radio, socket, monkeypatch)
        assert result.status == ("read_unconfirmed" if initial_psi else "not_started")
        assert result.read_reserved is initial_psi
        assert not result.response_validated and result.failure == "timeout"
        assert result.sample is None and result.normal_psi_after_response == 0
        assert socket.sent == [b"MDL\r", b"VER\r"] + ([b"FQK\r"] if initial_psi else [])
        assert len(factory.calls) == 1
        for event in ("psi", "packet", "connection"):
            assert len(radio.events._callbacks[event]) == 0
        with pytest.raises(DisplayReadRefused, match="already attempted"):
            probe.run(radio, operator_ready=True, timeout=0.15)
        assert socket.sent == [b"MDL\r", b"VER\r"] + ([b"FQK\r"] if initial_psi else [])
    assert socket.closed


def test_read_scope_does_not_implicitly_connect_udp():
    factory = FakeDatagramSocketFactory()
    radio = SDS200.network("192.0.2.10", socket_factory=factory)
    with (
        pytest.raises(UnsupportedScannerFeatureError, match="existing connection"),
        radio._display_read_research_scope(timeout=0.1),
    ):
        pytest.fail("Unexpected scope")
    assert factory.calls == [] and factory.socket.sent == []


def test_captured_clock_reply_replays_through_real_decoder_on_one_fake_socket(monkeypatch):
    socket = ReplySocket()
    socket.clock_fields = CAPTURED_FIELDS
    factory = FakeDatagramSocketFactory(socket)
    with SDS200.network("192.0.2.10", reconnect=False, socket_factory=factory) as radio:
        assert socket.receive_started.wait(timeout=1)
        probe = DisplayReadResearchAttempt(
            DisplayReadResearchPolicy(FIRMWARE, DisplayReadKind.CLOCK)
        )
        result = _run_with_ordered_psi(probe, radio, socket, monkeypatch)
        assert result.status == "reply_and_psi_observed"
        assert result.sample["scanner_local_time"] == "2026-09-17T03:38:10"
        assert result.sample["timezone_known"] is False
        assert socket.sent == [b"MDL\r", b"VER\r", b"DTM\r"]
        assert len(factory.calls) == 1
    assert socket.closed


def test_read_scope_refuses_custom_transport_even_with_udp_name():
    transport = FakeTransport("udp://192.0.2.10:50536")
    radio = SDS200.from_transport(transport)
    with (
        pytest.raises(UnsupportedScannerFeatureError, match="directly owned UDP"),
        radio._display_read_research_scope(timeout=0.1),
    ):
        pytest.fail("Unexpected scope")
    assert transport.writes == []
