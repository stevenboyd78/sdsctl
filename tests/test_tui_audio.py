from __future__ import annotations

import asyncio
import json
import struct
import threading
import wave
from collections.abc import Callable
from pathlib import Path

import pytest
from rich.text import Text
from textual.widgets import Static

from sds200.audio import AudioChunk, AudioStream
from sds200.audio_recording import PcmuWavRecorder
from sds200.audio_session import AudioRecordingSession, AudioSessionStatus
from sds200.network_audio import NetworkAudioStatistics
from sds200.recording_metadata import recording_metadata_path
from sds200.state import RadioStateSnapshot, snapshot_from_scanner_info
from sds200.tui import ScannerIdentity, ScannerTuiApp
from sds200.tui_audio import RecordingPathPolicy, TuiAudioSession
from sds200.tui_logging import TuiLogBuffer
from sds200.xml_protocol import ScannerInfoParser

from .fakes import BlockingStartAudioTransport, FakeAudioTransport


class StatisticalFakeAudioTransport(FakeAudioTransport):
    @property
    def statistics(self) -> NetworkAudioStatistics:
        return NetworkAudioStatistics(
            packets_lost=2,
            duplicate_packets=3,
            late_packets=4,
            malformed_packets=5,
            unexpected_source_packets=6,
            ssrc_mismatch_packets=7,
            timestamp_discontinuities=8,
            receive_errors=9,
            callback_errors=10,
        )


XML = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<ScannerInfo Mode="Trunk Scan" V_Screen="trunk_scan">\n'
    '<System Name="Example P25 System" />\n'
    '<Department Name="Example Department" />\n'
    '<Site Name="Example Simulcast" Mod="NFM" />\n'
    '<TGID Name="Example Dispatch" TGID="TGID:65132" SvcType="Interop" />\n'
    '<SiteFrequency Freq="769.431250MHz" />\n'
    '<Property VOL="10" SQL="2" Sig="5" Rssi="-86" Rec="Off" Mute="Unmute" />\n'
    "</ScannerInfo>"
)


def _app(
    session: AudioRecordingSession | TuiAudioSession,
    *,
    log_buffer: TuiLogBuffer | None = None,
) -> ScannerTuiApp:
    return ScannerTuiApp(
        ScannerIdentity(
            endpoint="udp://192.0.2.25:50536",
            model="SDS200",
            firmware="Version 1.26.01",
        ),
        snapshot_from_scanner_info(ScannerInfoParser().parse("GSI", XML)),
        audio_session=session,
        log_buffer=log_buffer,
    )


def _plain(widget: Static) -> str:
    content = widget.content
    assert isinstance(content, (str, Text))
    return content if isinstance(content, str) else content.plain


async def _wait_for_status(
    session: AudioRecordingSession | TuiAudioSession,
    status: AudioSessionStatus,
) -> None:
    for _ in range(200):
        if session.status is status:
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"Expected audio status {status.value}, received {session.status.value}")


async def _wait_for_pi_dashboard_layout(app: ScannerTuiApp, pilot) -> None:
    """Wait for the asynchronous audio/layout refresh to release its scrollbar."""
    for _ in range(200):
        body = app.query_one("#body")
        system = app.query_one("#system")
        if (
            body.max_scroll_y == 0
            and not body.show_vertical_scrollbar
            and system.region.width == body.region.width
        ):
            return
        await pilot.pause(0.01)
    raise AssertionError(
        "Pi dashboard did not settle without scrolling: "
        f"body={body.region}, max_scroll_y={body.max_scroll_y}, "
        f"vertical_scrollbar={body.show_vertical_scrollbar}, system={system.region}"
    )


def test_tui_audio_binding_records_updates_and_stops(tmp_path: Path) -> None:
    async def exercise() -> None:
        output = tmp_path / "tui-audio.wav"
        transport = StatisticalFakeAudioTransport()
        recorder = PcmuWavRecorder(output)
        session = AudioRecordingSession(AudioStream(transport), recorder)
        app = _app(session)

        bindings = {(binding.key, binding.action) for binding in ScannerTuiApp.BINDINGS}
        assert ("r", "toggle_audio_recording") in bindings

        async with app.run_test(size=(100, 46)) as pilot:
            assert app.audio_thread_alive
            await pilot.press("r")
            await _wait_for_status(session, AudioSessionStatus.RECORDING)

            transport.feed(AudioChunk(bytes((0xFF, 0x80, 0x00, 0x7F))))
            await pilot.pause()
            app._poll_audio_state()
            audio = _plain(app.query_one("#audio", Static))
            assert "Audio recording: RECORDING" in audio
            assert "Packets / samples: 1 / 4" in audio
            assert f"Output: {output}" in audio
            assert "RTP loss / duplicate: 2 / 3" in audio
            assert "RTP late / malformed: 4 / 5" in audio
            assert "Source / SSRC: 6 / 7" in audio
            assert "Receive / callback: 9 / 10" in audio
            assert "Timestamp gaps: 8" in audio
            assert "Audio recording" in audio
            assert app.audio_controls_available
            assert app.query_one("#audio", Static).border_title == "Network Audio"

            await pilot.press("r")
            await _wait_for_status(session, AudioSessionStatus.STOPPED)
            await pilot.pause()
            audio = _plain(app.query_one("#audio", Static))
            assert "Audio recording: STOPPED" in audio
            assert "Recording completed" in audio
            assert not recorder.open

        assert not app.audio_thread_alive
        with wave.open(str(output), "rb") as recording:
            assert recording.getnchannels() == 1
            assert recording.getsampwidth() == 2
            assert recording.getframerate() == 8000
            assert recording.getnframes() == 4
            assert struct.unpack("<4h", recording.readframes(4)) == (
                0,
                32124,
                -32124,
                0,
            )

    asyncio.run(exercise())


def test_tui_preserves_network_audio_at_physical_pi_size(tmp_path: Path) -> None:
    async def exercise() -> None:
        session = TuiAudioSession(
            AudioStream(FakeAudioTransport()),
            RecordingPathPolicy(output=tmp_path / "pi-network-audio.wav"),
            scanner="SDS200",
        )
        log_buffer = TuiLogBuffer(limit=10)
        for index in range(6):
            log_buffer.append(
                f"2026-09-03 WARNING sds200.test: event {index} " + "long diagnostic context " * 8
            )
        app = _app(session, log_buffer=log_buffer)

        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            await _wait_for_pi_dashboard_layout(app, pilot)
            assert app.audio_controls_available
            assert app.screen.has_class("-split")
            assert app.screen.has_class("-short")
            assert not app.screen.has_class("-no-audio")
            audio = app.query_one("#audio", Static)
            assert audio.border_title == "Network Audio"
            audio_text = _plain(audio)
            assert "Saved playback: STOPPED" in audio_text
            assert "Audio recording: IDLE" in audio_text
            assert "Saved / audio recording" not in audio_text
            assert app.check_action("toggle_audio_playback", ())
            assert app.check_action("toggle_audio_recording", ())
            assert app.check_action("toggle_recording_library", ())
            assert _plain(app.query_one("#compact-footer", Static)) == (
                "Q Quit | A Audio | R Record | C Reconnect | G Logs | ? Keys"
            )

            body = app.query_one("#body")
            connection = app.query_one("#connection")
            system = app.query_one("#system")
            channel = app.query_one("#channel")
            state = app.query_one("#state")
            status = app.query_one("#status")
            logs = app.query_one("#logs")

            assert app.screen.has_class("-pi-dashboard")
            assert not app.logs_visible
            assert not logs.display
            assert connection.region.y == channel.region.y == body.region.y
            assert connection.region.right < channel.region.x
            assert system.region.y == max(connection.region.bottom, channel.region.bottom)
            assert system.region.x == body.region.x
            assert system.region.width == body.region.width
            assert state.region.y == status.region.y == system.region.bottom
            assert state.region.right < status.region.x
            assert audio.region.y == max(state.region.bottom, status.region.bottom)
            assert audio.region.x == body.region.x
            assert audio.region.width == body.region.width
            assert audio.region.bottom <= body.region.bottom
            assert "Channel: Example Dispatch" in _plain(system)
            assert "Channel:" not in _plain(channel)

            await pilot.press("g")
            await pilot.pause()

            log_text = _plain(logs)
            assert app.logs_visible
            assert logs.display
            assert not audio.display
            assert logs.region.y == max(state.region.bottom, status.region.bottom)
            assert logs.region.x == body.region.x
            assert logs.region.width == body.region.width
            assert logs.region.bottom <= body.region.bottom
            assert "event 1" not in log_text
            assert "event 2" in log_text
            assert "event 3" in log_text
            assert "event 4" in log_text
            assert "event 5" in log_text
            assert logs.region.height == 7
            assert body.max_scroll_y == 0

            await pilot.press("question_mark")
            await pilot.pause()
            assert app.key_help_visible
            assert not app.logs_visible
            assert audio.display
            assert not logs.display

            await pilot.press("g")
            await pilot.pause()
            assert not app.key_help_visible
            assert app.logs_visible
            assert not app.query_one("#keys").display
            assert not audio.display

            for panel in (
                connection,
                system,
                channel,
                state,
                audio,
                status,
                logs,
            ):
                assert panel.styles.border_top[0] == "round"

    asyncio.run(exercise())


def test_tui_managed_recording_uses_live_state_for_metadata(
    tmp_path: Path,
) -> None:
    async def exercise() -> None:
        output = tmp_path / "managed.wav"
        transport = FakeAudioTransport()
        session = TuiAudioSession(
            AudioStream(transport),
            RecordingPathPolicy(output=output),
            metadata=True,
            scanner="SDS200",
        )
        app = _app(session)

        async with app.run_test(size=(100, 46)) as pilot:
            for _ in range(200):
                if session.open and not app._audio_pending:
                    break
                await asyncio.sleep(0.01)
            assert session.open
            assert not app._audio_pending

            await pilot.press("r")
            await _wait_for_status(session, AudioSessionStatus.RECORDING)
            app.update_snapshot(
                RadioStateSnapshot(
                    system="County",
                    department="Fire",
                    site="North",
                    channel="Tac 1",
                    frequency="154.2800",
                ),
                connected=True,
            )
            await pilot.press("r")
            await _wait_for_status(session, AudioSessionStatus.STOPPED)
            await pilot.pause()
            assert "Recording and metadata completed" in _plain(app.query_one("#audio", Static))

        payload = json.loads(recording_metadata_path(output).read_text(encoding="utf-8"))
        assert payload["boundaries"]["started"]["state"]["channel"] == ("Example Dispatch")
        assert payload["boundaries"]["stopped"]["state"]["channel"] == "Tac 1"

    asyncio.run(exercise())


def test_tui_shutdown_finalizes_active_audio_recording(tmp_path: Path) -> None:
    async def exercise() -> None:
        transport = FakeAudioTransport()
        recorder = PcmuWavRecorder(tmp_path / "shutdown.wav")
        session = AudioRecordingSession(AudioStream(transport), recorder)
        app = _app(session)

        async with app.run_test(size=(100, 46)) as pilot:
            await pilot.press("r")
            await _wait_for_status(session, AudioSessionStatus.RECORDING)
            assert recorder.open

        assert session.status is AudioSessionStatus.STOPPED
        assert not recorder.open
        assert not app.audio_thread_alive
        assert not app._poll_timers

    asyncio.run(exercise())


def test_tui_refreshes_skip_teardown_before_unmount(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def exercise() -> None:
        output = tmp_path / "late-refresh.wav"
        transport = FakeAudioTransport()
        recorder = PcmuWavRecorder(output)
        session = AudioRecordingSession(AudioStream(transport), recorder)
        app = _app(session)
        close_screens = app._close_all
        ran_late_refresh = False

        def late_refresh() -> None:
            nonlocal ran_late_refresh
            ran_late_refresh = True
            assert not app.screen_stack
            assert not app._shutdown_started.is_set()
            transport.feed(AudioChunk(b"\xff" * 4))
            assert session.snapshot() != app._audio_snapshot
            app._poll_audio_state()
            app._refresh_log_panel(force=True)
            app._refresh_daemon_link()
            app._refresh_responsive_view()

        async def close_screens_with_pending_refresh() -> None:
            await close_screens()
            # Deliver the pending tick at this teardown boundary without a sleep.
            timer = app.set_interval(0.25, late_refresh, pause=True)
            await timer._tick(next_timer=0.0, count=1)

        monkeypatch.setattr(app, "_close_all", close_screens_with_pending_refresh)
        async with app.run_test(size=(100, 46)) as pilot:
            await pilot.press("r")
            await _wait_for_status(session, AudioSessionStatus.RECORDING)
            transport.feed(AudioChunk(b"\xff" * 4))
            app._poll_audio_state()
            assert "Packets / samples: 1 / 4" in _plain(app.query_one("#audio", Static))

        assert ran_late_refresh
        assert session.status is AudioSessionStatus.STOPPED
        assert not recorder.open
        assert not app.audio_thread_alive
        assert not app._poll_timers
        with wave.open(str(output), "rb") as recording:
            assert recording.getnframes() == 8

    asyncio.run(exercise())


def test_tui_audio_poll_skips_rendering_after_shutdown(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transport = FakeAudioTransport()
    recorder = PcmuWavRecorder(tmp_path / "shutdown-poll.wav")
    session = AudioRecordingSession(AudioStream(transport), recorder)
    app = _app(session)
    app._audio_snapshot = None
    app._shutdown_started.set()

    def fail_refresh() -> None:
        raise AssertionError("shutdown polling attempted to refresh removed widgets")

    monkeypatch.setattr(app, "_refresh_view", fail_refresh)
    app._poll_audio_state()


def test_tui_rejects_repeated_record_requests_while_starting(
    tmp_path: Path,
) -> None:
    async def exercise() -> None:
        transport = BlockingStartAudioTransport()
        recorder = PcmuWavRecorder(tmp_path / "queued-start.wav")
        session = AudioRecordingSession(AudioStream(transport), recorder)
        app = _app(session)

        async with app.run_test(size=(100, 46)) as pilot:
            await pilot.press("r")
            assert await asyncio.to_thread(transport.start_entered.wait, 1.0)

            await pilot.press("r")
            await pilot.pause()
            audio = _plain(app.query_one("#audio", Static))
            assert "Audio recording: STARTING" in audio
            assert "Audio operation already queued" in audio
            assert transport.start_calls == 1

            transport.release_start.set()
            await _wait_for_status(session, AudioSessionStatus.RECORDING)
            await pilot.press("r")
            await _wait_for_status(session, AudioSessionStatus.STOPPED)

        assert transport.start_calls == 1
        assert transport.stop_calls == 1
        assert not recorder.open
        assert not app.audio_thread_alive

    asyncio.run(exercise())


@pytest.mark.parametrize("setup_delay", [0.0, 1.05])
def test_tui_shutdown_coordinates_with_audio_start_in_progress(
    tmp_path: Path,
    setup_delay: float,
) -> None:
    async def exercise() -> None:
        transport = BlockingStartAudioTransport()
        recorder = PcmuWavRecorder(tmp_path / "shutdown-during-start.wav")
        session = AudioRecordingSession(AudioStream(transport), recorder)
        app = _app(session)
        shutdown_entered = threading.Event()
        release_errors: list[Exception] = []
        original_stop_audio = app.stop_audio
        original_call_from_thread = app.call_from_thread
        dispatch_after_shutdown = threading.Event()

        def stop_audio() -> None:
            shutdown_entered.set()
            original_stop_audio()

        def call_from_thread(
            callback: Callable[..., object],
            *args: object,
            **kwargs: object,
        ) -> object:
            if shutdown_entered.is_set():
                dispatch_after_shutdown.set()
            return original_call_from_thread(callback, *args, **kwargs)

        def release_start() -> None:
            try:
                if not shutdown_entered.wait(1.0):
                    raise TimeoutError("TUI shutdown did not begin")
            except Exception as error:
                release_errors.append(error)
            finally:
                transport.release_start.set()

        release_thread = threading.Thread(target=release_start)
        app.stop_audio = stop_audio
        app.call_from_thread = call_from_thread

        try:
            async with app.run_test(size=(100, 46)) as pilot:
                try:
                    # Setup time is not part of the shutdown coordination deadline.
                    await asyncio.sleep(setup_delay)
                    await pilot.press("r")
                    assert await asyncio.to_thread(transport.start_entered.wait, 1.0)
                    release_thread.start()
                except BaseException:
                    transport.release_start.set()
                    raise
        finally:
            transport.release_start.set()
            if release_thread.ident is not None:
                release_thread.join(timeout=1.0)
        assert not release_thread.is_alive()
        assert release_errors == []
        assert not dispatch_after_shutdown.is_set()
        assert session.status is AudioSessionStatus.STOPPED
        assert transport.start_calls == 1
        assert transport.stop_calls == 1
        assert not recorder.open
        assert not app.audio_thread_alive

    asyncio.run(exercise())
