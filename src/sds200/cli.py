# PYTHON_ARGCOMPLETE_OK
from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import sys
import threading
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import sleep
from types import FrameType
from typing import Any, BinaryIO, Protocol, cast
from urllib.parse import urlsplit

from . import __version__
from .asterisk_moh import AsteriskMohSignalController, PcmStreamSink
from .audio import AudioStream, AudioTransport, DisabledAudioTransport
from .audio_recording import PcmuWavRecorder, decode_mulaw
from .audio_sinks import (
    AudioFanoutSession,
    PcmSink,
    PcmSinkRouter,
    PcmWavSink,
    SoundDevicePlaybackSink,
    inspect_audio_backend,
)
from .commands import NAVIGATION_TARGETS
from .completion import (
    SUPPORTED_SHELLS,
    command_completer,
    completion_script,
    enable_tab_completion,
    port_completer,
    profile_completer,
)
from .configuration import (
    APPLICATION_CONFIGURATION_FIELDS,
    DEFAULT_TUI_AUDIO_BUFFER_MS,
    DEFAULT_TUI_AUDIO_HISTORY_LIMIT,
    DEFAULT_TUI_PSI_AUTO_RECOVER,
    DEFAULT_TUI_PSI_RECOVER_AFTER,
    DEFAULT_TUI_PSI_RECOVERY_COOLDOWN,
    ConfigurationPaths,
    DaemonRuntimeConfiguration,
    ResolvedApplicationConfiguration,
    load_application_configuration,
    load_daemon_runtime_configuration,
    resolve_configuration_paths,
)
from .daemon_api import (
    DAEMON_API_DEFAULT_CONTROL_TIMEOUT,
    DAEMON_API_DEFAULT_HOLD_STATE_TIMEOUT,
    DAEMON_API_MAX_REQUEST_DURATION,
    DaemonApiOperation,
    DaemonReadOnlyApi,
)
from .daemon_client import (
    DAEMON_API_CLIENT_DEFAULT_TIMEOUT,
    DaemonApiClient,
)
from .daemon_destination_activation import (
    DaemonDestinationCoordinator,
    DaemonDestinationFactory,
)
from .daemon_destination_reload import DaemonDestinationReloader
from .daemon_destinations import (
    load_daemon_destination_configuration,
)
from .daemon_display_profile import DaemonDisplayProfile
from .daemon_event_client import (
    DaemonEventClient,
)
from .daemon_event_server import (
    DAEMON_EVENT_DEFAULT_MAX_CLIENTS,
    DAEMON_EVENT_DEFAULT_SEND_TIMEOUT,
    DAEMON_EVENT_DEFAULT_SHUTDOWN_TIMEOUT,
    DaemonEventServer,
)
from .daemon_event_stream import DaemonEventStream
from .daemon_events import (
    DAEMON_EVENT_DEFAULT_MAX_BYTES,
    DAEMON_EVENT_DEFAULT_QUEUE_CAPACITY,
    DaemonEvent,
    DaemonEventKind,
)
from .daemon_front_panel_control import QualifiedMenuControlPolicy
from .daemon_ipc import (
    DaemonSocketListener,
    resolve_daemon_event_socket_location,
    resolve_daemon_live_audio_socket_location,
    resolve_daemon_pcmu_socket_location,
    resolve_daemon_recording_file_socket_location,
    resolve_daemon_socket_location,
    resolve_daemon_waterfall_socket_location,
)
from .daemon_live_audio_server import (
    DAEMON_LIVE_AUDIO_DEFAULT_MAX_CLIENTS,
    DAEMON_LIVE_AUDIO_DEFAULT_SEND_TIMEOUT,
    DAEMON_LIVE_AUDIO_DEFAULT_SHUTDOWN_TIMEOUT,
    DaemonLiveAudioServer,
)
from .daemon_mqtt import load_daemon_mqtt_configuration
from .daemon_mqtt_paho import PahoMqttBrokerFactory
from .daemon_mqtt_worker import DaemonMqttWorker
from .daemon_pcmu_audio import DaemonPcmuAudioTransport
from .daemon_pcmu_client import DaemonPcmuClient
from .daemon_pcmu_server import (
    DAEMON_PCMU_DEFAULT_MAX_CLIENTS,
    DAEMON_PCMU_DEFAULT_SEND_TIMEOUT,
    DAEMON_PCMU_DEFAULT_SHUTDOWN_TIMEOUT,
    DaemonPcmuServer,
)
from .daemon_process import DaemonProcess
from .daemon_recording import DaemonRecordingManager
from .daemon_recording_file_client import (
    DAEMON_RECORDING_FILE_CLIENT_DEFAULT_MAX_CONTENT_BYTES,
    DaemonRecordingFileClient,
)
from .daemon_recording_file_protocol import (
    RECORDING_FILE_DEFAULT_MAX_IDENTIFIER_BYTES,
)
from .daemon_recording_file_server import (
    DAEMON_RECORDING_FILE_DEFAULT_CLIENT_TIMEOUT,
    DAEMON_RECORDING_FILE_DEFAULT_MAX_CLIENTS,
    DAEMON_RECORDING_FILE_DEFAULT_SHUTDOWN_TIMEOUT,
    DaemonRecordingFileServer,
)
from .daemon_remote import (
    DAEMON_REMOTE_DEFAULT_PORT,
    load_daemon_remote_configuration,
)
from .daemon_remote_client import (
    DAEMON_REMOTE_CLIENT_ENDPOINT,
    DaemonRemoteClientConfiguration,
    DaemonRemoteClientTransport,
)
from .daemon_remote_deployment import (
    DAEMON_REMOTE_COMPOSE_CONFIG_PATH,
    preflight_daemon_remote_container_deployment,
)
from .daemon_remote_profiles import load_daemon_remote_client_profiles
from .daemon_remote_reconnect import (
    DaemonRemoteReconnectPolicy,
    daemon_remote_error_is_reconnectable,
)
from .daemon_remote_runtime import (
    PackagedDaemonRemoteService,
    build_packaged_daemon_remote_service,
)
from .daemon_remote_service import DaemonRemoteService
from .daemon_runtime import DaemonRuntime
from .daemon_server import (
    DAEMON_API_DEFAULT_CLIENT_TIMEOUT,
    DAEMON_API_DEFAULT_MAX_CLIENTS,
    DAEMON_API_DEFAULT_MAX_REQUEST_BYTES,
    DAEMON_API_DEFAULT_MAX_RESPONSE_BYTES,
    DAEMON_API_DEFAULT_SHUTDOWN_TIMEOUT,
    DaemonApiServer,
)
from .daemon_tui import DaemonTuiRadio
from .daemon_waterfall_client import DaemonWaterfallClient
from .daemon_waterfall_protocol import (
    DAEMON_WATERFALL_DEFAULT_MAX_RECORD_BYTES,
    DaemonWaterfallRecord,
)
from .daemon_waterfall_server import DaemonWaterfallServer
from .device import choose_scanner, discover_scanners
from .discovery import (
    DEFAULT_DISCOVERY_TIMEOUT,
    DEFAULT_DISCOVERY_WORKERS,
    DEFAULT_MAX_DISCOVERY_HOSTS,
    discover_network_scanners,
)
from .exceptions import (
    CommandRejectedError,
    DaemonDisconnectedError,
    DaemonProtocolError,
    SDS200Error,
)
from .front_panel_keys import FrontPanelKey
from .home_assistant_live_audio import (
    LiveAudioEncoderPipeline,
    LiveAudioSession,
)
from .home_assistant_theme_activation import (
    HomeAssistantActivationInventory,
    activate_home_assistant_theme,
    deactivate_home_assistant_theme,
    home_assistant_activation_inventory,
)
from .logging_config import LOG_LEVEL_NAMES, configure_logging
from .managed_display import (
    MANAGED_DISPLAY_CONFIGURATION_EXIT,
    MANAGED_DISPLAY_TEMPORARY_EXIT,
    ManagedDisplayConfigurationError,
    inspect_managed_display_terminal,
    managed_display_failure_status,
    managed_display_service_template,
    report_managed_display_wait,
    require_observe_only_display,
)
from .models import HealthSummary, RadioEvent, RadioHealth, StatusResponse
from .monitor import TerminalMonitor
from .network import DEFAULT_UDP_PORT
from .network_audio import NetworkAudioTransport
from .pcmu_protocol import (
    PCMU_STREAM_DEFAULT_MAX_ENDPOINT_BYTES,
    PCMU_STREAM_DEFAULT_MAX_FRAME_BYTES,
    PCMU_STREAM_HEADER_BYTES,
)
from .pcmu_stream import PcmuStream
from .pcmu_subscriptions import (
    PCMU_DEFAULT_MAX_PAYLOAD_BYTES,
    PCMU_DEFAULT_QUEUE_CAPACITY,
)
from .profiles import (
    TRANSPORT_PREFERENCES,
    ConnectionProfile,
    ProfileRepairResult,
    ProfileStore,
    TransportPreference,
    profile_from_discovery,
    repair_profile,
)
from .radio import SDSScanner
from .recording_inventory import scan_recording_inventory
from .recording_organization import RecordingOrganizationPolicy
from .recording_paths import DEFAULT_RECORDING_TEMPLATE, RecordingPathPolicy
from .recording_retention import (
    RecordingRetentionPlan,
    RecordingRetentionPolicy,
    plan_recording_retention,
)
from .recording_retention_execution import (
    RecordingRetentionExecutionResult,
    execute_recording_retention,
    recording_retention_confirmation_token,
)
from .reliability import ReconnectPolicy
from .remote_audio_profiles import RemoteAudioProfileStore
from .rich_cli import (
    COLOR_MODES,
    RichCliRenderer,
    palette_for_name,
)
from .rtsp import DEFAULT_RTSP_PORT
from .scanner import SUPPORTED_SCANNER_MODELS, ScannerModel, normalize_model_name
from .state import snapshot_from_scanner_info
from .theme_lifecycle import (
    HOME_ASSISTANT_CODE_TRUST_TOKEN,
    THEME_INTERFACES,
    ThemeInventory,
    ThemePackageSummary,
    discover_theme_inventory,
    install_theme_package,
    remove_theme_package,
    validate_theme_package,
)
from .tui_audio import TuiAudioSession
from .tui_logging import TuiLogBuffer, capture_package_logs
from .tui_theme_runtime import (
    TuiThemeRuntimeAsset,
    TuiThemeRuntimeRegistry,
    build_tui_theme_runtime,
)
from .web_server import (
    WEB_DASHBOARD_CONTAINER_EXPOSURE_HOST,
    WEB_DASHBOARD_DEFAULT_ACCESS_LOG,
    WEB_DASHBOARD_DEFAULT_HOST,
    WEB_DASHBOARD_DEFAULT_PORT,
    WEB_DASHBOARD_HOME_ASSISTANT_INGRESS_HOST,
    WEB_DASHBOARD_INSTALL_ERROR,
    normalize_authenticated_lan_host,
    normalize_authenticated_lan_tls_files,
    normalize_web_dashboard_host,
    read_authenticated_lan_password_file,
    run_web_dashboard_server,
)

logger = logging.getLogger(__name__)


class _DaemonEventSignalController:
    """Close a blocking daemon event client on process stop signals."""

    def __init__(self, client: DaemonEventClient) -> None:
        self._client = client
        self._previous: dict[int, object] = {}
        self._active = False
        self._last_signal: int | None = None

    @property
    def last_signal(self) -> int | None:
        return self._last_signal

    def __enter__(self) -> _DaemonEventSignalController:
        if self._active:
            raise RuntimeError(
                "Daemon event signal controller is already active."
            )

        self._last_signal = None
        installed: list[int] = []
        try:
            for signum in _daemon_event_stop_signals():
                self._previous[signum] = signal.getsignal(signum)
                signal.signal(signum, self._handle)
                installed.append(signum)
        except BaseException:
            for signum in reversed(installed):
                signal.signal(
                    signum,
                    cast(Any, self._previous[signum]),
                )
            self._previous.clear()
            raise

        self._active = True
        return self

    def __exit__(
        self,
        exception_type: type[BaseException] | None,
        exception: BaseException | None,
        traceback: object,
    ) -> None:
        del exception_type, traceback

        restoration_failures: list[BaseException] = []
        for signum, previous in self._previous.items():
            try:
                signal.signal(signum, cast(Any, previous))
            except BaseException as restoration_error:
                restoration_failures.append(restoration_error)

        self._previous.clear()
        self._active = False

        if not restoration_failures:
            return
        if exception is not None:
            logger.error(
                "daemon event signal restoration failed "
                "process_error=%s restoration_error=%s",
                exception.__class__.__name__,
                restoration_failures[0].__class__.__name__,
            )
            return
        raise restoration_failures[0]

    def _handle(self, signum: int, frame: FrameType | None) -> None:
        del frame
        self._last_signal = signum
        self._client.close()
        raise KeyboardInterrupt


def _daemon_event_stop_signals() -> tuple[int, ...]:
    signals: list[int] = []
    for name in ("SIGINT", "SIGTERM"):
        value = getattr(signal, name, None)
        if isinstance(value, int) and value not in signals:
            signals.append(int(value))
    return tuple(signals)


class _CompletableAction(Protocol):
    completer: Callable[..., object]


def _set_completer(
    action: argparse.Action,
    completer: Callable[..., object],
) -> None:
    cast(_CompletableAction, action).completer = completer


def _configuration_parser_default(
    value: object,
    *,
    suppress: bool,
) -> object:
    return argparse.SUPPRESS if suppress else value


def _positive_integer(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("value must be greater than zero")
    return parsed


def _non_negative_integer(value: str) -> int:
    parsed = int(value)
    if parsed < 0:
        raise argparse.ArgumentTypeError("value must not be negative")
    return parsed


def _positive_float(value: str) -> float:
    parsed = float(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("value must be greater than zero")
    return parsed


def _non_negative_float(value: str) -> float:
    parsed = float(value)
    if parsed < 0:
        raise argparse.ArgumentTypeError("value must not be negative")
    return parsed


def _timezone_aware_datetime(value: str) -> datetime:
    normalized = f"{value[:-1]}+00:00" if value.endswith(("Z", "z")) else value
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            "value must be an ISO 8601 date and time"
        ) from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise argparse.ArgumentTypeError("value must include a UTC offset")
    return parsed.astimezone(UTC)


def _remote_port(value: str) -> int:
    parsed = int(value)
    if not 1 <= parsed <= 65535:
        raise argparse.ArgumentTypeError("port must be between 1 and 65535")
    return parsed


def _local_port(value: str) -> int:
    parsed = int(value)
    if not 0 <= parsed <= 65535:
        raise argparse.ArgumentTypeError("port must be between 0 and 65535")
    return parsed


def _web_listen_address(value: str) -> str:
    try:
        return normalize_web_dashboard_host(value)
    except (TypeError, ValueError) as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def _authenticated_lan_listen_address(value: str) -> str:
    try:
        return normalize_authenticated_lan_host(value)
    except (TypeError, ValueError) as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def _environment_variable_name(value: str) -> str:
    if (
        not value
        or value.strip() != value
        or not value.isascii()
        or not (value[0].isalpha() or value[0] == "_")
        or not all(character.isalnum() or character == "_" for character in value)
    ):
        raise argparse.ArgumentTypeError(
            "environment-variable name must use ASCII letters, digits, and "
            "underscores and must not start with a digit"
        )
    return value


def _name_integer_parameter(value: str) -> tuple[str, int]:
    name, separator, raw_integer = value.partition("=")
    if not separator or not name or name.strip() != name:
        raise argparse.ArgumentTypeError("parameter must use NAME=INTEGER")
    try:
        parsed = int(raw_integer)
    except ValueError as error:
        raise argparse.ArgumentTypeError("parameter must use NAME=INTEGER") from error
    return (name, parsed)


def _audio_device(value: str) -> str | int:
    try:
        return int(value)
    except ValueError:
        return value


def _recording_organization(value: str) -> RecordingOrganizationPolicy:
    try:
        return RecordingOrganizationPolicy.from_csv(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def _scanner_model(value: str) -> ScannerModel:
    model = normalize_model_name(value)
    if model is None:
        choices = ", ".join(SUPPORTED_SCANNER_MODELS)
        raise argparse.ArgumentTypeError(f"model must be one of: {choices}")
    return model


def _add_network_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--udp-port",
        type=_remote_port,
        metavar="PORT",
        help=f"Scanner UDP control port (default: {DEFAULT_UDP_PORT})",
    )
    parser.add_argument(
        "--bind-address",
        default="",
        metavar="ADDRESS",
        help="Local address for the UDP socket (requires --host)",
    )
    parser.add_argument(
        "--bind-port",
        type=_local_port,
        default=0,
        metavar="PORT",
        help="Local UDP port; 0 selects an ephemeral port (requires --host)",
    )


def _add_profile_recovery_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--recover-preferred",
        action=argparse.BooleanOptionalAction,
        default=False,
        dest="profile_recover_preferred",
        help="Return to the preferred endpoint after validated recovery",
    )
    parser.add_argument(
        "--recovery-probe-interval",
        type=_positive_float,
        default=30.0,
        dest="profile_recovery_probe_interval",
        metavar="SECONDS",
    )
    parser.add_argument(
        "--recovery-probe-timeout",
        type=_positive_float,
        default=2.0,
        dest="profile_recovery_probe_timeout",
        metavar="SECONDS",
    )
    parser.add_argument(
        "--recovery-stability-window",
        type=_non_negative_float,
        default=5.0,
        dest="profile_recovery_stability_window",
        metavar="SECONDS",
    )
    parser.add_argument(
        "--recovery-cooldown",
        type=_non_negative_float,
        default=30.0,
        dest="profile_recovery_cooldown",
        metavar="SECONDS",
    )


def build_parser(
    *,
    suppress_configuration_defaults: bool = False,
) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="sdsctl")
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "--config",
        type=Path,
        help="Connection profile file (default: XDG config directory)",
    )
    parser.add_argument(
        "--model",
        type=_scanner_model,
        metavar="MODEL",
        help="Expected USB scanner model: SDS100, SDS150, or SDS200",
    )
    connection = parser.add_mutually_exclusive_group()
    port_action = connection.add_argument(
        "--port",
        type=Path,
        help="Serial port or stable by-id path",
    )
    _set_completer(port_action, port_completer)
    connection.add_argument(
        "--host",
        help="SDS200 LAN hostname or IP address (SDS200 only)",
    )
    connection.add_argument(
        "--replay",
        type=Path,
        help="Replay a JSON Lines scanner capture instead of using hardware",
    )
    profile_action = connection.add_argument(
        "--profile",
        help="Use a saved serial or network connection profile",
    )
    _set_completer(profile_action, profile_completer)
    parser.add_argument(
        "--prefer",
        dest="connection_preference",
        choices=TRANSPORT_PREFERENCES,
        help="Override a fallback profile transport preference",
    )
    parser.add_argument(
        "--recover-preferred",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Override preferred recovery for a fallback profile",
    )
    parser.add_argument(
        "--recovery-probe-interval",
        type=_positive_float,
        default=None,
        metavar="SECONDS",
        help="Preferred endpoint probe interval for a fallback profile",
    )
    parser.add_argument(
        "--recovery-probe-timeout",
        type=_positive_float,
        default=None,
        metavar="SECONDS",
        help="Timeout for each preferred endpoint MDL probe",
    )
    parser.add_argument(
        "--recovery-stability-window",
        type=_non_negative_float,
        default=None,
        metavar="SECONDS",
        help="Required preferred endpoint stability before promotion",
    )
    parser.add_argument(
        "--recovery-cooldown",
        type=_non_negative_float,
        default=None,
        metavar="SECONDS",
        help="Minimum fallback time before probing the preferred endpoint",
    )
    _add_network_options(parser)
    parser.add_argument(
        "--max-xml-retries",
        type=_non_negative_integer,
        default=_configuration_parser_default(
            2,
            suppress=suppress_configuration_defaults,
        ),
        metavar="COUNT",
        help="Automatic retries after a lost UDP XML fragment (default: 2)",
    )
    parser.add_argument(
        "--reconnect-attempts",
        type=_non_negative_integer,
        default=_configuration_parser_default(
            0,
            suppress=suppress_configuration_defaults,
        ),
        metavar="COUNT",
        help="Reconnect attempts after a disconnect; 0 retries forever (default: 0)",
    )
    parser.add_argument(
        "--reconnect-initial-delay",
        type=_positive_float,
        default=_configuration_parser_default(
            1.0,
            suppress=suppress_configuration_defaults,
        ),
        metavar="SECONDS",
        help="Initial reconnect delay (default: 1.0)",
    )
    parser.add_argument(
        "--reconnect-multiplier",
        type=_positive_float,
        default=_configuration_parser_default(
            2.0,
            suppress=suppress_configuration_defaults,
        ),
        metavar="FACTOR",
        help="Reconnect backoff multiplier (default: 2.0)",
    )
    parser.add_argument(
        "--reconnect-max-delay",
        type=_positive_float,
        default=_configuration_parser_default(
            30.0,
            suppress=suppress_configuration_defaults,
        ),
        metavar="SECONDS",
        help="Maximum reconnect delay (default: 30.0)",
    )
    parser.add_argument(
        "--health-history-limit",
        type=_positive_integer,
        default=_configuration_parser_default(
            100,
            suppress=suppress_configuration_defaults,
        ),
        metavar="COUNT",
        help="Maximum in-memory health observations (default: 100)",
    )
    color = parser.add_mutually_exclusive_group()
    color.add_argument(
        "--color",
        choices=COLOR_MODES,
        default=_configuration_parser_default(
            "auto",
            suppress=suppress_configuration_defaults,
        ),
        help="ANSI styling policy: auto, always, or never (default: auto)",
    )
    color.add_argument(
        "--no-color",
        action="store_const",
        const="never",
        dest="color",
        default=argparse.SUPPRESS,
        help="Disable ANSI styling (alias for --color never)",
    )
    parser.add_argument(
        "--theme",
        default=_configuration_parser_default(
            "dark",
            suppress=suppress_configuration_defaults,
        ),
        metavar="ID",
        help="Terminal theme ID (default: dark)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="count",
        default=_configuration_parser_default(
            0,
            suppress=suppress_configuration_defaults,
        ),
        help="Increase logging verbosity; repeat for DEBUG",
    )
    parser.add_argument(
        "--log-level",
        type=str.upper,
        choices=LOG_LEVEL_NAMES,
        default=_configuration_parser_default(
            None,
            suppress=suppress_configuration_defaults,
        ),
        help="Operational log level; overrides -v/--verbose",
    )
    parser.add_argument(
        "--log-file",
        type=Path,
        default=_configuration_parser_default(
            None,
            suppress=suppress_configuration_defaults,
        ),
        help="Append operational logs to a watched file in addition to stderr",
    )
    parser.add_argument("--trace", type=Path, help="Append raw traffic to a trace file")
    parser.add_argument(
        "--capture",
        type=Path,
        help="Record a replayable JSON Lines transport session",
    )
    parser.add_argument(
        "--redact",
        action="append",
        default=[],
        metavar="TEXT",
        help="Replace literal text in --capture output; repeat as needed",
    )
    parser.add_argument(
        "--replay-speed",
        type=_non_negative_float,
        default=0.0,
        metavar="FACTOR",
        help="Replay timing factor; 0 runs immediately, 1 uses captured timing",
    )

    subparsers = parser.add_subparsers(dest="action", required=True)

    from .scanner_display_profile_cli import add_display_profile_parser
    from .service_configuration_cli import add_service_configuration_parser

    add_display_profile_parser(subparsers)
    add_service_configuration_parser(subparsers)

    discover = subparsers.add_parser(
        "discover",
        help="Find USB SDS-series scanners and LAN-connected SDS200 scanners",
    )
    discover.add_argument(
        "--network",
        action="append",
        metavar="CIDR",
        help="IPv4 network to probe; repeat for multiple networks",
    )
    discover.add_argument(
        "--timeout",
        type=_positive_float,
        default=DEFAULT_DISCOVERY_TIMEOUT,
        metavar="SECONDS",
        help=(
            "Per-host LAN probe timeout "
            f"(default: {DEFAULT_DISCOVERY_TIMEOUT})"
        ),
    )
    discover.add_argument(
        "--workers",
        type=_positive_integer,
        default=DEFAULT_DISCOVERY_WORKERS,
        metavar="COUNT",
        help=(
            "Maximum concurrent LAN probes "
            f"(default: {DEFAULT_DISCOVERY_WORKERS})"
        ),
    )
    discover.add_argument(
        "--max-hosts",
        type=_positive_integer,
        default=DEFAULT_MAX_DISCOVERY_HOSTS,
        metavar="COUNT",
        help="Safety limit for active LAN probes",
    )
    discovery_mode = discover.add_mutually_exclusive_group()
    discovery_mode.add_argument(
        "--usb-only",
        action="store_true",
        help="Only list locally attached USB scanners",
    )
    discovery_mode.add_argument(
        "--network-only",
        action="store_true",
        help="Only probe the local network",
    )

    subparsers.add_parser("info", help="Show model, firmware, volume, and squelch")
    subparsers.add_parser(
        "battery",
        help="Show available handheld battery information",
    )
    health = subparsers.add_parser(
        "health", help="Run or continuously watch connection health"
    )
    health.add_argument(
        "--watch",
        type=_positive_float,
        metavar="SECONDS",
        help="Repeat health checks until interrupted",
    )
    health.add_argument("--json", action="store_true", help="Print JSON output")
    health.add_argument(
        "--history",
        action="store_true",
        help="Include the bounded health-history summary",
    )
    events = subparsers.add_parser(
        "events",
        help="Stream structured connection, retry, failover, and state events",
    )
    events.add_argument("--json", action="store_true", help="Print JSON Lines output")
    events.add_argument(
        "--interval",
        type=_positive_integer,
        default=500,
        metavar="MS",
        help="PSI update interval used for state events (default: 500)",
    )
    subparsers.add_parser("raw", help="Print packets until interrupted")
    subparsers.add_parser("scanner-info", help="Get structured GSI scanner information")

    daemon_defaults = DaemonRuntimeConfiguration()
    daemon_psi_defaults = daemon_defaults.psi
    daemon = subparsers.add_parser(
        "daemon",
        help="Run the single-owner scanner and audio runtime in the foreground",
    )
    daemon.add_argument(
        "--runtime-config",
        type=Path,
        metavar="FILE",
        help="Versioned daemon runtime TOML (optional)",
    )
    daemon.add_argument(
        "--interval",
        type=_positive_integer,
        default=_configuration_parser_default(
            daemon_psi_defaults.interval_ms,
            suppress=suppress_configuration_defaults,
        ),
        metavar="MS",
        help="PSI update interval in milliseconds (default: 500)",
    )
    daemon.add_argument(
        "--psi-timeout",
        type=_positive_float,
        default=_configuration_parser_default(
            daemon_psi_defaults.timeout_seconds,
            suppress=suppress_configuration_defaults,
        ),
        metavar="SECONDS",
        help="Timeout for the initial PSI response (default: 3.0)",
    )
    daemon.add_argument(
        "--psi-auto-recover",
        action=argparse.BooleanOptionalAction,
        default=_configuration_parser_default(
            daemon_psi_defaults.auto_recover,
            suppress=suppress_configuration_defaults,
        ),
        help=(
            "Reconnect automatically after sustained silent PSI "
            "(default: enabled)"
        ),
    )
    daemon.add_argument(
        "--psi-recover-after",
        type=_positive_float,
        default=_configuration_parser_default(
            daemon_psi_defaults.recover_after_seconds,
            suppress=suppress_configuration_defaults,
        ),
        metavar="SECONDS",
        help=(
            "Reconnect after PSI remains silent this long "
            "(default: 10.0)"
        ),
    )
    daemon.add_argument(
        "--psi-recovery-cooldown",
        type=_non_negative_float,
        default=_configuration_parser_default(
            daemon_psi_defaults.recovery_cooldown_seconds,
            suppress=suppress_configuration_defaults,
        ),
        metavar="SECONDS",
        help=(
            "Minimum delay between automatic PSI reconnect attempts "
            "(default: 60.0)"
        ),
    )
    daemon.add_argument(
        "--enable-qualified-sds200-menu-control",
        action="store_true",
        help=(
            "Explicitly enable the exact SDS200 firmware 1.26.01 Menu press; "
            "every request still requires two fresh Trunk Scan preflights"
        ),
    )
    daemon.add_argument(
        "--rtsp-port",
        type=_remote_port,
        default=DEFAULT_RTSP_PORT,
        metavar="PORT",
        help=f"Scanner audio RTSP port (default: {DEFAULT_RTSP_PORT})",
    )
    daemon.add_argument(
        "--rtsp-timeout",
        type=_positive_float,
        default=_configuration_parser_default(
            daemon_defaults.audio.rtsp_timeout_seconds,
            suppress=suppress_configuration_defaults,
        ),
        metavar="SECONDS",
        help="RTSP operation timeout (default: 5.0)",
    )
    daemon.add_argument(
        "--rtp-bind-address",
        default="",
        metavar="ADDRESS",
        help="Local address for the daemon RTP socket",
    )
    daemon.add_argument(
        "--rtp-bind-port",
        type=_local_port,
        default=0,
        metavar="PORT",
        help="Local daemon RTP port; 0 selects an ephemeral port",
    )
    daemon.add_argument(
        "--keepalive-interval",
        type=_positive_float,
        default=_configuration_parser_default(
            daemon_defaults.audio.keepalive_interval_seconds,
            suppress=suppress_configuration_defaults,
        ),
        metavar="SECONDS",
        help="RTSP GET_PARAMETER interval (default: 15.0)",
    )
    daemon.add_argument(
        "--destination-config",
        type=Path,
        metavar="PATH",
        help=(
            "Explicit daemon destination manifest; otherwise use "
            "the user configuration directory"
        ),
    )
    daemon.add_argument(
        "--scanner-display-profile-config",
        type=Path,
        metavar="PATH",
        help="Opt in to an explicitly configured Mimic-SDS accepted profile (no auto-import)",
    )
    daemon.add_argument(
        "--mqtt-config",
        type=Path,
        metavar="PATH",
        help=(
            "Explicit daemon MQTT manifest; otherwise use "
            "the user configuration directory"
        ),
    )
    daemon.add_argument(
        "--remote-config",
        type=Path,
        metavar="PATH",
        help=(
            "Explicit authenticated remote-listener configuration; otherwise "
            "use daemon-remote.toml in the user configuration directory"
        ),
    )
    daemon.add_argument(
        "--recording-directory",
        type=Path,
        metavar="PATH",
        help=(
            "Directory for daemon-owned WAV recordings; otherwise use "
            "the user state directory"
        ),
    )
    daemon.add_argument(
        "--recording-file-socket-path",
        type=Path,
        metavar="PATH",
        help=(
            "Explicit absolute Unix recording-file socket path; otherwise "
            "use XDG_RUNTIME_DIR or the user state directory"
        ),
    )
    daemon.add_argument(
        "--recording-file-max-clients",
        type=_positive_integer,
        default=DAEMON_RECORDING_FILE_DEFAULT_MAX_CLIENTS,
        metavar="COUNT",
        help=(
            "Maximum concurrent local recording-file clients "
            f"(default: {DAEMON_RECORDING_FILE_DEFAULT_MAX_CLIENTS})"
        ),
    )
    daemon.add_argument(
        "--recording-file-max-identifier-bytes",
        type=_positive_integer,
        default=RECORDING_FILE_DEFAULT_MAX_IDENTIFIER_BYTES,
        metavar="BYTES",
        help=(
            "Maximum encoded recording inventory identifier size "
            f"(default: {RECORDING_FILE_DEFAULT_MAX_IDENTIFIER_BYTES})"
        ),
    )
    daemon.add_argument(
        "--recording-file-client-timeout",
        type=_positive_float,
        default=DAEMON_RECORDING_FILE_DEFAULT_CLIENT_TIMEOUT,
        metavar="SECONDS",
        help=(
            "Local recording-file client timeout "
            f"(default: {DAEMON_RECORDING_FILE_DEFAULT_CLIENT_TIMEOUT})"
        ),
    )
    daemon.add_argument(
        "--recording-file-shutdown-timeout",
        type=_positive_float,
        default=DAEMON_RECORDING_FILE_DEFAULT_SHUTDOWN_TIMEOUT,
        metavar="SECONDS",
        help=(
            "Local recording-file worker shutdown deadline "
            f"(default: {DAEMON_RECORDING_FILE_DEFAULT_SHUTDOWN_TIMEOUT})"
        ),
    )
    daemon.add_argument(
        "--socket-path",
        type=Path,
        metavar="PATH",
        help=(
            "Explicit absolute Unix socket path; otherwise use "
            "XDG_RUNTIME_DIR or the user state directory"
        ),
    )
    daemon.add_argument(
        "--api-max-clients",
        type=_positive_integer,
        default=_configuration_parser_default(
            daemon_defaults.api.max_clients,
            suppress=suppress_configuration_defaults,
        ),
        metavar="COUNT",
        help=(
            "Maximum concurrent local API clients "
            f"(default: {DAEMON_API_DEFAULT_MAX_CLIENTS})"
        ),
    )
    daemon.add_argument(
        "--api-max-request-bytes",
        type=_positive_integer,
        default=_configuration_parser_default(
            daemon_defaults.api.max_request_bytes,
            suppress=suppress_configuration_defaults,
        ),
        metavar="BYTES",
        help=(
            "Maximum local API request size "
            f"(default: {DAEMON_API_DEFAULT_MAX_REQUEST_BYTES})"
        ),
    )
    daemon.add_argument(
        "--api-max-response-bytes",
        type=_positive_integer,
        default=DAEMON_API_DEFAULT_MAX_RESPONSE_BYTES,
        metavar="BYTES",
        help=(
            "Maximum local API response size "
            f"(default: {DAEMON_API_DEFAULT_MAX_RESPONSE_BYTES})"
        ),
    )
    daemon.add_argument(
        "--api-client-timeout",
        type=_positive_float,
        default=_configuration_parser_default(
            daemon_defaults.api.client_timeout_seconds,
            suppress=suppress_configuration_defaults,
        ),
        metavar="SECONDS",
        help=(
            "Idle API client timeout "
            f"(default: {DAEMON_API_DEFAULT_CLIENT_TIMEOUT})"
        ),
    )
    daemon.add_argument(
        "--api-shutdown-timeout",
        type=_positive_float,
        default=_configuration_parser_default(
            daemon_defaults.api.shutdown_timeout_seconds,
            suppress=suppress_configuration_defaults,
        ),
        metavar="SECONDS",
        help=(
            "API worker shutdown deadline "
            f"(default: {DAEMON_API_DEFAULT_SHUTDOWN_TIMEOUT})"
        ),
    )
    daemon.add_argument(
        "--event-socket-path",
        type=Path,
        metavar="PATH",
        help=(
            "Explicit absolute Unix event socket path; otherwise use "
            "XDG_RUNTIME_DIR or the user state directory"
        ),
    )
    daemon.add_argument(
        "--waterfall-socket-path",
        type=Path,
        metavar="PATH",
        help=(
            "Explicit absolute Unix waterfall socket path; otherwise use "
            "XDG_RUNTIME_DIR or the user state directory"
        ),
    )
    daemon.add_argument(
        "--event-queue-capacity",
        type=_positive_integer,
        default=DAEMON_EVENT_DEFAULT_QUEUE_CAPACITY,
        metavar="COUNT",
        help=(
            "Maximum queued events per local subscriber "
            f"(default: {DAEMON_EVENT_DEFAULT_QUEUE_CAPACITY})"
        ),
    )
    daemon.add_argument(
        "--event-max-clients",
        type=_positive_integer,
        default=DAEMON_EVENT_DEFAULT_MAX_CLIENTS,
        metavar="COUNT",
        help=(
            "Maximum concurrent local event clients "
            f"(default: {DAEMON_EVENT_DEFAULT_MAX_CLIENTS})"
        ),
    )
    daemon.add_argument(
        "--event-max-bytes",
        type=_positive_integer,
        default=DAEMON_EVENT_DEFAULT_MAX_BYTES,
        metavar="BYTES",
        help=(
            "Maximum encoded local event size "
            f"(default: {DAEMON_EVENT_DEFAULT_MAX_BYTES})"
        ),
    )
    daemon.add_argument(
        "--event-send-timeout",
        type=_positive_float,
        default=DAEMON_EVENT_DEFAULT_SEND_TIMEOUT,
        metavar="SECONDS",
        help=(
            "Local event client send timeout "
            f"(default: {DAEMON_EVENT_DEFAULT_SEND_TIMEOUT})"
        ),
    )
    daemon.add_argument(
        "--event-shutdown-timeout",
        type=_positive_float,
        default=DAEMON_EVENT_DEFAULT_SHUTDOWN_TIMEOUT,
        metavar="SECONDS",
        help=(
            "Local event worker shutdown deadline "
            f"(default: {DAEMON_EVENT_DEFAULT_SHUTDOWN_TIMEOUT})"
        ),
    )
    daemon.add_argument(
        "--pcmu-socket-path",
        type=Path,
        metavar="PATH",
        help=(
            "Explicit absolute Unix PCMU socket path; otherwise use "
            "XDG_RUNTIME_DIR or the user state directory"
        ),
    )
    daemon.add_argument(
        "--live-audio-socket-path",
        type=Path,
        metavar="PATH",
        help=(
            "Enable the shared MP3 service at one explicit absolute "
            "private Unix socket path"
        ),
    )
    daemon.add_argument(
        "--live-audio-max-clients",
        type=_positive_integer,
        default=DAEMON_LIVE_AUDIO_DEFAULT_MAX_CLIENTS,
        metavar="COUNT",
        help=(
            "Maximum concurrent private MP3 clients "
            f"(default: {DAEMON_LIVE_AUDIO_DEFAULT_MAX_CLIENTS})"
        ),
    )
    daemon.add_argument(
        "--live-audio-send-timeout",
        type=_positive_float,
        default=DAEMON_LIVE_AUDIO_DEFAULT_SEND_TIMEOUT,
        metavar="SECONDS",
    )
    daemon.add_argument(
        "--live-audio-shutdown-timeout",
        type=_positive_float,
        default=DAEMON_LIVE_AUDIO_DEFAULT_SHUTDOWN_TIMEOUT,
        metavar="SECONDS",
    )
    daemon.add_argument(
        "--pcmu-queue-capacity",
        type=_positive_integer,
        default=PCMU_DEFAULT_QUEUE_CAPACITY,
        metavar="COUNT",
        help=(
            "Maximum queued PCMU packets per local subscriber "
            f"(default: {PCMU_DEFAULT_QUEUE_CAPACITY})"
        ),
    )
    daemon.add_argument(
        "--pcmu-max-clients",
        type=_positive_integer,
        default=DAEMON_PCMU_DEFAULT_MAX_CLIENTS,
        metavar="COUNT",
        help=(
            "Maximum concurrent local PCMU clients "
            f"(default: {DAEMON_PCMU_DEFAULT_MAX_CLIENTS})"
        ),
    )
    daemon.add_argument(
        "--pcmu-max-payload-bytes",
        type=_positive_integer,
        default=PCMU_DEFAULT_MAX_PAYLOAD_BYTES,
        metavar="BYTES",
        help=(
            "Maximum accepted PCMU packet payload size "
            f"(default: {PCMU_DEFAULT_MAX_PAYLOAD_BYTES})"
        ),
    )
    daemon.add_argument(
        "--pcmu-max-endpoint-bytes",
        type=_positive_integer,
        default=PCMU_STREAM_DEFAULT_MAX_ENDPOINT_BYTES,
        metavar="BYTES",
        help=(
            "Maximum encoded PCMU endpoint size "
            f"(default: {PCMU_STREAM_DEFAULT_MAX_ENDPOINT_BYTES})"
        ),
    )
    daemon.add_argument(
        "--pcmu-max-frame-bytes",
        type=_positive_integer,
        default=PCMU_STREAM_DEFAULT_MAX_FRAME_BYTES,
        metavar="BYTES",
        help=(
            "Maximum encoded PCMU frame size "
            f"(default: {PCMU_STREAM_DEFAULT_MAX_FRAME_BYTES})"
        ),
    )
    daemon.add_argument(
        "--pcmu-send-timeout",
        type=_positive_float,
        default=DAEMON_PCMU_DEFAULT_SEND_TIMEOUT,
        metavar="SECONDS",
        help=(
            "Local PCMU client send timeout "
            f"(default: {DAEMON_PCMU_DEFAULT_SEND_TIMEOUT})"
        ),
    )
    daemon.add_argument(
        "--pcmu-shutdown-timeout",
        type=_positive_float,
        default=DAEMON_PCMU_DEFAULT_SHUTDOWN_TIMEOUT,
        metavar="SECONDS",
        help=(
            "Local PCMU worker shutdown deadline "
            f"(default: {DAEMON_PCMU_DEFAULT_SHUTDOWN_TIMEOUT})"
        ),
    )

    daemon_remote_preflight = subparsers.add_parser(
        "daemon-remote-preflight",
        help="Validate the isolated remote-daemon Compose deployment",
    )
    daemon_remote_preflight.add_argument(
        "--published-address",
        required=True,
        metavar="ADDRESS",
        help="Exact private or link-local Docker-host publication address",
    )

    kiosk = subparsers.add_parser(
        "browser-kiosk", help="Preflight or launch a role-selected manual-login Chromium kiosk",
    )
    subparsers.add_parser(
        "browser-kiosk-service", help="Print the opt-in graphical-session user-service template",
    )
    kiosk.add_argument("--origin", required=True, metavar="HTTPS_ORIGIN")
    kiosk.add_argument("--ca-file", type=Path, help="Absolute public CA file for preflight")
    kiosk.add_argument("--browser", type=Path, help="Absolute installed Chromium executable")
    kiosk.add_argument("--profile-directory", type=Path, help="Dedicated mode-0700 browser profile")
    kiosk.add_argument(
        "--role",
        choices=("display", "operator"),
        default="display",
        help="Dashboard role; operator is privileged and requires its own profile",
    )
    kiosk.add_argument(
        "--preflight-only", action="store_true", help="Check HTTPS without launching",
    )
    kiosk.add_argument(
        "--automatic-audio",
        action="store_true",
        help=(
            "Allow an opted-in display profile to start authorized browser audio "
            "without a gesture"
        ),
    )

    browser_server = subparsers.add_parser(
        "browser-device-server", help="Prepare/check an experimental server offline",
    )
    browser_server.add_argument("--experimental", action="store_true", required=True,
                                help="Acknowledge offline preparation, not production enablement")
    server_actions = browser_server.add_subparsers(dest="browser_server_action", required=True)
    server_create = server_actions.add_parser("create", help="Prepare a new empty authority")
    server_create.add_argument("--directory", type=Path, required=True,
                               help="New absolute directory inside an owned mode-0700 parent")
    server_create.add_argument("--native-origin", required=True, metavar="HTTPS_ORIGIN")
    server_admin = server_create.add_mutually_exclusive_group(required=True)
    server_admin.add_argument("--native-only", action="store_true",
                              help="Explicitly omit Ingress administration; not an App setup")
    server_admin.add_argument("--ingress-origin", metavar="HTTPS_ORIGIN",
                              help="Exact administrator-facing Home Assistant HTTPS origin")
    server_create.add_argument("--admin-user-id", action="append", default=[],
                               help="Explicit allowed Home Assistant user ID; repeat for each ID")
    server_check = server_actions.add_parser("check", help="Read-only config/authority check")
    server_check.add_argument("--server-config", type=Path, required=True,
                              help="Absolute existing private server JSON; no network checks")

    browser_profile = subparsers.add_parser(
        "browser-device-profile", help="Experimental offline browser-device profile setup",
    )
    browser_profile.add_argument(
        "--experimental", action="store_true", required=True,
        help="Acknowledge this does not install or enable unattended browser login",
    )
    browser_profile_actions = browser_profile.add_subparsers(
        dest="browser_profile_action", required=True,
    )
    browser_profile_create = browser_profile_actions.add_parser(
        "create", help="Import a fresh private issuance into a new profile; never overwrite",
    )
    browser_profile_check = browser_profile_actions.add_parser(
        "check", help="Read-only local checks; no network, authentication or state reset",
    )
    for command in (browser_profile_create, browser_profile_check):
        command.add_argument(
            "--directory", type=Path, required=True,
            help="Absolute private native profile directory, not a browser profile",
        )
    browser_profile_create.add_argument("--enrollment-file", type=Path, required=True)
    browser_profile_create.add_argument("--ca-file", type=Path, required=True)
    browser_profile_create.add_argument("--origin", required=True, metavar="HTTPS_ORIGIN")
    browser_profile_create.add_argument("--device-id", required=True)
    browser_profile_create.add_argument(
        "--extension-id", required=True,
        help="Explicit reviewed 32-letter Chromium extension identity",
    )

    browser_bundle = subparsers.add_parser(
        "browser-device-bundle", help="Prepare an inert experimental browser review bundle",
    )
    browser_bundle.add_argument(
        "--experimental", action="store_true", required=True,
        help="Acknowledge this does not register an extension or enable unattended login",
    )
    bundle_actions = browser_bundle.add_subparsers(dest="browser_bundle_action", required=True)
    bundle_identity = bundle_actions.add_parser("identity", help="Inspect a public extension key")
    bundle_create = bundle_actions.add_parser("create", help="Prepare a new private review bundle")
    for command in (bundle_identity, bundle_create):
        command.add_argument("--public-key", type=Path, required=True,
                             help="Absolute protected public SPKI PEM file; never a private key")
    bundle_create.add_argument("--directory", type=Path, required=True)
    bundle_create.add_argument("--profile", type=Path, required=True,
                               help="Absolute protected experimental native profile")

    browser_register = subparsers.add_parser(
        "browser-device-register", help="Register an experimental host in new Chromium data",
    )
    browser_register.add_argument("--experimental", action="store_true", required=True,
                                  help="Acknowledge new-directory registration; no browser launch")
    for option in ("directory", "bundle", "profile", "public-key"):
        browser_register.add_argument("--" + option, type=Path, required=True)

    browser_start = subparsers.add_parser(
        "browser-device-start", help="Check or launch an experimental managed Chromium display",
    )
    browser_start.add_argument("--experimental", action="store_true", required=True)
    for option in ("directory", "bundle", "profile", "public-key", "browser"):
        browser_start.add_argument("--" + option, type=Path, required=True)
    browser_start_mode = browser_start.add_mutually_exclusive_group()
    browser_start_mode.add_argument("--check", action="store_true",
                                    help="Offline read-only check; no browser or native request")
    browser_start_mode.add_argument("--setup", action="store_true",
                                    help="Open explicit first-run setup instead of managed startup")

    browser_service = subparsers.add_parser(
        "browser-device-service", help="Prepare/check inert experimental user-service files",
    )
    browser_service.add_argument("--experimental", action="store_true", required=True)
    service_actions = browser_service.add_subparsers(dest="browser_service_action", required=True)
    service_create = service_actions.add_parser("create", help="New private review directory only")
    service_check = service_actions.add_parser("check", help="Offline canonical service-file check")
    for command in (service_create, service_check):
        command.add_argument("--directory", type=Path, required=True,
                             help="Absolute private service review directory")
    for option in ("browser-directory", "bundle", "profile", "public-key", "browser"):
        service_create.add_argument("--" + option, type=Path, required=True)

    browser_maintenance = subparsers.add_parser(
        "browser-device-maintenance", help="Experimental stopped-browser update or retirement",
    )
    browser_maintenance.add_argument("--experimental", action="store_true", required=True)
    maintenance_actions = browser_maintenance.add_subparsers(
        dest="browser_maintenance_action", required=True,
    )
    maintenance_update = maintenance_actions.add_parser("update", help="Switch canonical bundle")
    maintenance_retire = maintenance_actions.add_parser("retire", help="Unregister; preserve files")
    for command in (maintenance_update, maintenance_retire):
        for option in ("directory", "bundle", "profile", "public-key", "previous-python", "backup"):
            command.add_argument("--" + option, type=Path, required=True)
        command.add_argument("--confirm-stopped-maintenance", action="store_true", required=True,
                             help="Confirm browser/service is stopped and backup scope reviewed")
    maintenance_update.add_argument("--replacement-bundle", type=Path, required=True)

    display_preflight = subparsers.add_parser(
        "display-client-preflight",
        help="Validate an observe-only managed remote TUI display",
    )
    display_preflight.add_argument(
        "--remote-profile",
        required=True,
        metavar="PROFILE",
        help="Exact observe-only authenticated remote profile",
    )
    display_preflight.add_argument(
        "--terminal",
        type=Path,
        default=Path("/dev/tty1"),
        metavar="PATH",
        help="Exact physical console character device (default: /dev/tty1)",
    )
    display_preflight.add_argument(
        "--timeout",
        type=_positive_float,
        default=DAEMON_API_CLIENT_DEFAULT_TIMEOUT,
        metavar="SECONDS",
        help=(
            "Remote API, event, and audio service timeout "
            f"(default: {DAEMON_API_CLIENT_DEFAULT_TIMEOUT})"
        ),
    )
    display_preflight.add_argument(
        "--audio-playback",
        action="store_true",
        help="Also require an available local PortAudio output device",
    )
    display_preflight.add_argument(
        "--audio-device",
        type=_audio_device,
        metavar="DEVICE",
        help="Require one exact PortAudio output device name or index",
    )
    subparsers.add_parser(
        "display-client-service",
        help="Print the packaged managed Raspberry Pi systemd unit",
    )
    daemon_remote_preflight.add_argument(
        "--expected-port",
        type=_remote_port,
        default=DAEMON_REMOTE_DEFAULT_PORT,
        metavar="PORT",
        help=(
            "Expected matching host, container, and listener TCP port "
            f"(default: {DAEMON_REMOTE_DEFAULT_PORT})"
        ),
    )
    daemon_remote_preflight.add_argument(
        "--remote-config",
        type=Path,
        default=DAEMON_REMOTE_COMPOSE_CONFIG_PATH,
        metavar="PATH",
        help=(
            "Container listener configuration path "
            f"(default: {DAEMON_REMOTE_COMPOSE_CONFIG_PATH})"
        ),
    )

    daemon_client = subparsers.add_parser(
        "daemon-client",
        help="Query a running local daemon without opening scanner hardware",
    )
    daemon_client.add_argument(
        "--socket-path",
        type=Path,
        metavar="PATH",
        help=(
            "Explicit absolute daemon API socket path; otherwise use "
            "XDG_RUNTIME_DIR or the user state directory"
        ),
    )
    daemon_client.add_argument(
        "--remote-profile",
        metavar="PROFILE",
        help=(
            "Use one explicitly named authenticated remote profile instead "
            "of the local Unix sockets"
        ),
    )
    daemon_client.add_argument(
        "--timeout",
        type=_positive_float,
        default=DAEMON_API_CLIENT_DEFAULT_TIMEOUT,
        metavar="SECONDS",
        help=(
            "Daemon connection timeout; also bounds API responses "
            f"(default: {DAEMON_API_CLIENT_DEFAULT_TIMEOUT})"
        ),
    )
    daemon_client.add_argument(
        "--max-response-bytes",
        type=_positive_integer,
        default=None,
        metavar="BYTES",
        help=(
            "Maximum accepted daemon API response size "
            f"(default: {DAEMON_API_DEFAULT_MAX_RESPONSE_BYTES})"
        ),
    )
    daemon_client_commands = daemon_client.add_subparsers(
        dest="daemon_client_action",
        required=True,
    )
    daemon_status = daemon_client_commands.add_parser(
        "status",
        help="Show negotiated protocol and current daemon status",
    )
    daemon_status.add_argument(
        "--json",
        action="store_true",
        help="Print the negotiated status as JSON",
    )
    daemon_client_commands.add_parser(
        "health",
        help="Check daemon scanner readiness for container health probes",
    )
    daemon_client_commands.add_parser(
        "snapshot",
        help="Print the complete authoritative runtime snapshot as JSON",
    )
    daemon_audio = daemon_client_commands.add_parser(
        "audio",
        help="Play and/or record audio from the daemon-owned PCMU stream",
    )
    daemon_audio.add_argument(
        "--pcmu-socket-path",
        type=Path,
        metavar="PATH",
        help=(
            "Explicit absolute daemon PCMU socket path; otherwise use "
            "XDG_RUNTIME_DIR or the user state directory"
        ),
    )
    daemon_audio.add_argument(
        "--max-endpoint-bytes",
        type=_positive_integer,
        default=PCMU_STREAM_DEFAULT_MAX_ENDPOINT_BYTES,
        metavar="BYTES",
        help=(
            "Maximum accepted encoded PCMU endpoint size "
            f"(default: {PCMU_STREAM_DEFAULT_MAX_ENDPOINT_BYTES})"
        ),
    )
    daemon_audio.add_argument(
        "--max-frame-bytes",
        type=_positive_integer,
        default=PCMU_STREAM_DEFAULT_MAX_FRAME_BYTES,
        metavar="BYTES",
        help=(
            "Maximum accepted complete PCMU frame size "
            f"(default: {PCMU_STREAM_DEFAULT_MAX_FRAME_BYTES})"
        ),
    )
    daemon_audio.add_argument(
        "--output",
        type=Path,
        metavar="FILE",
        help="Destination 8 kHz mono signed 16-bit PCM WAV file",
    )
    daemon_audio.add_argument(
        "--play",
        action="store_true",
        help="Play daemon-owned live audio through a local output device",
    )
    daemon_audio.add_argument(
        "--device",
        type=_audio_device,
        metavar="DEVICE",
        help="PortAudio output device name or index (default: system output)",
    )
    daemon_audio.add_argument(
        "--buffer-ms",
        type=_positive_integer,
        default=250,
        metavar="MS",
        help="Bounded local-playback queue in milliseconds (default: 250)",
    )
    daemon_audio.add_argument(
        "--duration",
        type=_positive_float,
        metavar="SECONDS",
        help="Stop after this many seconds; otherwise run until interrupted",
    )
    daemon_audio.add_argument(
        "--force",
        action="store_true",
        help="Overwrite an existing output file",
    )

    daemon_events = daemon_client_commands.add_parser(
        "events",
        help="Watch the ordered daemon event stream without scanner hardware",
    )
    daemon_events.add_argument(
        "--event-socket-path",
        type=Path,
        metavar="PATH",
        help=(
            "Explicit absolute daemon event socket path; otherwise use "
            "XDG_RUNTIME_DIR or the user state directory"
        ),
    )
    daemon_events.add_argument(
        "--max-event-bytes",
        type=_positive_integer,
        default=DAEMON_EVENT_DEFAULT_MAX_BYTES,
        metavar="BYTES",
        help=(
            "Maximum accepted encoded daemon event size "
            f"(default: {DAEMON_EVENT_DEFAULT_MAX_BYTES})"
        ),
    )
    daemon_events.add_argument(
        "--kind",
        action="append",
        choices=[kind.value for kind in DaemonEventKind],
        metavar="KIND",
        help=(
            "Only print this event kind locally; repeat for multiple kinds. "
            "Filtered output may skip sequence values"
        ),
    )
    daemon_events.add_argument(
        "--count",
        type=_positive_integer,
        metavar="COUNT",
        help="Stop after printing this many matching events",
    )
    daemon_events.add_argument(
        "--json",
        action="store_true",
        help="Print validated daemon events as JSON Lines",
    )

    daemon_waterfall = daemon_client_commands.add_parser(
        "waterfall",
        help="Capture a bounded validated daemon waterfall stream",
    )
    daemon_waterfall.add_argument(
        "--waterfall-socket-path",
        type=Path,
        metavar="PATH",
        help=(
            "Explicit absolute daemon waterfall socket path; otherwise use "
            "XDG_RUNTIME_DIR or the user state directory"
        ),
    )
    daemon_waterfall.add_argument(
        "--max-record-bytes",
        type=_positive_integer,
        default=DAEMON_WATERFALL_DEFAULT_MAX_RECORD_BYTES,
        metavar="BYTES",
        help=(
            "Maximum accepted encoded waterfall record size "
            f"(default: {DAEMON_WATERFALL_DEFAULT_MAX_RECORD_BYTES})"
        ),
    )
    daemon_waterfall.add_argument(
        "--count",
        type=_positive_integer,
        default=100,
        metavar="COUNT",
        help="Stop after at most this many records (default: 100)",
    )
    daemon_waterfall.add_argument(
        "--duration",
        type=_positive_float,
        default=10.0,
        metavar="SECONDS",
        help="Stop after this many seconds even if count is not met (default: 10)",
    )
    daemon_waterfall.add_argument(
        "--json",
        action="store_true",
        help="Print validated waterfall records as JSON Lines",
    )

    for action_name, action_help in (
        ("hold", "Hold a documented scanner selection through the daemon"),
        (
            "next",
            "Move forward through a documented daemon-owned selection list",
        ),
        (
            "previous",
            "Move backward through a documented daemon-owned selection list",
        ),
    ):
        daemon_control = daemon_client_commands.add_parser(
            action_name,
            help=action_help,
        )
        daemon_control.add_argument(
            "target",
            type=str.upper,
            choices=NAVIGATION_TARGETS,
        )
        daemon_control.add_argument(
            "first",
            nargs="?",
            help="Primary protocol index or frequency",
        )
        daemon_control.add_argument(
            "second",
            nargs="?",
            help="Optional parent index required by some targets",
        )
        if action_name != "hold":
            daemon_control.add_argument(
                "--count",
                type=_positive_integer,
                default=1,
                choices=range(1, 9),
                help="Number of selections to move (1-8)",
            )
        daemon_control.add_argument(
            "--control-timeout",
            type=_positive_float,
            default=DAEMON_API_DEFAULT_CONTROL_TIMEOUT,
            metavar="SECONDS",
            help=(
                "Bounded daemon scanner-control timeout "
                f"(default: {DAEMON_API_DEFAULT_CONTROL_TIMEOUT})"
            ),
        )
        daemon_control.add_argument(
            "--json",
            action="store_true",
            help="Print the authoritative completion result as JSON",
        )

    daemon_hold_state = daemon_client_commands.add_parser(
        "hold-state",
        help="Set one daemon-owned hold scope to an exact desired state",
    )
    daemon_hold_state.add_argument(
        "scope",
        choices=("system", "department", "site", "channel"),
    )
    daemon_hold_state.add_argument("state", choices=("on", "off"))
    daemon_hold_state.add_argument(
        "--control-timeout",
        type=_positive_float,
        default=DAEMON_API_DEFAULT_HOLD_STATE_TIMEOUT,
        metavar="SECONDS",
    )
    daemon_hold_state.add_argument("--json", action="store_true")

    for action_name in ("volume", "squelch"):
        daemon_level = daemon_client_commands.add_parser(
            action_name,
            help=f"Set one exact daemon-owned scanner {action_name} level",
        )
        daemon_level.add_argument("level", type=_non_negative_integer)
        daemon_level.add_argument(
            "--control-timeout",
            type=_positive_float,
            default=DAEMON_API_DEFAULT_CONTROL_TIMEOUT,
            metavar="SECONDS",
        )
        daemon_level.add_argument("--json", action="store_true")

    daemon_reconnect = daemon_client_commands.add_parser(
        "reconnect",
        help="Request one bounded daemon-owned scanner reconnect",
    )
    daemon_reconnect.add_argument(
        "--control-timeout",
        type=_positive_float,
        default=DAEMON_API_DEFAULT_CONTROL_TIMEOUT,
        metavar="SECONDS",
        help=(
            "Bounded daemon scanner-control timeout "
            f"(default: {DAEMON_API_DEFAULT_CONTROL_TIMEOUT})"
        ),
    )
    daemon_reconnect.add_argument(
        "--json",
        action="store_true",
        help="Print the authoritative completion result as JSON",
    )

    daemon_menu = daemon_client_commands.add_parser(
        "front-panel-menu",
        help=(
            "Press Menu once through the explicitly enabled, exact qualified "
            "SDS200 control boundary"
        ),
    )
    daemon_menu.add_argument(
        "--control-timeout",
        type=_positive_float,
        default=DAEMON_API_DEFAULT_CONTROL_TIMEOUT,
        metavar="SECONDS",
    )
    daemon_menu.add_argument("--json", action="store_true")

    web = subparsers.add_parser(
        "web",
        help="Serve the optional daemon-backed web dashboard",
    )
    web.add_argument(
        "--home-assistant-ingress",
        action="store_true",
        help=(
            "Serve in Home Assistant App Ingress mode on "
            f"{WEB_DASHBOARD_HOME_ASSISTANT_INGRESS_HOST}; requests are "
            "restricted to the Supervisor Ingress peer"
        ),
    )
    web.add_argument(
        "--container-exposure",
        action="store_true",
        help=(
            "Bind the generic container listener to "
            f"{WEB_DASHBOARD_CONTAINER_EXPOSURE_HOST}; Docker must constrain "
            "host publication to loopback"
        ),
    )
    web.add_argument(
        "--authenticated-lan",
        action="store_true",
        help=(
            "Enable the explicit password-authenticated native-TLS LAN mode; "
            "all --lan-* options are required"
        ),
    )
    web.add_argument(
        "--experimental-browser-devices",
        action="store_true",
        help="Opt in to experimental managed browser sessions or Ingress administration",
    )
    web.add_argument(
        "--browser-device-config",
        type=Path,
        metavar="PATH",
        help="Existing private server JSON; requires --experimental-browser-devices",
    )
    web.add_argument(
        "--favorites-profile-directory",
        type=Path,
        metavar="PATH",
        help=(
            "Explicit private server directory for saved Favorites profiles; "
            "requires authenticated LAN access or Home Assistant Ingress"
        ),
    )
    web.add_argument(
        "--favorites-profile-editing",
        action="store_true",
        help="Allow native HTTPS operators to edit and save new Favorites profile revisions",
    )
    web.add_argument(
        "--favorites-ftp-source-config",
        type=Path,
        metavar="PATH",
        help="Private TOML for one read-only SDS200 source; requires --favorites-profile-editing",
    )
    web.add_argument(
        "--scanner-display-admin-config", type=Path, metavar="PATH",
        help="Explicit display-profile deployment TOML; Home Assistant Ingress only",
    )
    web.add_argument(
        "--scanner-display-recording-directory", type=Path, metavar="PATH",
        help="Actual daemon recording root; required with --scanner-display-admin-config",
    )
    web.add_argument(
        "--lan-listen-address",
        type=_authenticated_lan_listen_address,
        metavar="ADDRESS",
        help="Explicit private, unique-local, or link-local LAN interface address",
    )
    web.add_argument(
        "--lan-origin",
        metavar="HTTPS_ORIGIN",
        help="Canonical HTTPS browser origin, including the nondefault port",
    )
    web.add_argument(
        "--lan-public-port",
        type=_positive_integer,
        metavar="PORT",
        help=(
            "Externally mapped HTTPS port when it differs from --listen-port; "
            "authenticated LAN mode only"
        ),
    )
    lan_password = web.add_mutually_exclusive_group()
    lan_password.add_argument(
        "--lan-password-env",
        type=_environment_variable_name,
        metavar="NAME",
        help="Environment-variable name containing the dashboard password",
    )
    lan_password.add_argument(
        "--lan-password-file",
        type=Path,
        metavar="PATH",
        help="Absolute mode-0600 file containing the dashboard password",
    )
    web.add_argument(
        "--lan-display-password-file",
        type=Path,
        metavar="PATH",
        help="Optional separate mode-0600 password file enabling display-only browser login",
    )
    web.add_argument(
        "--lan-display-audio",
        action="store_true",
        help=(
            "Allow user-initiated live browser audio playback in authenticated "
            "display-only sessions; playback never starts automatically"
        ),
    )
    web.add_argument(
        "--lan-tls-certfile",
        type=Path,
        metavar="PATH",
        help="Absolute PEM certificate-chain path for native TLS",
    )
    web.add_argument(
        "--lan-tls-keyfile",
        type=Path,
        metavar="PATH",
        help="Absolute PEM private-key path for native TLS",
    )
    web.add_argument(
        "--daemon-socket-path",
        type=Path,
        metavar="PATH",
        help=(
            "Explicit absolute daemon API socket path; otherwise use "
            "XDG_RUNTIME_DIR or the user state directory"
        ),
    )
    web.add_argument(
        "--daemon-event-socket-path",
        type=Path,
        metavar="PATH",
        help=(
            "Explicit daemon event socket path; otherwise use "
            "XDG_RUNTIME_DIR or the user state directory"
        ),
    )
    web.add_argument(
        "--daemon-pcmu-socket-path",
        type=Path,
        metavar="PATH",
        help=(
            "Explicit daemon PCMU socket path; otherwise use "
            "XDG_RUNTIME_DIR or the user state directory"
        ),
    )
    web.add_argument(
        "--daemon-recording-file-socket-path",
        type=Path,
        metavar="PATH",
        help=(
            "Explicit daemon recording-file socket path; otherwise use "
            "XDG_RUNTIME_DIR or the user state directory"
        ),
    )
    web.add_argument(
        "--daemon-waterfall-socket-path",
        type=Path,
        metavar="PATH",
        help=(
            "Explicit daemon waterfall socket path; otherwise use "
            "XDG_RUNTIME_DIR or the user state directory"
        ),
    )
    web.add_argument(
        "--daemon-timeout",
        type=_positive_float,
        default=_configuration_parser_default(
            DAEMON_API_CLIENT_DEFAULT_TIMEOUT,
            suppress=suppress_configuration_defaults,
        ),
        metavar="SECONDS",
        help=(
            "Daemon API, event, PCMU, recording-file, and waterfall connection "
            f"timeout (default: {DAEMON_API_CLIENT_DEFAULT_TIMEOUT})"
        ),
    )
    web.add_argument(
        "--daemon-max-response-bytes",
        type=_positive_integer,
        default=None,
        metavar="BYTES",
        help=(
            "Maximum accepted daemon API response size "
            f"(default: {DAEMON_API_DEFAULT_MAX_RESPONSE_BYTES})"
        ),
    )
    web.add_argument(
        "--daemon-max-event-bytes",
        type=_positive_integer,
        default=None,
        metavar="BYTES",
        help=(
            "Maximum accepted daemon event size "
            f"(default: {DAEMON_EVENT_DEFAULT_MAX_BYTES})"
        ),
    )
    web.add_argument(
        "--daemon-pcmu-max-endpoint-bytes",
        type=_positive_integer,
        default=None,
        metavar="BYTES",
        help=(
            "Maximum accepted daemon PCMU endpoint size "
            f"(default: {PCMU_STREAM_DEFAULT_MAX_ENDPOINT_BYTES})"
        ),
    )
    web.add_argument(
        "--daemon-pcmu-max-frame-bytes",
        type=_positive_integer,
        default=None,
        metavar="BYTES",
        help=(
            "Maximum accepted daemon PCMU frame size "
            f"(default: {PCMU_STREAM_DEFAULT_MAX_FRAME_BYTES})"
        ),
    )
    web.add_argument(
        "--daemon-recording-file-max-content-bytes",
        type=_positive_integer,
        default=None,
        metavar="BYTES",
        help=(
            "Maximum accepted completed recording size "
            f"(default: {DAEMON_RECORDING_FILE_CLIENT_DEFAULT_MAX_CONTENT_BYTES})"
        ),
    )
    web.add_argument(
        "--daemon-waterfall-max-record-bytes",
        type=_positive_integer,
        default=None,
        metavar="BYTES",
        help=(
            "Maximum accepted daemon waterfall record size "
            f"(default: {DAEMON_WATERFALL_DEFAULT_MAX_RECORD_BYTES})"
        ),
    )
    web.add_argument(
        "--listen-address",
        type=_web_listen_address,
        default=None,
        metavar="ADDRESS",
        help=(
            "Loopback listen address; remote exposure is intentionally "
            f"unsupported (default: {WEB_DASHBOARD_DEFAULT_HOST})"
        ),
    )
    web.add_argument(
        "--listen-port",
        type=_remote_port,
        default=_configuration_parser_default(
            WEB_DASHBOARD_DEFAULT_PORT,
            suppress=suppress_configuration_defaults,
        ),
        metavar="PORT",
        help=(
            "Local web-dashboard TCP port "
            f"(default: {WEB_DASHBOARD_DEFAULT_PORT})"
        ),
    )
    web.add_argument(
        "--access-log",
        action=argparse.BooleanOptionalAction,
        default=_configuration_parser_default(
            WEB_DASHBOARD_DEFAULT_ACCESS_LOG,
            suppress=suppress_configuration_defaults,
        ),
        help="Enable or disable the HTTP access log (default: enabled)",
    )

    tui = subparsers.add_parser(
        "tui",
        help="Launch the optional full-screen Textual interface",
    )
    tui.add_argument(
        "--daemon-client",
        action="store_true",
        help=(
            "Use a running local daemon without opening scanner hardware; "
            "standalone scanner ownership remains the default"
        ),
    )
    tui.add_argument(
        "--remote-profile",
        metavar="PROFILE",
        help=(
            "Use one explicitly named authenticated remote profile with "
            "--daemon-client instead of local Unix sockets"
        ),
    )
    tui.add_argument(
        "--managed-display",
        action="store_true",
        help=(
            "Use observe-only service-manager exit semantics; requires an "
            "authenticated remote profile"
        ),
    )
    tui.add_argument(
        "--startup-view",
        dest="tui_startup_view",
        choices=("dashboard", "mimic"),
        default=_configuration_parser_default(
            "dashboard",
            suppress=suppress_configuration_defaults,
        ),
        help=(
            "Initial TUI view; overrides application configuration for this "
            "invocation (default: dashboard)"
        ),
    )
    tui.add_argument(
        "--daemon-socket-path",
        type=Path,
        metavar="PATH",
        help=(
            "Explicit daemon API socket path used with --daemon-client; "
            "otherwise use XDG_RUNTIME_DIR or the user state directory"
        ),
    )
    tui.add_argument(
        "--daemon-event-socket-path",
        type=Path,
        metavar="PATH",
        help=(
            "Explicit daemon event socket path used with --daemon-client; "
            "otherwise use XDG_RUNTIME_DIR or the user state directory"
        ),
    )
    tui.add_argument(
        "--daemon-timeout",
        type=_positive_float,
        default=None,
        metavar="SECONDS",
        help=(
            "Daemon API, event, PCMU, and waterfall connection timeout "
            f"(default: {DAEMON_API_CLIENT_DEFAULT_TIMEOUT})"
        ),
    )
    tui.add_argument(
        "--daemon-max-response-bytes",
        type=_positive_integer,
        default=None,
        metavar="BYTES",
        help=(
            "Maximum accepted daemon API response size "
            f"(default: {DAEMON_API_DEFAULT_MAX_RESPONSE_BYTES})"
        ),
    )
    tui.add_argument(
        "--daemon-max-event-bytes",
        type=_positive_integer,
        default=None,
        metavar="BYTES",
        help=(
            "Maximum accepted daemon event size "
            f"(default: {DAEMON_EVENT_DEFAULT_MAX_BYTES})"
        ),
    )
    tui.add_argument(
        "--daemon-pcmu-socket-path",
        type=Path,
        metavar="PATH",
        help=(
            "Explicit daemon PCMU socket path used with --daemon-client; "
            "otherwise use XDG_RUNTIME_DIR or the user state directory"
        ),
    )
    tui.add_argument(
        "--daemon-waterfall-socket-path",
        type=Path,
        metavar="PATH",
        help=(
            "Explicit daemon waterfall socket path used with --daemon-client; "
            "otherwise use XDG_RUNTIME_DIR or the user state directory"
        ),
    )
    tui.add_argument(
        "--daemon-pcmu-max-endpoint-bytes",
        type=_positive_integer,
        default=None,
        metavar="BYTES",
        help=(
            "Maximum accepted daemon PCMU endpoint size "
            f"(default: {PCMU_STREAM_DEFAULT_MAX_ENDPOINT_BYTES})"
        ),
    )
    tui.add_argument(
        "--daemon-pcmu-max-frame-bytes",
        type=_positive_integer,
        default=None,
        metavar="BYTES",
        help=(
            "Maximum accepted daemon PCMU frame size "
            f"(default: {PCMU_STREAM_DEFAULT_MAX_FRAME_BYTES})"
        ),
    )
    tui.add_argument(
        "--daemon-waterfall-max-record-bytes",
        type=_positive_integer,
        default=None,
        metavar="BYTES",
        help=(
            "Maximum accepted daemon waterfall record size "
            f"(default: {DAEMON_WATERFALL_DEFAULT_MAX_RECORD_BYTES})"
        ),
    )
    tui.add_argument(
        "--interval",
        type=_positive_integer,
        dest="tui_interval_ms",
        default=_configuration_parser_default(
            500,
            suppress=suppress_configuration_defaults,
        ),
        metavar="MS",
        help="Standalone PSI update interval in milliseconds (default: 500)",
    )
    tui.add_argument(
        "--stale-after",
        type=_positive_float,
        dest="tui_stale_after",
        default=_configuration_parser_default(
            3.0,
            suppress=suppress_configuration_defaults,
        ),
        metavar="SECONDS",
        help="Mark live scanner state stale after this age (default: 3.0)",
    )
    tui.add_argument(
        "--psi-auto-recover",
        action=argparse.BooleanOptionalAction,
        default=_configuration_parser_default(
            DEFAULT_TUI_PSI_AUTO_RECOVER,
            suppress=suppress_configuration_defaults,
        ),
        help="Reconnect automatically after sustained stale PSI (default: enabled)",
    )
    tui.add_argument(
        "--psi-recover-after",
        type=_positive_float,
        default=_configuration_parser_default(
            DEFAULT_TUI_PSI_RECOVER_AFTER,
            suppress=suppress_configuration_defaults,
        ),
        metavar="SECONDS",
        help="Reconnect after PSI remains stale this long (default: 10.0)",
    )
    tui.add_argument(
        "--psi-recovery-cooldown",
        type=_non_negative_float,
        default=_configuration_parser_default(
            DEFAULT_TUI_PSI_RECOVERY_COOLDOWN,
            suppress=suppress_configuration_defaults,
        ),
        metavar="SECONDS",
        help="Minimum interval between automatic PSI reconnects (default: 60.0)",
    )
    tui_audio_destination = tui.add_mutually_exclusive_group()
    tui_audio_destination.add_argument(
        "--audio-output",
        type=Path,
        metavar="FILE",
        help="Use one explicit R-key PCM WAV destination",
    )
    tui_audio_destination.add_argument(
        "--audio-directory",
        type=Path,
        metavar="DIRECTORY",
        help="Store repeatable timestamped recordings and build the TUI library",
    )
    tui.add_argument(
        "--audio-template",
        metavar="TEMPLATE",
        help="Recording filename template using {timestamp} (requires --audio-directory)",
    )
    tui.add_argument(
        "--audio-organize-by",
        type=_recording_organization,
        metavar="COMPONENTS",
        help=(
            "Comma-separated recording directories from scanner,date,system,"
            "department,site,channel (requires --audio-directory)"
        ),
    )
    tui.add_argument(
        "--audio-force",
        action="store_true",
        help="Overwrite an existing explicit --audio-output file",
    )
    tui.add_argument(
        "--audio-metadata",
        action=argparse.BooleanOptionalAction,
        default=_configuration_parser_default(
            False,
            suppress=suppress_configuration_defaults,
        ),
        help=(
            "Enable or disable adjacent JSON sidecars (enabling requires "
            "--audio-output or --audio-directory)"
        ),
    )
    tui.add_argument(
        "--audio-playback",
        action="store_true",
        help="Start live playback after the first connected live PSI update",
    )
    tui.add_argument(
        "--audio-device",
        type=_audio_device,
        metavar="DEVICE",
        help="PortAudio output device name or index for TUI playback",
    )
    tui.add_argument(
        "--audio-buffer-ms",
        type=_positive_integer,
        default=_configuration_parser_default(
            DEFAULT_TUI_AUDIO_BUFFER_MS,
            suppress=suppress_configuration_defaults,
        ),
        metavar="MS",
        help="Bounded TUI playback queue in milliseconds (default: 250)",
    )
    tui.add_argument(
        "--audio-history-limit",
        type=_positive_integer,
        default=_configuration_parser_default(
            DEFAULT_TUI_AUDIO_HISTORY_LIMIT,
            suppress=suppress_configuration_defaults,
        ),
        metavar="COUNT",
        help="Newest compatible recordings retained in the TUI library (default: 100)",
    )
    tui.add_argument(
        "--audio-rtsp-port",
        type=_remote_port,
        default=DEFAULT_RTSP_PORT,
        metavar="PORT",
        help=f"Scanner audio RTSP port (default: {DEFAULT_RTSP_PORT})",
    )
    tui.add_argument(
        "--audio-rtp-bind-address",
        default="",
        metavar="ADDRESS",
        help="Local address for the TUI audio RTP socket",
    )
    tui.add_argument(
        "--audio-rtp-bind-port",
        type=_local_port,
        default=0,
        metavar="PORT",
        help="Local TUI audio RTP port; 0 selects an ephemeral port",
    )
    tui.add_argument(
        "--audio-keepalive-interval",
        type=_positive_float,
        default=15.0,
        metavar="SECONDS",
        help="TUI audio RTSP GET_PARAMETER interval (default: 15.0)",
    )
    favorites = subparsers.add_parser(
        "favorites",
        help="Browse, edit, import, or preview transfers for Favorites Lists",
    )
    favorites_commands = favorites.add_subparsers(
        dest="favorites_action",
        required=True,
    )
    favorites_edit = favorites_commands.add_parser(
        "edit",
        help="Launch the optional local interactive Favorites editor",
    )
    favorites_source = favorites_edit.add_mutually_exclusive_group(required=True)
    favorites_source.add_argument(
        "--copied-tree",
        type=Path,
        metavar="DIRECTORY",
        help="Explicit offline copied favorites_lists directory",
    )
    favorites_source.add_argument(
        "--usb",
        type=Path,
        metavar="PATH",
        help="Explicit mounted Linux scanner path to freshly qualify as USB",
    )
    favorites_edit.add_argument(
        "--usb-host-state",
        type=Path,
        metavar="DIRECTORY",
        help=(
            "Private canonical host directory for USB backup, rollback, and "
            "operation artifacts (default: XDG state directory)"
        ),
    )
    favorites_edit.add_argument(
        "--radioreference-preview",
        action="store_true",
        help="Enable explicit, read-only RadioReference refresh in the editor",
    )
    favorites_edit.add_argument(
        "--radioreference-username",
        metavar="USERNAME",
        help="RadioReference account username (never the password)",
    )
    favorites_edit.add_argument(
        "--radioreference-application-key-env",
        type=_environment_variable_name,
        metavar="VARIABLE",
        help="Environment-variable name containing the RadioReference application key",
    )
    favorites_edit.add_argument(
        "--radioreference-password-env",
        type=_environment_variable_name,
        metavar="VARIABLE",
        help="Environment-variable name containing the RadioReference password",
    )
    favorites_edit.add_argument(
        "--radioreference-provenance",
        type=Path,
        metavar="FILE",
        help="Explicit private external-provenance JSON file",
    )
    favorites_edit.add_argument(
        "--radioreference-dataset",
        metavar="IDENTIFIER",
        help="Stable operator-selected identity for this reviewed provider dataset",
    )
    favorites_edit.add_argument(
        "--radioreference-operation",
        choices=(
            "getSubcatFreqs",
            "getCountyFreqsByTag",
            "getAgencyFreqsByTag",
            "getTrsTalkgroups",
        ),
        metavar="OPERATION",
        help="One reviewed RadioReference observation operation",
    )
    favorites_edit.add_argument(
        "--radioreference-parameter",
        action="append",
        type=_name_integer_parameter,
        metavar="NAME=INTEGER",
        help="Exact WSDL parameter in reviewed order; repeat for each parameter",
    )
    favorites_import = favorites_commands.add_parser(
        "import-profile",
        help="Create a saved Favorites profile from an offline copied directory",
    )
    favorites_import.add_argument(
        "--copied-tree", type=Path, required=True, metavar="DIRECTORY",
        help="Copied favorites_lists directory containing f_list.cfg and its HPD files",
    )
    favorites_import.add_argument(
        "--favorites-profile-directory", type=Path, required=True, metavar="DIRECTORY",
        help="Absolute private server directory used by sdsctl web",
    )
    favorites_import.add_argument("--name", required=True, help="Name for the new saved profile")
    favorites_import.add_argument(
        "--compatibility", choices=("sds100", "sds200", "shared"), required=True,
        help="Scanner model or shared profile",
    )
    favorites_transfer_preview = favorites_commands.add_parser(
        "preview-transfer",
        help="Review a downloaded SDS100 transfer against an offline copy or a mounted scanner",
    )
    favorites_transfer_preview.add_argument(
        "--archive", type=Path, required=True, metavar="FILE",
        help="Downloaded Favorites transfer ZIP",
    )
    transfer_target = favorites_transfer_preview.add_mutually_exclusive_group(required=True)
    transfer_target.add_argument(
        "--copied-tree", type=Path, metavar="DIRECTORY",
        help="Offline copy of favorites_lists containing the catalog and HPD files",
    )
    transfer_target.add_argument(
        "--usb", type=Path, metavar="DIRECTORY",
        help="Explicit Linux USB mount for an SDS100 you have identified locally",
    )
    subparsers.add_parser(
        "capabilities",
        help="Show model limits, validation status, and supported control features",
    )
    subparsers.add_parser(
        "audio-devices",
        help="List local PortAudio host APIs and output devices",
    )

    audio = subparsers.add_parser(
        "audio",
        help="Play and/or record SDS200 network audio",
    )
    audio.add_argument(
        "--output",
        type=Path,
        metavar="FILE",
        help="Destination 8 kHz mono signed 16-bit PCM WAV file",
    )
    audio.add_argument(
        "--play",
        action="store_true",
        help="Play live audio through a local output device",
    )
    audio.add_argument(
        "--device",
        type=_audio_device,
        metavar="DEVICE",
        help="PortAudio output device name or index (default: system output)",
    )
    audio.add_argument(
        "--buffer-ms",
        type=_positive_integer,
        default=250,
        metavar="MS",
        help="Bounded local-playback queue in milliseconds (default: 250)",
    )
    audio.add_argument(
        "--duration",
        type=_positive_float,
        metavar="SECONDS",
        help="Stop after this many seconds; otherwise record until interrupted",
    )
    audio.add_argument(
        "--force",
        action="store_true",
        help="Overwrite an existing output file",
    )
    audio.add_argument(
        "--rtsp-port",
        type=_remote_port,
        default=DEFAULT_RTSP_PORT,
        metavar="PORT",
        help=f"Scanner RTSP port (default: {DEFAULT_RTSP_PORT})",
    )
    audio.add_argument(
        "--rtp-bind-address",
        default="",
        metavar="ADDRESS",
        help="Local address for the RTP UDP socket",
    )
    audio.add_argument(
        "--rtp-bind-port",
        type=_local_port,
        default=0,
        metavar="PORT",
        help="Local RTP UDP port; 0 selects an ephemeral port",
    )
    audio.add_argument(
        "--keepalive-interval",
        type=_positive_float,
        default=15.0,
        metavar="SECONDS",
        help="RTSP GET_PARAMETER interval (default: 15.0)",
    )

    remote_audio = subparsers.add_parser(
        "remote-audio",
        allow_abbrev=False,
        help="Inspect and migrate saved remote-audio security policy",
    )
    remote_audio.add_argument(
        "--profiles-file",
        dest="remote_audio_profiles_file",
        type=Path,
        metavar="FILE",
        help=(
            "Explicit remote-audio profile file "
            "(default: legacy XDG configuration path)"
        ),
    )
    remote_audio_commands = remote_audio.add_subparsers(
        dest="remote_audio_action",
        required=True,
    )
    remote_audio_list = remote_audio_commands.add_parser(
        "list",
        allow_abbrev=False,
        help="List profiles and cleartext-credential acknowledgement state",
    )
    remote_audio_list.add_argument(
        "--json",
        action="store_true",
        help="Print stable credential-free JSON",
    )
    remote_audio_acknowledge = remote_audio_commands.add_parser(
        "acknowledge-cleartext",
        allow_abbrev=False,
        help="Acknowledge ordinary-HTTP credential exposure for one profile",
    )
    remote_audio_acknowledge.add_argument("name", metavar="PROFILE")
    remote_audio_acknowledge.add_argument(
        "--acknowledge-cleartext-credentials",
        action="store_true",
        required=True,
        help=(
            "Explicitly accept that source and metadata credentials are sent "
            "without transport encryption"
        ),
    )
    remote_audio_revoke = remote_audio_commands.add_parser(
        "revoke-cleartext",
        allow_abbrev=False,
        help="Block future ordinary-HTTP transport construction from one profile",
    )
    remote_audio_revoke.add_argument("name", metavar="PROFILE")

    themes = subparsers.add_parser(
        "themes",
        help="Validate and manage local third-party theme packages",
    )
    themes.add_argument(
        "--root",
        dest="theme_root",
        type=Path,
        metavar="DIRECTORY",
        help="Explicit managed theme root (default: XDG user configuration)",
    )
    theme_commands = themes.add_subparsers(dest="themes_action", required=True)
    theme_list = theme_commands.add_parser(
        "list",
        help="List built-in, valid managed, and invalid managed themes",
    )
    theme_list.add_argument("--json", action="store_true", help="Print stable JSON")
    theme_validate = theme_commands.add_parser(
        "validate",
        help="Validate one unpacked local theme directory without installing it",
    )
    theme_validate.add_argument("source", type=Path, metavar="DIRECTORY")
    theme_validate.add_argument("--json", action="store_true", help="Print stable JSON")
    theme_install = theme_commands.add_parser(
        "install",
        help="Stage, revalidate, and install one local theme directory",
    )
    theme_install.add_argument("source", type=Path, metavar="DIRECTORY")
    theme_install.add_argument(
        "--replace",
        action="store_true",
        help="Explicitly replace an existing managed theme with rollback protection",
    )
    theme_install.add_argument(
        "--trust-home-assistant-code",
        action="store_true",
        help="Acknowledge that a Home Assistant theme contains executable JavaScript",
    )
    theme_install.add_argument("--json", action="store_true", help="Print stable JSON")
    theme_remove = theme_commands.add_parser(
        "remove",
        help="Remove one exact managed theme through a recoverable tombstone",
    )
    theme_remove.add_argument("interface", choices=THEME_INTERFACES)
    theme_remove.add_argument("identifier", metavar="ID")
    theme_remove.add_argument(
        "--confirm",
        required=True,
        metavar="INTERFACE/ID",
        help="Exact interface and identity confirmation token",
    )
    theme_remove.add_argument("--json", action="store_true", help="Print stable JSON")
    theme_activate = theme_commands.add_parser(
        "activate",
        help="Explicitly approve and deploy one managed Home Assistant theme",
    )
    theme_activate.add_argument("interface", choices=("home-assistant",))
    theme_activate.add_argument("identifier", metavar="ID")
    theme_activate.add_argument(
        "--target-directory",
        required=True,
        type=Path,
        metavar="DIRECTORY",
        help="Exact absolute Home Assistant www/sds200 directory",
    )
    theme_activate.add_argument(
        "--confirm-sha256",
        required=True,
        metavar="SHA256",
        help="Exact current complete package SHA-256 shown by themes list",
    )
    theme_activate.add_argument(
        "--trust-home-assistant-code",
        action="store_true",
        help="Acknowledge that the approved theme contains executable JavaScript",
    )
    theme_activate.add_argument("--json", action="store_true", help="Print stable JSON")
    theme_deactivate = theme_commands.add_parser(
        "deactivate",
        help="Remove one exact ledger-pinned Home Assistant theme module",
    )
    theme_deactivate.add_argument("interface", choices=("home-assistant",))
    theme_deactivate.add_argument("identifier", metavar="ID")
    theme_deactivate.add_argument(
        "--target-directory",
        required=True,
        type=Path,
        metavar="DIRECTORY",
        help="Exact absolute Home Assistant www/sds200 directory",
    )
    theme_deactivate.add_argument(
        "--confirm",
        required=True,
        metavar="HOME-ASSISTANT/ID",
        help="Exact interface and identity confirmation token",
    )
    theme_deactivate.add_argument("--json", action="store_true", help="Print stable JSON")
    theme_activations = theme_commands.add_parser(
        "activations",
        help="Show digest-pinned Home Assistant activation status",
    )
    theme_activations.add_argument("--json", action="store_true", help="Print stable JSON")

    recordings = subparsers.add_parser(
        "recordings",
        help="Inspect and safely manage local recording files",
    )
    recording_commands = recordings.add_subparsers(
        dest="recordings_action",
        required=True,
    )
    recording_list = recording_commands.add_parser(
        "list",
        help="List or search the local recording inventory",
    )
    recording_list.add_argument(
        "root",
        type=Path,
        metavar="DIRECTORY",
        help="Recording inventory root",
    )
    recording_list.add_argument(
        "--match",
        default="",
        metavar="TEXT",
        help="Find text in inventory-relative paths, ignoring case",
    )
    recording_list.add_argument(
        "--scanner-match",
        metavar="TEXT",
        help="Find text in System, Department, Channel or Site labels in recording sidecars",
    )
    recording_list.add_argument("--json", action="store_true", help="Print stable JSON output")

    retention = recording_commands.add_parser(
        "retention",
        help="Preview or explicitly execute a recording-retention policy",
    )
    retention.add_argument(
        "root",
        type=Path,
        metavar="DIRECTORY",
        help="Recording inventory root",
    )
    retention.add_argument(
        "--maximum-age-days",
        type=_positive_float,
        metavar="DAYS",
        help="Select eligible recordings older than this many days",
    )
    retention.add_argument(
        "--maximum-units",
        type=_non_negative_integer,
        metavar="COUNT",
        help="Retain at most this many managed recording units",
    )
    retention.add_argument(
        "--maximum-total-bytes",
        type=_non_negative_integer,
        metavar="BYTES",
        help="Retain at most this many managed bytes",
    )
    retention.add_argument(
        "--planned-at",
        type=_timezone_aware_datetime,
        metavar="TIMESTAMP",
        help=(
            "Fixed timezone-aware ISO 8601 planning boundary; required when "
            "executing an age policy"
        ),
    )
    retention.add_argument(
        "--json",
        action="store_true",
        help="Print stable JSON output",
    )
    retention.add_argument(
        "--execute",
        metavar="CONFIRMATION",
        help=(
            "Execute the exact plan only when this value matches its displayed "
            "confirmation token"
        ),
    )

    asterisk_moh = subparsers.add_parser(
        "asterisk-moh",
        help="Stream SDS200 network audio to Asterisk custom Music on Hold",
    )
    asterisk_moh.add_argument(
        "--rtsp-port",
        type=_remote_port,
        default=DEFAULT_RTSP_PORT,
        metavar="PORT",
        help=f"Scanner RTSP port (default: {DEFAULT_RTSP_PORT})",
    )
    asterisk_moh.add_argument(
        "--rtsp-timeout",
        type=_positive_float,
        default=_configuration_parser_default(
            2.0,
            suppress=suppress_configuration_defaults,
        ),
        metavar="SECONDS",
        help="RTSP operation timeout (default: 2.0)",
    )
    asterisk_moh.add_argument(
        "--rtp-bind-address",
        default="",
        metavar="ADDRESS",
        help="Local address for the RTP UDP socket",
    )
    asterisk_moh.add_argument(
        "--rtp-bind-port",
        type=_local_port,
        default=0,
        metavar="PORT",
        help="Local RTP UDP port; 0 selects an ephemeral port",
    )
    asterisk_moh.add_argument(
        "--keepalive-interval",
        type=_positive_float,
        default=_configuration_parser_default(
            15.0,
            suppress=suppress_configuration_defaults,
        ),
        metavar="SECONDS",
        help="RTSP GET_PARAMETER interval (default: 15.0)",
    )
    asterisk_moh.add_argument(
        "--buffer-seconds",
        type=_positive_float,
        default=_configuration_parser_default(
            1.0,
            suppress=suppress_configuration_defaults,
        ),
        metavar="SECONDS",
        help="Bounded newest-audio stdout queue (default: 1.0)",
    )
    asterisk_moh.add_argument(
        "--stop-timeout",
        type=_positive_float,
        default=_configuration_parser_default(
            1.0,
            suppress=suppress_configuration_defaults,
        ),
        metavar="SECONDS",
        help="Maximum stdout-worker shutdown time (default: 1.0)",
    )

    for action_name, action_help in (
        ("hold", "Hold a documented scanner selection"),
        ("next", "Move forward through a documented scanner selection list"),
        ("previous", "Move backward through a documented scanner selection list"),
    ):
        navigation = subparsers.add_parser(action_name, help=action_help)
        navigation.add_argument("target", type=str.upper, choices=NAVIGATION_TARGETS)
        navigation.add_argument(
            "first",
            nargs="?",
            help="Primary protocol index or frequency; omit when the target allows it",
        )
        navigation.add_argument(
            "second",
            nargs="?",
            help="Optional parent index required by some targets",
        )
        if action_name != "hold":
            navigation.add_argument(
                "--count",
                type=_positive_integer,
                default=1,
                choices=range(1, 9),
                help="Number of selections to move (1-8)",
            )
        navigation.add_argument("--timeout", type=_positive_float, default=2.0)

    hold_state = subparsers.add_parser(
        "hold-state",
        help="Set one hold scope to an exact scanner-confirmed state",
    )
    hold_state.add_argument(
        "scope",
        choices=("system", "department", "site", "channel"),
    )
    hold_state.add_argument("state", choices=("on", "off"))
    hold_state.add_argument("--timeout", type=_positive_float, default=4.0)

    for action_name in ("volume", "squelch"):
        level_control = subparsers.add_parser(
            action_name,
            help=f"Set one exact scanner {action_name} level",
        )
        level_control.add_argument("level", type=_non_negative_integer)
        level_control.add_argument("--timeout", type=_positive_float, default=2.0)

    monitor = subparsers.add_parser(
        "monitor",
        help="Continuously display live PSI scanner state",
    )
    monitor.add_argument(
        "--interval",
        type=_positive_integer,
        default=500,
        metavar="MS",
        help="PSI update interval in milliseconds (default: 500)",
    )
    monitor.add_argument(
        "--no-clear",
        action="store_true",
        help="Print each changed state instead of refreshing the screen",
    )

    command = subparsers.add_parser("command", help="Send one raw command")
    command_action = command.add_argument(
        "value",
        help="Command without the terminating carriage return",
    )
    _set_completer(command_action, command_completer)
    command.add_argument("--timeout", type=_positive_float, default=2.0)

    completion = subparsers.add_parser(
        "completion",
        help="Print a shell tab-completion activation script",
    )
    completion.add_argument("shell", choices=SUPPORTED_SHELLS)

    profile = subparsers.add_parser(
        "profile",
        help="Manage saved scanner connection profiles",
    )
    profile_commands = profile.add_subparsers(dest="profile_action", required=True)
    profile_commands.add_parser("list", help="List saved profiles")
    profile_show = profile_commands.add_parser("show", help="Show one saved profile")
    profile_show.add_argument("name")
    profile_remove = profile_commands.add_parser("remove", help="Delete a saved profile")
    profile_remove.add_argument("name")
    profile_add = profile_commands.add_parser("add", help="Create or replace a profile")
    profile_add.add_argument("name")
    profile_add.add_argument("--port", dest="profile_port", type=Path)
    profile_add.add_argument("--host", dest="profile_host")
    profile_add.add_argument(
        "--model",
        dest="profile_model",
        type=_scanner_model,
        metavar="MODEL",
        help="Scanner model for a serial profile",
    )
    profile_add.add_argument(
        "--udp-port",
        dest="profile_udp_port",
        type=_remote_port,
        default=DEFAULT_UDP_PORT,
    )
    profile_add.add_argument(
        "--bind-address",
        dest="profile_bind_address",
        default="",
    )
    profile_add.add_argument(
        "--bind-port",
        dest="profile_bind_port",
        type=_local_port,
        default=0,
    )
    profile_add.add_argument(
        "--prefer",
        dest="profile_preference",
        choices=TRANSPORT_PREFERENCES,
        default="serial",
        help="Preferred endpoint when both --port and --host are supplied",
    )
    _add_profile_recovery_options(profile_add)
    profile_discover = profile_commands.add_parser(
        "discover",
        help="Discover a scanner and save a serial, network, or fallback profile",
    )
    profile_discover.add_argument("name")
    profile_discover.add_argument(
        "--model",
        dest="profile_model",
        type=_scanner_model,
        metavar="MODEL",
        help="Only discover this scanner model",
    )
    profile_discover.add_argument(
        "--network",
        dest="profile_networks",
        action="append",
        metavar="CIDR",
        help="IPv4 network to probe; repeat for multiple networks",
    )
    profile_discover.add_argument(
        "--timeout",
        dest="profile_timeout",
        type=_positive_float,
        default=DEFAULT_DISCOVERY_TIMEOUT,
    )
    profile_discover.add_argument(
        "--workers",
        dest="profile_workers",
        type=_positive_integer,
        default=DEFAULT_DISCOVERY_WORKERS,
    )
    profile_discover.add_argument(
        "--max-hosts",
        dest="profile_max_hosts",
        type=_positive_integer,
        default=DEFAULT_MAX_DISCOVERY_HOSTS,
    )
    profile_discover.add_argument(
        "--prefer",
        dest="profile_preference",
        choices=TRANSPORT_PREFERENCES,
        default="serial",
    )
    _add_profile_recovery_options(profile_discover)

    profile_discovery_mode = profile_discover.add_mutually_exclusive_group()
    profile_discovery_mode.add_argument("--usb-only", action="store_true")
    profile_discovery_mode.add_argument("--network-only", action="store_true")

    profile_repair = profile_commands.add_parser(
        "repair",
        help="Refresh stale USB and network endpoints using discovery",
    )
    profile_repair.add_argument("name")
    profile_repair.add_argument(
        "--network",
        dest="profile_networks",
        action="append",
        metavar="CIDR",
        help="IPv4 network to probe; repeat for multiple networks",
    )
    profile_repair.add_argument(
        "--timeout",
        dest="profile_timeout",
        type=_positive_float,
        default=DEFAULT_DISCOVERY_TIMEOUT,
    )
    profile_repair.add_argument(
        "--workers",
        dest="profile_workers",
        type=_positive_integer,
        default=DEFAULT_DISCOVERY_WORKERS,
    )
    profile_repair.add_argument(
        "--max-hosts",
        dest="profile_max_hosts",
        type=_positive_integer,
        default=DEFAULT_MAX_DISCOVERY_HOSTS,
    )
    profile_repair.add_argument(
        "--dry-run",
        action="store_true",
        help="Show repairs without writing the profile file",
    )
    return parser


def selected_port(
    explicit: Path | None,
    model: ScannerModel | None = None,
) -> Path:
    return choose_scanner(explicit, model=model)


_TUI_AUDIO_PREFERENCE_DEFAULTS = (
    ("audio_buffer_ms", DEFAULT_TUI_AUDIO_BUFFER_MS),
    ("audio_history_limit", DEFAULT_TUI_AUDIO_HISTORY_LIMIT),
)


_ASTERISK_MOH_TIMING_OPTIONS = (
    "rtsp_timeout", "keepalive_interval", "buffer_seconds", "stop_timeout",
)


def _uses_loopback_web_preferences(args: argparse.Namespace) -> bool:
    return not (args.authenticated_lan or args.home_assistant_ingress or args.container_exposure)


def _apply_cli_configuration(
    args: argparse.Namespace,
    *,
    paths: ConfigurationPaths | None = None,
    environ: Mapping[str, str] | None = None,
) -> ResolvedApplicationConfiguration:
    command_line_values = {
        field: getattr(args, field)
        for field in APPLICATION_CONFIGURATION_FIELDS
        if hasattr(args, field)
    }
    if args.action == "tui" and not args.daemon_client:
        # Keep daemon-backed launches on their explicit flags and defaults.
        for field in ("psi_auto_recover", "psi_recover_after", "psi_recovery_cooldown"):
            if hasattr(args, field):
                command_line_values[f"tui_{field}"] = getattr(args, field)

    if args.action == "web" and _uses_loopback_web_preferences(args):
        if hasattr(args, "listen_port"):
            command_line_values["web_loopback_port"] = args.listen_port
        if hasattr(args, "access_log"):
            command_line_values["web_loopback_access_log"] = args.access_log
        if hasattr(args, "daemon_timeout"):
            command_line_values["web_loopback_daemon_timeout"] = args.daemon_timeout
        max_response_bytes = getattr(args, "daemon_max_response_bytes", None)
        if max_response_bytes is not None:
            command_line_values["web_loopback_daemon_max_response_bytes"] = max_response_bytes
        max_event_bytes = getattr(args, "daemon_max_event_bytes", None)
        if max_event_bytes is not None:
            command_line_values["web_loopback_daemon_max_event_bytes"] = max_event_bytes
        pcmu_endpoint_limit = getattr(args, "daemon_pcmu_max_endpoint_bytes", None)
        if pcmu_endpoint_limit is not None:
            command_line_values["web_loopback_daemon_pcmu_max_endpoint_bytes"] = pcmu_endpoint_limit
        pcmu_frame_limit = getattr(args, "daemon_pcmu_max_frame_bytes", None)
        if pcmu_frame_limit is not None:
            command_line_values["web_loopback_daemon_pcmu_max_frame_bytes"] = pcmu_frame_limit
        waterfall_limit = getattr(args, "daemon_waterfall_max_record_bytes", None)
        if waterfall_limit is not None:
            command_line_values["web_loopback_daemon_waterfall_max_record_bytes"] = waterfall_limit
        recording_file_limit = getattr(args, "daemon_recording_file_max_content_bytes", None)
        if recording_file_limit is not None:
            command_line_values["web_loopback_daemon_recording_file_max_content_bytes"] = (
                recording_file_limit
            )

    if args.action == "asterisk-moh":
        command_line_values.update(
            (f"asterisk_moh_{option}", getattr(args, option))
            for option in _ASTERISK_MOH_TIMING_OPTIONS
            if hasattr(args, option)
        )

    if args.action == "tui" and not args.managed_display:
        command_line_values.update(
            (f"tui_{option}", getattr(args, option))
            for option, _ in _TUI_AUDIO_PREFERENCE_DEFAULTS
            if hasattr(args, option)
        )
        if hasattr(args, "audio_metadata"):
            command_line_values["tui_audio_metadata"] = args.audio_metadata

    if hasattr(args, "verbose") and "log_level" not in command_line_values:
        command_line_values["log_level"] = (
            "INFO" if args.verbose == 1 else "DEBUG"
        )

    resolved = load_application_configuration(
        paths=paths,
        environ=environ,
        command_line_values=command_line_values,
    )
    configuration = resolved.configuration

    for field in APPLICATION_CONFIGURATION_FIELDS:
        setattr(args, field, getattr(configuration, field))
    if args.action == "asterisk-moh":
        for option in _ASTERISK_MOH_TIMING_OPTIONS:
            setattr(args, option, getattr(configuration, f"asterisk_moh_{option}"))

    if args.action == "tui":
        for option, default in _TUI_AUDIO_PREFERENCE_DEFAULTS:
            value = (
                getattr(args, option, default)
                if args.managed_display
                else getattr(configuration, f"tui_{option}")
            )
            setattr(args, option, value)

        # Keep explicit enables for launch-time destination validation.
        if not hasattr(args, "audio_metadata"):
            args.audio_metadata = (
                not args.managed_display
                and (args.audio_output is not None or args.audio_directory is not None)
                and configuration.tui_audio_metadata
            )

    if not hasattr(args, "verbose"):
        args.verbose = 0

    return resolved


def _reconnect_policy_from_args(args: argparse.Namespace) -> ReconnectPolicy:
    max_attempts = args.reconnect_attempts or None
    return ReconnectPolicy(
        initial_delay=args.reconnect_initial_delay,
        multiplier=args.reconnect_multiplier,
        max_delay=args.reconnect_max_delay,
        max_attempts=max_attempts,
    )


def _profile_with_recovery_overrides(
    profile: ConnectionProfile,
    args: argparse.Namespace,
) -> ConnectionProfile:
    overrides = (
        args.recover_preferred,
        args.recovery_probe_interval,
        args.recovery_probe_timeout,
        args.recovery_stability_window,
        args.recovery_cooldown,
    )
    if all(value is None for value in overrides):
        return profile
    if profile.kind != "fallback":
        raise ValueError(
            "Preferred recovery options require a fallback --profile"
        )

    numeric_override = any(value is not None for value in overrides[1:])
    recover_preferred = (
        args.recover_preferred
        if args.recover_preferred is not None
        else profile.recover_preferred or numeric_override
    )
    return replace(
        profile,
        recover_preferred=recover_preferred,
        recovery_probe_interval=(
            args.recovery_probe_interval
            if args.recovery_probe_interval is not None
            else profile.recovery_probe_interval
        ),
        recovery_probe_timeout=(
            args.recovery_probe_timeout
            if args.recovery_probe_timeout is not None
            else profile.recovery_probe_timeout
        ),
        recovery_stability_window=(
            args.recovery_stability_window
            if args.recovery_stability_window is not None
            else profile.recovery_stability_window
        ),
        recovery_cooldown=(
            args.recovery_cooldown
            if args.recovery_cooldown is not None
            else profile.recovery_cooldown
        ),
    )


def _radio_from_profile(
    profile: ConnectionProfile,
    *,
    preference: TransportPreference | None,
    trace_path: Path | None,
    max_xml_retries: int,
    reconnect_policy: ReconnectPolicy,
    health_history_limit: int,
    capture_path: Path | None,
    capture_redactions: tuple[str, ...],
) -> SDSScanner:
    return SDSScanner.from_profile(
        profile,
        preference=preference,
        trace_path=trace_path,
        max_xml_retries=max_xml_retries,
        reconnect_policy=reconnect_policy,
        health_history_limit=health_history_limit,
        capture_path=capture_path,
        capture_redactions=capture_redactions,
    )


def selected_radio(
    args: argparse.Namespace,
    *,
    profile_store: ProfileStore | None = None,
) -> SDSScanner:
    reconnect_policy = _reconnect_policy_from_args(args)
    capture_redactions: tuple[str, ...] = tuple(args.redact)
    if capture_redactions and args.capture is None:
        raise ValueError("--redact requires --capture")
    if args.replay is not None:
        if args.connection_preference is not None:
            raise ValueError("--prefer cannot be used with --replay")
        recovery_options = (
            args.recover_preferred,
            args.recovery_probe_interval,
            args.recovery_probe_timeout,
            args.recovery_stability_window,
            args.recovery_cooldown,
        )
        if any(value is not None for value in recovery_options):
            raise ValueError("Preferred recovery options cannot be used with --replay")
        if args.udp_port is not None or args.bind_address or args.bind_port:
            raise ValueError("Network socket options cannot be used with --replay")
        if args.capture is not None:
            raise ValueError("--capture cannot be combined with --replay")
        return SDSScanner.replay(
            args.replay,
            speed=args.replay_speed,
            expected_model=args.model,
            trace_path=args.trace,
            health_history_limit=args.health_history_limit,
        )
    if args.replay_speed != 0:
        raise ValueError("--replay-speed requires --replay")
    if args.profile is not None:
        if args.model is not None:
            raise ValueError("--model cannot override a saved profile")
        if args.udp_port is not None or args.bind_address or args.bind_port:
            raise ValueError(
                "--udp-port, --bind-address, and --bind-port cannot override a profile"
            )
        store = profile_store or ProfileStore(args.config)
        profile = _profile_with_recovery_overrides(store.get(args.profile), args)
        return _radio_from_profile(
            profile,
            preference=args.connection_preference,
            trace_path=args.trace,
            max_xml_retries=args.max_xml_retries,
            reconnect_policy=reconnect_policy,
            health_history_limit=args.health_history_limit,
            capture_path=args.capture,
            capture_redactions=capture_redactions,
        )
    recovery_options = (
        args.recover_preferred,
        args.recovery_probe_interval,
        args.recovery_probe_timeout,
        args.recovery_stability_window,
        args.recovery_cooldown,
    )
    if any(value is not None for value in recovery_options):
        raise ValueError("Preferred recovery options require a fallback --profile")
    if args.connection_preference is not None:
        raise ValueError("--prefer requires a fallback --profile")
    if args.host is not None:
        if args.model not in {None, "SDS200"}:
            raise ValueError("Native network control is only available on the SDS200")
        return SDSScanner.network(
            args.host,
            remote_port=args.udp_port or DEFAULT_UDP_PORT,
            local_host=args.bind_address,
            local_port=args.bind_port,
            max_xml_retries=args.max_xml_retries,
            reconnect_policy=reconnect_policy,
            trace_path=args.trace,
            health_history_limit=args.health_history_limit,
            capture_path=args.capture,
            capture_redactions=capture_redactions,
        )
    if args.udp_port is not None or args.bind_address or args.bind_port:
        raise ValueError("--udp-port, --bind-address, and --bind-port require --host")
    return SDSScanner(
        selected_port(args.port, args.model),
        reconnect_policy=reconnect_policy,
        trace_path=args.trace,
        health_history_limit=args.health_history_limit,
        expected_model=args.model,
        capture_path=args.capture,
        capture_redactions=capture_redactions,
    )


def _print_health(health: RadioHealth, *, as_json: bool = False) -> None:
    if as_json:
        print(json.dumps(health.as_dict(), indent=2, sort_keys=True))
        return
    print(f"Checked:   {health.checked_at.isoformat()}")
    print(f"Status:    {health.status}")
    print(f"Endpoint:  {health.endpoint}")
    print(f"Connected: {'yes' if health.connected else 'no'}")
    print(f"Model:     {health.model or '-'}")
    print(f"Firmware:  {health.firmware or '-'}")
    print(
        "Latency:   "
        + (f"{health.latency_ms:.1f} ms" if health.latency_ms is not None else "-")
    )
    print(f"Connection events: {health.connection_events}")
    print(f"Last connected:    {health.last_connected_at or '-'}")
    print(f"Last disconnected: {health.last_disconnected_at or '-'}")
    print(f"Last response:     {health.last_response_at or '-'}")
    print(f"Last state:        {health.last_state_at or '-'}")
    print(f"PSI active:        {'yes' if health.psi_active else 'no'}")
    if health.error is not None:
        print(f"Error:      {health.error}")
    if health.statistics:
        print("Transport statistics:")
        for name, value in health.statistics.items():
            print(f"  {name.replace('_', ' ').title():28s} {value}")


def _print_health_summary(
    summary: HealthSummary,
    *,
    as_json: bool = False,
) -> None:
    if as_json:
        print(json.dumps({"history": summary.as_dict()}, sort_keys=True))
        return
    print("Health history:")
    print(f"  Samples:             {summary.samples}")
    print(f"  Healthy:             {summary.healthy_samples}")
    print(f"  Degraded:            {summary.degraded_samples}")
    print(f"  Unhealthy:           {summary.unhealthy_samples}")
    print(f"  Disconnected:        {summary.disconnected_samples}")
    print(f"  Error rate:          {summary.error_rate:.1%}")
    average = summary.average_latency_ms
    maximum = summary.maximum_latency_ms
    print(
        f"  Average latency:     {average:.1f} ms"
        if average is not None
        else "  Average latency:     -"
    )
    print(
        f"  Maximum latency:     {maximum:.1f} ms"
        if maximum is not None
        else "  Maximum latency:     -"
    )
    print(f"  Connection changes:  {summary.connection_events_delta}")
    print(f"  Reconnects:          {summary.reconnects}")
    print(f"  Failovers:           {summary.failovers}")
    print(f"  Preferred recoveries: {summary.preferred_recoveries}")
    if summary.recent_errors:
        print("  Recent errors:")
        for error in summary.recent_errors:
            print(f"    - {error}")


def _print_event(event: RadioEvent, *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(event.as_dict(), sort_keys=True), flush=True)
        return
    endpoint = f" [{event.endpoint}]" if event.endpoint else ""
    print(
        f"{event.observed_at.isoformat()} {event.kind}{endpoint}: {event.message}",
        flush=True,
    )


def _run_events(radio: SDSScanner, args: argparse.Namespace) -> int:
    radio.on_event(lambda event: _print_event(event, as_json=args.json))
    _print_event(
        RadioEvent.create(
            "session.started",
            "Structured event stream started",
            endpoint=radio.endpoint,
            data={"connected": radio.connected},
        ),
        as_json=args.json,
    )
    try:
        with radio.scanner_info_push(args.interval):
            radio.wait()
    except KeyboardInterrupt:
        return 0
    return 0


def _print_health_observation(
    radio: SDSScanner,
    health: RadioHealth,
    args: argparse.Namespace,
) -> None:
    if args.json:
        payload = health.as_dict()
        if args.history:
            payload["history"] = radio.health_summary().as_dict()
        print(json.dumps(payload, sort_keys=True))
        return
    _print_health(health)
    if args.history:
        _print_health_summary(radio.health_summary())


def _run_health(radio: SDSScanner, args: argparse.Namespace) -> int:
    if args.watch is None:
        _print_health_observation(radio, radio.health_check(), args)
        return 0
    try:
        while True:
            try:
                health = radio.health_check()
            except SDS200Error as exc:
                health = radio.health_snapshot(error=str(exc))
            _print_health_observation(radio, health, args)
            if not args.json:
                print()
            sleep(args.watch)
    except KeyboardInterrupt:
        return 0


def _manage_profile(args: argparse.Namespace, store: ProfileStore) -> int:
    if args.profile_action == "list":
        profiles = store.list()
        if not profiles:
            print(f"No profiles in {store.path}")
            return 0
        for profile in profiles:
            if profile.kind == "serial":
                endpoint = profile.port
            elif profile.kind == "network":
                endpoint = profile.host
            else:
                endpoint = (
                    f"{profile.preference}: {profile.host} | {profile.port}"
                )
            model = profile.model or "unknown"
            print(f"{profile.name:20s} {model:7s} {profile.kind:8s} {endpoint}")
        return 0

    if args.profile_action == "show":
        profile = store.get(args.name)
        print(f"Name:         {profile.name}")
        print(f"Kind:         {profile.kind}")
        print(f"Model:        {profile.model or 'unknown'}")
        if profile.kind in {"serial", "fallback"}:
            print(f"Port:         {profile.port}")
        if profile.kind in {"network", "fallback"}:
            print(f"Host:         {profile.host}")
            print(f"UDP port:     {profile.udp_port}")
            print(f"Bind address: {profile.bind_address or '*'}")
            print(f"Bind port:    {profile.bind_port}")
        if profile.kind == "fallback":
            print(f"Preference:   {profile.preference}")
            print(
                "Recovery:     "
                + ("enabled" if profile.recover_preferred else "disabled")
            )
            if profile.recover_preferred:
                print(f"Probe interval: {profile.recovery_probe_interval:g} s")
                print(f"Probe timeout:  {profile.recovery_probe_timeout:g} s")
                print(
                    f"Stability:      {profile.recovery_stability_window:g} s"
                )
                print(f"Cooldown:       {profile.recovery_cooldown:g} s")
        return 0

    if args.profile_action == "remove":
        store.remove(args.name)
        print(f"Removed profile {args.name!r}")
        return 0

    if args.profile_action == "add":
        if args.profile_port is None and args.profile_host is None:
            raise ValueError("profile add requires --port, --host, or both")
        if args.profile_port is not None and args.profile_host is not None:
            if args.profile_model not in {None, "SDS200"}:
                raise ValueError("Fallback profiles are only supported for the SDS200")
            profile = ConnectionProfile.fallback(
                args.name,
                port=args.profile_port,
                host=args.profile_host,
                udp_port=args.profile_udp_port,
                bind_address=args.profile_bind_address,
                bind_port=args.profile_bind_port,
                preference=args.profile_preference,
                recover_preferred=args.profile_recover_preferred,
                recovery_probe_interval=args.profile_recovery_probe_interval,
                recovery_probe_timeout=args.profile_recovery_probe_timeout,
                recovery_stability_window=args.profile_recovery_stability_window,
                recovery_cooldown=args.profile_recovery_cooldown,
            )
        elif args.profile_port is not None:
            if args.profile_recover_preferred:
                raise ValueError("Preferred recovery requires a fallback profile")
            profile = ConnectionProfile.serial(
                args.name,
                args.profile_port,
                model=args.profile_model,
            )
        else:
            if args.profile_model not in {None, "SDS200"}:
                raise ValueError("Network profiles are only supported for the SDS200")
            if args.profile_recover_preferred:
                raise ValueError("Preferred recovery requires a fallback profile")
            assert args.profile_host is not None
            profile = ConnectionProfile.network(
                args.name,
                args.profile_host,
                udp_port=args.profile_udp_port,
                bind_address=args.profile_bind_address,
                bind_port=args.profile_bind_port,
            )
        store.put(profile)
        print(f"Saved profile {profile.name!r} in {store.path}")
        return 0
    if args.profile_action == "discover":
        serial_devices = (
            ()
            if args.network_only
            else tuple(discover_scanners(model=args.profile_model))
        )
        if args.network_only and args.profile_model not in {None, "SDS200"}:
            raise ValueError("Network discovery is only supported for the SDS200")
        network_scanners = (
            ()
            if args.usb_only or args.profile_model not in {None, "SDS200"}
            else tuple(
                discover_network_scanners(
                    args.profile_networks,
                    timeout=args.profile_timeout,
                    workers=args.profile_workers,
                    max_hosts=args.profile_max_hosts,
                )
            )
        )
        profile = profile_from_discovery(
            args.name,
            serial_devices,
            network_scanners,
            preference=args.profile_preference,
            recover_preferred=args.profile_recover_preferred,
            recovery_probe_interval=args.profile_recovery_probe_interval,
            recovery_probe_timeout=args.profile_recovery_probe_timeout,
            recovery_stability_window=args.profile_recovery_stability_window,
            recovery_cooldown=args.profile_recovery_cooldown,
        )
        store.put(profile)
        print(
            f"Saved discovered {profile.kind} profile {profile.name!r} "
            f"for {profile.model or 'unknown model'} in {store.path}"
        )
        if profile.kind == "fallback":
            print(f"Preferred: {profile.preference}")
            print(f"USB:       {profile.port}")
            print(f"Network:   udp://{profile.host}:{profile.udp_port}")
        return 0
    if args.profile_action == "repair":
        current = store.get(args.name)
        serial_devices = (
            tuple(discover_scanners(model=current.model))
            if current.kind in {"serial", "fallback"}
            else ()
        )
        network_scanners = (
            tuple(
                discover_network_scanners(
                    args.profile_networks,
                    timeout=args.profile_timeout,
                    workers=args.profile_workers,
                    max_hosts=args.profile_max_hosts,
                )
            )
            if current.kind in {"network", "fallback"}
            else ()
        )
        result: ProfileRepairResult = repair_profile(
            current,
            serial_devices,
            network_scanners,
        )
        if not result.changed:
            print(f"Profile {current.name!r} is already current.")
            return 0
        print(f"Repairs for profile {current.name!r}:")
        for field, change in result.changes.items():
            print(f"  {field}: {change}")
        if args.dry_run:
            print("Dry run; profile file was not changed.")
            return 0
        store.put(result.repaired)
        print(f"Updated profile in {store.path}")
        return 0
    raise ValueError(f"Unsupported profile action: {args.profile_action}")



def _daemon_host(
    args: argparse.Namespace,
    *,
    profile_store: ProfileStore | None = None,
) -> str | None:
    if args.replay is not None:
        raise ValueError("daemon does not support replay captures")

    if args.profile is not None:
        if args.model is not None:
            raise ValueError("--model cannot override a saved profile")
        store = profile_store or ProfileStore(args.config)
        profile = store.get(args.profile)
        if profile.kind == "serial":
            return None
        if profile.kind not in {"network", "fallback"} or profile.host is None:
            raise ValueError(
                "daemon requires a serial or network-capable scanner profile"
            )
        return profile.host

    if args.host is not None:
        if args.model not in {None, "SDS200"}:
            raise ValueError(
                "Daemon network audio is only available on the SDS200"
            )
        return cast(str, args.host)
    if args.port is not None:
        return None
    raise ValueError(
        "daemon requires --host, --port, or a saved scanner --profile"
    )


def _run_daemon(
    args: argparse.Namespace,
    *,
    configuration_paths: ConfigurationPaths | None = None,
    environ: Mapping[str, str] | None = None,
) -> int:
    resolved_paths = (
        configuration_paths
        if configuration_paths is not None
        else resolve_configuration_paths(environ=environ)
    )
    from .scanner_display_configuration import load_scanner_display_configuration

    saved_runtime = load_daemon_runtime_configuration(args.runtime_config)
    saved_psi = saved_runtime.psi
    saved_api = saved_runtime.api
    api_max_clients = getattr(args, "api_max_clients", saved_api.max_clients)
    api_max_request_bytes = getattr(args, "api_max_request_bytes", saved_api.max_request_bytes)
    api_client_timeout = getattr(
        args, "api_client_timeout", saved_api.client_timeout_seconds
    )
    api_shutdown_timeout = getattr(
        args, "api_shutdown_timeout", saved_api.shutdown_timeout_seconds
    )
    if not 0 < api_client_timeout < float("inf"):
        raise ValueError("Daemon API client timeout must be finite and greater than zero.")
    if not DAEMON_API_MAX_REQUEST_DURATION < api_shutdown_timeout < float("inf"):
        raise ValueError(
            "Daemon API shutdown timeout must be finite and greater than the "
            f"maximum request duration of {DAEMON_API_MAX_REQUEST_DURATION:g} seconds."
        )
    psi_auto_recover = getattr(args, "psi_auto_recover", saved_psi.auto_recover)
    display_config_path = getattr(args, "scanner_display_profile_config", None)
    display_configuration = (
        None if display_config_path is None
        else load_scanner_display_configuration(display_config_path)
    )
    destination_manifest_path = (
        args.destination_config
        if args.destination_config is not None
        else resolved_paths.daemon_destination_config_file
    )
    destination_configuration = (
        load_daemon_destination_configuration(
            destination_manifest_path,
        )
    )
    mqtt_manifest_path = (
        args.mqtt_config
        if args.mqtt_config is not None
        else resolved_paths.daemon_mqtt_config_file
    )
    mqtt_configuration = load_daemon_mqtt_configuration(
        mqtt_manifest_path,
    )
    remote_manifest_path = (
        args.remote_config
        if args.remote_config is not None
        else resolved_paths.daemon_remote_config_file
    )
    remote_configuration = load_daemon_remote_configuration(
        remote_manifest_path,
    )
    mqtt_broker_factory = (
        PahoMqttBrokerFactory()
        if mqtt_configuration is not None
        else None
    )
    recording_directory = (
        args.recording_directory
        if args.recording_directory is not None
        else resolved_paths.daemon_recording_dir
    )
    if display_configuration is not None:
        display_configuration.require_separate_recordings(recording_directory)

    profile_store = ProfileStore(args.config) if args.profile is not None else None
    host = _daemon_host(args, profile_store=profile_store)
    if args.enable_qualified_sds200_menu_control and host is None:
        raise ValueError(
            "--enable-qualified-sds200-menu-control requires direct network ownership."
        )
    scanner = selected_radio(args, profile_store=profile_store)
    from .scanner_display_profile_storage import DisplayProfileStorageError

    try:
        display_profile = (
            None if display_configuration is None
            else DaemonDisplayProfile(display_configuration, lambda: scanner.endpoint)
        )
    except DisplayProfileStorageError as exc:
        raise ValueError(str(exc)) from None

    socket_location = resolve_daemon_socket_location(
        args.socket_path,
        environ=environ,
        configuration_paths=resolved_paths,
    )
    event_socket_location = resolve_daemon_event_socket_location(
        args.event_socket_path,
        environ=environ,
        configuration_paths=resolved_paths,
    )
    pcmu_socket_location = resolve_daemon_pcmu_socket_location(
        args.pcmu_socket_path,
        environ=environ,
        configuration_paths=resolved_paths,
    )
    live_audio_socket_location = (
        None
        if args.live_audio_socket_path is None
        else resolve_daemon_live_audio_socket_location(
            args.live_audio_socket_path,
            environ=environ,
            configuration_paths=resolved_paths,
        )
    )
    recording_file_socket_location = (
        resolve_daemon_recording_file_socket_location(
            args.recording_file_socket_path,
            environ=environ,
            configuration_paths=resolved_paths,
        )
    )
    waterfall_socket_location = resolve_daemon_waterfall_socket_location(
        args.waterfall_socket_path,
        environ=environ,
        configuration_paths=resolved_paths,
    )

    router = PcmSinkRouter(name="daemon-pcm")
    network_transport: NetworkAudioTransport | None = None
    if host is None:
        audio_transport: AudioTransport = DisabledAudioTransport()
    else:
        network_transport = NetworkAudioTransport(
            host,
            rtsp_port=args.rtsp_port,
            local_host=args.rtp_bind_address,
            local_port=args.rtp_bind_port,
            rtsp_timeout=getattr(args, "rtsp_timeout", saved_runtime.audio.rtsp_timeout_seconds),
            keepalive_interval=getattr(
                args, "keepalive_interval", saved_runtime.audio.keepalive_interval_seconds
            ),
        )
        audio_transport = network_transport
    audio = AudioFanoutSession(AudioStream(audio_transport), (router,))
    runtime = DaemonRuntime(
        scanner,
        audio,
        router,
        psi_interval_ms=getattr(args, "interval", saved_psi.interval_ms),
        psi_timeout=getattr(args, "psi_timeout", saved_psi.timeout_seconds),
        psi_auto_recover=psi_auto_recover,
        allow_degraded_psi_startup=host is None and psi_auto_recover,
        psi_recover_after=getattr(args, "psi_recover_after", saved_psi.recover_after_seconds),
        psi_recovery_cooldown=getattr(
            args, "psi_recovery_cooldown", saved_psi.recovery_cooldown_seconds
        ),
        front_panel_control=(
            QualifiedMenuControlPolicy()
            if args.enable_qualified_sds200_menu_control
            else None
        ),
    )
    recording_manager: DaemonRecordingManager | None = None
    recording_file_server: DaemonRecordingFileServer | None = None
    if host is not None:
        recording_manager = DaemonRecordingManager(
            runtime,
            recording_directory,
        )
        recording_file_server = DaemonRecordingFileServer(
            DaemonSocketListener(recording_file_socket_location),
            recording_manager,
            max_clients=args.recording_file_max_clients,
            max_identifier_bytes=args.recording_file_max_identifier_bytes,
            client_timeout=args.recording_file_client_timeout,
            shutdown_timeout=args.recording_file_shutdown_timeout,
        )

    daemon_api = DaemonReadOnlyApi(
        runtime,
        recording_manager=recording_manager,
        reconnect_available=host is not None,
    )
    if display_profile is not None:
        daemon_api.display_profile = display_profile
    listener = DaemonSocketListener(socket_location)
    api_server = DaemonApiServer(
        listener,
        daemon_api,
        max_clients=api_max_clients,
        max_request_bytes=api_max_request_bytes,
        max_response_bytes=args.api_max_response_bytes,
        client_timeout=api_client_timeout,
        shutdown_timeout=api_shutdown_timeout,
    )

    event_stream = DaemonEventStream(
        runtime,
        recording_manager=recording_manager,
        queue_capacity=args.event_queue_capacity,
        max_subscribers=args.event_max_clients,
        max_event_bytes=args.event_max_bytes,
    )
    event_server = DaemonEventServer(
        DaemonSocketListener(event_socket_location),
        event_stream,
        max_clients=args.event_max_clients,
        max_event_bytes=args.event_max_bytes,
        send_timeout=args.event_send_timeout,
        shutdown_timeout=args.event_shutdown_timeout,
    )
    waterfall_session = getattr(scanner, "waterfall_session", None)
    waterfall_server = (
        None
        if waterfall_session is None
        else DaemonWaterfallServer(
            DaemonSocketListener(waterfall_socket_location),
            waterfall_session,
        )
    )
    waterfall_process_options = (
        {"waterfall_server": waterfall_server}
        if waterfall_server is not None
        else {}
    )

    pcmu_stream: PcmuStream | None = None
    pcmu_server: DaemonPcmuServer | None = None
    live_audio_session: LiveAudioSession | None = None
    live_audio_server: DaemonLiveAudioServer | None = None
    mqtt_worker: DaemonMqttWorker | None = None
    destination_coordinator: DaemonDestinationCoordinator | None = None
    destination_reloader: DaemonDestinationReloader | None = None
    remote_service: PackagedDaemonRemoteService | None = None
    try:
        if host is not None:
            assert network_transport is not None
            pcmu_stream = PcmuStream(
                network_transport,
                queue_capacity=args.pcmu_queue_capacity,
                max_subscribers=args.pcmu_max_clients,
                max_payload_bytes=args.pcmu_max_payload_bytes,
            )
            pcmu_server = DaemonPcmuServer(
                DaemonSocketListener(pcmu_socket_location),
                pcmu_stream,
                max_clients=args.pcmu_max_clients,
                max_endpoint_bytes=args.pcmu_max_endpoint_bytes,
                max_frame_bytes=args.pcmu_max_frame_bytes,
                send_timeout=args.pcmu_send_timeout,
                shutdown_timeout=args.pcmu_shutdown_timeout,
            )

            if live_audio_socket_location is not None:
                live_audio_session = LiveAudioSession(
                    LiveAudioEncoderPipeline(router),
                    max_leases=args.live_audio_max_clients,
                )
                live_audio_server = DaemonLiveAudioServer(
                    DaemonSocketListener(live_audio_socket_location),
                    live_audio_session,
                    max_clients=args.live_audio_max_clients,
                    send_timeout=args.live_audio_send_timeout,
                    shutdown_timeout=args.live_audio_shutdown_timeout,
                )

            destination_factory = DaemonDestinationFactory(
                remote_profile_store=RemoteAudioProfileStore(
                    resolved_paths.legacy_remote_audio_profiles_file
                ),
                environ=environ,
            )
            destination_coordinator = DaemonDestinationCoordinator(
                runtime,
                factory=destination_factory,
                initial_configuration=destination_configuration,
            )
            destination_reloader = DaemonDestinationReloader(
                destination_coordinator,
                destination_manifest_path,
            )
        elif destination_configuration.destinations:
            raise ValueError(
                "Daemon audio destinations require a network audio source."
            )

        if mqtt_configuration is not None:
            assert mqtt_broker_factory is not None
            mqtt_worker = DaemonMqttWorker(
                mqtt_configuration,
                event_stream,
                mqtt_broker_factory,
                control_api=daemon_api,
                configured_audio_outputs=(
                    destination_coordinator.configured_output_count
                    if destination_coordinator is not None else None
                ),
                environ=environ,
            )

        if remote_configuration is not None and remote_configuration.enabled:
            remote_service = build_packaged_daemon_remote_service(
                remote_manifest_path,
                remote_configuration,
                api=daemon_api,
                event_stream=event_stream,
                waterfall_session=waterfall_session,
                pcmu_stream=pcmu_stream,
                api_max_clients=api_max_clients,
                api_max_request_bytes=api_max_request_bytes,
                api_max_response_bytes=args.api_max_response_bytes,
                api_client_timeout=api_client_timeout,
                api_shutdown_timeout=api_shutdown_timeout,
                max_event_bytes=args.event_max_bytes,
                max_waterfall_record_bytes=(
                    DAEMON_WATERFALL_DEFAULT_MAX_RECORD_BYTES
                ),
                max_audio_endpoint_bytes=args.pcmu_max_endpoint_bytes,
                max_audio_frame_bytes=args.pcmu_max_frame_bytes,
            )
    except BaseException as construction_error:
        cleanup_errors: list[BaseException] = []

        if destination_coordinator is not None:
            try:
                destination_coordinator.close()
            except BaseException as cleanup_error:
                cleanup_errors.append(cleanup_error)

        if mqtt_worker is not None:
            try:
                mqtt_worker.close()
            except BaseException as cleanup_error:
                cleanup_errors.append(cleanup_error)

        if pcmu_stream is not None:
            try:
                pcmu_stream.close()
            except BaseException as cleanup_error:
                cleanup_errors.append(cleanup_error)

        if live_audio_session is not None:
            try:
                live_audio_session.close()
            except BaseException as cleanup_error:
                cleanup_errors.append(cleanup_error)

        try:
            event_stream.close()
        except BaseException as cleanup_error:
            cleanup_errors.append(cleanup_error)

        if cleanup_errors:
            logger.error(
                "daemon PCMU construction cleanup failed "
                "construction_error=%s cleanup_error=%s",
                construction_error.__class__.__name__,
                cleanup_errors[0].__class__.__name__,
            )
        raise

    live_audio_process_options = (
        {"live_audio_server": live_audio_server}
        if live_audio_server is not None
        else {}
    )
    remote_process_options = (
        {"remote_service": remote_service}
        if remote_service is not None
        else {}
    )
    if mqtt_worker is None:
        process = DaemonProcess(
            runtime,
            destination_coordinator=destination_coordinator,
            destination_reloader=destination_reloader,
            recording_manager=recording_manager,
            recording_file_server=recording_file_server,
            api_server=api_server,
            event_server=event_server,
            pcmu_server=pcmu_server,
            **cast(Any, remote_process_options),
            **cast(Any, live_audio_process_options),
            **cast(Any, waterfall_process_options),
        )
    else:
        process = DaemonProcess(
            runtime,
            destination_coordinator=destination_coordinator,
            destination_reloader=destination_reloader,
            mqtt_service=mqtt_worker,
            recording_manager=recording_manager,
            recording_file_server=recording_file_server,
            api_server=api_server,
            event_server=event_server,
            pcmu_server=pcmu_server,
            **cast(Any, remote_process_options),
            **cast(Any, live_audio_process_options),
            **cast(Any, waterfall_process_options),
        )
    # Attach only around the actual daemon lifecycle, after construction succeeds.
    # It observes existing PSI; it never starts a scanner/audio session of its own.
    if display_profile is None:
        result = process.run()
    else:
        from .daemon_display_frames import DaemonDisplayFrames

        display_frames = DaemonDisplayFrames(display_profile, scanner)
        daemon_api.display_frames = display_frames
        try:
            display_frames.start()
            result = process.run()
        finally:
            display_frames.close()
    logger.info(
        "foreground daemon stopped audio_host=%s socket=%s event_socket=%s "
        "pcmu_socket=%s live_audio_socket=%s recording_file_socket=%s "
        "waterfall_socket=%s signal=%s",
        host,
        socket_location.path,
        event_socket_location.path,
        pcmu_socket_location.path,
        (
            None
            if live_audio_socket_location is None
            else live_audio_socket_location.path
        ),
        recording_file_socket_location.path,
        waterfall_socket_location.path,
        result.last_signal,
    )
    return 0


def _run_daemon_remote_preflight(args: argparse.Namespace) -> int:
    preflight_daemon_remote_container_deployment(
        args.remote_config,
        published_address=args.published_address,
        expected_port=args.expected_port,
    )
    print("Remote daemon container deployment preflight passed.")
    return 0


def _probe_remote_display_service(
    configuration: DaemonRemoteClientConfiguration,
    service: DaemonRemoteService,
    *,
    timeout: float,
) -> None:
    connection = DaemonRemoteClientTransport(configuration, service).connect(
        timeout=timeout
    )
    connection.close()


def _run_display_client_preflight(
    args: argparse.Namespace,
    *,
    configuration_paths: ConfigurationPaths | None = None,
    environ: Mapping[str, str] | None = None,
) -> int:
    try:
        from . import tui as _tui_module

        del _tui_module
    except ModuleNotFoundError as exc:
        missing = exc.name.split(".", 1)[0] if exc.name is not None else ""
        if missing == "textual":
            raise ValueError(
                "Textual TUI support is not installed; install it with: "
                'python -m pip install "sds200[tui]"'
            ) from exc
        raise

    terminal = inspect_managed_display_terminal(args.terminal)
    configuration = _selected_remote_client_configuration(
        args.remote_profile,
        configuration_paths=configuration_paths,
        environ=environ,
    )
    assert configuration is not None

    api_transport = DaemonRemoteClientTransport(
        configuration,
        DaemonRemoteService.API,
    )
    with DaemonApiClient(
        api_transport,
        timeout=args.timeout,
        max_response_bytes=DAEMON_API_DEFAULT_MAX_RESPONSE_BYTES,
    ) as api_client:
        hello = api_client.hello()
        _require_daemon_client_operation(
            hello,
            DaemonApiOperation.RUNTIME_SNAPSHOT,
        )
        require_observe_only_display(hello)
        api_client.runtime_snapshot()

    _probe_remote_display_service(
        configuration,
        DaemonRemoteService.EVENTS,
        timeout=args.timeout,
    )
    _probe_remote_display_service(
        configuration,
        DaemonRemoteService.AUDIO,
        timeout=args.timeout,
    )

    playback = "not requested"
    if args.audio_playback or args.audio_device is not None:
        backend = inspect_audio_backend()
        candidates = backend.output_devices
        if args.audio_device is not None:
            candidates = tuple(
                device
                for device in candidates
                if (
                    device.index == args.audio_device
                    if isinstance(args.audio_device, int)
                    else device.name == args.audio_device
                )
            )
        if not candidates:
            raise ValueError("Managed display audio has no output device.")
        playback = "available"

    print("Managed display preflight passed.")
    print(f"Terminal geometry: {terminal.columns} columns x {terminal.rows} rows")
    print(f"Responsive layout: {terminal.layout}")
    print("Remote services: API, events, audio")
    print("Authorization: observe only")
    print(f"Audio playback: {playback}")
    return 0


def _run_display_client_preflight_with_status(
    args: argparse.Namespace,
    *,
    configuration_paths: ConfigurationPaths | None = None,
    environ: Mapping[str, str] | None = None,
) -> int:
    try:
        return _run_display_client_preflight(
            args,
            configuration_paths=configuration_paths,
            environ=environ,
        )
    except Exception as exc:
        status = managed_display_failure_status(exc)
        category = (
            "temporary"
            if status == MANAGED_DISPLAY_TEMPORARY_EXIT
            else "configuration"
            if status == MANAGED_DISPLAY_CONFIGURATION_EXIT
            else "local"
        )
        print(f"error: managed display {category} preflight failed.", file=sys.stderr)
        return status


def _managed_display_runtime_failure(error: BaseException) -> int:
    """Render one fixed runtime failure class and return its stable status."""

    exit_status = managed_display_failure_status(error)
    category = (
        "temporarily unavailable"
        if exit_status == MANAGED_DISPLAY_TEMPORARY_EXIT
        else "configuration failed"
        if exit_status == MANAGED_DISPLAY_CONFIGURATION_EXIT
        else "stopped unexpectedly"
    )
    logger.error(
        "managed display stopped category=%s error=%s",
        category.replace(" ", "_"),
        error.__class__.__name__,
    )
    print(
        f"Managed sdsctl display {category}. "
        "Review the service journal for the sanitized failure class.",
        flush=True,
    )
    return exit_status


def _reject_daemon_client_scanner_options(args: argparse.Namespace) -> None:
    if any(
        value is not None
        for value in (
            args.config,
            args.model,
            args.port,
            args.host,
            args.replay,
            args.profile,
            args.connection_preference,
        )
    ):
        raise ValueError(
            "Scanner connection selectors are not used with daemon-client."
        )
    if args.udp_port is not None or args.bind_address or args.bind_port:
        raise ValueError(
            "Scanner network socket options are not used with daemon-client."
        )
    recovery_options = (
        args.recover_preferred,
        args.recovery_probe_interval,
        args.recovery_probe_timeout,
        args.recovery_stability_window,
        args.recovery_cooldown,
    )
    if any(value is not None for value in recovery_options):
        raise ValueError(
            "Scanner recovery options are not used with daemon-client."
        )
    if (
        args.trace is not None
        or args.capture is not None
        or args.redact
        or args.replay_speed != 0
    ):
        raise ValueError(
            "Scanner trace, capture, and replay options are not used with "
            "daemon-client."
        )


def _selected_remote_client_configuration(
    profile_name: str | None,
    *,
    configuration_paths: ConfigurationPaths | None,
    environ: Mapping[str, str] | None,
) -> DaemonRemoteClientConfiguration | None:
    if profile_name is None:
        return None
    resolved_paths = (
        configuration_paths
        if configuration_paths is not None
        else resolve_configuration_paths(environ=environ)
    )
    profiles = load_daemon_remote_client_profiles(paths=resolved_paths)
    return profiles.select(profile_name)


def _reject_remote_profile_socket_options(
    remote_configuration: DaemonRemoteClientConfiguration | None,
    *socket_paths: Path | None,
) -> None:
    if remote_configuration is not None and any(
        path is not None for path in socket_paths
    ):
        raise ValueError(
            "--remote-profile cannot be combined with local daemon socket "
            "overrides."
        )


def _daemon_client_mapping(
    payload: Mapping[str, object],
    name: str,
) -> Mapping[str, object]:
    value = payload.get(name)
    if not isinstance(value, Mapping):
        return {}
    if any(not isinstance(key, str) for key in value):
        return {}
    return cast(Mapping[str, object], value)


def _daemon_client_flag(value: object) -> str:
    if value is True:
        return "yes"
    if value is False:
        return "no"
    return "-"


def _require_daemon_client_operation(
    hello: Mapping[str, object],
    operation: DaemonApiOperation,
    *,
    control: bool = False,
) -> None:
    if control:
        if hello.get("read_only") is True:
            raise DaemonProtocolError(
                "The connected daemon is read-only and does not support "
                f"{operation.value}."
            )

        control_operations = hello.get("control_operations")
        if (
            not isinstance(control_operations, list)
            or operation.value not in control_operations
        ):
            raise DaemonProtocolError(
                "The daemon does not advertise "
                f"{operation.value} control support."
            )

    operations = hello.get("operations")
    if not isinstance(operations, list) or operation.value not in operations:
        raise DaemonProtocolError(
            f"The daemon does not advertise {operation.value} support."
        )


def _reject_daemon_stream_api_options(
    args: argparse.Namespace,
    *,
    action: str,
    socket_option: str,
) -> None:
    if args.socket_path is not None:
        raise ValueError(
            f"--socket-path is not used with daemon-client {action}; "
            f"use {socket_option}."
        )
    if args.max_response_bytes is not None:
        raise ValueError(
            f"--max-response-bytes is not used with daemon-client {action}."
        )


def _run_daemon_client_audio(
    args: argparse.Namespace,
    *,
    remote_configuration: DaemonRemoteClientConfiguration | None = None,
    configuration_paths: ConfigurationPaths | None = None,
    environ: Mapping[str, str] | None = None,
) -> int:
    _reject_daemon_stream_api_options(
        args,
        action="audio",
        socket_option="--pcmu-socket-path",
    )
    if args.force and args.output is None:
        raise ValueError("--force requires --output")
    if args.device is not None and not args.play:
        raise ValueError("--device requires --play")
    if args.output is None and not args.play:
        raise ValueError(
            "daemon-client audio requires --play, --output, or both"
        )

    output = args.output.expanduser() if args.output is not None else None
    _reject_remote_profile_socket_options(
        remote_configuration,
        args.pcmu_socket_path,
    )
    endpoint = (
        DaemonRemoteClientTransport(
            remote_configuration,
            DaemonRemoteService.AUDIO,
        )
        if remote_configuration is not None
        else resolve_daemon_pcmu_socket_location(
            args.pcmu_socket_path,
            environ=environ,
            configuration_paths=configuration_paths,
        )
    )
    client = DaemonPcmuClient(
        endpoint,
        timeout=args.timeout,
        max_endpoint_bytes=args.max_endpoint_bytes,
        max_frame_bytes=args.max_frame_bytes,
    )

    sinks: list[PcmSink] = []
    playback: SoundDevicePlaybackSink | None = None
    if args.play:
        playback = SoundDevicePlaybackSink(
            device=args.device,
            buffer_ms=args.buffer_ms,
        )
        sinks.append(playback)
    if output is not None:
        sinks.append(
            PcmWavSink(
                PcmuWavRecorder(
                    output,
                    overwrite=args.force,
                )
            )
        )

    router = PcmSinkRouter(name="daemon-client-audio")
    expired = threading.Event()
    timer: threading.Timer | None = None
    failure: BaseException | None = None
    reconnect_policy = (
        DaemonRemoteReconnectPolicy()
        if remote_configuration is not None
        else None
    )
    reconnect_attempt = 0

    try:
        client.connect()
        router.start()
        for sink in sinks:
            router.attach(sink)

        if args.duration is not None:
            def expire() -> None:
                expired.set()
                client.close()

            timer = threading.Timer(args.duration, expire)
            timer.daemon = True
            timer.start()

        while not expired.is_set():
            try:
                delivery = client.receive()
            except Exception as error:
                if expired.is_set():
                    break
                if (
                    reconnect_policy is None
                    or reconnect_attempt >= reconnect_policy.attempts
                    or not daemon_remote_error_is_reconnectable(error)
                ):
                    raise
                reconnect_attempt += 1
                client.close()
                if expired.wait(reconnect_policy.delay(reconnect_attempt)):
                    break
                continue

            reconnect_attempt = 0

            payload = delivery.packet.payload
            if not payload:
                continue
            pcm = decode_mulaw(payload)
            router.submit_pcm(pcm)
    except KeyboardInterrupt:
        pass
    except BaseException as error:
        failure = error
    finally:
        if timer is not None:
            timer.cancel()
        client.close()
        try:
            router.stop(raise_on_failure=True)
        except BaseException as error:
            if failure is None:
                failure = error

    if failure is not None:
        raise failure

    snapshot = client.snapshot()
    print(f"Streamed {snapshot.audio_duration_seconds:.1f} seconds")
    print(f"Packets: {snapshot.packets_received}")
    print(f"Audio samples: {snapshot.samples_received}")
    print(
        "PCMU first stream sequence: "
        f"{snapshot.first_stream_sequence or '-'}"
    )
    print(
        "PCMU last stream sequence: "
        f"{snapshot.last_stream_sequence or '-'}"
    )
    print(f"PCMU stream packets skipped: {snapshot.stream_packets_skipped}")
    print(f"PCMU queue packets dropped: {snapshot.packets_dropped}")
    print(
        "PCMU queue payload bytes dropped: "
        f"{snapshot.payload_bytes_dropped}"
    )
    print(f"PCMU queue overflows: {snapshot.overflows}")
    print(f"RTP missing packets: {snapshot.rtp_missing_packets}")
    print(f"RTP missing samples: {snapshot.rtp_missing_samples}")
    print(
        "RTP timestamp backwards: "
        f"{snapshot.rtp_timestamp_backwards}"
    )
    if playback is not None:
        statistics = playback.statistics
        print(f"Playback device: {args.device or 'default'}")
        print(f"Playback written bytes: {statistics.bytes_written}")
        print(f"Playback dropped bytes: {statistics.bytes_dropped}")
        print(f"Playback underflows: {statistics.underflows}")
        print(f"Playback overflows: {statistics.overflows}")
        print(
            "Playback callback statuses: "
            f"{statistics.callback_statuses}"
        )
    if output is not None:
        print(f"Output: {output}")
    return 0


def _print_daemon_event(event: DaemonEvent, *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(event.as_dict(), sort_keys=True), flush=True)
        return

    payload = json.dumps(
        event.as_dict()["payload"],
        sort_keys=True,
        separators=(",", ":"),
    )
    print(
        f"{event.observed_at.isoformat()} "
        f"#{event.sequence} {event.kind}: {payload}",
        flush=True,
    )


def _print_daemon_waterfall_record(
    record: DaemonWaterfallRecord,
    *,
    as_json: bool,
) -> None:
    if as_json:
        print(json.dumps(record.as_dict(), sort_keys=True), flush=True)
        return

    payload = json.dumps(
        record.as_dict()["payload"],
        sort_keys=True,
        separators=(",", ":"),
    )
    print(
        f"{record.observed_at.isoformat()} "
        f"#{record.sequence} {record.kind.value}: {payload}",
        flush=True,
    )


def _run_daemon_client_waterfall(
    args: argparse.Namespace,
    *,
    remote_configuration: DaemonRemoteClientConfiguration | None = None,
    configuration_paths: ConfigurationPaths | None = None,
    environ: Mapping[str, str] | None = None,
) -> int:
    _reject_daemon_stream_api_options(
        args,
        action="waterfall",
        socket_option="--waterfall-socket-path",
    )
    _reject_remote_profile_socket_options(
        remote_configuration,
        args.waterfall_socket_path,
    )
    endpoint = (
        DaemonRemoteClientTransport(
            remote_configuration,
            DaemonRemoteService.WATERFALL,
        )
        if remote_configuration is not None
        else resolve_daemon_waterfall_socket_location(
            args.waterfall_socket_path,
            environ=environ,
            configuration_paths=configuration_paths,
        )
    )
    client = DaemonWaterfallClient(
        endpoint,
        timeout=args.timeout,
        max_record_bytes=args.max_record_bytes,
    )
    expired = threading.Event()

    def expire() -> None:
        expired.set()
        client.close()

    timer = threading.Timer(args.duration, expire)
    timer.daemon = True
    timer.start()
    try:
        try:
            watch_options: dict[str, object] = {"count": args.count}
            if remote_configuration is not None:
                watch_options.update(
                    reconnect_policy=DaemonRemoteReconnectPolicy(),
                    stop_event=expired,
                )
            for record in client.watch(**cast(Any, watch_options)):
                if expired.is_set():
                    break
                _print_daemon_waterfall_record(record, as_json=args.json)
        except DaemonDisconnectedError:
            if not expired.is_set():
                raise
        except KeyboardInterrupt:
            return 0
    finally:
        timer.cancel()
        client.close()
    return 0


def _print_daemon_control_result(result: Mapping[str, object]) -> None:
    snapshot = _daemon_client_mapping(result, "snapshot")
    print(f"Control:            {result.get('operation', '-')}")
    print(f"Sequence:           {result.get('sequence', '-')}")
    print(f"Started:            {result.get('started_at', '-')}")
    print(f"Completed:          {result.get('completed_at', '-')}")
    print(f"Runtime:            {snapshot.get('state', '-')}")
    print(
        "Scanner connected:  "
        f"{_daemon_client_flag(snapshot.get('scanner_connected'))}"
    )
    print(f"Scanner endpoint:   {snapshot.get('scanner_endpoint', '-')}")


def _print_daemon_client_status(
    socket_path: Path,
    socket_source: str,
    hello: Mapping[str, object],
    snapshot: Mapping[str, object],
) -> None:
    audio = _daemon_client_mapping(snapshot, "audio")
    router = _daemon_client_mapping(snapshot, "router")

    print(f"Daemon socket:      {socket_path}")
    print(f"Socket source:      {socket_source}")
    print(
        "Protocol:           "
        f"{hello.get('protocol', '-')} v{hello.get('selected_version', '-')}"
    )
    print(f"Runtime:            {snapshot.get('state', '-')}")
    print(
        "Scanner connected:  "
        f"{_daemon_client_flag(snapshot.get('scanner_connected'))}"
    )
    print(f"Scanner endpoint:   {snapshot.get('scanner_endpoint', '-')}")
    print(f"PSI active:         {_daemon_client_flag(snapshot.get('psi_active'))}")
    print(f"PSI interval:       {snapshot.get('psi_interval_ms', '-')} ms")
    print(f"Audio running:      {_daemon_client_flag(audio.get('running'))}")
    print(f"Router running:     {_daemon_client_flag(router.get('running'))}")
    print(f"Last error:         {snapshot.get('last_error') or '-'}")


def _print_remote_daemon_client_status(
    hello: Mapping[str, object],
    snapshot: Mapping[str, object],
) -> None:
    audio = _daemon_client_mapping(snapshot, "audio")
    router = _daemon_client_mapping(snapshot, "router")

    print(f"Remote daemon:      {DAEMON_REMOTE_CLIENT_ENDPOINT}")
    print("Endpoint source:    remote-profile")
    print(
        "Protocol:           "
        f"{hello.get('protocol', '-')} v{hello.get('selected_version', '-')}"
    )
    print(f"Runtime:            {snapshot.get('state', '-')}")
    print(
        "Scanner connected:  "
        f"{_daemon_client_flag(snapshot.get('scanner_connected'))}"
    )
    print("Scanner endpoint:   -")
    print(f"PSI active:         {_daemon_client_flag(snapshot.get('psi_active'))}")
    print(f"PSI interval:       {snapshot.get('psi_interval_ms', '-')} ms")
    print(f"Audio running:      {_daemon_client_flag(audio.get('running'))}")
    print(f"Router running:     {_daemon_client_flag(router.get('running'))}")
    print("Last error:         -")


def _daemon_client_ready(snapshot: Mapping[str, object]) -> bool:
    return (
        snapshot.get("state") == "running"
        and snapshot.get("scanner_connected") is True
        and snapshot.get("psi_active") is True
    )


def _print_daemon_client_health(snapshot: Mapping[str, object]) -> None:
    ready = _daemon_client_ready(snapshot)
    print(f"Daemon health:       {'healthy' if ready else 'unhealthy'}")
    print(f"Runtime:             {snapshot.get('state', '-')}")
    print(
        "Scanner connected:   "
        f"{_daemon_client_flag(snapshot.get('scanner_connected'))}"
    )
    print(f"PSI active:          {_daemon_client_flag(snapshot.get('psi_active'))}")


def _run_daemon_client(
    args: argparse.Namespace,
    *,
    configuration_paths: ConfigurationPaths | None = None,
    environ: Mapping[str, str] | None = None,
) -> int:
    _reject_daemon_client_scanner_options(args)
    remote_configuration = _selected_remote_client_configuration(
        args.remote_profile,
        configuration_paths=configuration_paths,
        environ=environ,
    )
    action = args.daemon_client_action
    if action == "audio":
        return _run_daemon_client_audio(
            args,
            remote_configuration=remote_configuration,
            configuration_paths=configuration_paths,
            environ=environ,
        )

    if action == "waterfall":
        return _run_daemon_client_waterfall(
            args,
            remote_configuration=remote_configuration,
            configuration_paths=configuration_paths,
            environ=environ,
        )

    if action == "events":
        _reject_daemon_stream_api_options(
            args,
            action="events",
            socket_option="--event-socket-path",
        )

        _reject_remote_profile_socket_options(
            remote_configuration,
            args.event_socket_path,
        )
        event_endpoint = (
            DaemonRemoteClientTransport(
                remote_configuration,
                DaemonRemoteService.EVENTS,
            )
            if remote_configuration is not None
            else resolve_daemon_event_socket_location(
                args.event_socket_path,
                environ=environ,
                configuration_paths=configuration_paths,
            )
        )
        with (
            DaemonEventClient(
                event_endpoint,
                timeout=args.timeout,
                max_event_bytes=args.max_event_bytes,
            ) as event_client,
            _DaemonEventSignalController(event_client),
        ):
            try:
                watch_options: dict[str, object] = {
                    "kinds": args.kind,
                    "count": args.count,
                }
                if remote_configuration is not None:
                    watch_options["reconnect_policy"] = (
                        DaemonRemoteReconnectPolicy()
                    )
                for event in event_client.watch(
                    **cast(Any, watch_options),
                ):
                    _print_daemon_event(event, as_json=args.json)
            except KeyboardInterrupt:
                return 0
        return 0

    _reject_remote_profile_socket_options(
        remote_configuration,
        args.socket_path,
    )
    location = (
        None
        if remote_configuration is not None
        else resolve_daemon_socket_location(
            args.socket_path,
            environ=environ,
            configuration_paths=configuration_paths,
        )
    )
    api_endpoint = (
        DaemonRemoteClientTransport(
            remote_configuration,
            DaemonRemoteService.API,
        )
        if remote_configuration is not None
        else location
    )
    assert api_endpoint is not None

    snapshot: dict[str, object] | None = None
    control_result: dict[str, object] | None = None

    with DaemonApiClient(
        api_endpoint,
        timeout=args.timeout,
        max_response_bytes=(
            DAEMON_API_DEFAULT_MAX_RESPONSE_BYTES
            if args.max_response_bytes is None
            else args.max_response_bytes
        ),
    ) as client:
        hello = client.hello()

        if action in {"status", "health", "snapshot"}:
            _require_daemon_client_operation(
                hello,
                DaemonApiOperation.RUNTIME_SNAPSHOT,
            )
            snapshot = client.runtime_snapshot()
        elif action == "hold":
            _require_daemon_client_operation(
                hello,
                DaemonApiOperation.SCANNER_HOLD,
                control=True,
            )
            control_result = client.hold(
                args.target,
                args.first,
                args.second,
                timeout=args.control_timeout,
            )
        elif action == "front-panel-menu":
            _require_daemon_client_operation(
                hello,
                DaemonApiOperation.SCANNER_FRONT_PANEL_PRESS,
                control=True,
            )
            control_result = client.press_front_panel(
                FrontPanelKey.MENU,
                timeout=args.control_timeout,
            )
        elif action == "hold-state":
            _require_daemon_client_operation(
                hello,
                DaemonApiOperation.SCANNER_HOLD_STATE,
                control=True,
            )
            control_result = client.hold_state(
                args.scope,
                args.state == "on",
                timeout=args.control_timeout,
            )
        elif action == "volume":
            _require_daemon_client_operation(
                hello,
                DaemonApiOperation.SCANNER_VOLUME_SET,
                control=True,
            )
            control_result = client.set_volume(
                args.level,
                timeout=args.control_timeout,
            )
        elif action == "squelch":
            _require_daemon_client_operation(
                hello,
                DaemonApiOperation.SCANNER_SQUELCH_SET,
                control=True,
            )
            control_result = client.set_squelch(
                args.level,
                timeout=args.control_timeout,
            )
        elif action == "next":
            _require_daemon_client_operation(
                hello,
                DaemonApiOperation.SCANNER_NEXT,
                control=True,
            )
            control_result = client.next(
                args.target,
                args.first,
                args.second,
                count=args.count,
                timeout=args.control_timeout,
            )
        elif action == "previous":
            _require_daemon_client_operation(
                hello,
                DaemonApiOperation.SCANNER_PREVIOUS,
                control=True,
            )
            control_result = client.previous(
                args.target,
                args.first,
                args.second,
                count=args.count,
                timeout=args.control_timeout,
            )
        elif action == "reconnect":
            _require_daemon_client_operation(
                hello,
                DaemonApiOperation.SCANNER_RECONNECT,
                control=True,
            )
            control_result = client.reconnect(
                timeout=args.control_timeout,
            )
        else:
            raise ValueError(f"Unsupported daemon-client action: {action}")

    if action == "snapshot":
        assert snapshot is not None
        print(json.dumps(snapshot, indent=2, sort_keys=True))
        return 0

    if action == "health":
        assert snapshot is not None
        _print_daemon_client_health(snapshot)
        return 0 if _daemon_client_ready(snapshot) else 1

    if control_result is not None:
        if args.json:
            print(json.dumps(control_result, indent=2, sort_keys=True))
        else:
            _print_daemon_control_result(control_result)
        return 0

    assert action == "status"
    assert snapshot is not None
    if args.json:
        endpoint: dict[str, object]
        if remote_configuration is None:
            assert location is not None
            endpoint = {
                "socket": {
                    "path": str(location.path),
                    "source": location.source.value,
                }
            }
        else:
            endpoint = {
                "remote": {
                    "endpoint": DAEMON_REMOTE_CLIENT_ENDPOINT,
                    "source": "remote-profile",
                }
            }
        print(
            json.dumps(
                {
                    **endpoint,
                    "hello": hello,
                    "runtime": snapshot,
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0

    if remote_configuration is not None:
        _print_remote_daemon_client_status(hello, snapshot)
        return 0
    assert location is not None
    _print_daemon_client_status(
        location.path,
        location.source.value,
        hello,
        snapshot,
    )
    return 0


def _asterisk_moh_host(args: argparse.Namespace) -> str:
    if args.port is not None:
        raise ValueError("asterisk-moh does not use USB serial control")
    if args.replay is not None:
        raise ValueError("asterisk-moh does not support replay captures")
    if args.udp_port is not None or args.bind_address or args.bind_port:
        raise ValueError(
            "--udp-port, --bind-address, and --bind-port are control-only; "
            "use the Asterisk MOH RTP options instead"
        )
    if args.connection_preference is not None:
        raise ValueError("--prefer is not used with asterisk-moh")
    recovery_options = (
        args.recover_preferred,
        args.recovery_probe_interval,
        args.recovery_probe_timeout,
        args.recovery_stability_window,
        args.recovery_cooldown,
    )
    if any(value is not None for value in recovery_options):
        raise ValueError("Preferred recovery options are not used with asterisk-moh")
    if args.capture is not None:
        raise ValueError("--capture is not supported for asterisk-moh")
    if args.redact:
        raise ValueError("--redact requires --capture")
    if args.trace is not None:
        raise ValueError("--trace currently records control traffic, not audio")
    if args.replay_speed != 0:
        raise ValueError("--replay-speed requires --replay")

    if args.profile is not None:
        if args.model is not None:
            raise ValueError("--model cannot override a saved profile")
        profile = ProfileStore(args.config).get(args.profile)
        if profile.kind not in {"network", "fallback"} or profile.host is None:
            raise ValueError(
                "asterisk-moh requires a network-capable SDS200 connection profile"
            )
        return profile.host

    if args.host is None:
        raise ValueError(
            "asterisk-moh requires --host or a network-capable SDS200 --profile"
        )
    if args.model not in {None, "SDS200"}:
        raise ValueError("Asterisk MOH network audio is only available on the SDS200")
    return cast(str, args.host)


def _stdout_binary_stream() -> BinaryIO:
    output = getattr(sys.stdout, "buffer", None)
    if output is None:
        raise ValueError("asterisk-moh requires a binary standard-output stream")
    return cast(BinaryIO, output)


def _run_asterisk_moh(args: argparse.Namespace) -> int:
    host = _asterisk_moh_host(args)
    transport = NetworkAudioTransport(
        host,
        rtsp_port=args.rtsp_port,
        local_host=args.rtp_bind_address,
        local_port=args.rtp_bind_port,
        rtsp_timeout=args.rtsp_timeout,
        keepalive_interval=args.keepalive_interval,
    )
    sink = PcmStreamSink(
        _stdout_binary_stream(),
        name="asterisk-moh",
        buffer_seconds=args.buffer_seconds,
        stop_timeout=args.stop_timeout,
    )
    session = AudioFanoutSession(AudioStream(transport), (sink,))

    with AsteriskMohSignalController() as stop:
        try:
            session.start()
            while not stop.wait(0.1):
                if sink.wait(0):
                    break
        except KeyboardInterrupt:
            pass
        finally:
            session.stop()

    snapshot = sink.snapshot()
    logger.info(
        "Asterisk MOH bridge stopped host=%s submitted=%d written=%d dropped=%d "
        "reader_closed=%s",
        host,
        snapshot.statistics.bytes_submitted,
        snapshot.statistics.bytes_written,
        snapshot.statistics.bytes_dropped,
        snapshot.reader_closed,
    )
    return 0


def _run_audio_devices() -> int:
    backend = inspect_audio_backend()
    print(f"Backend: {backend.backend}")
    print(f"Version: {backend.version}")

    default = next(
        (device for device in backend.output_devices if device.default),
        None,
    )
    if default is None:
        print("Default output: unavailable")
    else:
        print(
            f"Default output: {default.index}: {default.name} "
            f"[{default.host_api_name}]"
        )

    print("Host APIs:")
    if backend.host_apis:
        for host_api in backend.host_apis:
            default_index = (
                str(host_api.default_output_device)
                if host_api.default_output_device is not None
                else "none"
            )
            print(
                f"  {host_api.index}: {host_api.name} "
                f"(default output: {default_index})"
            )
    else:
        print("  none")

    print("Output devices:")
    if backend.output_devices:
        for device in backend.output_devices:
            marker = " (default)" if device.default else ""
            print(
                f"  {device.index}: {device.name} [{device.host_api_name}] "
                f"channels={device.max_output_channels} "
                f"default-rate={device.default_samplerate:g} Hz{marker}"
            )
    else:
        print("  none")
    return 0


def _run_audio(args: argparse.Namespace) -> int:
    if args.host is None:
        raise ValueError("audio requires an explicit SDS200 --host")
    if args.model not in {None, "SDS200"}:
        raise ValueError("Network audio is only available on the SDS200")
    if args.udp_port is not None or args.bind_address or args.bind_port:
        raise ValueError(
            "--udp-port, --bind-address, and --bind-port are control-only; "
            "use the audio RTP options instead"
        )
    if args.connection_preference is not None:
        raise ValueError("--prefer is not used with audio")
    recovery_options = (
        args.recover_preferred,
        args.recovery_probe_interval,
        args.recovery_probe_timeout,
        args.recovery_stability_window,
        args.recovery_cooldown,
    )
    if any(value is not None for value in recovery_options):
        raise ValueError("Preferred recovery options are not used with audio")
    if args.capture is not None:
        raise ValueError("--capture is not supported for audio recordings")
    if args.redact:
        raise ValueError("--redact requires --capture")
    if args.trace is not None:
        raise ValueError("--trace currently records control traffic, not audio")
    if args.replay_speed != 0:
        raise ValueError("--replay-speed requires --replay")

    if args.force and args.output is None:
        raise ValueError("--force requires --output")
    if args.device is not None and not args.play:
        raise ValueError("--device requires --play")
    if args.output is None and not args.play:
        raise ValueError("audio requires --play, --output, or both")

    output = args.output.expanduser() if args.output is not None else None
    transport = NetworkAudioTransport(
        args.host,
        rtsp_port=args.rtsp_port,
        local_host=args.rtp_bind_address,
        local_port=args.rtp_bind_port,
        keepalive_interval=args.keepalive_interval,
    )
    stream = AudioStream(transport)
    sinks: list[PcmSink] = []
    playback: SoundDevicePlaybackSink | None = None
    if args.play:
        playback = SoundDevicePlaybackSink(
            device=args.device,
            buffer_ms=args.buffer_ms,
        )
        sinks.append(playback)
    if output is not None:
        sinks.append(PcmWavSink(PcmuWavRecorder(output, overwrite=args.force)))
    session = AudioFanoutSession(stream, sinks)

    try:
        session.start()
        if args.duration is None:
            while True:
                sleep(3600)
        else:
            sleep(args.duration)
    except KeyboardInterrupt:
        pass
    finally:
        session.stop()

    snapshot = session.snapshot()
    print(f"Streamed {snapshot.audio_duration_seconds:.1f} seconds")
    print(f"Packets: {snapshot.packets}")
    print(f"Audio samples: {snapshot.samples}")
    statistics = transport.statistics
    print(f"RTP lost: {statistics.packets_lost}")
    print(f"RTP duplicates: {statistics.duplicate_packets}")
    print(f"RTP late: {statistics.late_packets}")
    print(f"RTP malformed: {statistics.malformed_packets}")
    print(f"RTP unexpected source: {statistics.unexpected_source_packets}")
    print(f"RTP SSRC mismatches: {statistics.ssrc_mismatch_packets}")
    print(f"Timestamp discontinuities: {statistics.timestamp_discontinuities}")
    if playback is not None:
        playback_statistics = playback.statistics
        print(f"Playback device: {args.device or 'default'}")
        print(f"Playback written bytes: {playback_statistics.bytes_written}")
        print(f"Playback dropped bytes: {playback_statistics.bytes_dropped}")
        print(f"Playback underflows: {playback_statistics.underflows}")
        print(f"Playback overflows: {playback_statistics.overflows}")
        print(
            "Playback callback statuses: "
            f"{playback_statistics.callback_statuses}"
        )
    if output is not None:
        print(f"Output: {output}")
    return 0


def _run_remote_audio(
    args: argparse.Namespace,
    *,
    configuration_paths: ConfigurationPaths | None = None,
    environ: Mapping[str, str] | None = None,
) -> int:
    paths = configuration_paths or resolve_configuration_paths(environ=environ)
    profile_path = (
        args.remote_audio_profiles_file.expanduser().absolute()
        if args.remote_audio_profiles_file is not None
        else paths.legacy_remote_audio_profiles_file
    )
    store = RemoteAudioProfileStore(profile_path)

    if args.remote_audio_action == "list":
        profiles = store.list()
        payload = [
            {
                "name": profile.name,
                "kind": profile.kind,
                "ordinary_http_cleartext_credentials_acknowledged": (
                    profile.acknowledge_cleartext_credentials
                ),
            }
            for profile in profiles
        ]
        if args.json:
            print(json.dumps(payload, indent=2, sort_keys=True))
        elif not profiles:
            print(f"No remote-audio profiles in {store.path}")
        else:
            for profile in profiles:
                status = (
                    "acknowledged"
                    if profile.acknowledge_cleartext_credentials
                    else "acknowledgement required"
                )
                print(
                    f"{profile.name!r:22s} {profile.kind:12s} "
                    f"ordinary HTTP: {status}"
                )
        return 0

    if args.remote_audio_action == "acknowledge-cleartext":
        if not args.acknowledge_cleartext_credentials:
            raise ValueError(
                "acknowledge-cleartext requires "
                "--acknowledge-cleartext-credentials"
            )
        profile = store.get(args.name)
        store.put(
            replace(
                profile,
                acknowledge_cleartext_credentials=True,
            )
        )
        print(
            "Recorded explicit ordinary-HTTP cleartext-credential "
            f"acknowledgement for profile {profile.name!r}."
        )
        print("The Broadcastify transport remains unencrypted ordinary HTTP.")
        return 0

    if args.remote_audio_action == "revoke-cleartext":
        profile = store.get(args.name)
        store.put(
            replace(
                profile,
                acknowledge_cleartext_credentials=False,
            )
        )
        print(
            "Revoked ordinary-HTTP cleartext-credential acknowledgement for "
            f"saved profile {profile.name!r}."
        )
        print(
            "Future construction from this saved profile is blocked. To stop an "
            "active transport, remove its destination from the daemon manifest "
            "and reload, or stop the daemon."
        )
        return 0

    raise ValueError(
        f"Unsupported remote-audio action: {args.remote_audio_action!r}"
    )


def _reject_standalone_tui_daemon_options(
    args: argparse.Namespace,
) -> None:
    if args.managed_display:
        raise ValueError(
            "--managed-display requires --daemon-client and --remote-profile."
        )
    if any(
        value is not None
        for value in (
            args.daemon_socket_path,
            args.daemon_event_socket_path,
            args.daemon_timeout,
            args.daemon_max_response_bytes,
            args.daemon_max_event_bytes,
            args.daemon_pcmu_socket_path,
            args.daemon_pcmu_max_endpoint_bytes,
            args.daemon_pcmu_max_frame_bytes,
            args.daemon_waterfall_socket_path,
            args.daemon_waterfall_max_record_bytes,
            args.remote_profile,
        )
    ):
        raise ValueError(
            "Daemon TUI socket and limit options require --daemon-client."
        )


def _reject_daemon_tui_scanner_options(
    args: argparse.Namespace,
) -> None:
    if any(
        value is not None
        for value in (
            args.config,
            args.model,
            args.port,
            args.host,
            args.replay,
            args.profile,
            args.connection_preference,
        )
    ):
        raise ValueError(
            "Scanner connection selectors are not used with the "
            "daemon-backed TUI."
        )

    if args.udp_port is not None or args.bind_address or args.bind_port:
        raise ValueError(
            "Scanner network socket options are not used with the "
            "daemon-backed TUI."
        )

    recovery_options = (
        args.recover_preferred,
        args.recovery_probe_interval,
        args.recovery_probe_timeout,
        args.recovery_stability_window,
        args.recovery_cooldown,
    )
    if any(value is not None for value in recovery_options):
        raise ValueError(
            "Scanner recovery options are not used with the daemon-backed TUI."
        )

    if (
        args.trace is not None
        or args.capture is not None
        or args.redact
        or args.replay_speed != 0
    ):
        raise ValueError(
            "Scanner trace, capture, and replay options are not used with the "
            "daemon-backed TUI."
        )


def _reject_daemon_tui_rtsp_options(
    args: argparse.Namespace,
) -> None:
    direct_rtsp_requested = any(
        (
            args.audio_rtsp_port != DEFAULT_RTSP_PORT,
            bool(args.audio_rtp_bind_address),
            args.audio_rtp_bind_port != 0,
            args.audio_keepalive_interval != 15.0,
        )
    )
    if direct_rtsp_requested:
        raise ValueError(
            "Daemon-backed TUI audio consumes the daemon PCMU socket; "
            "direct RTSP/RTP audio options are not used."
        )


def _run_web(
    args: argparse.Namespace,
    *,
    configuration_paths: ConfigurationPaths | None = None,
    environ: Mapping[str, str] | None = None,
) -> int:
    _reject_daemon_client_scanner_options(args)
    paths = configuration_paths or resolve_configuration_paths(environ=environ)

    listen_port = getattr(args, "listen_port", WEB_DASHBOARD_DEFAULT_PORT)
    access_log = getattr(args, "access_log", WEB_DASHBOARD_DEFAULT_ACCESS_LOG)
    timeout = getattr(args, "daemon_timeout", DAEMON_API_CLIENT_DEFAULT_TIMEOUT)
    use_loopback_preferences = _uses_loopback_web_preferences(args)
    if use_loopback_preferences:
        listen_port = getattr(args, "web_loopback_port", listen_port)
        access_log = getattr(args, "web_loopback_access_log", access_log)
        saved_timeout = getattr(args, "web_loopback_daemon_timeout", None)
        if saved_timeout is not None:
            timeout = saved_timeout

    display_admin_config = args.scanner_display_admin_config
    display_recordings = args.scanner_display_recording_directory
    if (display_admin_config is None) != (display_recordings is None):
        raise ValueError(
            "Display-profile administration requires both configuration and recording root."
        )
    if display_admin_config is not None and (
        not args.home_assistant_ingress or args.authenticated_lan or args.container_exposure
        or not display_recordings.is_absolute()
    ):
        raise ValueError(
            "Display-profile administration requires Ingress and an absolute recording root."
        )

    if args.experimental_browser_devices != (args.browser_device_config is not None):
        raise ValueError(
            "--experimental-browser-devices and --browser-device-config are required together."
        )
    if args.experimental_browser_devices and (
        not (args.authenticated_lan or args.home_assistant_ingress) or args.container_exposure
    ):
        raise ValueError(
            "Experimental browser devices require native HTTPS or Home Assistant Ingress."
        )

    favorites_profile_directory = args.favorites_profile_directory
    if args.favorites_profile_editing and (
        favorites_profile_directory is None
        or not args.authenticated_lan
        or args.home_assistant_ingress
    ):
        raise ValueError(
            "--favorites-profile-editing requires --favorites-profile-directory "
            "and --authenticated-lan."
        )
    if favorites_profile_directory is not None and (
        not favorites_profile_directory.is_absolute()
        or not (args.authenticated_lan or args.home_assistant_ingress)
        or args.container_exposure
    ):
        raise ValueError(
            "Favorites profiles require one absolute private directory and "
            "native HTTPS or Home Assistant Ingress."
        )
    ftp_source_config = args.favorites_ftp_source_config
    if ftp_source_config is not None and not args.favorites_profile_editing:
        raise ValueError("--favorites-ftp-source-config requires --favorites-profile-editing.")

    lan_values = (
        args.lan_listen_address,
        args.lan_origin,
        args.lan_public_port,
        args.lan_password_env,
        args.lan_password_file,
        args.lan_display_password_file,
        args.lan_tls_certfile,
        args.lan_tls_keyfile,
    )
    if not args.authenticated_lan and (
        any(value is not None for value in lan_values) or args.lan_display_audio
    ):
        raise ValueError("--lan-* options require --authenticated-lan.")

    if args.authenticated_lan:
        if args.home_assistant_ingress or args.container_exposure:
            raise ValueError(
                "--authenticated-lan cannot be used with "
                "--home-assistant-ingress or --container-exposure."
            )
        if args.listen_address is not None:
            raise ValueError(
                "--listen-address cannot be used with --authenticated-lan; "
                "use --lan-listen-address."
            )
        required_lan_options = {
            "--lan-listen-address": args.lan_listen_address,
            "--lan-origin": args.lan_origin,
            "--lan-tls-certfile": args.lan_tls_certfile,
            "--lan-tls-keyfile": args.lan_tls_keyfile,
        }
        missing_lan_options = [
            name for name, value in required_lan_options.items() if value is None
        ]
        if missing_lan_options:
            raise ValueError(
                "--authenticated-lan requires: " + ", ".join(missing_lan_options) + "."
            )
        if args.lan_password_env is None and args.lan_password_file is None:
            raise ValueError(
                "--authenticated-lan requires one of --lan-password-env or "
                "--lan-password-file."
            )
        if (
            args.lan_display_audio
            and args.lan_display_password_file is None
            and not args.experimental_browser_devices
        ):
            raise ValueError(
                "--lan-display-audio requires --lan-display-password-file or "
                "--experimental-browser-devices."
            )

    if (
        args.home_assistant_ingress
        and args.listen_address is not None
    ):
        raise ValueError(
            "--listen-address cannot be used with "
            "--home-assistant-ingress; Home Assistant Ingress binds "
            f"{WEB_DASHBOARD_HOME_ASSISTANT_INGRESS_HOST}."
        )

    if args.container_exposure and args.listen_address is not None:
        raise ValueError(
            "--listen-address cannot be used with --container-exposure; "
            "generic container exposure binds "
            f"{WEB_DASHBOARD_CONTAINER_EXPOSURE_HOST}."
        )

    if args.home_assistant_ingress and args.container_exposure:
        raise ValueError(
            "--container-exposure cannot be used with "
            "--home-assistant-ingress."
        )

    try:
        from .web_auth import WebDashboardAuthentication
        from .web_dashboard import create_web_dashboard_app
    except ModuleNotFoundError as error:
        if error.name == "fastapi":
            raise ValueError(
                WEB_DASHBOARD_INSTALL_ERROR
            ) from error
        raise

    if args.authenticated_lan:
        environment = os.environ if environ is None else environ
        password: str
        if args.lan_password_file is not None:
            password = read_authenticated_lan_password_file(
                args.lan_password_file
            )
        else:
            assert args.lan_password_env is not None
            environment_password = environment.get(args.lan_password_env)
            if not environment_password:
                raise ValueError(
                    "Authenticated LAN password environment variable "
                    f"{args.lan_password_env!r} is not set."
                )
            password = environment_password
        assert args.lan_origin is not None
        lan_authentication = WebDashboardAuthentication(
            password,
            args.lan_origin,
            display_password=(
                read_authenticated_lan_password_file(args.lan_display_password_file)
                if args.lan_display_password_file is not None else None
            ),
        )
        del password
        parsed_origin = urlsplit(lan_authentication.origin)
        origin_port = parsed_origin.port or 443
        expected_origin_port = args.lan_public_port or listen_port
        if origin_port != expected_origin_port:
            raise ValueError(
                "Authenticated LAN origin port must match --listen-port or "
                "the explicit --lan-public-port."
            )
        certificate_path, private_key_path = normalize_authenticated_lan_tls_files(
            args.lan_tls_certfile,
            args.lan_tls_keyfile,
        )
    else:
        lan_authentication = None
        certificate_path = None
        private_key_path = None

    api_location = resolve_daemon_socket_location(
        args.daemon_socket_path,
        environ=environ,
        configuration_paths=paths,
    )
    event_location = resolve_daemon_event_socket_location(
        args.daemon_event_socket_path,
        environ=environ,
        configuration_paths=paths,
    )
    pcmu_location = resolve_daemon_pcmu_socket_location(
        args.daemon_pcmu_socket_path,
        environ=environ,
        configuration_paths=paths,
    )
    recording_file_location = resolve_daemon_recording_file_socket_location(
        args.daemon_recording_file_socket_path,
        environ=environ,
        configuration_paths=paths,
    )
    waterfall_location = resolve_daemon_waterfall_socket_location(
        args.daemon_waterfall_socket_path,
        environ=environ,
        configuration_paths=paths,
    )
    max_response_bytes = args.daemon_max_response_bytes
    if max_response_bytes is None and use_loopback_preferences:
        max_response_bytes = getattr(args, "web_loopback_daemon_max_response_bytes", None)
    if max_response_bytes is None:
        max_response_bytes = DAEMON_API_DEFAULT_MAX_RESPONSE_BYTES
    max_event_bytes = args.daemon_max_event_bytes
    if max_event_bytes is None and use_loopback_preferences:
        max_event_bytes = getattr(args, "web_loopback_daemon_max_event_bytes", None)
    if max_event_bytes is None:
        max_event_bytes = DAEMON_EVENT_DEFAULT_MAX_BYTES
    max_pcmu_endpoint_bytes = args.daemon_pcmu_max_endpoint_bytes
    if max_pcmu_endpoint_bytes is None and use_loopback_preferences:
        max_pcmu_endpoint_bytes = getattr(args, "web_loopback_daemon_pcmu_max_endpoint_bytes", None)
    if max_pcmu_endpoint_bytes is None:
        max_pcmu_endpoint_bytes = PCMU_STREAM_DEFAULT_MAX_ENDPOINT_BYTES
    max_pcmu_frame_bytes = args.daemon_pcmu_max_frame_bytes
    if max_pcmu_frame_bytes is None and use_loopback_preferences:
        max_pcmu_frame_bytes = getattr(args, "web_loopback_daemon_pcmu_max_frame_bytes", None)
    if max_pcmu_frame_bytes is None:
        max_pcmu_frame_bytes = PCMU_STREAM_DEFAULT_MAX_FRAME_BYTES
    max_recording_file_content_bytes = args.daemon_recording_file_max_content_bytes
    if max_recording_file_content_bytes is None and use_loopback_preferences:
        max_recording_file_content_bytes = getattr(
            args, "web_loopback_daemon_recording_file_max_content_bytes", None,
        )
    if max_recording_file_content_bytes is None:
        max_recording_file_content_bytes = DAEMON_RECORDING_FILE_CLIENT_DEFAULT_MAX_CONTENT_BYTES
    max_waterfall_record_bytes = args.daemon_waterfall_max_record_bytes
    if max_waterfall_record_bytes is None and use_loopback_preferences:
        max_waterfall_record_bytes = getattr(
            args, "web_loopback_daemon_waterfall_max_record_bytes", None,
        )
    if max_waterfall_record_bytes is None:
        max_waterfall_record_bytes = DAEMON_WATERFALL_DEFAULT_MAX_RECORD_BYTES
    if max_pcmu_frame_bytes < PCMU_STREAM_HEADER_BYTES:
        raise ValueError(
            "--daemon-pcmu-max-frame-bytes must be at least "
            f"{PCMU_STREAM_HEADER_BYTES}."
        )
    if max_pcmu_frame_bytes > PCMU_STREAM_DEFAULT_MAX_FRAME_BYTES:
        raise ValueError(
            "--daemon-pcmu-max-frame-bytes must not exceed the browser "
            f"stream limit of {PCMU_STREAM_DEFAULT_MAX_FRAME_BYTES}."
        )
    if max_waterfall_record_bytes > DAEMON_WATERFALL_DEFAULT_MAX_RECORD_BYTES:
        raise ValueError(
            "--daemon-waterfall-max-record-bytes must not exceed the browser "
            "stream limit of "
            f"{DAEMON_WATERFALL_DEFAULT_MAX_RECORD_BYTES}."
        )

    def api_client_factory() -> DaemonApiClient:
        return DaemonApiClient(
            api_location,
            timeout=timeout,
            max_response_bytes=max_response_bytes,
        )

    def event_client_factory() -> DaemonEventClient:
        return DaemonEventClient(
            event_location,
            timeout=timeout,
            max_event_bytes=max_event_bytes,
        )

    def pcmu_client_factory() -> DaemonPcmuClient:
        return DaemonPcmuClient(
            pcmu_location,
            timeout=timeout,
            max_endpoint_bytes=max_pcmu_endpoint_bytes,
            max_frame_bytes=max_pcmu_frame_bytes,
        )

    def recording_file_client_factory() -> DaemonRecordingFileClient:
        return DaemonRecordingFileClient(
            recording_file_location,
            timeout=timeout,
            max_content_bytes=max_recording_file_content_bytes,
        )

    def waterfall_client_factory() -> DaemonWaterfallClient:
        return DaemonWaterfallClient(
            waterfall_location,
            timeout=timeout,
            max_record_bytes=max_waterfall_record_bytes,
        )

    browser_options: dict[str, Any] = {}
    if display_admin_config is not None:
        from .scanner_display_admin import ScannerDisplayProfileAdmin
        from .scanner_display_deployment import load_scanner_display_deployment
        from .scanner_display_ingress import ScannerDisplayIngress

        display_deployment = load_scanner_display_deployment(display_admin_config)
        display_configuration = display_deployment.preflight(display_recordings)
        # Verify the selected local API before exposing administrator actions.
        # This is read-only: browser startup must never import or reload state.
        with api_client_factory() as display_client:
            display_current = display_client.request(DaemonApiOperation.DISPLAY_PROFILE)
        if (
            display_current.get("endpoint_id") != str(display_configuration.binding.endpoint_id)
            or display_current.get("configured") is not True
            or display_current.get("failure") is not None
        ):
            raise ValueError(
                "The local daemon does not match the configured display-profile endpoint."
            )
        browser_options["scanner_display_admin_ingress"] = ScannerDisplayIngress(
            ScannerDisplayProfileAdmin(
                display_configuration, recording_directory=display_recordings,
                daemon_socket_path=api_location.path,
                allow_upload=display_deployment.allow_upload,
            ),
            display_deployment.ingress_origin, display_deployment.admin_user_ids,
        )
    if args.experimental_browser_devices:
        from .browser_device_admin import BrowserDeviceAdmin
        from .browser_device_ingress import BrowserDeviceIngress
        from .browser_device_server import load_browser_device_server_configuration
        from .browser_device_sessions import BrowserDeviceSessions
        from .browser_device_store import BrowserDeviceStore

        browser_configuration = load_browser_device_server_configuration(args.browser_device_config)
        browser_store = BrowserDeviceStore(browser_configuration.authority_path)
        if args.authenticated_lan:
            assert lan_authentication is not None
            browser_configuration.require_native_origin(lan_authentication.origin)
            browser_options["browser_device_sessions"] = BrowserDeviceSessions(browser_store)
        else:
            browser_configuration.require_ingress_admin()
            assert browser_configuration.ingress_origin is not None
            browser_options["browser_device_admin_ingress"] = BrowserDeviceIngress(
                BrowserDeviceAdmin(browser_store), browser_configuration.ingress_origin,
                browser_configuration.admin_user_ids,
            )

    if args.lan_display_audio:
        browser_options["display_audio"] = True

    if ftp_source_config is not None:
        from .favorites_ftp_configuration import load_favorites_ftp_source_configuration

        browser_options["favorites_profile_ftp_source"] = load_favorites_ftp_source_configuration(
            ftp_source_config, environ=environ,
        )

    favorites_profile_store = None
    if favorites_profile_directory is not None:
        from .favorites_profile_store import FavoritesProfileStore

        favorites_profile_store = FavoritesProfileStore(favorites_profile_directory)
        browser_options["favorites_profile_store"] = favorites_profile_store
        if args.favorites_profile_editing:
            browser_options["favorites_profile_editing"] = True

    try:
        app = create_web_dashboard_app(
            api_client_factory,
            event_client_factory,
            pcmu_client_factory,
            recording_file_client_factory,
            waterfall_client_factory,
            home_assistant_ingress=args.home_assistant_ingress,
            lan_authentication=lan_authentication,
            managed_theme_root=paths.theme_dir,
            **browser_options,
        )
        server_host = (
            args.lan_listen_address
            if args.authenticated_lan
            else (
                WEB_DASHBOARD_HOME_ASSISTANT_INGRESS_HOST
                if args.home_assistant_ingress
                else (
                    WEB_DASHBOARD_CONTAINER_EXPOSURE_HOST
                    if args.container_exposure
                    else (args.listen_address or WEB_DASHBOARD_DEFAULT_HOST)
                )
            )
        )
        assert server_host is not None

        return run_web_dashboard_server(
            app,
            host=server_host,
            port=listen_port,
            access_log=access_log,
            home_assistant_ingress=args.home_assistant_ingress,
            container_exposure=args.container_exposure,
            authenticated_lan=args.authenticated_lan,
            ssl_certfile=certificate_path,
            ssl_keyfile=private_key_path,
        )
    finally:
        if favorites_profile_store is not None:
            favorites_profile_store.close()


def _selected_terminal_theme(
    identifier: str,
    *,
    configuration_paths: ConfigurationPaths | None = None,
    environ: Mapping[str, str] | None = None,
) -> tuple[TuiThemeRuntimeRegistry, TuiThemeRuntimeAsset]:
    paths = configuration_paths or resolve_configuration_paths(environ=environ)
    runtime = build_tui_theme_runtime(paths.theme_dir)
    return runtime, runtime.require_asset(identifier)


def _run_tui(
    args: argparse.Namespace,
    *,
    log_buffer: TuiLogBuffer | None = None,
    configuration_paths: ConfigurationPaths | None = None,
    environ: Mapping[str, str] | None = None,
) -> int:
    try:
        from .tui import run_tui
    except ModuleNotFoundError as exc:
        missing = exc.name.split(".", 1)[0] if exc.name is not None else ""
        if missing == "textual":
            raise ValueError(
                "Textual TUI support is not installed; install it with: "
                'python -m pip install "sds200[tui]"'
            ) from exc
        raise

    from .scanner_display_reader import MAX_DISPLAY_RESPONSE_BYTES, daemon_display_source

    theme_runtime, theme_asset = _selected_terminal_theme(
        args.theme,
        configuration_paths=configuration_paths,
        environ=environ,
    )
    palette = palette_for_name(args.theme, registry=theme_runtime.registry)
    managed_stylesheet = (
        theme_asset.stylesheet if theme_asset.origin == "managed" else None
    )

    if args.audio_force and args.audio_output is None:
        raise ValueError("--audio-force requires --audio-output")
    if args.audio_template is not None and args.audio_directory is None:
        raise ValueError("--audio-template requires --audio-directory")
    if args.audio_organize_by is not None and args.audio_directory is None:
        raise ValueError("--audio-organize-by requires --audio-directory")
    if (
        args.audio_metadata
        and args.audio_output is None
        and args.audio_directory is None
    ):
        raise ValueError(
            "--audio-metadata requires --audio-output or --audio-directory"
        )

    if args.daemon_client:
        _reject_daemon_tui_scanner_options(args)
        _reject_daemon_tui_rtsp_options(args)
        if args.managed_display and args.remote_profile is None:
            raise ValueError(
                "--managed-display requires one explicit --remote-profile."
            )

        timeout = (
            DAEMON_API_CLIENT_DEFAULT_TIMEOUT
            if args.daemon_timeout is None
            else args.daemon_timeout
        )
        remote_configuration = _selected_remote_client_configuration(
            args.remote_profile,
            configuration_paths=configuration_paths,
            environ=environ,
        )
        _reject_remote_profile_socket_options(
            remote_configuration,
            args.daemon_socket_path,
            args.daemon_event_socket_path,
            args.daemon_pcmu_socket_path,
            args.daemon_waterfall_socket_path,
        )
        api_endpoint = (
            DaemonRemoteClientTransport(
                remote_configuration,
                DaemonRemoteService.API,
            )
            if remote_configuration is not None
            else resolve_daemon_socket_location(
                args.daemon_socket_path,
                environ=environ,
                configuration_paths=configuration_paths,
            )
        )
        event_endpoint = (
            DaemonRemoteClientTransport(
                remote_configuration,
                DaemonRemoteService.EVENTS,
            )
            if remote_configuration is not None
            else resolve_daemon_event_socket_location(
                args.daemon_event_socket_path,
                environ=environ,
                configuration_paths=configuration_paths,
            )
        )
        pcmu_endpoint = (
            DaemonRemoteClientTransport(
                remote_configuration,
                DaemonRemoteService.AUDIO,
            )
            if remote_configuration is not None
            else resolve_daemon_pcmu_socket_location(
                args.daemon_pcmu_socket_path,
                environ=environ,
                configuration_paths=configuration_paths,
            )
        )
        waterfall_endpoint = (
            DaemonRemoteClientTransport(
                remote_configuration,
                DaemonRemoteService.WATERFALL,
            )
            if remote_configuration is not None
            else resolve_daemon_waterfall_socket_location(
                args.daemon_waterfall_socket_path,
                environ=environ,
                configuration_paths=configuration_paths,
            )
        )
        api_client = DaemonApiClient(
            api_endpoint,
            timeout=timeout,
            max_response_bytes=(
                DAEMON_API_DEFAULT_MAX_RESPONSE_BYTES
                if args.daemon_max_response_bytes is None
                else args.daemon_max_response_bytes
            ),
        )
        event_client = DaemonEventClient(
            event_endpoint,
            timeout=timeout,
            max_event_bytes=(
                DAEMON_EVENT_DEFAULT_MAX_BYTES
                if args.daemon_max_event_bytes is None
                else args.daemon_max_event_bytes
            ),
        )
        pcmu_client = DaemonPcmuClient(
            pcmu_endpoint,
            timeout=timeout,
            max_endpoint_bytes=(
                PCMU_STREAM_DEFAULT_MAX_ENDPOINT_BYTES
                if args.daemon_pcmu_max_endpoint_bytes is None
                else args.daemon_pcmu_max_endpoint_bytes
            ),
            max_frame_bytes=(
                PCMU_STREAM_DEFAULT_MAX_FRAME_BYTES
                if args.daemon_pcmu_max_frame_bytes is None
                else args.daemon_pcmu_max_frame_bytes
            ),
        )
        max_waterfall_record_bytes = (
            DAEMON_WATERFALL_DEFAULT_MAX_RECORD_BYTES
            if args.daemon_waterfall_max_record_bytes is None
            else args.daemon_waterfall_max_record_bytes
        )
        if max_waterfall_record_bytes > DAEMON_WATERFALL_DEFAULT_MAX_RECORD_BYTES:
            raise ValueError(
                "--daemon-waterfall-max-record-bytes must not exceed the TUI "
                "waterfall protocol limit of "
                f"{DAEMON_WATERFALL_DEFAULT_MAX_RECORD_BYTES}."
            )

        def waterfall_client_factory() -> DaemonWaterfallClient:
            return DaemonWaterfallClient(
                waterfall_endpoint,
                timeout=timeout,
                max_record_bytes=max_waterfall_record_bytes,
            )

        remote_reconnect_policy = (
            DaemonRemoteReconnectPolicy()
            if remote_configuration is not None
            else None
        )
        radio_options = (
            {"reconnect_policy": remote_reconnect_policy}
            if remote_reconnect_policy is not None
            else {}
        )
        audio_transport_options = (
            {"reconnect_policy": remote_reconnect_policy}
            if remote_reconnect_policy is not None
            else {}
        )
        with DaemonTuiRadio(
            api_client,
            event_client,
            **cast(Any, radio_options),
        ) as radio:
            hello = api_client.hello()
            _require_daemon_client_operation(
                hello,
                DaemonApiOperation.RUNTIME_SNAPSHOT,
            )
            if args.managed_display:
                require_observe_only_display(hello)
            daemon_operations = hello.get("operations")
            display_capable = (
                isinstance(daemon_operations, list)
                and DaemonApiOperation.DISPLAY_FRAME.value in daemon_operations
            )
            if args.tui_startup_view == "mimic" and not display_capable:
                message = (
                    "The Mimic-SDS startup view requires a negotiated daemon "
                    "display source."
                )
                if args.managed_display:
                    raise ManagedDisplayConfigurationError(message)
                raise ValueError(message)
            initial = radio.initialize(api_client.runtime_snapshot())
            daemon_audio_session = TuiAudioSession(
                AudioStream(
                    DaemonPcmuAudioTransport(
                        pcmu_client,
                        **cast(Any, audio_transport_options),
                    )
                ),
                RecordingPathPolicy(
                    output=(
                        args.audio_output.expanduser()
                        if args.audio_output is not None
                        else None
                    ),
                    directory=(
                        args.audio_directory.expanduser()
                        if args.audio_directory is not None
                        else None
                    ),
                    template=(
                        args.audio_template or DEFAULT_RECORDING_TEMPLATE
                    ),
                    overwrite=args.audio_force,
                    organization=(
                        args.audio_organize_by
                        or RecordingOrganizationPolicy()
                    ),
                ),
                live_playback=args.audio_playback,
                device=args.audio_device,
                buffer_ms=args.audio_buffer_ms,
                history_limit=args.audio_history_limit,
                metadata=args.audio_metadata,
                scanner=initial.model,
            )
            front_panel_capable = (
                isinstance(daemon_operations, list)
                and DaemonApiOperation.SCANNER_FRONT_PANEL_INVENTORY.value
                in daemon_operations
            )
            front_panel_inventory = (
                api_client.front_panel_inventory()
                if display_capable and front_panel_capable
                else None
            )
            display_source = (
                daemon_display_source(DaemonApiClient(
                    api_endpoint,
                    timeout=min(timeout, 2.0),
                    max_response_bytes=min(
                        MAX_DISPLAY_RESPONSE_BYTES,
                        DAEMON_API_DEFAULT_MAX_RESPONSE_BYTES
                        if args.daemon_max_response_bytes is None
                        else args.daemon_max_response_bytes,
                    ),
                ))
                if display_capable
                else None
            )
            run_tui(
                endpoint=initial.endpoint,
                model=initial.model,
                firmware=initial.firmware,
                connection_target=(
                    (
                        f"[{remote_configuration.address}]"
                        if ":" in remote_configuration.address
                        else remote_configuration.address
                    )
                    + f":{remote_configuration.port}"
                    if remote_configuration is not None
                    else None
                ),
                snapshot=initial.snapshot,
                radio=radio,
                daemon_version_source=lambda: radio.application_version,
                daemon_link_since_source=lambda: radio.event_link_connected_at,
                audio_session=daemon_audio_session,
                interval_ms=args.tui_interval_ms,
                stale_after=args.tui_stale_after,
                psi_auto_recover=getattr(
                    args, "psi_auto_recover", DEFAULT_TUI_PSI_AUTO_RECOVER
                ),
                psi_recover_after=getattr(
                    args, "psi_recover_after", DEFAULT_TUI_PSI_RECOVER_AFTER
                ),
                psi_recovery_cooldown=getattr(
                    args, "psi_recovery_cooldown", DEFAULT_TUI_PSI_RECOVERY_COOLDOWN
                ),
                connected=initial.connected,
                display_source=display_source,
                startup_view=args.tui_startup_view,
                front_panel_inventory=front_panel_inventory,
                waterfall_client_factory=waterfall_client_factory,
                palette=palette,
                screen_class=theme_asset.manifest.screen_class,
                managed_stylesheet=managed_stylesheet,
                terminal_failure_subscribe=(
                    radio.on_terminal_stream_failure
                    if args.managed_display
                    else None
                ),
                log_buffer=log_buffer,
            )
            if args.managed_display:
                terminal_failure = radio.terminal_stream_failure
                if terminal_failure is not None:
                    raise terminal_failure
        return 0

    _reject_standalone_tui_daemon_options(args)
    if args.tui_startup_view == "mimic":
        raise ValueError(
            "The Mimic-SDS startup view requires a negotiated daemon display source."
        )

    audio_requested = args.host is not None or any(
        (
            args.audio_output is not None,
            args.audio_directory is not None,
            args.audio_organize_by is not None,
            args.audio_metadata,
            args.audio_playback,
            args.audio_device is not None,
        )
    )
    audio_session: TuiAudioSession | None = None
    if audio_requested:
        if args.host is None:
            raise ValueError(
                "TUI audio requires an explicit SDS200 --host connection"
            )
        if args.model not in {None, "SDS200"}:
            raise ValueError("TUI network audio is only available on the SDS200")
        audio_transport = NetworkAudioTransport(
            args.host,
            rtsp_port=args.audio_rtsp_port,
            local_host=args.audio_rtp_bind_address,
            local_port=args.audio_rtp_bind_port,
            keepalive_interval=args.audio_keepalive_interval,
        )
        audio_session = TuiAudioSession(
            AudioStream(audio_transport),
            RecordingPathPolicy(
                output=(
                    args.audio_output.expanduser()
                    if args.audio_output is not None
                    else None
                ),
                directory=(
                    args.audio_directory.expanduser()
                    if args.audio_directory is not None
                    else None
                ),
                template=args.audio_template or DEFAULT_RECORDING_TEMPLATE,
                overwrite=args.audio_force,
                organization=(
                    args.audio_organize_by or RecordingOrganizationPolicy()
                ),
            ),
            live_playback=args.audio_playback,
            device=args.audio_device,
            buffer_ms=args.audio_buffer_ms,
            history_limit=args.audio_history_limit,
            metadata=args.audio_metadata,
            scanner="SDS200",
        )

    with selected_radio(args) as direct_radio:
        run_tui(
            endpoint=direct_radio.endpoint,
            model=str(direct_radio.get_model()),
            firmware=str(direct_radio.get_firmware()),
            snapshot=snapshot_from_scanner_info(direct_radio.get_scanner_info()),
            radio=direct_radio,
            audio_session=audio_session,
            interval_ms=args.tui_interval_ms,
            stale_after=args.tui_stale_after,
            psi_auto_recover=args.tui_psi_auto_recover,
            psi_recover_after=args.tui_psi_recover_after,
            psi_recovery_cooldown=args.tui_psi_recovery_cooldown,
            connected=direct_radio.connected,
            palette=palette,
            screen_class=theme_asset.manifest.screen_class,
            managed_stylesheet=managed_stylesheet,
            startup_view=args.tui_startup_view,
            log_buffer=log_buffer,
        )
    return 0


def _run_favorites_transfer_preview(args: argparse.Namespace) -> int:
    from .favorites_profile_store import (
        FAVORITES_PROFILE_DEFAULT_MAX_DOCUMENTS,
        FAVORITES_PROFILE_DEFAULT_MAX_SNAPSHOT_BYTES,
        FavoritesProfileCompatibility,
    )
    from .favorites_storage_local import (
        FavoritesCopiedTreeStorageError,
        FavoritesCopiedTreeStorageSource,
        read_favorites_regular_file,
    )
    from .favorites_usb_transfer import (
        MAX_FAVORITES_USB_TRANSFER_BYTES,
        preview_favorites_usb_transfer,
        review_favorites_usb_transfer,
    )
    from .favorites_write_usb import FavoritesUsbWritePreflightError

    preflight = None
    try:
        archive = read_favorites_regular_file(
            args.archive.expanduser().absolute(),
            description="Favorites transfer archive",
            max_bytes=MAX_FAVORITES_USB_TRANSFER_BYTES,
            require_single_link=True,
        )
        if args.usb is None:
            current = FavoritesCopiedTreeStorageSource(
                args.copied_tree.expanduser().absolute(),
            ).read_snapshot(
                max_snapshot_bytes=FAVORITES_PROFILE_DEFAULT_MAX_SNAPSHOT_BYTES,
                max_documents=FAVORITES_PROFILE_DEFAULT_MAX_DOCUMENTS,
                require_single_link=True,
            )
            preview = preview_favorites_usb_transfer(
                archive, current, compatibility=FavoritesProfileCompatibility.SDS100,
            )
        else:
            preview, preflight = review_favorites_usb_transfer(
                archive, args.usb.expanduser().absolute(),
                compatibility=FavoritesProfileCompatibility.SDS100,
            )
    except (
        FavoritesCopiedTreeStorageError, FavoritesUsbWritePreflightError, OSError, ValueError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    print("Read-only Favorites transfer preview (SDS100)")
    if preflight is not None:
        print(f"USB Favorites directory {str(preflight.qualification.favorites_directory)!r}")
        print(f"Mounted Favorites tree SHA-256 {preflight.tree_evidence.sha256}")
    print(
        f"Profile {preview.profile_id}, revisions {preview.baseline_revision} "
        f"to {preview.intended_revision}"
    )
    print(f"Archive SHA-256 {preview.archive_sha256}")
    print(f"Name Tag in {preview.filename!r}, record {preview.source_index + 1}")
    print(f"Before  {preview.previous_name!r}")
    print(f"After   {preview.intended_name!r}")
    return 0


def _run_favorites_editor(
    args: argparse.Namespace,
    *,
    configuration_paths: ConfigurationPaths | None = None,
    environ: Mapping[str, str] | None = None,
) -> int:
    try:
        from .favorites_editor import (
            open_favorites_copied_tree_editor,
            open_favorites_usb_editor,
        )
        from .favorites_editor_tui import run_favorites_editor
    except ModuleNotFoundError as exc:
        missing = exc.name.split(".", 1)[0] if exc.name is not None else ""
        if missing == "textual":
            raise ValueError(
                "Textual TUI support is not installed; install it with: "
                'python -m pip install "sds200[tui]"'
            ) from exc
        raise

    if args.favorites_action != "edit":
        raise ValueError(f"Unsupported Favorites action: {args.favorites_action!r}")

    radioreference_values = {
        "--radioreference-username": args.radioreference_username,
        "--radioreference-application-key-env": (
            args.radioreference_application_key_env
        ),
        "--radioreference-password-env": args.radioreference_password_env,
        "--radioreference-provenance": args.radioreference_provenance,
        "--radioreference-dataset": args.radioreference_dataset,
        "--radioreference-operation": args.radioreference_operation,
    }
    parameters = tuple(args.radioreference_parameter or ())
    if not args.radioreference_preview:
        supplied = tuple(
            name for name, value in radioreference_values.items() if value is not None
        )
        if supplied or parameters:
            raise ValueError(
                "RadioReference preview options require --radioreference-preview."
            )
    else:
        missing_options = tuple(
            name for name, value in radioreference_values.items() if value is None
        )
        if missing_options:
            raise ValueError(
                "RadioReference preview requires: "
                + ", ".join(missing_options)
                + "."
            )
        if not parameters:
            raise ValueError(
                "RadioReference preview requires at least one "
                "--radioreference-parameter NAME=INTEGER."
            )

    if args.copied_tree is not None:
        if args.usb_host_state is not None:
            raise ValueError("--usb-host-state is only valid with --usb.")
        session = open_favorites_copied_tree_editor(
            args.copied_tree.expanduser().absolute()
        )
    else:
        paths = configuration_paths or resolve_configuration_paths(environ=environ)
        host_state = (
            args.usb_host_state.expanduser().resolve(strict=False)
            if args.usb_host_state is not None
            else (paths.user_state_dir / "favorites-usb-writes").resolve(strict=False)
        )
        session = open_favorites_usb_editor(
            args.usb.expanduser().absolute(),
            host_state_directory=host_state,
        )

    if not args.radioreference_preview:
        run_favorites_editor(session)
        return 0

    from .favorites_editor_external_preview import (
        FavoritesEditorExternalPreviewController,
        FavoritesEditorRadioReferenceRefreshOwnerFactory,
    )
    from .favorites_external import FavoritesExternalSourceIdentity
    from .favorites_external_assisted_sync import (
        RadioReferenceAssistedSynchronizationSourceFactory,
    )
    from .radioreference import (
        RADIOREFERENCE_PROVIDER,
        RadioReferenceConfiguration,
        RadioReferenceCredential,
    )
    from .radioreference_http import RadioReferenceHttpsSoapExchangeFactory
    from .radioreference_records import RadioReferenceWsdlOperation
    from .radioreference_session import RadioReferenceObservationRequestPlan

    credential = RadioReferenceCredential(
        username=args.radioreference_username,
        application_key_environment_variable=(
            args.radioreference_application_key_env
        ),
        password_environment_variable=args.radioreference_password_env,
    )
    request_plan = RadioReferenceObservationRequestPlan(
        source=FavoritesExternalSourceIdentity(
            RADIOREFERENCE_PROVIDER,
            args.radioreference_dataset,
        ),
        operation=RadioReferenceWsdlOperation(args.radioreference_operation),
        parameters=parameters,
    )
    secret_resolver = None if environ is None else environ.__getitem__
    source_factory = RadioReferenceAssistedSynchronizationSourceFactory(
        configuration=RadioReferenceConfiguration(credential),
        request_plan=request_plan,
        exchange_factory=RadioReferenceHttpsSoapExchangeFactory(),
        secret_resolver=secret_resolver,
    )
    provenance_path = args.radioreference_provenance.expanduser().resolve(strict=False)
    owner_factory = FavoritesEditorRadioReferenceRefreshOwnerFactory(
        storage=session.storage,
        provenance_path=provenance_path,
        source_factory=source_factory,
    )
    controller = FavoritesEditorExternalPreviewController(session, owner_factory)
    run_favorites_editor(session, controller)
    return 0


def _run_tui_with_logging(
    args: argparse.Namespace,
    *,
    configuration_paths: ConfigurationPaths | None = None,
    environ: Mapping[str, str] | None = None,
) -> int:
    log_buffer = TuiLogBuffer()
    with capture_package_logs(log_buffer):
        logger.info("sdsctl starting version=%s action=%s", __version__, args.action)
        try:
            while True:
                try:
                    return _run_tui(
                        args,
                        log_buffer=log_buffer,
                        configuration_paths=configuration_paths,
                        environ=environ,
                    )
                except Exception as error:
                    if (
                        not args.managed_display
                        or not args.daemon_client
                        or args.remote_profile is None
                        or not sys.stdin.isatty()
                        or not sys.stdout.isatty()
                        or managed_display_failure_status(error)
                        != MANAGED_DISPLAY_TEMPORARY_EXIT
                    ):
                        raise
                    from .managed_display_wait import wait_for_managed_display

                    configuration = _selected_remote_client_configuration(
                        args.remote_profile,
                        configuration_paths=configuration_paths,
                        environ=environ,
                    )
                    assert configuration is not None
                    address = configuration.address
                    target = (
                        f"[{address}]:{configuration.port}"
                        if ":" in address
                        else f"{address}:{configuration.port}"
                    )

                    def probe(
                        selected: DaemonRemoteClientConfiguration = configuration,
                    ) -> None:
                        _probe_remote_display_service(
                            selected,
                            DaemonRemoteService.API,
                            timeout=(
                                DAEMON_API_CLIENT_DEFAULT_TIMEOUT
                                if args.daemon_timeout is None
                                else args.daemon_timeout
                            ),
                        )

                    report_managed_display_wait("waiting", error)
                    if not wait_for_managed_display(target, probe):
                        return 0
                    # Readiness is not a cached authorization or scanner state.
                    # The normal path repeats hello, observe-scope verification
                    # and an authoritative snapshot with fresh transports.
                    report_managed_display_wait("ready")
        finally:
            logger.info("sdsctl stopped action=%s", args.action)


def _recording_retention_policy(
    args: argparse.Namespace,
) -> RecordingRetentionPolicy:
    maximum_age = (
        timedelta(days=args.maximum_age_days)
        if args.maximum_age_days is not None
        else None
    )
    return RecordingRetentionPolicy(
        maximum_age=maximum_age,
        maximum_units=args.maximum_units,
        maximum_total_bytes=args.maximum_total_bytes,
    )


def _recording_retention_plan_payload(
    plan: RecordingRetentionPlan,
    confirmation_token: str,
) -> dict[str, object]:
    return {
        "mode": "preview",
        "confirmation_token": confirmation_token,
        "plan": plan.as_dict(),
    }


def _print_recording_retention_plan(
    plan: RecordingRetentionPlan,
    confirmation_token: str,
) -> None:
    summary = plan.summary
    policy = plan.policy
    print("Recording retention preview")
    print(f"Root:                 {plan.inventory.root}")
    print(f"Planned at:           {plan.now.isoformat() if plan.now else '-'}")
    print(
        "Maximum age:          "
        + (
            f"{policy.maximum_age.total_seconds() / 86400:g} days"
            if policy.maximum_age is not None
            else "-"
        )
    )
    print(
        "Maximum units:        "
        + (
            str(policy.maximum_units)
            if policy.maximum_units is not None
            else "-"
        )
    )
    print(
        "Maximum total bytes:  "
        + (
            str(policy.maximum_total_bytes)
            if policy.maximum_total_bytes is not None
            else "-"
        )
    )
    print(f"Managed units:        {summary.managed_units}")
    print(f"Managed bytes:        {summary.managed_bytes}")
    print(f"Selected units:       {summary.selected_units}")
    print(f"Selected bytes:       {summary.selected_bytes}")
    print(f"Retained units:       {summary.retained_units}")
    print(f"Protected units:      {summary.protected_units}")
    print(f"Projected units:      {summary.projected_units}")
    print(f"Projected bytes:      {summary.projected_bytes}")
    print(
        "All limits satisfied: "
        + ("yes" if summary.all_limits_satisfied else "no")
    )
    print(f"Confirmation token:   {confirmation_token}")
    print("Decisions:")
    for decision in plan.decisions:
        reasons = ",".join(reason.value for reason in decision.reasons)
        print(
            f"  {decision.disposition.value:7s} "
            f"{decision.total_size_bytes:12d} "
            f"{decision.entry.relative_audio_path} "
            f"[{reasons}]"
        )


def _recording_retention_execution_payload(
    plan: RecordingRetentionPlan,
    result: RecordingRetentionExecutionResult,
) -> dict[str, object]:
    return {
        "mode": "execution",
        "plan": plan.as_dict(),
        "execution": result.as_dict(),
    }


def _print_recording_retention_execution(
    result: RecordingRetentionExecutionResult,
) -> None:
    summary = result.summary
    print()
    print("Recording retention execution")
    print(f"Attempted units:      {summary.attempted_units}")
    print(f"Completed units:      {summary.completed_units}")
    print(f"Skipped units:        {summary.skipped_units}")
    print(f"Failed units:         {summary.failed_units}")
    print(f"Audio files deleted:  {summary.audio_files_deleted}")
    print(f"Sidecars deleted:     {summary.metadata_files_deleted}")
    print(f"Deleted bytes:        {summary.deleted_bytes}")
    print(f"All completed:        {'yes' if summary.all_completed else 'no'}")
    print("Results:")
    for entry in result.entries:
        message = f" — {entry.message}" if entry.message else ""
        print(
            f"  {entry.status.value:9s} "
            f"{entry.deleted_bytes:12d} "
            f"{entry.entry.relative_audio_path} "
            f"[{entry.reason.value}]{message}"
        )


def _reject_recording_connection_options(args: argparse.Namespace) -> None:
    if any(
        value is not None
        for value in (
            args.model,
            args.port,
            args.host,
            args.replay,
            args.profile,
            args.connection_preference,
        )
    ):
        raise ValueError("Connection selectors are not used with recordings.")
    if args.udp_port is not None or args.bind_address or args.bind_port:
        raise ValueError("Network socket options are not used with recordings.")


def _list_recordings(args: argparse.Namespace) -> int:
    scanner_query = (
        args.scanner_match.strip().casefold() if args.scanner_match is not None else None
    )
    if scanner_query == "":
        raise ValueError("--scanner-match requires nonblank text.")
    inventory = scan_recording_inventory(
        args.root, include_scanner_labels=scanner_query is not None
    )
    path_query = args.match.casefold()
    entries = [
        entry
        for entry in inventory.entries
        if path_query in str(entry.relative_audio_path).casefold()
        and (
            scanner_query is None
            or any(scanner_query in label.casefold() for label in entry.scanner_labels)
        )
    ]
    if args.json:
        payload = {
            "root": str(inventory.root),
            "total_entries": len(inventory.entries),
            "issues": list(inventory.issues),
            "entries": [entry.as_dict() for entry in entries],
        }
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(f"{len(entries)} of {len(inventory.entries)} recording entries.")
        if inventory.issues:
            print(f"Inventory scan issues: {len(inventory.issues)}. Use --json for details.")
        for entry in entries:
            print(
                f"  {str(entry.relative_audio_path)!r}"
                f"  {entry.audio_status} / {entry.metadata_status}"
            )
    return 0


def _run_recordings(args: argparse.Namespace) -> int:
    _reject_recording_connection_options(args)
    if args.recordings_action == "list":
        return _list_recordings(args)
    if args.recordings_action != "retention":
        raise ValueError(f"Unsupported recordings action: {args.recordings_action}")

    policy = _recording_retention_policy(args)
    if args.planned_at is not None and policy.maximum_age is None:
        raise ValueError("--planned-at requires --maximum-age-days.")
    if (
        args.execute is not None
        and policy.maximum_age is not None
        and args.planned_at is None
    ):
        raise ValueError(
            "--planned-at is required with --execute when "
            "--maximum-age-days is used."
        )

    planned_at = args.planned_at
    if policy.maximum_age is not None and planned_at is None:
        planned_at = datetime.now(UTC)

    inventory = scan_recording_inventory(args.root)
    plan = plan_recording_retention(
        inventory,
        policy,
        now=planned_at,
    )
    confirmation_token = recording_retention_confirmation_token(plan)

    if args.execute is None:
        if args.json:
            print(
                json.dumps(
                    _recording_retention_plan_payload(
                        plan,
                        confirmation_token,
                    ),
                    indent=2,
                    sort_keys=True,
                )
            )
        else:
            _print_recording_retention_plan(plan, confirmation_token)
        return 0 if plan.summary.all_limits_satisfied else 1

    result = execute_recording_retention(
        plan,
        confirmation=args.execute,
    )
    if args.json:
        print(
            json.dumps(
                _recording_retention_execution_payload(plan, result),
                indent=2,
                sort_keys=True,
            )
        )
    else:
        _print_recording_retention_plan(plan, confirmation_token)
        _print_recording_retention_execution(result)

    return (
        0
        if plan.summary.all_limits_satisfied and result.summary.all_completed
        else 1
    )


def _reject_theme_connection_options(args: argparse.Namespace) -> None:
    if any(
        value is not None
        for value in (
            args.model,
            args.port,
            args.host,
            args.replay,
            args.profile,
            args.connection_preference,
            args.trace,
            args.capture,
        )
    ):
        raise ValueError("Scanner connection and traffic options are not used with themes.")
    if args.udp_port is not None or args.bind_address or args.bind_port:
        raise ValueError("Network socket options are not used with themes.")


def _print_theme_package(package: ThemePackageSummary) -> None:
    executable = " executable-code" if package.executable else ""
    digest = f" sha256={package.sha256}" if package.sha256 is not None else ""
    print(
        f"  {package.identity:40s} {package.origin:8s} "
        f"order={package.order:<4d}{executable}{digest}"
    )


def _print_theme_inventory(inventory: ThemeInventory) -> None:
    print("Theme package inventory")
    print(f"Root: {inventory.root}")
    print("Packages:")
    for package in inventory.packages:
        _print_theme_package(package)
    print("Invalid managed entries:")
    if not inventory.issues:
        print("  none")
    for issue in inventory.issues:
        identity = issue.identity or "unidentified"
        print(f"  {identity:40s} {issue.path}: {issue.message}")


def _print_home_assistant_activation_inventory(
    inventory: HomeAssistantActivationInventory,
) -> None:
    print("Home Assistant theme activations")
    print(f"Root: {inventory.root}")
    print(f"Ledger: {inventory.ledger}")
    if not inventory.statuses:
        print("Activations: none")
        return
    print("Activations:")
    for status in inventory.statuses:
        identity = status.record.identity if status.record is not None else "invalid-ledger"
        target = (
            f" target={status.record.target_path}" if status.record is not None else ""
        )
        print(f"  {identity:40s} {status.state}{target}")
        print(f"    {status.message}")


def _run_themes(
    args: argparse.Namespace,
    *,
    configuration_paths: ConfigurationPaths | None = None,
    environ: Mapping[str, str] | None = None,
) -> int:
    _reject_theme_connection_options(args)
    paths = configuration_paths or resolve_configuration_paths(environ=environ)
    root = (
        args.theme_root.expanduser().absolute()
        if args.theme_root is not None
        else paths.theme_dir
    )

    if args.themes_action == "list":
        inventory = discover_theme_inventory(root)
        if args.json:
            print(json.dumps(inventory.as_dict(), indent=2, sort_keys=True))
        else:
            _print_theme_inventory(inventory)
        return 1 if inventory.issues else 0

    if args.themes_action == "validate":
        package = validate_theme_package(args.source)
        payload = {"valid": True, "package": package.summary.as_dict()}
        if args.json:
            print(json.dumps(payload, indent=2, sort_keys=True))
        else:
            print("Theme package is valid but not activated.")
            _print_theme_package(package.summary)
        return 0

    if args.themes_action == "install":
        installed = install_theme_package(
            args.source,
            root,
            replace=args.replace,
            home_assistant_code_trust=(
                HOME_ASSISTANT_CODE_TRUST_TOKEN
                if args.trust_home_assistant_code
                else None
            ),
        )
        payload = {
            "installed": True,
            "activated": False,
            "package": installed.as_dict(),
        }
        if args.json:
            print(json.dumps(payload, indent=2, sort_keys=True))
        else:
            print("Theme package installed and discoverable but not activated.")
            _print_theme_package(installed)
        return 0

    if args.themes_action == "remove":
        removed = remove_theme_package(
            root,
            args.interface,
            args.identifier,
            confirmation=args.confirm,
        )
        if args.json:
            print(json.dumps(removed.as_dict(), indent=2, sort_keys=True))
        else:
            print(f"Removed managed theme: {removed.identity}")
        return 0

    if args.themes_action == "activate":
        activated = activate_home_assistant_theme(
            root,
            args.identifier,
            args.target_directory,
            confirmed_sha256=args.confirm_sha256,
            home_assistant_code_trust=(
                HOME_ASSISTANT_CODE_TRUST_TOKEN
                if args.trust_home_assistant_code
                else None
            ),
        )
        payload = {"activated": True, "activation": activated.as_dict()}
        if args.json:
            print(json.dumps(payload, indent=2, sort_keys=True))
        else:
            print(f"Activated managed Home Assistant theme: {activated.identity}")
            print(f"Target: {activated.target_path}")
            print(f"Resource URL: {activated.resource_url}")
            print("Register or update that Lovelace resource manually in Home Assistant.")
        return 0

    if args.themes_action == "deactivate":
        deactivated = deactivate_home_assistant_theme(
            root,
            args.identifier,
            args.target_directory,
            confirmation=args.confirm,
        )
        payload = {"deactivated": True, "activation": deactivated.as_dict()}
        if args.json:
            print(json.dumps(payload, indent=2, sort_keys=True))
        else:
            print(f"Deactivated managed Home Assistant theme: {deactivated.identity}")
            print(f"Removed target: {deactivated.target_path}")
            print("Remove the Lovelace resource manually if it is no longer needed.")
        return 0

    if args.themes_action == "activations":
        activation_inventory = home_assistant_activation_inventory(root)
        if args.json:
            print(json.dumps(activation_inventory.as_dict(), indent=2, sort_keys=True))
        else:
            _print_home_assistant_activation_inventory(activation_inventory)
        return 0 if activation_inventory.valid else 1

    raise ValueError(f"Unsupported themes action: {args.themes_action!r}")


def _run_discovery(args: argparse.Namespace) -> int:
    if (
        args.port is not None
        or args.host is not None
        or args.profile is not None
        or args.connection_preference is not None
    ):
        raise ValueError("Connection selectors are not used with discover.")
    if args.udp_port is not None or args.bind_address or args.bind_port:
        raise ValueError("Use discover --network CIDR instead of connection options.")

    found = False
    if not args.network_only:
        for device in discover_scanners(model=args.model):
            found = True
            model = device.model or "unknown"
            print(f"USB      {device.path} -> {device.resolved_path}  {model}")

    if args.network_only and args.model not in {None, "SDS200"}:
        raise ValueError("Network discovery is only supported for the SDS200")

    if not args.usb_only and args.model in {None, "SDS200"}:
        scanners = discover_network_scanners(
            args.network,
            timeout=args.timeout,
            workers=args.workers,
            max_hosts=args.max_hosts,
        )
        for scanner in scanners:
            found = True
            print(
                f"NETWORK  {scanner.endpoint}  {scanner.model}  "
                f"{scanner.latency_ms:.1f} ms"
            )

    if not found:
        print("No matching supported SDS-series scanner found.")
        return 1
    return 0


def _run_browser_device_server_setup(args: argparse.Namespace) -> int:
    from .browser_device_server import (
        BrowserDeviceServerError,
        load_browser_device_server_configuration,
    )
    from .browser_device_server_setup import prepare_browser_device_server

    try:
        if args.browser_server_action == "create":
            prepare_browser_device_server(
                args.directory, native_origin=args.native_origin, native_only=args.native_only,
                ingress_origin=args.ingress_origin, admin_user_ids=tuple(args.admin_user_id),
            )
            print("Experimental empty authority and server configuration created.")
        else:
            load_browser_device_server_configuration(args.server_config)
        print("Offline server checks passed; no devices were enrolled or state reset.")
        print("Server readiness and TLS trust are not confirmed. "
              "No service, listener, password or trust store was created or changed.")
        return 0
    except BrowserDeviceServerError as error:
        print(f"error: {error}", file=sys.stderr)
        return 78


def _run_browser_device_lifecycle(args: argparse.Namespace) -> int:
    from .browser_device_maintenance import maintain_browser_registration
    from .browser_device_service import create_browser_service, inspect_browser_service
    from .exceptions import ConfigurationError

    try:
        if args.action == "browser-device-service":
            if args.browser_service_action == "create":
                create_browser_service(
                    args.directory, directory=args.browser_directory, bundle=args.bundle,
                    profile=args.profile, public_key=args.public_key, browser=args.browser,
                )
                print("Experimental service files prepared in the new private review directory.")
            else:
                inspect_browser_service(args.directory)
                print("Experimental service files are valid offline; not proof of login/readiness.")
            print("No service was installed, enabled or started; no browser state was changed.")
        else:
            maintain_browser_registration(
                args.directory, bundle=args.bundle, profile=args.profile,
                public_key=args.public_key,
                previous_python=args.previous_python, backup=args.backup,
                replacement_bundle=getattr(args, "replacement_bundle", None),
            )
            print("Experimental registration " + (
                "updated." if args.browser_maintenance_action == "update" else "retired locally."
            ))
            print("Private review backup retained. Browser state, credentials and trust preserved. "
                  "No service started, state resumed or server credential revoked.")
        return 0
    except ConfigurationError as error:
        print(f"error: {error}", file=sys.stderr)
        return 78


def main(
    argv: list[str] | None = None,
    *,
    configuration_paths: ConfigurationPaths | None = None,
    environ: Mapping[str, str] | None = None,
) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser(suppress_configuration_defaults=True)
    enable_tab_completion(parser)
    args = parser.parse_args(arguments)

    # This explicit offline tool must not load scanner defaults or open a
    # configured log file, especially during a read-only authority check.
    if args.action == "browser-device-server":
        return _run_browser_device_server_setup(args)
    if args.action in {"browser-device-service", "browser-device-maintenance"}:
        return _run_browser_device_lifecycle(args)
    if args.action == "service-config":
        from .service_configuration_cli import run_service_configuration_command

        return run_service_configuration_command(args)
    if args.action == "favorites" and args.favorites_action == "preview-transfer":
        # This command reads only its explicit archive and copied tree.
        return _run_favorites_transfer_preview(args)

    try:
        _apply_cli_configuration(
            args,
            paths=configuration_paths,
            environ=environ,
        )
    except (SDS200Error, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    try:
        configure_logging(
            args.verbose,
            level_name=args.log_level,
            log_file=args.log_file,
        )
    except OSError as exc:
        print(f"error: could not configure logging: {exc}", file=sys.stderr)
        return 2

    if args.action == "tui":
        try:
            return _run_tui_with_logging(
                args,
                configuration_paths=configuration_paths,
                environ=environ,
            )
        except (SDS200Error, OSError, ValueError) as exc:
            if args.managed_display:
                return _managed_display_runtime_failure(exc)
            print(f"error: {exc}", file=sys.stderr)
            return 2
        except Exception as exc:
            if args.managed_display:
                return _managed_display_runtime_failure(exc)
            raise

    logger.info("sdsctl starting version=%s action=%s", __version__, args.action)

    try:
        if args.action == "completion":
            print(completion_script(args.shell))
            return 0

        if args.action == "profile":
            return _manage_profile(args, ProfileStore(args.config))

        if args.action == "scanner-display-profile":
            from .scanner_display_profile_cli import run_display_profile_command

            return run_display_profile_command(args)

        if args.action == "discover":
            return _run_discovery(args)

        if args.action == "audio-devices":
            return _run_audio_devices()

        if args.action == "daemon-remote-preflight":
            return _run_daemon_remote_preflight(args)

        if args.action == "display-client-preflight":
            return _run_display_client_preflight_with_status(
                args,
                configuration_paths=configuration_paths,
                environ=environ,
            )

        if args.action == "display-client-service":
            print(managed_display_service_template(), end="")
            return 0

        if args.action == "browser-kiosk-service":
            from importlib.resources import files

            print(files("sds200.service_assets").joinpath("sdsctl-browser-kiosk.service")
                  .read_text(encoding="utf-8"), end="")
            return 0

        if args.action == "browser-device-profile":
            from .browser_device_profile import (
                BrowserProfileError,
                create_browser_profile,
                inspect_browser_profile,
            )

            try:
                if args.browser_profile_action == "create":
                    result = create_browser_profile(
                        args.directory, enrollment_file=args.enrollment_file, ca_file=args.ca_file,
                        origin=args.origin, device_id=args.device_id,
                        extension_id=args.extension_id,
                    )
                    print("Experimental native profile created; source files were preserved.")
                else:
                    result = inspect_browser_profile(args.directory)
                print(f"Offline profile checks passed. Local recovery mode: {result.mode.value}.")
                print("This does not prove server authentication or browser readiness. "
                      "No extension, trust store or service was installed or started.")
                return 0
            except BrowserProfileError as error:
                print(f"error: {error}", file=sys.stderr)
                return 78

        if args.action == "browser-device-bundle":
            from .browser_device_bundle import (
                BrowserBundleError,
                browser_extension_identity,
                create_browser_bundle,
            )

            try:
                if args.browser_bundle_action == "create":
                    key = create_browser_bundle(args.directory, profile=args.profile,
                                                public_key=args.public_key)
                    print("Experimental review bundle created; selected profile was not changed.")
                else:
                    key = browser_extension_identity(args.public_key)
                print(f"Extension ID: {key.extension_id}")
                print(f"Public key SHA-256: {key.public_key_sha256}")
                print("No browser registration, saved-state initialization or login occurred. "
                      "This is not a production installer or proof of trusted distribution.")
                return 0
            except BrowserBundleError as error:
                print(f"error: {error}", file=sys.stderr)
                return 78

        if args.action == "browser-device-register":
            from .browser_device_registration import (
                BrowserRegistrationError,
                register_browser_directory,
            )

            try:
                registered = register_browser_directory(
                    args.directory, bundle=args.bundle, profile=args.profile,
                    public_key=args.public_key,
                )
                print("Experimental host registered only in the new dedicated browser directory.")
                print(f"First-run extension page: {registered.setup_url}")
                print("No extension was loaded, browser state initialized, login attempted, "
                      "or browser/service started. Do not use a personal browser profile.")
                return 0
            except BrowserRegistrationError as error:
                print(f"error: {error}", file=sys.stderr)
                return 78

        if args.action == "browser-device-start":
            from .browser_device_startup import (
                BrowserStartupError,
                check_browser_startup,
                run_browser_startup,
            )

            try:
                if args.check:
                    check_browser_startup(args.directory, browser=args.browser, bundle=args.bundle,
                                          profile=args.profile, public_key=args.public_key)
                    print("Experimental registration is valid offline. No browser was started "
                          "or state reset. Server login and browser trust are not confirmed.")
                    return 0
                return run_browser_startup(
                    args.directory, browser=args.browser, bundle=args.bundle,
                    profile=args.profile, public_key=args.public_key, setup=args.setup,
                )
            except BrowserStartupError as error:
                print(f"error: {error}", file=sys.stderr)
                return 78

        if args.action == "browser-kiosk":
            from .browser_kiosk import kiosk_preflight, run_browser_kiosk
            from .exceptions import ConfigurationError

            try:
                if args.automatic_audio and args.role != "display":
                    raise ValueError("Automatic audio is available only to a display kiosk.")
                if args.preflight_only:
                    if args.automatic_audio:
                        raise ValueError("Automatic audio applies only when launching a kiosk.")
                    kiosk_preflight(args.origin, args.ca_file, args.role)
                    print(
                        f"{args.role.capitalize()} login/TLS preflight passed; "
                        "verify browser trust separately."
                    )
                    return 0
                if args.browser is None or args.profile_directory is None:
                    raise ValueError("Kiosk launch requires --browser and --profile-directory.")
                return run_browser_kiosk(
                    args.origin,
                    args.browser,
                    args.profile_directory,
                    args.ca_file,
                    args.role,
                    args.automatic_audio,
                )
            except (ConfigurationError, ValueError):
                print("Kiosk setup requires attention; check HTTPS trust, paths and desktop.",
                      file=sys.stderr)
                return 78
            except (ConnectionError, OSError):
                print("Kiosk unavailable; check connectivity and local files.", file=sys.stderr)
                return 75

        if args.action == "daemon":
            return _run_daemon(
                args,
                configuration_paths=configuration_paths,
                environ=environ,
            )

        if args.action == "daemon-client":
            return _run_daemon_client(
                args,
                configuration_paths=configuration_paths,
                environ=environ,
            )

        if args.action == "web":
            return _run_web(
                args,
                configuration_paths=configuration_paths,
                environ=environ,
            )

        if args.action == "favorites":
            if args.favorites_action == "import-profile":
                from .favorites_profile_import import import_favorites_copied_tree_profile
                from .favorites_profile_store import FavoritesProfileCompatibility

                profile = import_favorites_copied_tree_profile(
                    args.copied_tree.expanduser(),
                    args.favorites_profile_directory.expanduser(),
                    name=args.name,
                    compatibility=FavoritesProfileCompatibility(args.compatibility),
                )
                print(
                    f"Imported {profile.name} ({profile.compatibility.value.upper()}) "
                    f"at revision {profile.revision} with {profile.document_count} HPD file(s)."
                )
                return 0
            return _run_favorites_editor(
                args,
                configuration_paths=configuration_paths,
                environ=environ,
            )

        if args.action == "asterisk-moh":
            return _run_asterisk_moh(args)

        if args.action == "audio":
            return _run_audio(args)

        if args.action == "remote-audio":
            return _run_remote_audio(
                args,
                configuration_paths=configuration_paths,
                environ=environ,
            )

        if args.action == "recordings":
            return _run_recordings(args)

        if args.action == "themes":
            return _run_themes(
                args,
                configuration_paths=configuration_paths,
                environ=environ,
            )

        scanner_info_palette = None
        if args.action == "scanner-info":
            theme_runtime, _ = _selected_terminal_theme(
                args.theme,
                configuration_paths=configuration_paths,
                environ=environ,
            )
            scanner_info_palette = palette_for_name(
                args.theme,
                registry=theme_runtime.registry,
            )

        with selected_radio(args) as radio:
            if args.action == "info":
                print(f"Endpoint: {radio.endpoint}")
                print(f"Model:    {radio.get_model()}")
                print(f"Firmware: {radio.get_firmware()}")
                print(f"Volume:   {radio.get_volume()}")
                print(f"Squelch:  {radio.get_squelch()}")
                return 0

            if args.action == "battery":
                model = radio.get_model()
                capabilities = radio.capabilities
                assert capabilities is not None
                if capabilities.battery_level:
                    level = radio.get_battery_level()
                    value = f"{level:g}" if level is not None else "unavailable"
                    print(f"Model:   {model}")
                    print(f"Battery: {value}")
                    print("Source:  GSI Property")
                    return 0

                status = radio.get_charge_status()
                print(f"Model:       {model}")
                print(f"Status:      {status.status}")
                print(f"Capacity:    {status.capacity_percent}%")
                print(f"Voltage:     {status.voltage_mv} mV")
                print(f"Current:     {status.current_ma} mA")
                print(f"Temperature: {status.temperature_c:.2f} C")
                return 0

            if args.action == "capabilities":
                model = radio.get_model()
                capabilities = radio.capabilities
                assert capabilities is not None
                print(f"Model:              {model}")
                print(f"Validation:         {capabilities.validation_status}")
                print(f"Endpoint:           {radio.endpoint}")
                print(f"Serial control:     {'yes' if capabilities.serial_control else 'no'}")
                print(f"Network control:    {'yes' if capabilities.network_control else 'no'}")
                print(f"Scanner info:       {'yes' if capabilities.scanner_info else 'no'}")
                print(f"PSI updates:        {'yes' if capabilities.scanner_info_push else 'no'}")
                print(f"Navigation control: {'yes' if capabilities.navigation_control else 'no'}")
                print(f"Battery level:      {'optional' if capabilities.battery_level else 'no'}")
                print(f"Charge status:      {'yes' if capabilities.charge_status else 'no'}")
                print(f"Maximum volume:     {capabilities.maximum_volume}")
                print(f"Maximum squelch:    {capabilities.maximum_squelch}")
                return 0

            if args.action == "hold":
                radio.hold(args.target, args.first, args.second, timeout=args.timeout)
                print("OK")
                return 0

            if args.action == "hold-state":
                radio.hold_state(
                    args.scope,
                    args.state == "on",
                    timeout=args.timeout,
                )
                print(f"{args.scope.capitalize()} hold: {args.state}")
                return 0

            if args.action == "volume":
                radio.set_volume(args.level, timeout=args.timeout)
                confirmed = radio.get_volume(timeout=args.timeout)
                if confirmed != args.level:
                    raise CommandRejectedError(
                        "Scanner volume did not match the requested level."
                    )
                print(f"Volume: {confirmed}")
                return 0

            if args.action == "squelch":
                radio.set_squelch(args.level, timeout=args.timeout)
                confirmed = radio.get_squelch(timeout=args.timeout)
                if confirmed != args.level:
                    raise CommandRejectedError(
                        "Scanner squelch did not match the requested level."
                    )
                print(f"Squelch: {confirmed}")
                return 0

            if args.action == "next":
                radio.next(
                    args.target,
                    args.first,
                    args.second,
                    count=args.count,
                    timeout=args.timeout,
                )
                print("OK")
                return 0

            if args.action == "previous":
                radio.previous(
                    args.target,
                    args.first,
                    args.second,
                    count=args.count,
                    timeout=args.timeout,
                )
                print("OK")
                return 0

            if args.action == "health":
                return _run_health(radio, args)

            if args.action == "events":
                return _run_events(radio, args)

            if args.action == "scanner-info":
                info = radio.get_scanner_info()
                assert scanner_info_palette is not None
                RichCliRenderer(
                    palette=scanner_info_palette,
                    color=args.color,
                ).print_scanner_info(info, connected=radio.connected)
                return 0

            if args.action == "monitor":
                terminal = TerminalMonitor(clear=not args.no_clear)
                radio.on_state(lambda state: terminal.render(state, radio.endpoint))
                with radio.scanner_info_push(args.interval):
                    radio.wait()
                return 0

            if args.action == "raw":
                radio.on_packet(lambda packet: print(packet.raw, flush=True))
                radio.wait()
                return 0

            if args.action == "command":
                response = radio.command(args.value, timeout=args.timeout)
                if isinstance(response, StatusResponse):
                    print(f"display_form={response.display_form}")
                    for number, line in enumerate(response.lines, start=1):
                        print(f"{number:02d}: {line.text!r} mode={line.mode!r}")
                elif hasattr(response, "packet"):
                    print(response)
                else:
                    print(getattr(response, "raw", response))
                return 0

    except (SDS200Error, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    finally:
        logger.info("sdsctl stopped action=%s", args.action)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
