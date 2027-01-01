
from __future__ import annotations

from pathlib import Path
from types import TracebackType
from typing import Self

import pytest

from sds200 import cli, resolve_configuration_paths, tui
from sds200.models import ScannerInfo
from sds200.tui_audio import TuiAudioSession
from sds200.xml_protocol import ScannerInfoParser

from .fakes import FakeAudioTransport

XML = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<ScannerInfo Mode="Trunk Scan" V_Screen="trunk_scan">\n'
    '<Property VOL="10" SQL="2" Sig="5" Rssi="-86" />\n'
    '</ScannerInfo>'
)


class FakeTuiRadio:
    endpoint = "udp://192.0.2.25:50536"
    connected = True

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        del exc_type, exc_value, traceback

    def get_model(self) -> str:
        return "SDS200"

    def get_firmware(self) -> str:
        return "Version 1.26.01"

    def get_scanner_info(self) -> ScannerInfo:
        return ScannerInfoParser().parse("GSI", XML)


@pytest.mark.parametrize(
    ("saved_preferences", "overrides", "expected_audio_preferences", "expected_metadata"),
    [
        (False, (), (250, 100), False),
        (False, ("--audio-metadata",), (250, 100), True),
        (True, (), (325, 42), True),
        (
            True,
            ("--audio-buffer-ms", "500", "--audio-history-limit", "20", "--no-audio-metadata"),
            (500, 20),
            False,
        ),
    ],
)
def test_tui_cli_builds_optional_audio_session(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    saved_preferences: bool,
    overrides: tuple[str, ...],
    expected_audio_preferences: tuple[int, int],
    expected_metadata: bool,
) -> None:
    paths = resolve_configuration_paths(
        environ={}, home=tmp_path / "home", system_config_dir=tmp_path / "etc"
    )
    if saved_preferences:
        paths.user_config_dir.mkdir(parents=True)
        paths.user_config_file.write_text(
            "version = 1\n[application]\ntui_audio_buffer_ms = 325\n"
            "tui_audio_history_limit = 42\ntui_audio_metadata = true\n",
            encoding="utf-8",
        )
    output = tmp_path / "tui.wav"
    radio = FakeTuiRadio()
    audio_transport = FakeAudioTransport()
    captured: dict[str, object] = {}

    monkeypatch.setattr(cli, "selected_radio", lambda args: radio)
    monkeypatch.setattr(
        cli,
        "NetworkAudioTransport",
        lambda *args, **kwargs: audio_transport,
    )
    monkeypatch.setattr(tui, "run_tui", lambda **kwargs: captured.update(kwargs))

    preferences: list[tuple[object, object]] = []

    def create_audio_session(*args, **kwargs):
        preferences.append((kwargs["buffer_ms"], kwargs["history_limit"]))
        return TuiAudioSession(*args, **kwargs)

    monkeypatch.setattr(cli, "TuiAudioSession", create_audio_session)

    result = cli.main(
        [
            "--host",
            "192.0.2.25",
            "tui",
            "--audio-output",
            str(output),
            *overrides,
        ],
        configuration_paths=paths,
        environ={},
    )

    assert result == 0
    assert preferences == [expected_audio_preferences]
    session = captured["audio_session"]
    assert isinstance(session, TuiAudioSession)
    assert session.path_policy.output == output
    assert session.metadata_enabled is expected_metadata
    assert not session.repeatable
    assert session.stream.transport is audio_transport
    assert not output.exists()


@pytest.mark.parametrize(
    ("mode", "overrides", "expected", "expected_metadata"),
    [
        (("--daemon-client",), (), (325, 42), True),
        (("--daemon-client", "--managed-display"), (), (250, 100), False),
        (
            ("--daemon-client", "--managed-display"),
            ("--audio-buffer-ms", "400", "--audio-history-limit", "80", "--audio-metadata"),
            (400, 80),
            True,
        ),
    ],
)
def test_saved_tui_audio_limits_respect_managed_display_settings(
    tmp_path: Path,
    mode: tuple[str, ...],
    overrides: tuple[str, ...],
    expected: tuple[int, int],
    expected_metadata: bool,
) -> None:
    paths = resolve_configuration_paths(
        environ={}, home=tmp_path / "home", system_config_dir=tmp_path / "etc"
    )
    paths.system_config_dir.mkdir()
    paths.system_config_file.write_text(
        "version = 1\n[application]\ntui_audio_buffer_ms = 325\n"
        "tui_audio_history_limit = 42\ntui_audio_metadata = true\n",
        encoding="utf-8",
    )
    args = cli.build_parser(suppress_configuration_defaults=True).parse_args(
        ["tui", *mode, "--audio-directory", str(tmp_path / "recordings"), *overrides]
    )

    cli._apply_cli_configuration(args, paths=paths, environ={})

    assert (args.audio_buffer_ms, args.audio_history_limit) == expected
    assert args.audio_metadata is expected_metadata
    assert not args.audio_playback


@pytest.mark.parametrize(
    ("overrides", "expected_exit"),
    [((), 0), (("--no-audio-metadata",), 0), (("--audio-metadata",), 2)],
)
def test_tui_metadata_without_a_recording_destination(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    overrides: tuple[str, ...],
    expected_exit: int,
) -> None:
    paths = resolve_configuration_paths(
        environ={}, home=tmp_path / "home", system_config_dir=tmp_path / "etc"
    )
    paths.user_config_dir.mkdir(parents=True)
    paths.user_config_file.write_text(
        "version = 1\n[application]\ntui_audio_metadata = true\n",
        encoding="utf-8",
    )
    captured: dict[str, object] = {}

    monkeypatch.setattr(cli, "selected_radio", lambda args: FakeTuiRadio())
    monkeypatch.setattr(tui, "run_tui", lambda **kwargs: captured.update(kwargs))

    assert cli.main(
        ["tui", *overrides], configuration_paths=paths, environ={}
    ) == expected_exit
    if expected_exit:
        assert "--audio-metadata requires --audio-output or --audio-directory" in (
            capsys.readouterr().err
        )
        assert not captured
    else:
        assert captured["audio_session"] is None


@pytest.mark.parametrize(
    ("saved_template", "explicit_template", "expected_template"),
    [
        (None, None, "sds200-{timestamp}.wav"),
        ("saved-{timestamp}.WAV", None, "saved-{timestamp}.WAV"),
        ("saved-{timestamp}.wav", "temporary-{timestamp}.wav", "temporary-{timestamp}.wav"),
    ],
)
def test_tui_cli_builds_organized_audio_session(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    saved_template: str | None,
    explicit_template: str | None,
    expected_template: str,
) -> None:
    radio = FakeTuiRadio()
    audio_transport = FakeAudioTransport()
    captured: dict[str, object] = {}

    monkeypatch.setattr(cli, "selected_radio", lambda args: radio)
    monkeypatch.setattr(
        cli,
        "NetworkAudioTransport",
        lambda *args, **kwargs: audio_transport,
    )
    monkeypatch.setattr(tui, "run_tui", lambda **kwargs: captured.update(kwargs))
    paths = resolve_configuration_paths(
        environ={}, home=tmp_path / "home", system_config_dir=tmp_path / "etc"
    )
    if saved_template is not None:
        paths.user_config_dir.mkdir(parents=True)
        paths.user_config_file.write_text(
            f'version = 1\n[application]\ntui_audio_template = "{saved_template}"\n',
            encoding="utf-8",
        )
    destination = tmp_path / "recordings"
    override = ["--audio-template", explicit_template] if explicit_template is not None else []

    result = cli.main(
        [
            "--host",
            "192.0.2.25",
            "tui",
            "--audio-directory",
            str(destination),
            "--audio-organize-by",
            "scanner,date,channel",
            *override,
        ],
        configuration_paths=paths,
        environ={},
    )

    assert result == 0
    session = captured["audio_session"]
    assert isinstance(session, TuiAudioSession)
    assert session.path_policy.template == expected_template
    assert session.path_policy.directory == destination
    assert not destination.exists()
    assert session.path_policy.organization.components == (
        "scanner",
        "date",
        "channel",
    )


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ((), None),
        (("--audio-output", "one.wav"), None),
        (("--daemon-client", "--audio-directory", "recordings"), "user-{timestamp}.wav"),
        (("--daemon-client", "--managed-display", "--audio-directory", "recordings"), None),
        (
            (
                "--daemon-client", "--managed-display", "--audio-directory", "recordings",
                "--audio-template", "managed-{timestamp}.wav",
            ),
            "managed-{timestamp}.wav",
        ),
    ],
)
def test_saved_recording_filename_template_respects_launch_destination(
    tmp_path: Path, options: tuple[str, ...], expected: str | None,
) -> None:
    paths = resolve_configuration_paths(
        environ={}, home=tmp_path / "home", system_config_dir=tmp_path / "etc"
    )
    paths.system_config_dir.mkdir()
    paths.user_config_dir.mkdir(parents=True)
    for name, path in (("system", paths.system_config_file), ("user", paths.user_config_file)):
        path.write_text(
            f'version = 1\n[application]\ntui_audio_template = "{name}-{{timestamp}}.wav"\n',
            encoding="utf-8",
        )
    args = cli.build_parser(suppress_configuration_defaults=True).parse_args(["tui", *options])

    cli._apply_cli_configuration(args, paths=paths, environ={})

    assert args.audio_template == expected


def test_tui_audio_organization_requires_directory(
    capsys: pytest.CaptureFixture[str],
) -> None:
    result = cli.main(["tui", "--audio-organize-by", "scanner,date"])

    assert result == 2
    assert "--audio-organize-by requires --audio-directory" in capsys.readouterr().err


def test_tui_audio_requires_explicit_network_host(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    result = cli.main(
        ["tui", "--audio-output", str(tmp_path / "tui.wav")]
    )

    assert result == 2
    assert "requires an explicit SDS200 --host" in capsys.readouterr().err


def test_tui_audio_force_requires_output(
    capsys: pytest.CaptureFixture[str],
) -> None:
    result = cli.main(["tui", "--audio-force"])

    assert result == 2
    assert "--audio-force requires --audio-output" in capsys.readouterr().err
