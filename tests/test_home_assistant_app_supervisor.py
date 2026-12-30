from __future__ import annotations

import json
import logging
import signal
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Self

import pytest

from sds200.exceptions import SDS200Error
from sds200.home_assistant_app import (
    HOME_ASSISTANT_APP_MQTT_PASSWORD_VARIABLE,
    HOME_ASSISTANT_APP_NATIVE_DASHBOARD_PORT_KEY,
    HOME_ASSISTANT_APP_REMOTE_DAEMON_PORT_KEY,
    HOME_ASSISTANT_SUPERVISOR_TOKEN_VARIABLE,
    HomeAssistantAppAdvancedExposure,
    HomeAssistantAppOptions,
    HomeAssistantAppSupervisorInfo,
    HomeAssistantMqttService,
)
from sds200.home_assistant_app_advanced import (
    HomeAssistantAppAdvancedAccessPaths,
    default_home_assistant_app_advanced_access_paths,
    issue_home_assistant_app_remote_client,
    load_home_assistant_app_advanced_access_context,
    rotate_home_assistant_app_dashboard_password,
    rotate_home_assistant_app_server_identity,
)
from sds200.home_assistant_app_runtime import HomeAssistantAppRuntimePaths
from sds200.home_assistant_app_supervisor import (
    HomeAssistantAppLaunchPlan,
    HomeAssistantAppSupervisor,
    migrate_home_assistant_app_recordings,
    prepare_home_assistant_app_launch_plan,
    prepare_home_assistant_live_audio_bridge_secret,
    run_home_assistant_app,
)
from sds200.home_assistant_themes import HomeAssistantThemeError


class FakeSignals:
    def __init__(
        self,
        *,
        stop_after_waits: int | None = None,
        reload_after_waits: int | None = None,
    ) -> None:
        self.stop_after_waits = stop_after_waits
        self.reload_after_waits = reload_after_waits
        self.wait_calls = 0
        self.enter_calls = 0
        self.exit_calls = 0
        self._stop_requested = False
        self._last_signal: int | None = None
        self._reload_requested = False

    @property
    def stop_requested(self) -> bool:
        return self._stop_requested

    @property
    def last_signal(self) -> int | None:
        return self._last_signal

    def request_stop(self, signum: int = int(signal.SIGTERM)) -> None:
        self._last_signal = signum
        self._stop_requested = True

    def wait(self, timeout: float | None = None) -> bool:
        del timeout
        self.wait_calls += 1
        if (
            self.reload_after_waits is not None
            and self.wait_calls == self.reload_after_waits
        ):
            self.request_reload()
            return True
        if (
            self.stop_after_waits is not None
            and self.wait_calls >= self.stop_after_waits
        ):
            self.request_stop()
            return True
        return False

    def request_reload(self) -> None:
        self._last_signal = int(signal.SIGHUP)
        self._reload_requested = True

    def consume_reload_request(self) -> bool:
        if not self._reload_requested:
            return False
        self._reload_requested = False
        return True

    def __enter__(self) -> Self:
        self.enter_calls += 1
        return self

    def __exit__(
        self,
        exception_type: type[BaseException] | None,
        exception: BaseException | None,
        traceback: object,
    ) -> None:
        del exception_type, exception, traceback
        self.exit_calls += 1


class FakeProcess:
    def __init__(
        self,
        name: str,
        events: list[str],
        *,
        returncode: int | None = None,
        timeout_on_wait: bool = False,
    ) -> None:
        self.name = name
        self.events = events
        self.returncode = returncode
        self.timeout_on_wait = timeout_on_wait
        self.terminate_calls = 0
        self.kill_calls = 0
        self.wait_calls: list[float | None] = []
        self.sent_signals: list[int] = []

    def poll(self) -> int | None:
        return self.returncode

    def terminate(self) -> None:
        self.terminate_calls += 1
        self.events.append(f"{self.name}:terminate")

    def kill(self) -> None:
        self.kill_calls += 1
        self.events.append(f"{self.name}:kill")
        self.returncode = -9

    def wait(self, timeout: float | None = None) -> int:
        self.wait_calls.append(timeout)
        self.events.append(f"{self.name}:wait")
        if self.timeout_on_wait and self.kill_calls == 0:
            raise subprocess.TimeoutExpired(self.name, timeout)
        if self.returncode is None:
            self.returncode = 0
        return self.returncode

    def send_signal(self, signal_number: int) -> None:
        self.sent_signals.append(signal_number)
        self.events.append(f"{self.name}:signal:{signal_number}")


def runtime_paths(tmp_path: Path) -> HomeAssistantAppRuntimePaths:
    runtime = tmp_path / "run" / "sdsctl"
    return HomeAssistantAppRuntimePaths(
        runtime_directory=runtime,
        mqtt_configuration=runtime / "daemon-mqtt.toml",
        daemon_socket=runtime / "daemon.sock",
        event_socket=runtime / "events.sock",
        pcmu_socket=runtime / "pcmu.sock",
        recording_file_socket=runtime / "recordings.sock",
        recording_directory=tmp_path / "data" / "recordings",
    )


def advanced_paths(tmp_path: Path) -> HomeAssistantAppAdvancedAccessPaths:
    return default_home_assistant_app_advanced_access_paths(
        root=tmp_path / "data" / "advanced-access",
        runtime_directory=tmp_path / "run" / "sdsctl",
    )


def launch_plan(tmp_path: Path) -> HomeAssistantAppLaunchPlan:
    paths = runtime_paths(tmp_path)
    return HomeAssistantAppLaunchPlan(
        options=HomeAssistantAppOptions(scanner_host="192.0.2.25"),
        mqtt_service=HomeAssistantMqttService(
            host="mqtt",
            port=1883,
            ssl=False,
            username="user",
            password="secret",
            protocol="3.1.1",
        ),
        paths=paths,
        daemon_command=("daemon-child",),
        web_command=("web-child",),
        daemon_environment={"DAEMON": "1"},
        web_environment={"WEB": "1"},
    )


def test_launch_plan_repr_does_not_expose_child_environments(
    tmp_path: Path,
) -> None:
    rendered = repr(launch_plan(tmp_path))

    assert "secret" not in rendered
    assert "daemon_environment" not in rendered
    assert "web_environment" not in rendered


def test_migrate_home_assistant_app_recordings_preserves_library(
    tmp_path: Path,
) -> None:
    legacy = tmp_path / "data" / "recordings"
    destination = tmp_path / "media" / "sdsctl" / "recordings"
    nested = legacy / "system" / "department"
    nested.mkdir(parents=True)

    recording = nested / "test.wav"
    metadata = nested / "test.wav.json"
    recording.write_bytes(b"RIFF-test-recording")
    metadata.write_text(
        '{"recording": "test.wav"}\n',
        encoding="utf-8",
    )

    migrated = migrate_home_assistant_app_recordings(
        destination,
        legacy_directory=legacy,
    )

    assert migrated == 2
    assert (
        destination / "system" / "department" / "test.wav"
    ).read_bytes() == b"RIFF-test-recording"
    assert (
        destination / "system" / "department" / "test.wav.json"
    ).read_text(encoding="utf-8") == '{"recording": "test.wav"}\n'
    assert not legacy.exists()

    assert (
        migrate_home_assistant_app_recordings(
            destination,
            legacy_directory=legacy,
        )
        == 0
    )


def test_migrate_home_assistant_app_recordings_rejects_conflicts_without_changes(
    tmp_path: Path,
) -> None:
    legacy = tmp_path / "data" / "recordings"
    destination = tmp_path / "media" / "sdsctl" / "recordings"
    legacy.mkdir(parents=True)
    destination.mkdir(parents=True)

    migratable = legacy / "a.wav"
    conflicting_source = legacy / "b.wav"
    conflicting_destination = destination / "b.wav"

    migratable.write_bytes(b"migratable")
    conflicting_source.write_bytes(b"legacy")
    conflicting_destination.write_bytes(b"existing")

    with pytest.raises(
        SDS200Error,
        match="conflicting destination file",
    ):
        migrate_home_assistant_app_recordings(
            destination,
            legacy_directory=legacy,
        )

    assert migratable.read_bytes() == b"migratable"
    assert conflicting_source.read_bytes() == b"legacy"
    assert conflicting_destination.read_bytes() == b"existing"
    assert not (destination / "a.wav").exists()



@pytest.mark.parametrize(
    "target_is_directory",
    [False, True],
    ids=["file-symlink", "directory-symlink"],
)
def test_migrate_home_assistant_app_recordings_rejects_symlink_entries(
    tmp_path: Path,
    target_is_directory: bool,
) -> None:
    legacy = tmp_path / "data" / "recordings"
    destination = tmp_path / "media" / "sdsctl" / "recordings"
    legacy.mkdir(parents=True)
    destination.mkdir(parents=True)

    outside = tmp_path / "outside"
    if target_is_directory:
        outside.mkdir()
    else:
        outside.write_bytes(b"outside")

    unsafe = legacy / "unsafe"
    unsafe.symlink_to(
        outside,
        target_is_directory=target_is_directory,
    )

    with pytest.raises(
        SDS200Error,
        match="refuses symlinks",
    ):
        migrate_home_assistant_app_recordings(
            destination,
            legacy_directory=legacy,
        )

    assert unsafe.is_symlink()
    assert list(destination.iterdir()) == []


def test_migrate_home_assistant_app_recordings_rejects_symlink_source(
    tmp_path: Path,
) -> None:
    actual_legacy = tmp_path / "actual-legacy"
    actual_legacy.mkdir()
    (actual_legacy / "test.wav").write_bytes(b"recording")

    legacy_parent = tmp_path / "data"
    legacy_parent.mkdir()
    legacy = legacy_parent / "recordings"
    legacy.symlink_to(
        actual_legacy,
        target_is_directory=True,
    )

    destination = tmp_path / "media" / "sdsctl" / "recordings"

    with pytest.raises(
        SDS200Error,
        match="refuses symlinks",
    ):
        migrate_home_assistant_app_recordings(
            destination,
            legacy_directory=legacy,
        )

    assert legacy.is_symlink()
    assert (actual_legacy / "test.wav").read_bytes() == b"recording"
    assert not destination.exists()


@pytest.mark.parametrize(
    "argument",
    [
        "daemon_ready_timeout",
        "daemon_ready_poll_interval",
        "daemon_probe_timeout",
        "web_stop_timeout",
        "daemon_stop_timeout",
        "force_stop_timeout",
        "supervisor_poll_interval",
    ],
)
@pytest.mark.parametrize("value", [0.0, float("nan"), float("inf")])
def test_supervisor_requires_finite_positive_timeouts(
    tmp_path: Path,
    argument: str,
    value: float,
) -> None:
    with pytest.raises(ValueError, match="finite and greater than zero"):
        HomeAssistantAppSupervisor(
            launch_plan(tmp_path),
            **{argument: value},
        )


def test_prepare_launch_plan_generates_config_and_separates_child_secrets(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    options_path = tmp_path / "options.json"
    options_path.write_text(
        json.dumps(
            {
                "scanner_host": "192.0.2.25",
                "mqtt_topic_prefix": "scanner/main",
                "qualified_sds200_menu_control_enabled": True,
            }
        ),
        encoding="utf-8",
    )
    paths = runtime_paths(tmp_path)
    paths.recording_directory.mkdir(parents=True)
    paths.recording_directory.chmod(0o711)

    service = HomeAssistantMqttService(
        host="mqtt",
        port=1883,
        ssl=False,
        username="user",
        password="secret",
        protocol="3.1.1",
    )
    calls: list[Mapping[str, str] | None] = []

    def fake_fetch(
        *,
        environ: Mapping[str, str] | None = None,
        **kwargs: object,
    ) -> HomeAssistantMqttService:
        del kwargs
        calls.append(environ)
        return service

    monkeypatch.setattr(
        "sds200.home_assistant_app_supervisor.fetch_home_assistant_mqtt_service",
        fake_fetch,
    )

    plan = prepare_home_assistant_app_launch_plan(
        options_path=options_path,
        paths=paths,
        supervisor_info=HomeAssistantAppSupervisorInfo(
            container_address="172.30.33.7",
            network={
                HOME_ASSISTANT_APP_REMOTE_DAEMON_PORT_KEY: None,
                HOME_ASSISTANT_APP_NATIVE_DASHBOARD_PORT_KEY: None,
            },
            options={"qualified_sds200_menu_control_enabled": True},
        ),
        environ={
            HOME_ASSISTANT_SUPERVISOR_TOKEN_VARIABLE: "supervisor-token",
            HOME_ASSISTANT_APP_MQTT_PASSWORD_VARIABLE: "stale-password",
            "PATH": "/usr/bin",
        },
    )

    assert calls == [
        {
            HOME_ASSISTANT_SUPERVISOR_TOKEN_VARIABLE: "supervisor-token",
            HOME_ASSISTANT_APP_MQTT_PASSWORD_VARIABLE: "stale-password",
            "PATH": "/usr/bin",
        }
    ]
    assert paths.runtime_directory.is_dir()
    assert paths.recording_directory.is_dir()
    assert paths.recording_directory.stat().st_mode & 0o777 == 0o711
    assert paths.mqtt_configuration.is_file()
    rendered = paths.mqtt_configuration.read_text(encoding="utf-8")
    assert "secret" not in rendered
    assert "commands_enabled = false" in rendered
    assert "[home_assistant]\nenabled = true" in rendered

    assert plan.daemon_environment["PATH"] == "/usr/bin"
    assert (
        plan.daemon_environment[HOME_ASSISTANT_APP_MQTT_PASSWORD_VARIABLE]
        == "secret"
    )
    assert HOME_ASSISTANT_SUPERVISOR_TOKEN_VARIABLE not in plan.daemon_environment

    assert plan.web_environment == {"PATH": "/usr/bin"}
    assert HOME_ASSISTANT_SUPERVISOR_TOKEN_VARIABLE not in plan.web_environment
    assert HOME_ASSISTANT_APP_MQTT_PASSWORD_VARIABLE not in plan.web_environment
    assert plan.daemon_command.count("--enable-qualified-sds200-menu-control") == 1


def test_prepare_launch_plan_rejects_advanced_files_outside_runtime_directory(
    tmp_path: Path,
) -> None:
    options_path = tmp_path / "options.json"
    options_path.write_text(
        '{"scanner_host":"scanner.local"}\n',
        encoding="utf-8",
    )
    misplaced = default_home_assistant_app_advanced_access_paths(
        root=tmp_path / "data" / "advanced-access",
        runtime_directory=tmp_path / "other-run",
    )

    with pytest.raises(ValueError, match="directly inside the App runtime"):
        prepare_home_assistant_app_launch_plan(
            options_path=options_path,
            paths=runtime_paths(tmp_path),
            advanced_paths=misplaced,
            supervisor_info=HomeAssistantAppSupervisorInfo(
                container_address="172.30.33.7",
                network={
                    HOME_ASSISTANT_APP_REMOTE_DAEMON_PORT_KEY: None,
                    HOME_ASSISTANT_APP_NATIVE_DASHBOARD_PORT_KEY: None,
                },
            ),
        )


@pytest.mark.parametrize("browser_devices", [False, True])
def test_prepare_launch_plan_enables_reconciled_advanced_children(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    browser_devices: bool,
) -> None:
    options_path = tmp_path / "options.json"
    options_path.write_text(
        json.dumps(
            {
                "scanner_host": "192.0.2.25",
                "remote_daemon_enabled": True,
                "native_dashboard_enabled": True,
                "advanced_access_server_name": "sdsctl.local",
                "advanced_access_host_address": "192.168.20.15",
            }
        ),
        encoding="utf-8",
    )
    browser_options: dict[str, object] = {}
    if browser_devices:
        from sds200.browser_device_store import BrowserDeviceStore

        browser_root = tmp_path / "browser"
        browser_root.mkdir(mode=0o700)
        BrowserDeviceStore.initialize(browser_root / "authority.sqlite")
        browser_config = browser_root / "server.json"
        browser_config.write_text(json.dumps({
            "version": 1, "authority_path": str(browser_root / "authority.sqlite"),
            "native_origin": "https://sdsctl.local:15443",
            "ingress_admin": {"origin": "https://ha.example.test", "user_ids": ["a" * 32]},
        }))
        browser_config.chmod(0o600)
        browser_options = {"experimental_browser_devices_enabled": True,
                           "browser_device_server_config": str(browser_config)}
        original_options = json.loads(options_path.read_text())
        options_path.write_text(json.dumps({**original_options, **browser_options}))
    app_paths = runtime_paths(tmp_path)
    lifecycle_paths = advanced_paths(tmp_path)
    rotate_home_assistant_app_server_identity(
        lifecycle_paths,
        "sdsctl.local",
        generator=lambda server_name: (
            b"-----BEGIN CERTIFICATE-----\npublic\n-----END CERTIFICATE-----\n",
            b"-----BEGIN PRIVATE KEY-----\nprivate\n-----END PRIVATE KEY-----\n",
        ),
    )
    dashboard_password = rotate_home_assistant_app_dashboard_password(
        lifecycle_paths
    ).password
    enrollment = issue_home_assistant_app_remote_client(
        lifecycle_paths,
        client_id="pi-display",
        control=False,
        host_address="192.168.20.15",
        server_name="sdsctl.local",
        host_port=15044,
    )
    service = HomeAssistantMqttService(
        host="mqtt",
        port=1883,
        ssl=False,
        username="user",
        password="secret",
        protocol="3.1.1",
    )
    monkeypatch.setattr(
        "sds200.home_assistant_app_supervisor.fetch_home_assistant_mqtt_service",
        lambda **kwargs: service,
    )

    plan = prepare_home_assistant_app_launch_plan(
        options_path=options_path,
        paths=app_paths,
        advanced_paths=lifecycle_paths,
        supervisor_info=HomeAssistantAppSupervisorInfo(
            container_address="172.30.33.7",
            network={
                HOME_ASSISTANT_APP_REMOTE_DAEMON_PORT_KEY: 15044,
                HOME_ASSISTANT_APP_NATIVE_DASHBOARD_PORT_KEY: 15443,
            },
            options={
                "remote_daemon_enabled": True,
                "native_dashboard_enabled": True,
                "advanced_access_server_name": "sdsctl.local",
                "advanced_access_host_address": "192.168.20.15",
                **browser_options,
            },
        ),
        environ={
            HOME_ASSISTANT_SUPERVISOR_TOKEN_VARIABLE: "supervisor-token",
            "PATH": "/usr/bin",
        },
    )

    assert plan.advanced_paths is lifecycle_paths
    assert plan.advanced_exposure is not None
    assert plan.advanced_exposure.remote_daemon_host_port == 15044
    assert plan.advanced_exposure.native_dashboard_host_port == 15443
    assert plan.daemon_command[-2:] == (
        "--remote-config",
        str(lifecycle_paths.runtime_remote_configuration),
    )
    assert lifecycle_paths.runtime_remote_configuration.is_file()
    assert plan.native_web_command
    assert "--home-assistant-ingress" not in plan.native_web_command
    assert plan.native_web_environment == {"PATH": "/usr/bin"}
    assert dashboard_password not in repr(plan)
    assert enrollment.credential not in repr(plan)
    context = load_home_assistant_app_advanced_access_context(lifecycle_paths)
    for command in (plan.web_command, plan.native_web_command):
        assert ("--experimental-browser-devices" in command) is browser_devices
        if browser_devices:
            assert command[command.index("--browser-device-config") + 1] == str(browser_config)
    for key, value in browser_options.items():
        assert context.options[key] == value
    assert context.container_address == "172.30.33.7"
    assert context.network[HOME_ASSISTANT_APP_REMOTE_DAEMON_PORT_KEY] == 15044
    assert HOME_ASSISTANT_SUPERVISOR_TOKEN_VARIABLE not in (
        lifecycle_paths.runtime_remote_configuration.parent
        / "home-assistant-advanced-context.json"
    ).read_text(encoding="ascii")


@pytest.mark.parametrize("problem", ["missing-config", "missing-authority", "wrong-origin",
                                     "no-admin", "unprepared-native", "public-config"])
def test_browser_preflight_precedes_runtime_writes_and_service_discovery(
    tmp_path, monkeypatch, problem,
):
    from sds200.browser_device_store import BrowserDeviceStore

    root = tmp_path / "browser"
    root.mkdir(mode=0o700)
    database = root / "authority.sqlite"
    if problem != "missing-authority":
        BrowserDeviceStore.initialize(database)
    config = root / "server.json"
    document = {
        "version": 1, "authority_path": str(database),
        "native_origin": "https://wrong.example.test" if problem == "wrong-origin"
        else "https://192.168.20.15:8443",
        "ingress_admin": None if problem == "no-admin" else {
            "origin": "https://ha.example.test", "user_ids": ["a" * 32],
        },
    }
    if problem != "missing-config":
        config.write_text(json.dumps(document))
        config.chmod(0o644 if problem == "public-config" else 0o600)
    options = tmp_path / "options.json"
    options.write_text(json.dumps({
        "scanner_host": "192.0.2.25", "native_dashboard_enabled": True,
        "advanced_access_server_name": "192.168.20.15",
        "experimental_browser_devices_enabled": True, "browser_device_server_config": str(config),
    }))
    for name in (
        "fetch_home_assistant_mqtt_service", "write_home_assistant_app_advanced_access_context",
        "_prepare_runtime_directories",
    ):
        monkeypatch.setattr("sds200.home_assistant_app_supervisor." + name,
                            lambda *a, **kw: pytest.fail("Preflight must precede runtime setup"))
    with pytest.raises(SDS200Error):
        prepare_home_assistant_app_launch_plan(
            options_path=options, paths=runtime_paths(tmp_path),
            advanced_paths=advanced_paths(tmp_path),
            supervisor_info=HomeAssistantAppSupervisorInfo(
                container_address="172.30.33.7", network={"8443/tcp": 8443},
            ), environ={},
        )
    if problem == "missing-authority":
        assert not database.exists()


def test_prepare_launch_plan_removes_stale_disabled_remote_configuration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    options_path = tmp_path / "options.json"
    options_path.write_text('{"scanner_host":"192.0.2.25"}\n', encoding="utf-8")
    lifecycle_paths = advanced_paths(tmp_path)
    lifecycle_paths.runtime_remote_configuration.parent.mkdir(parents=True)
    lifecycle_paths.runtime_remote_configuration.write_text(
        "stale\n",
        encoding="utf-8",
    )
    service = HomeAssistantMqttService(
        host="mqtt",
        port=1883,
        ssl=False,
        username="user",
        password="secret",
        protocol="3.1.1",
    )
    monkeypatch.setattr(
        "sds200.home_assistant_app_supervisor.fetch_home_assistant_mqtt_service",
        lambda **kwargs: service,
    )

    plan = prepare_home_assistant_app_launch_plan(
        options_path=options_path,
        paths=runtime_paths(tmp_path),
        advanced_paths=lifecycle_paths,
        supervisor_info=HomeAssistantAppSupervisorInfo(
            container_address="172.30.33.7",
            network={
                HOME_ASSISTANT_APP_REMOTE_DAEMON_PORT_KEY: None,
                HOME_ASSISTANT_APP_NATIVE_DASHBOARD_PORT_KEY: None,
            },
        ),
        environ={HOME_ASSISTANT_SUPERVISOR_TOKEN_VARIABLE: "supervisor-token"},
    )

    assert "--remote-config" not in plan.daemon_command
    assert plan.native_web_command == ()
    assert not lifecycle_paths.runtime_remote_configuration.exists()


def test_prepare_launch_plan_withholds_incomplete_advanced_listeners(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    options_path = tmp_path / "options.json"
    options_path.write_text(
        json.dumps(
            {
                "scanner_host": "192.0.2.25",
                "remote_daemon_enabled": True,
                "native_dashboard_enabled": True,
                "advanced_access_server_name": "sdsctl.local",
                "advanced_access_host_address": "192.168.20.15",
            }
        ),
        encoding="utf-8",
    )
    service = HomeAssistantMqttService(
        host="mqtt",
        port=1883,
        ssl=False,
        username="user",
        password="secret",
        protocol="3.1.1",
    )
    monkeypatch.setattr(
        "sds200.home_assistant_app_supervisor.fetch_home_assistant_mqtt_service",
        lambda **kwargs: service,
    )
    caplog.set_level(logging.WARNING)

    plan = prepare_home_assistant_app_launch_plan(
        options_path=options_path,
        paths=runtime_paths(tmp_path),
        advanced_paths=advanced_paths(tmp_path),
        supervisor_info=HomeAssistantAppSupervisorInfo(
            container_address="172.30.33.7",
            network={
                HOME_ASSISTANT_APP_REMOTE_DAEMON_PORT_KEY: 15044,
                HOME_ASSISTANT_APP_NATIVE_DASHBOARD_PORT_KEY: 15443,
            },
        ),
        environ={HOME_ASSISTANT_SUPERVISOR_TOKEN_VARIABLE: "supervisor-token"},
    )

    assert "--remote-config" not in plan.daemon_command
    assert plan.native_web_command == ()
    assert "remote daemon is enabled" in caplog.text
    assert "native dashboard is enabled" in caplog.text


def test_app_startup_reports_invalid_utf8_options_without_starting_services(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from sds200 import home_assistant_app_supervisor as app

    path = tmp_path / "options.json"
    contents = b'{"scanner_host":"\xff"}'
    path.write_bytes(contents)

    def refuse_runtime(*args: object, **kwargs: object) -> None:
        pytest.fail("Malformed App options must stop before access to Supervisor or services")

    def run_fixture() -> int:
        return run_home_assistant_app(
            options_path=path, environ={}, lovelace_card_installer=refuse_runtime
        )

    monkeypatch.setattr(app, "fetch_home_assistant_app_supervisor_info", refuse_runtime)
    monkeypatch.setattr(app, "HomeAssistantAppSupervisor", refuse_runtime)
    monkeypatch.setattr(app, "run_home_assistant_app", run_fixture)

    assert app.main() == 2
    captured = capsys.readouterr()
    assert not captured.out
    assert captured.err == f"error: Home Assistant App options {path} must be encoded as UTF-8.\n"
    assert path.read_bytes() == contents


def test_run_home_assistant_app_installs_lovelace_card_before_supervisor(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = launch_plan(tmp_path)
    events: list[str] = []

    def fake_prepare(**kwargs: object) -> HomeAssistantAppLaunchPlan:
        del kwargs
        events.append("prepare")
        return plan

    class FakeSupervisor:
        def __init__(
            self,
            received: HomeAssistantAppLaunchPlan,
        ) -> None:
            assert received is plan

        def run(self) -> int:
            events.append("supervisor")
            return 7

    def installer() -> Path:
        events.append("install")
        return tmp_path / "sds200-card.js"

    monkeypatch.setattr(
        "sds200.home_assistant_app_supervisor."
        "prepare_home_assistant_app_launch_plan",
        fake_prepare,
    )
    monkeypatch.setattr(
        "sds200.home_assistant_app_supervisor."
        "HomeAssistantAppSupervisor",
        FakeSupervisor,
    )

    assert (
        run_home_assistant_app(
            lovelace_card_installer=installer,
        )
        == 7
    )
    assert events == [
        "prepare",
        "install",
        "supervisor",
    ]


@pytest.mark.parametrize(
    "installation_error",
    [
        SDS200Error("unsafe Lovelace target"),
        HomeAssistantThemeError("invalid built-in theme manifest"),
        PermissionError(
            "read-only Home Assistant configuration"
        ),
    ],
)
def test_run_home_assistant_app_isolates_lovelace_installation_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    installation_error: Exception,
) -> None:
    plan = launch_plan(tmp_path)
    events: list[str] = []

    def fake_prepare(**kwargs: object) -> HomeAssistantAppLaunchPlan:
        del kwargs
        events.append("prepare")
        return plan

    class FakeSupervisor:
        def __init__(
            self,
            received: HomeAssistantAppLaunchPlan,
        ) -> None:
            assert received is plan

        def run(self) -> int:
            events.append("supervisor")
            return 11

    def installer() -> Path:
        events.append("install")
        raise installation_error

    monkeypatch.setattr(
        "sds200.home_assistant_app_supervisor."
        "prepare_home_assistant_app_launch_plan",
        fake_prepare,
    )
    monkeypatch.setattr(
        "sds200.home_assistant_app_supervisor."
        "HomeAssistantAppSupervisor",
        FakeSupervisor,
    )

    caplog.set_level(logging.WARNING)

    assert (
        run_home_assistant_app(
            lovelace_card_installer=installer,
        )
        == 11
    )
    assert events == [
        "prepare",
        "install",
        "supervisor",
    ]
    assert (
        "Home Assistant Lovelace card installation failed"
        in caplog.text
    )
    assert installation_error.__class__.__name__ in caplog.text


def test_run_home_assistant_app_custom_paths_do_not_install_lovelace_card(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = launch_plan(tmp_path)
    paths = runtime_paths(tmp_path)
    events: list[str] = []

    def fake_prepare(**kwargs: object) -> HomeAssistantAppLaunchPlan:
        assert kwargs["paths"] is paths
        events.append("prepare")
        return plan

    class FakeSupervisor:
        def __init__(
            self,
            received: HomeAssistantAppLaunchPlan,
        ) -> None:
            assert received is plan

        def run(self) -> int:
            events.append("supervisor")
            return 13

    def forbidden_installer() -> Path:
        raise AssertionError(
            "custom runtime paths must not install into Home Assistant"
        )

    monkeypatch.setattr(
        "sds200.home_assistant_app_supervisor."
        "prepare_home_assistant_app_launch_plan",
        fake_prepare,
    )
    monkeypatch.setattr(
        "sds200.home_assistant_app_supervisor."
        "HomeAssistantAppSupervisor",
        FakeSupervisor,
    )

    assert (
        run_home_assistant_app(
            paths=paths,
            lovelace_card_installer=forbidden_installer,
        )
        == 13
    )
    assert events == [
        "prepare",
        "supervisor",
    ]


def test_supervisor_starts_web_only_after_daemon_readiness(
    tmp_path: Path,
) -> None:
    events: list[str] = []
    daemon = FakeProcess("daemon", events)
    web = FakeProcess("web", events)
    created: list[tuple[tuple[str, ...], dict[str, str]]] = []
    processes = iter((daemon, web))
    signals = FakeSignals(stop_after_waits=1)
    probes = 0

    def factory(
        command: Sequence[str],
        environment: Mapping[str, str],
    ) -> FakeProcess:
        created.append((tuple(command), dict(environment)))
        child = next(processes)
        events.append(f"start:{child.name}")
        return child

    def ready_probe(path: Path, timeout: float) -> bool:
        nonlocal probes
        probes += 1
        assert path == launch_plan(tmp_path).paths.daemon_socket
        assert timeout == 0.5
        events.append("daemon:ready")
        return True

    plan = launch_plan(tmp_path)
    supervisor = HomeAssistantAppSupervisor(
        plan,
        process_factory=factory,
        daemon_ready_probe=ready_probe,
        signals=signals,
    )

    assert supervisor.run() == 0

    assert probes == 1
    assert created == [
        (("daemon-child",), {"DAEMON": "1"}),
        (("web-child",), {"WEB": "1"}),
    ]
    assert events[:3] == [
        "start:daemon",
        "daemon:ready",
        "start:web",
    ]


def test_supervisor_forwards_reload_signal_only_to_daemon(
    tmp_path: Path,
) -> None:
    events: list[str] = []
    daemon = FakeProcess("daemon", events)
    web = FakeProcess("web", events)
    processes = iter((daemon, web))

    base = launch_plan(tmp_path)
    plan = HomeAssistantAppLaunchPlan(
        options=base.options,
        mqtt_service=base.mqtt_service,
        paths=base.paths,
        daemon_command=base.daemon_command,
        web_command=base.web_command,
        daemon_environment=base.daemon_environment,
        web_environment=base.web_environment,
        advanced_exposure=HomeAssistantAppAdvancedExposure(
            container_address="172.30.33.7",
            remote_daemon_host_port=50443,
        ),
    )
    supervisor = HomeAssistantAppSupervisor(
        plan,
        process_factory=lambda command, environment: next(processes),
        daemon_ready_probe=lambda path, timeout: True,
        signals=FakeSignals(reload_after_waits=1, stop_after_waits=2),
    )

    assert supervisor.run() == 0
    assert daemon.sent_signals == [int(signal.SIGHUP)]
    assert web.sent_signals == []
    assert events[-4:] == [
        "web:terminate",
        "web:wait",
        "daemon:terminate",
        "daemon:wait",
    ]


def test_supervisor_does_not_start_web_when_stop_arrives_during_readiness(
    tmp_path: Path,
) -> None:
    events: list[str] = []
    daemon = FakeProcess("daemon", events)
    signals = FakeSignals(stop_after_waits=1)
    created = 0

    def factory(
        command: Sequence[str],
        environment: Mapping[str, str],
    ) -> FakeProcess:
        nonlocal created
        del command, environment
        created += 1
        return daemon

    supervisor = HomeAssistantAppSupervisor(
        launch_plan(tmp_path),
        process_factory=factory,
        daemon_ready_probe=lambda path, timeout: False,
        signals=signals,
    )

    assert supervisor.run() == 0
    assert created == 1
    assert daemon.terminate_calls == 1


def test_supervisor_rejects_daemon_exit_before_readiness(
    tmp_path: Path,
) -> None:
    events: list[str] = []
    daemon = FakeProcess("daemon", events, returncode=7)

    supervisor = HomeAssistantAppSupervisor(
        launch_plan(tmp_path),
        process_factory=lambda command, environment: daemon,
        daemon_ready_probe=lambda path, timeout: False,
        signals=FakeSignals(),
    )

    with pytest.raises(
        Exception,
        match="daemon exited before readiness with status 7",
    ):
        supervisor.run()

    assert daemon.terminate_calls == 0


@pytest.mark.parametrize(
    ("failed_child", "returncode", "message"),
    [
        ("daemon", 0, "daemon exited unexpectedly with status 0"),
        ("daemon", 3, "daemon exited unexpectedly with status 3"),
        ("web", 0, "web process exited unexpectedly with status 0"),
        ("web", 4, "web process exited unexpectedly with status 4"),
    ],
)
def test_supervisor_stops_sibling_when_child_exits(
    tmp_path: Path,
    failed_child: str,
    returncode: int,
    message: str,
) -> None:
    events: list[str] = []
    daemon = FakeProcess("daemon", events)
    web = FakeProcess(
        "web",
        events,
        returncode=returncode if failed_child == "web" else None,
    )
    processes = iter((daemon, web))

    def factory(
        command: Sequence[str],
        environment: Mapping[str, str],
    ) -> FakeProcess:
        del command, environment
        child = next(processes)
        if child is web and failed_child == "daemon":
            daemon.returncode = returncode
        return child

    supervisor = HomeAssistantAppSupervisor(
        launch_plan(tmp_path),
        process_factory=factory,
        daemon_ready_probe=lambda path, timeout: True,
        signals=FakeSignals(),
    )

    with pytest.raises(Exception, match=message):
        supervisor.run()

    if failed_child == "daemon":
        assert web.terminate_calls == 1
        assert daemon.terminate_calls == 0
    else:
        assert web.terminate_calls == 0
        assert daemon.terminate_calls == 1


def test_clean_finite_daemon_exit_is_not_normal_app_shutdown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A finite acceptance child needs its own shutdown integration.

    Do not turn every clean child exit into App success: the normal daemon and
    web server must remain long-lived until the App receives a stop request.
    """
    from sds200 import home_assistant_app_supervisor as app

    events: list[str] = []
    daemon = FakeProcess("daemon", events)
    web = FakeProcess("web", events)
    processes = iter((daemon, web))

    def factory(command: Sequence[str], environment: Mapping[str, str]) -> FakeProcess:
        del command, environment
        child = next(processes)
        if child is web:
            daemon.returncode = 0
        return child

    supervisor = HomeAssistantAppSupervisor(
        launch_plan(tmp_path),
        process_factory=factory,
        daemon_ready_probe=lambda path, timeout: True,
        signals=FakeSignals(),
    )
    monkeypatch.setattr(app, "run_home_assistant_app", supervisor.run)

    assert app.main() == 2
    assert "daemon exited unexpectedly with status 0" in capsys.readouterr().err
    assert web.terminate_calls == 1
    assert daemon.terminate_calls == 0


def test_supervisor_forces_child_after_bounded_graceful_stop(
    tmp_path: Path,
) -> None:
    events: list[str] = []
    daemon = FakeProcess(
        "daemon",
        events,
        timeout_on_wait=True,
    )
    web = FakeProcess("web", events)
    processes = iter((daemon, web))

    supervisor = HomeAssistantAppSupervisor(
        launch_plan(tmp_path),
        process_factory=lambda command, environment: next(processes),
        daemon_ready_probe=lambda path, timeout: True,
        signals=FakeSignals(stop_after_waits=1),
        web_stop_timeout=1.0,
        daemon_stop_timeout=2.0,
        force_stop_timeout=0.5,
    )

    assert supervisor.run() == 0
    assert web.kill_calls == 0
    assert web.wait_calls == [1.0]
    assert daemon.terminate_calls == 1
    assert daemon.kill_calls == 1
    assert daemon.wait_calls == [2.0, 0.5]
    assert events.index("web:terminate") < events.index("daemon:terminate")


def test_supervisor_readiness_timeout_is_bounded(
    tmp_path: Path,
) -> None:
    events: list[str] = []
    daemon = FakeProcess("daemon", events)
    times = iter((0.0, 0.0, 1.1))

    supervisor = HomeAssistantAppSupervisor(
        launch_plan(tmp_path),
        process_factory=lambda command, environment: daemon,
        daemon_ready_probe=lambda path, timeout: False,
        signals=FakeSignals(),
        daemon_ready_timeout=1.0,
        daemon_ready_poll_interval=0.1,
        monotonic=lambda: next(times),
    )

    with pytest.raises(
        Exception,
        match="did not become ready before the 1-second deadline",
    ):
        supervisor.run()

    assert daemon.terminate_calls == 1


def test_supervisor_uses_distinct_default_child_stop_budgets(
    tmp_path: Path,
) -> None:
    supervisor = HomeAssistantAppSupervisor(
        launch_plan(tmp_path),
        process_factory=lambda command, environment: FakeProcess(
            "unused",
            [],
        ),
        daemon_ready_probe=lambda path, timeout: True,
        signals=FakeSignals(stop_after_waits=1),
    )

    assert supervisor.web_stop_timeout == 5.0
    assert supervisor.daemon_stop_timeout == 30.0
    assert supervisor.force_stop_timeout == 5.0


def test_supervisor_brackets_media_child_between_web_and_daemon(
    tmp_path: Path,
) -> None:
    events: list[str] = []
    daemon = FakeProcess("daemon", events)
    media = FakeProcess("media", events)
    web = FakeProcess("web", events)
    processes = iter((daemon, media, web))
    base = launch_plan(tmp_path)
    plan = HomeAssistantAppLaunchPlan(
        options=base.options,
        mqtt_service=base.mqtt_service,
        paths=base.paths,
        daemon_command=base.daemon_command,
        web_command=base.web_command,
        daemon_environment=base.daemon_environment,
        web_environment=base.web_environment,
        media_command=("media-child",),
        media_environment={"MEDIA": "1"},
    )
    created: list[tuple[tuple[str, ...], dict[str, str]]] = []

    def factory(
        command: Sequence[str],
        environment: Mapping[str, str],
    ) -> FakeProcess:
        created.append((tuple(command), dict(environment)))
        child = next(processes)
        events.append(f"start:{child.name}")
        return child

    supervisor = HomeAssistantAppSupervisor(
        plan,
        process_factory=factory,
        daemon_ready_probe=lambda path, timeout: True,
        signals=FakeSignals(stop_after_waits=1),
    )

    assert supervisor.run() == 0
    assert created == [
        (("daemon-child",), {"DAEMON": "1"}),
        (("media-child",), {"MEDIA": "1"}),
        (("web-child",), {"WEB": "1"}),
    ]
    assert events[:3] == ["start:daemon", "start:media", "start:web"]
    assert events[-6:] == [
        "web:terminate",
        "web:wait",
        "media:terminate",
        "media:wait",
        "daemon:terminate",
        "daemon:wait",
    ]


def test_supervisor_starts_and_stops_optional_native_web_child(
    tmp_path: Path,
) -> None:
    events: list[str] = []
    daemon = FakeProcess("daemon", events)
    media = FakeProcess("media", events)
    web = FakeProcess("web", events)
    native_web = FakeProcess("native-web", events)
    processes = iter((daemon, media, web, native_web))
    base = launch_plan(tmp_path)
    plan = HomeAssistantAppLaunchPlan(
        options=base.options,
        mqtt_service=base.mqtt_service,
        paths=base.paths,
        daemon_command=base.daemon_command,
        web_command=base.web_command,
        daemon_environment=base.daemon_environment,
        web_environment=base.web_environment,
        media_command=("media-child",),
        media_environment={"MEDIA": "1"},
        native_web_command=("native-web-child",),
        native_web_environment={"NATIVE_WEB": "1"},
    )

    assert (
        HomeAssistantAppSupervisor(
            plan,
            process_factory=lambda command, environment: next(processes),
            daemon_ready_probe=lambda path, timeout: True,
            signals=FakeSignals(stop_after_waits=1),
        ).run()
        == 0
    )

    assert events[-8:] == [
        "native-web:terminate",
        "native-web:wait",
        "web:terminate",
        "web:wait",
        "media:terminate",
        "media:wait",
        "daemon:terminate",
        "daemon:wait",
    ]


def test_live_audio_bridge_secret_is_created_once_mode_0600(
    tmp_path: Path,
) -> None:
    path = tmp_path / "data" / "live-audio-bridge.key"

    prepare_home_assistant_live_audio_bridge_secret(path)
    first = path.read_bytes()
    prepare_home_assistant_live_audio_bridge_secret(path)

    assert path.read_bytes() == first
    assert len(first.strip()) == 43
    assert path.stat().st_mode & 0o777 == 0o600


def test_live_audio_bridge_secret_rejects_symlink(tmp_path: Path) -> None:
    target = tmp_path / "target"
    target.write_text("x" * 43, encoding="ascii")
    target.chmod(0o600)
    path = tmp_path / "live-audio-bridge.key"
    path.symlink_to(target)

    with pytest.raises(SDS200Error, match="mode-0600 regular file"):
        prepare_home_assistant_live_audio_bridge_secret(path)
