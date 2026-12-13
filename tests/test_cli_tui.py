from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from sds200 import (
    DAEMON_REMOTE_CLIENT_ENDPOINT,
    DaemonPcmuAudioTransport,
    DaemonRemoteClientTransport,
    DaemonRemoteReconnectPolicy,
    DaemonRemoteService,
    DaemonTuiRadio,
    DaemonWaterfallClient,
    cli,
    resolve_configuration_paths,
)
from sds200.front_panel_keys import front_panel_inventory_snapshot
from sds200.models import ScannerInfo
from sds200.radio import SDSScanner
from sds200.state import RadioStateSnapshot
from sds200.theme import DEFAULT_LIGHT_THEME
from sds200.tui_audio import TuiAudioSession
from sds200.xml_protocol import ScannerInfoParser

from .fakes import FakeAudioTransport

FIXTURE = Path(__file__).parent / "fixtures" / "replay" / "sds100-tui.jsonl"
XML = """<?xml version="1.0" encoding="utf-8"?>
<ScannerInfo Mode="Trunk Scan" V_Screen="trunk_scan">
<Property VOL="10" SQL="2" Sig="5" Rssi="-86" />
</ScannerInfo>"""


class FakeTuiRadio:
    endpoint = "udp://192.0.2.25:50536"
    connected = True

    def get_model(self) -> str:
        return "SDS200"

    def get_firmware(self) -> str:
        return "Version 1.26.01"

    def get_scanner_info(self) -> ScannerInfo:
        return ScannerInfoParser().parse("GSI", XML)


def test_tui_cli_uses_replay_radio_and_selected_theme(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    captured: dict[str, object] = {}

    def fake_run_tui(**kwargs: object) -> None:
        captured.update(kwargs)

    monkeypatch.setattr("sds200.tui.run_tui", fake_run_tui)

    assert (
        cli.main(
            [
                "--replay",
                str(FIXTURE),
                "--theme",
                "light",
                "tui",
                "--interval",
                "250",
                "--stale-after",
                "1.5",
            ],
            configuration_paths=resolve_configuration_paths(
                environ={}, home=tmp_path / "home", system_config_dir=tmp_path / "etc",
            ),
            environ={},
        )
        == 0
    )

    assert captured["endpoint"] == f"replay://{FIXTURE.resolve()}"
    assert captured["model"] == "SDS100"
    assert captured["firmware"] == "Version 1.26.01"
    assert captured["connected"] is True
    assert captured.get("connection_target") is None
    assert captured.get("daemon_version_source") is None
    assert captured.get("daemon_link_since_source") is None
    assert captured["palette"] is DEFAULT_LIGHT_THEME
    assert captured["interval_ms"] == 250
    assert captured["stale_after"] == 1.5
    assert captured["psi_auto_recover"] is True
    assert captured["psi_recover_after"] == 10.0
    assert captured["psi_recovery_cooldown"] == 60.0
    assert captured["startup_view"] == "dashboard"
    assert captured["audio_session"] is None
    radio = captured["radio"]
    assert isinstance(radio, SDSScanner)
    assert radio.endpoint == f"replay://{FIXTURE.resolve()}"
    snapshot = captured["snapshot"]
    assert isinstance(snapshot, RadioStateSnapshot)
    assert snapshot.system == "Example P25 System"
    assert snapshot.channel == "Example Dispatch"


@pytest.mark.parametrize(
    ("overrides", "interval_ms", "stale_after"),
    [([], 250, 2.5), (["--interval", "500", "--stale-after", "3"], 500, 3.0)],
)
def test_tui_timing_configuration_reaches_replay_entry_point(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    overrides: list[str],
    interval_ms: int,
    stale_after: float,
) -> None:
    paths = resolve_configuration_paths(
        environ={},
        home=tmp_path / "home",
        system_config_dir=tmp_path / "etc",
    )
    paths.system_config_dir.mkdir(parents=True)
    paths.user_config_dir.mkdir(parents=True)
    paths.system_config_file.write_text(
        "version = 1\n[application]\ntui_interval_ms = 750\ntui_stale_after = 2.5\n",
        encoding="utf-8",
    )
    paths.user_config_file.write_text(
        "version = 1\n[application]\ntui_interval_ms = 250\n",
        encoding="utf-8",
    )
    captured: dict[str, object] = {}
    monkeypatch.setattr("sds200.tui.run_tui", lambda **kwargs: captured.update(kwargs))

    assert cli.main(
        ["--replay", str(FIXTURE), "tui", *overrides],
        configuration_paths=paths,
        environ={},
    ) == 0

    assert captured["interval_ms"] == interval_ms
    assert captured["stale_after"] == stale_after


@pytest.mark.parametrize(
    ("file_enabled", "overrides", "expected"),
    [
        (False, [], (False, 25.0, 90.0)),
        (
            False,
            [
                "--psi-auto-recover",
                "--psi-recover-after", "10",
                "--psi-recovery-cooldown", "60",
            ],
            (True, 10.0, 60.0),
        ),
        (
            True,
            ["--no-psi-auto-recover", "--psi-recovery-cooldown", "0"],
            (False, 25.0, 0.0),
        ),
    ],
)
def test_standalone_tui_psi_recovery_uses_file_and_explicit_flag_precedence(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    file_enabled: bool,
    overrides: list[str],
    expected: tuple[bool, float, float],
) -> None:
    paths = resolve_configuration_paths(
        environ={}, home=tmp_path / "home", system_config_dir=tmp_path / "etc",
    )
    paths.system_config_dir.mkdir(parents=True)
    paths.user_config_dir.mkdir(parents=True)
    paths.system_config_file.write_text(
        "version = 1\n[application]\ntui_psi_recover_after = 15\n"
        "tui_psi_recovery_cooldown = 90\n",
        encoding="utf-8",
    )
    paths.user_config_file.write_text(
        "version = 1\n[application]\ntui_psi_recover_after = 25\n"
        f"tui_psi_auto_recover = {str(file_enabled).lower()}\n",
        encoding="utf-8",
    )
    captured: dict[str, object] = {}
    monkeypatch.setattr("sds200.tui.run_tui", lambda **kwargs: captured.update(kwargs))

    assert cli.main(
        ["--replay", str(FIXTURE), "tui", *overrides],
        configuration_paths=paths,
        environ={"SDSCTL_TUI_PSI_RECOVER_AFTER": "100"},
    ) == 0

    assert (
        captured["psi_auto_recover"],
        captured["psi_recover_after"],
        captured["psi_recovery_cooldown"],
    ) == expected


def test_tui_startup_view_cli_override_wins_over_application_file(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    paths = resolve_configuration_paths(
        environ={},
        home=tmp_path / "home",
        system_config_dir=tmp_path / "etc",
    )
    paths.user_config_dir.mkdir(parents=True)
    paths.user_config_file.write_text(
        "version = 1\n\n"
        "[application]\n"
        'tui_startup_view = "mimic"\n',
        encoding="utf-8",
    )
    captured: dict[str, object] = {}
    monkeypatch.setattr(
        "sds200.tui.run_tui",
        lambda **kwargs: captured.update(kwargs),
    )

    assert cli.main(
        [
            "--replay",
            str(FIXTURE),
            "tui",
            "--startup-view",
            "dashboard",
        ],
        configuration_paths=paths,
        environ={},
    ) == 0

    assert captured["startup_view"] == "dashboard"


def test_mimic_startup_view_rejects_a_tui_without_daemon_display_source(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    paths = resolve_configuration_paths(
        environ={},
        home=tmp_path / "home",
        system_config_dir=tmp_path / "etc",
    )
    paths.user_config_dir.mkdir(parents=True)
    paths.user_config_file.write_text(
        "version = 1\n\n"
        "[application]\n"
        'tui_startup_view = "mimic"\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(
        cli,
        "selected_radio",
        lambda *args, **kwargs: pytest.fail("scanner access must not begin"),
    )

    assert cli.main(
        ["--replay", str(FIXTURE), "tui"],
        configuration_paths=paths,
        environ={},
    ) == 2
    assert "requires a negotiated daemon display source" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("extra", "autostart"),
    [([], False), (["--audio-device", "3"], False), (["--audio-playback"], True)],
)
def test_host_tui_always_builds_manual_playback_session(
    monkeypatch: pytest.MonkeyPatch,
    extra: list[str],
    autostart: bool,
) -> None:
    captured: dict[str, object] = {}
    radio = FakeTuiRadio()

    @contextmanager
    def selected_radio(args: object) -> Iterator[FakeTuiRadio]:
        del args
        yield radio

    def fake_run_tui(**kwargs: object) -> None:
        captured.update(kwargs)

    monkeypatch.setattr(cli, "selected_radio", selected_radio)
    monkeypatch.setattr(cli, "NetworkAudioTransport", lambda *args, **kwargs: FakeAudioTransport())
    monkeypatch.setattr("sds200.tui.run_tui", fake_run_tui)

    assert cli.main(["--host", "192.0.2.25", "tui", *extra]) == 0

    session = captured["audio_session"]
    assert isinstance(session, TuiAudioSession)
    assert session.playback_available
    assert session.live_playback_enabled is autostart


def test_tui_parser_accepts_explicit_daemon_client_options() -> None:
    args = cli.build_parser().parse_args(
        [
            "tui",
            "--daemon-client",
            "--daemon-socket-path",
            "/tmp/sdsctl-daemon.sock",
            "--daemon-event-socket-path",
            "/tmp/sdsctl-events.sock",
            "--daemon-timeout",
            "1.5",
            "--daemon-max-response-bytes",
            "8192",
            "--daemon-max-event-bytes",
            "4096",
            "--daemon-pcmu-socket-path",
            "/tmp/sdsctl-pcmu.sock",
            "--daemon-pcmu-max-endpoint-bytes",
            "2048",
            "--daemon-pcmu-max-frame-bytes",
            "16384",
            "--daemon-waterfall-socket-path",
            "/tmp/sdsctl-waterfall.sock",
            "--daemon-waterfall-max-record-bytes",
            "32768",
            "--startup-view",
            "mimic",
        ]
    )

    assert args.daemon_client is True
    assert args.daemon_socket_path == Path("/tmp/sdsctl-daemon.sock")
    assert args.daemon_event_socket_path == Path("/tmp/sdsctl-events.sock")
    assert args.daemon_timeout == 1.5
    assert args.daemon_max_response_bytes == 8192
    assert args.daemon_max_event_bytes == 4096
    assert args.daemon_pcmu_socket_path == Path("/tmp/sdsctl-pcmu.sock")
    assert args.daemon_pcmu_max_endpoint_bytes == 2048
    assert args.daemon_pcmu_max_frame_bytes == 16384
    assert args.daemon_waterfall_socket_path == Path("/tmp/sdsctl-waterfall.sock")
    assert args.daemon_waterfall_max_record_bytes == 32768
    assert args.tui_startup_view == "mimic"


@pytest.mark.parametrize("display_capable", [False, True])
def test_tui_cli_uses_daemon_without_opening_scanner_or_rtsp(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    display_capable: bool,
) -> None:
    captured: dict[str, object] = {}
    output = tmp_path / "daemon-tui.wav"
    paths = resolve_configuration_paths(
        environ={}, home=tmp_path / "home", system_config_dir=tmp_path / "etc"
    )
    paths.system_config_dir.mkdir()
    paths.system_config_file.write_text(
        "version = 1\n[application]\ntui_audio_metadata = true\n",
        encoding="utf-8",
    )

    class FakeApiClient:
        instances: list[FakeApiClient] = []

        def __init__(
            self,
            location: object,
            *,
            timeout: float,
            max_response_bytes: int,
        ) -> None:
            self.location = location
            self.timeout = timeout
            self.max_response_bytes = max_response_bytes
            self.closed = False
            self.hello_calls = 0
            self.snapshot_calls = 0
            self.front_panel_calls = 0
            self.instances.append(self)

        def hello(self) -> dict[str, object]:
            self.hello_calls += 1
            return {
                "operations": [
                    "runtime.snapshot",
                    "scanner.front_panel.inventory",
                ]
                + (["display.frame"] if display_capable else [])
            }

        def front_panel_inventory(self) -> dict[str, object]:
            self.front_panel_calls += 1
            return front_panel_inventory_snapshot("SDS200")

        def display_frame(self) -> dict[str, object]:
            return {"test_frame": True}

        def runtime_snapshot(self) -> dict[str, object]:
            self.snapshot_calls += 1
            return {
                "application_version": "99.1.2",
                "scanner_endpoint": "udp://192.0.2.25:50536",
                "scanner_model": "SDS200",
                "scanner_firmware": "Version 1.26.01",
                "scanner_connected": True,
                "radio_state": {
                    "screen_kind": "scanning",
                    "system": "Metro",
                    "channel": "Primary",
                    "signal": 5,
                    "rssi": -74,
                },
            }

        def close(self) -> None:
            self.closed = True

    class FakeEventClient:
        instances: list[FakeEventClient] = []

        def __init__(
            self,
            location: object,
            *,
            timeout: float,
            max_event_bytes: int,
        ) -> None:
            self.location = location
            self.timeout = timeout
            self.max_event_bytes = max_event_bytes
            self.closed = False
            self.receive_calls = 0
            self.instances.append(self)

        def receive(self) -> object:
            self.receive_calls += 1
            pytest.fail("run_tui stub must not start the event stream")

        def close(self) -> None:
            self.closed = True

    class FakePcmuClient:
        instances: list[FakePcmuClient] = []

        def __init__(
            self,
            location: object,
            *,
            timeout: float,
            max_endpoint_bytes: int,
            max_frame_bytes: int,
        ) -> None:
            self.location = location
            self.timeout = timeout
            self.max_endpoint_bytes = max_endpoint_bytes
            self.max_frame_bytes = max_frame_bytes
            self.connected = False
            self.close_calls = 0
            self.instances.append(self)

        def connect(self) -> object:
            pytest.fail("run_tui stub must not connect to daemon PCMU")

        def receive(self) -> object:
            pytest.fail("run_tui stub must not receive daemon PCMU")

        def close(self) -> None:
            self.close_calls += 1
            self.connected = False

    def unexpected_selected_radio(
        *args: object,
        **kwargs: object,
    ) -> object:
        del args, kwargs
        pytest.fail("daemon-backed TUI must not open scanner hardware")

    def unexpected_audio_transport(
        *args: object,
        **kwargs: object,
    ) -> object:
        del args, kwargs
        pytest.fail("daemon-backed TUI must not open scanner RTSP audio")

    def fake_run_tui(**kwargs: object) -> None:
        captured.update(kwargs)
        version_source = kwargs["daemon_version_source"]
        assert callable(version_source) and version_source() == "99.1.2"
        link_source = kwargs["daemon_link_since_source"]
        assert callable(link_source) and link_source() is None

    monkeypatch.setattr(cli, "DaemonApiClient", FakeApiClient)
    monkeypatch.setattr(cli, "DaemonEventClient", FakeEventClient)
    monkeypatch.setattr(cli, "DaemonPcmuClient", FakePcmuClient)
    monkeypatch.setattr(cli, "selected_radio", unexpected_selected_radio)
    monkeypatch.setattr(
        cli,
        "NetworkAudioTransport",
        unexpected_audio_transport,
    )
    monkeypatch.setattr("sds200.tui.run_tui", fake_run_tui)

    assert (
        cli.main(
            [
                "tui",
                "--daemon-client",
                "--daemon-socket-path",
                "/tmp/sdsctl-daemon.sock",
                "--daemon-event-socket-path",
                "/tmp/sdsctl-events.sock",
                "--daemon-pcmu-socket-path",
                "/tmp/sdsctl-pcmu.sock",
                "--daemon-timeout",
                "1.5",
                "--daemon-max-response-bytes",
                "8192",
                "--daemon-max-event-bytes",
                "4096",
                "--daemon-pcmu-max-endpoint-bytes",
                "2048",
                "--daemon-pcmu-max-frame-bytes",
                "16384",
                "--daemon-waterfall-socket-path",
                "/tmp/sdsctl-waterfall.sock",
                "--daemon-waterfall-max-record-bytes",
                "32768",
                "--audio-output",
                str(output),
                "--audio-playback",
                "--audio-device",
                "3",
                "--audio-buffer-ms",
                "400",
            ],
            configuration_paths=paths,
            environ={},
        )
        == 0
    )

    assert captured["endpoint"] == "udp://192.0.2.25:50536"
    assert captured["model"] == "SDS200"
    assert captured["firmware"] == "Version 1.26.01"
    assert captured["connected"] is True
    assert captured["startup_view"] == "dashboard"
    assert captured["interval_ms"] == 500
    assert captured["stale_after"] == 3.0
    assert captured["connection_target"] is None
    assert captured["front_panel_inventory"] == (
        front_panel_inventory_snapshot("SDS200") if display_capable else None
    )
    assert isinstance(captured["radio"], DaemonTuiRadio)

    snapshot = captured["snapshot"]
    assert isinstance(snapshot, RadioStateSnapshot)
    assert snapshot.channel == "Primary"
    assert snapshot.rssi == -74.0

    session = captured["audio_session"]
    assert isinstance(session, TuiAudioSession)
    assert session.path_policy.output == output
    assert session.metadata_enabled
    assert session.live_playback_enabled is True
    assert not output.exists()

    transport = session.stream.transport
    assert isinstance(transport, DaemonPcmuAudioTransport)

    api_client = FakeApiClient.instances[0]
    event_client = FakeEventClient.instances[0]
    pcmu_client = FakePcmuClient.instances[0]

    assert api_client.location.path == Path("/tmp/sdsctl-daemon.sock")
    assert api_client.timeout == 1.5
    assert api_client.max_response_bytes == 8192
    assert api_client.hello_calls == 1
    assert api_client.snapshot_calls == 1
    assert api_client.front_panel_calls == int(display_capable)
    assert api_client.closed is True

    if display_capable:
        from sds200.scanner_display_reader import DisplayFrameSource
        source = captured["display_source"]
        assert isinstance(source, DisplayFrameSource)
        assert len(FakeApiClient.instances) == 2
        display_client = FakeApiClient.instances[1]
        assert display_client is not api_client
        assert display_client.location is api_client.location
        assert display_client.timeout == 1.5 and display_client.max_response_bytes == 8192
        assert display_client.hello_calls == 0 and display_client.snapshot_calls == 0
        assert source.read() == {"test_frame": True}
        assert display_client.hello_calls == 1
        source.close()
        assert display_client.closed
    else:
        assert captured["display_source"] is None and len(FakeApiClient.instances) == 1

    assert event_client.location.path == Path("/tmp/sdsctl-events.sock")
    assert event_client.timeout == 1.5
    assert event_client.max_event_bytes == 4096
    assert event_client.receive_calls == 0
    assert event_client.closed is True

    assert transport.client is pcmu_client
    assert pcmu_client.location.path == Path("/tmp/sdsctl-pcmu.sock")
    assert pcmu_client.timeout == 1.5
    assert pcmu_client.max_endpoint_bytes == 2048
    assert pcmu_client.max_frame_bytes == 16384
    assert pcmu_client.connected is False
    assert pcmu_client.close_calls == 0

    waterfall_factory = captured["waterfall_client_factory"]
    assert callable(waterfall_factory)
    waterfall_client = waterfall_factory()
    assert isinstance(waterfall_client, DaemonWaterfallClient)
    assert waterfall_client.location is not None
    assert waterfall_client.location.path == Path("/tmp/sdsctl-waterfall.sock")
    assert waterfall_client.timeout == 1.5
    assert waterfall_client.max_record_bytes == 32768
    assert not waterfall_client.connected


@pytest.mark.parametrize(
    ("overrides", "expected_recovery"),
    [
        ([], (True, 10.0, 60.0)),
        (
            [
                "--no-psi-auto-recover",
                "--psi-recover-after", "20",
                "--psi-recovery-cooldown", "0",
            ],
            (False, 20.0, 0.0),
        ),
    ],
)
def test_tui_cli_remote_profile_builds_independent_authenticated_services(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    overrides: list[str],
    expected_recovery: tuple[bool, float, float],
) -> None:
    captured: dict[str, object] = {}
    paths = resolve_configuration_paths(
        environ={},
        home=tmp_path / "home",
        system_config_dir=tmp_path / "etc",
    )
    profile_path = paths.daemon_remote_client_profiles_file
    profile_path.parent.mkdir(parents=True)
    profile_path.write_text(
        "version = 1\n\n"
        "[profiles.pi-display]\n"
        'address = "192.168.20.41"\n'
        'server_hostname = "scanner.private.example"\n'
        f'certificate_file = "{tmp_path / "private-ca.pem"}"\n'
        'client_id = "pi-display"\n'
        f'credential_file = "{tmp_path / "private-client.secret"}"\n',
        encoding="utf-8",
    )
    paths.user_config_file.write_text(
        "version = 1\n\n"
        "[application]\n"
        'tui_startup_view = "mimic"\n'
        "tui_interval_ms = 750\n"
        "tui_stale_after = 4.5\n"
        "tui_psi_auto_recover = false\n"
        "tui_psi_recover_after = 40\n"
        "tui_psi_recovery_cooldown = 120\n",
        encoding="utf-8",
    )

    class FakeApiClient:
        def __init__(self, location: object, **kwargs: object) -> None:
            del kwargs
            self.location = location
            self.sanitizes_private_state = True

        def hello(self) -> dict[str, object]:
            return {
                "operations": ["runtime.snapshot", "display.frame"],
                "control_operations": [],
            }

        def display_frame(self) -> dict[str, object]:
            return {"test_frame": True}

        def runtime_snapshot(self) -> dict[str, object]:
            return {
                "application_version": "99.2.3",
                "scanner_model": "SDS200",
                "scanner_firmware": "Version 1.26.01",
                "scanner_connected": True,
                "radio_state": {"channel": "Remote Dispatch"},
            }

        def close(self) -> None:
            return None

    class FakeEventClient:
        def __init__(self, location: object, **kwargs: object) -> None:
            del kwargs
            self.location = location
            self.sanitizes_private_state = True

        def receive(self) -> object:
            pytest.fail("run_tui stub must not start the event stream")

        def close(self) -> None:
            return None

    class FakePcmuClient:
        location = None
        connected = False
        sanitizes_private_state = True

        def __init__(self, location: object, **kwargs: object) -> None:
            del kwargs
            self.transport = location

        def connect(self) -> object:
            pytest.fail("run_tui stub must not start remote audio")

        def receive(self) -> object:
            pytest.fail("run_tui stub must not receive remote audio")

        def close(self) -> None:
            return None

    def fake_run_tui(**kwargs: object) -> None:
        captured.update(kwargs)
        version_source = kwargs["daemon_version_source"]
        assert callable(version_source) and version_source() == "99.2.3"
        link_source = kwargs["daemon_link_since_source"]
        assert callable(link_source) and link_source() is None

    monkeypatch.setattr(cli, "DaemonApiClient", FakeApiClient)
    monkeypatch.setattr(cli, "DaemonEventClient", FakeEventClient)
    monkeypatch.setattr(cli, "DaemonPcmuClient", FakePcmuClient)
    monkeypatch.setattr("sds200.tui.run_tui", fake_run_tui)

    assert cli.main(
        [
            "tui",
            "--daemon-client",
            "--remote-profile",
            "pi-display",
            "--managed-display",
            *overrides,
        ],
        configuration_paths=paths,
        environ={},
    ) == 0

    radio = captured["radio"]
    assert isinstance(radio, DaemonTuiRadio)
    assert isinstance(radio.reconnect_policy, DaemonRemoteReconnectPolicy)
    terminal_failure_subscribe = captured["terminal_failure_subscribe"]
    assert callable(terminal_failure_subscribe)
    assert captured["endpoint"] == DAEMON_REMOTE_CLIENT_ENDPOINT
    assert captured["connection_target"] == "192.168.20.41:50443"
    assert captured["startup_view"] == "mimic"
    assert captured["interval_ms"] == 750
    assert captured["stale_after"] == 4.5
    assert (
        captured["psi_auto_recover"],
        captured["psi_recover_after"],
        captured["psi_recovery_cooldown"],
    ) == expected_recovery
    assert captured["display_source"] is not None
    assert captured["front_panel_inventory"] is None
    assert captured["snapshot"].channel == "Remote Dispatch"

    api_transport = radio.api_client.location
    event_transport = radio.event_client.location
    audio_transport = captured["audio_session"].stream.transport
    assert isinstance(api_transport, DaemonRemoteClientTransport)
    assert isinstance(event_transport, DaemonRemoteClientTransport)
    assert isinstance(audio_transport, DaemonPcmuAudioTransport)
    assert isinstance(audio_transport.client.transport, DaemonRemoteClientTransport)
    assert api_transport.service is DaemonRemoteService.API
    assert event_transport.service is DaemonRemoteService.EVENTS
    assert audio_transport.client.transport.service is DaemonRemoteService.AUDIO
    assert isinstance(audio_transport.reconnect_policy, DaemonRemoteReconnectPolicy)
    waterfall_factory = captured["waterfall_client_factory"]
    assert callable(waterfall_factory)
    waterfall_client = waterfall_factory()
    assert isinstance(waterfall_client, DaemonWaterfallClient)
    assert isinstance(waterfall_client.transport, DaemonRemoteClientTransport)
    assert waterfall_client.transport.service is DaemonRemoteService.WATERFALL
    assert waterfall_client.sanitizes_private_state


@pytest.mark.parametrize(
    "arguments",
    [
        ["--host", "192.0.2.25", "tui", "--daemon-client"],
        ["--port", "/dev/ttyACM0", "tui", "--daemon-client"],
        ["--replay", str(FIXTURE), "tui", "--daemon-client"],
    ],
)
def test_tui_daemon_client_rejects_scanner_selectors(
    arguments: list[str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(arguments, environ={}) == 2
    assert "not used with the daemon-backed TUI" in capsys.readouterr().err


@pytest.mark.parametrize(
    "option",
    [
        "--daemon-socket-path",
        "--daemon-event-socket-path",
        "--daemon-pcmu-socket-path",
        "--daemon-waterfall-socket-path",
        "--remote-profile",
    ],
)
def test_tui_daemon_options_require_explicit_mode(
    option: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert (
        cli.main(
            [
                "tui",
                option,
                "/tmp/sdsctl-daemon.sock",
            ],
            environ={},
        )
        == 2
    )
    assert "require --daemon-client" in capsys.readouterr().err


def test_tui_waterfall_record_limit_is_bounded(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert (
        cli.main(
            [
                "tui",
                "--daemon-client",
                "--daemon-waterfall-max-record-bytes",
                "65537",
            ],
            environ={},
        )
        == 2
    )
    assert "must not exceed the TUI waterfall protocol limit" in capsys.readouterr().err


@pytest.mark.parametrize(
    "options",
    [
        ["--audio-rtsp-port", "8554"],
        ["--audio-rtp-bind-port", "40000"],
        ["--audio-keepalive-interval", "10"],
    ],
)
def test_tui_daemon_client_rejects_direct_rtsp_audio_options(
    options: list[str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert (
        cli.main(
            [
                "tui",
                "--daemon-client",
                *options,
            ],
            environ={},
        )
        == 2
    )
    assert "direct RTSP/RTP audio options" in capsys.readouterr().err
