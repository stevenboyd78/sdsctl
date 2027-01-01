from __future__ import annotations

import os
import re
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from math import isfinite
from pathlib import Path
from types import MappingProxyType
from typing import Literal, TypeAlias

from .daemon_waterfall_protocol import DAEMON_WATERFALL_DEFAULT_MAX_RECORD_BYTES
from .exceptions import ConfigurationError
from .logging_config import LOG_LEVEL_NAMES
from .pcmu_protocol import PCMU_STREAM_DEFAULT_MAX_FRAME_BYTES, PCMU_STREAM_HEADER_BYTES
from .recording_paths import RecordingPathPolicy
from .reliability import ReconnectPolicy
from .web_server import (
    WEB_DASHBOARD_DEFAULT_ACCESS_LOG,
    WEB_DASHBOARD_DEFAULT_PORT,
    normalize_web_dashboard_port,
)

APPLICATION_CONFIG_FILENAME = "config.toml"
APPLICATION_CONFIGURATION_VERSION = 1
DEFAULT_TUI_AUDIO_BUFFER_MS = 250
DEFAULT_TUI_AUDIO_HISTORY_LIMIT = 100
CONFIG_DIRECTORY_NAME = "sdsctl"
CONNECTION_PROFILE_FILENAME = "profiles.toml"
DAEMON_DESTINATION_CONFIG_FILENAME = "daemon-destinations.toml"
DAEMON_MQTT_CONFIG_FILENAME = "daemon-mqtt.toml"
DAEMON_REMOTE_CONFIG_FILENAME = "daemon-remote.toml"
DAEMON_REMOTE_CLIENT_PROFILES_FILENAME = "daemon-remote-clients.toml"
DAEMON_API_DEFAULT_CLIENT_TIMEOUT = 5.0
DAEMON_API_DEFAULT_SHUTDOWN_TIMEOUT = 5.0
DAEMON_RECORDING_DIRECTORY_NAME = "recordings"
FAVORITES_EXTERNAL_PROVENANCE_FILENAME = "favorites-external-provenance.json"
THEME_DIRECTORY_NAME = "themes"
DEFAULT_SYSTEM_CONFIG_DIR = Path("/etc/sdsctl")
DEFAULT_TUI_PSI_AUTO_RECOVER = True
DEFAULT_TUI_PSI_RECOVER_AFTER = 10.0
DEFAULT_TUI_PSI_RECOVERY_COOLDOWN = 60.0
LEGACY_CONFIG_DIRECTORY_NAME = "sds200"
REMOTE_AUDIO_PROFILE_FILENAME = "remote-audio-profiles.toml"

ConfigurationSource: TypeAlias = Literal[
    "default",
    "system",
    "user",
    "environment",
    "command-line",
]
FileConfigurationSource: TypeAlias = Literal["system", "user"]
ColorMode: TypeAlias = Literal["auto", "always", "never"]
ThemeName: TypeAlias = str
TuiStartupView: TypeAlias = Literal["dashboard", "mimic"]

CONFIGURATION_SOURCE_PRECEDENCE: tuple[ConfigurationSource, ...] = (
    "default",
    "system",
    "user",
    "environment",
    "command-line",
)
APPLICATION_CONFIGURATION_FIELDS: tuple[str, ...] = (
    "max_xml_retries",
    "reconnect_attempts",
    "reconnect_initial_delay",
    "reconnect_multiplier",
    "reconnect_max_delay",
    "health_history_limit",
    "color",
    "theme",
    "log_level",
    "log_file",
    "tui_startup_view",
    "tui_interval_ms",
    "tui_stale_after",
    "tui_psi_auto_recover",
    "tui_psi_recover_after",
    "tui_psi_recovery_cooldown",
    "web_loopback_port",
    "web_loopback_access_log",
    "web_loopback_daemon_timeout",
    "web_loopback_daemon_max_response_bytes",
    "web_loopback_daemon_max_event_bytes",
    "web_loopback_daemon_pcmu_max_endpoint_bytes",
    "web_loopback_daemon_pcmu_max_frame_bytes",
    "asterisk_moh_rtsp_timeout",
    "asterisk_moh_keepalive_interval",
    "asterisk_moh_buffer_seconds",
    "asterisk_moh_stop_timeout",
    "tui_audio_buffer_ms",
    "tui_audio_history_limit",
    "web_loopback_daemon_waterfall_max_record_bytes",
    "web_loopback_daemon_recording_file_max_content_bytes",
    "tui_audio_metadata",
    "tui_audio_template",
)
ENVIRONMENT_CONFIGURATION_VARIABLES: tuple[tuple[str, str], ...] = (
    ("max_xml_retries", "SDSCTL_MAX_XML_RETRIES"),
    ("reconnect_attempts", "SDSCTL_RECONNECT_ATTEMPTS"),
    ("reconnect_initial_delay", "SDSCTL_RECONNECT_INITIAL_DELAY"),
    ("reconnect_multiplier", "SDSCTL_RECONNECT_MULTIPLIER"),
    ("reconnect_max_delay", "SDSCTL_RECONNECT_MAX_DELAY"),
    ("health_history_limit", "SDSCTL_HEALTH_HISTORY_LIMIT"),
    ("color", "SDSCTL_COLOR"),
    ("theme", "SDSCTL_THEME"),
    ("log_level", "SDSCTL_LOG_LEVEL"),
    ("log_file", "SDSCTL_LOG_FILE"),
)
_COLOR_MODES: tuple[ColorMode, ...] = ("auto", "always", "never")
_TUI_STARTUP_VIEWS: tuple[TuiStartupView, ...] = ("dashboard", "mimic")
_THEME_NAME_PATTERN = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")


@dataclass(frozen=True, slots=True)
class ConfigurationPaths:
    """Deterministic application, state, cache, and legacy configuration paths."""

    system_config_dir: Path
    user_config_dir: Path
    user_state_dir: Path
    user_cache_dir: Path
    legacy_user_config_dir: Path

    @property
    def system_config_file(self) -> Path:
        return self.system_config_dir / APPLICATION_CONFIG_FILENAME

    @property
    def user_config_file(self) -> Path:
        return self.user_config_dir / APPLICATION_CONFIG_FILENAME

    @property
    def daemon_destination_config_file(self) -> Path:
        return self.user_config_dir / DAEMON_DESTINATION_CONFIG_FILENAME

    @property
    def daemon_mqtt_config_file(self) -> Path:
        return self.user_config_dir / DAEMON_MQTT_CONFIG_FILENAME

    @property
    def daemon_remote_config_file(self) -> Path:
        """Return the optional remote daemon-listener configuration path."""

        return self.user_config_dir / DAEMON_REMOTE_CONFIG_FILENAME

    @property
    def daemon_remote_client_profiles_file(self) -> Path:
        """Return the optional named remote daemon-client profile path."""

        return self.user_config_dir / DAEMON_REMOTE_CLIENT_PROFILES_FILENAME

    @property
    def daemon_recording_dir(self) -> Path:
        return self.user_state_dir / DAEMON_RECORDING_DIRECTORY_NAME

    @property
    def favorites_external_provenance_file(self) -> Path:
        """Return the deterministic external Favorites provenance state file."""

        return self.user_state_dir / FAVORITES_EXTERNAL_PROVENANCE_FILENAME

    @property
    def theme_dir(self) -> Path:
        """Return the managed third-party theme package root."""

        return self.user_config_dir / THEME_DIRECTORY_NAME

    @property
    def legacy_connection_profiles_file(self) -> Path:
        return self.legacy_user_config_dir / CONNECTION_PROFILE_FILENAME

    @property
    def legacy_remote_audio_profiles_file(self) -> Path:
        return self.legacy_user_config_dir / REMOTE_AUDIO_PROFILE_FILENAME


@dataclass(frozen=True, slots=True)
class LegacyConfigurationDiscovery:
    """Read-only discovery result for known legacy configuration locations."""

    root: Path
    root_exists: bool
    connection_profiles: Path
    connection_profiles_exists: bool
    remote_audio_profiles: Path
    remote_audio_profiles_exists: bool

    @property
    def found(self) -> bool:
        return (
            self.root_exists
            or self.connection_profiles_exists
            or self.remote_audio_profiles_exists
        )


@dataclass(frozen=True, slots=True)
class ApplicationConfiguration:
    """Validated renderer-neutral operational configuration values."""

    max_xml_retries: int = 2
    reconnect_attempts: int = 0
    reconnect_initial_delay: float = 1.0
    reconnect_multiplier: float = 2.0
    reconnect_max_delay: float = 30.0
    health_history_limit: int = 100
    color: ColorMode = "auto"
    theme: ThemeName = "dark"
    log_level: str | None = None
    log_file: Path | None = None
    tui_startup_view: TuiStartupView = "dashboard"
    tui_interval_ms: int = 500
    tui_stale_after: float = 3.0
    tui_psi_auto_recover: bool = DEFAULT_TUI_PSI_AUTO_RECOVER
    tui_psi_recover_after: float = DEFAULT_TUI_PSI_RECOVER_AFTER
    tui_psi_recovery_cooldown: float = DEFAULT_TUI_PSI_RECOVERY_COOLDOWN
    web_loopback_port: int = WEB_DASHBOARD_DEFAULT_PORT
    web_loopback_access_log: bool = WEB_DASHBOARD_DEFAULT_ACCESS_LOG
    web_loopback_daemon_timeout: float | None = None
    web_loopback_daemon_max_response_bytes: int | None = None
    web_loopback_daemon_max_event_bytes: int | None = None
    web_loopback_daemon_pcmu_max_endpoint_bytes: int | None = None
    web_loopback_daemon_pcmu_max_frame_bytes: int | None = None
    asterisk_moh_rtsp_timeout: float = 2.0
    asterisk_moh_keepalive_interval: float = 15.0
    asterisk_moh_buffer_seconds: float = 1.0
    asterisk_moh_stop_timeout: float = 1.0
    tui_audio_buffer_ms: int = DEFAULT_TUI_AUDIO_BUFFER_MS
    tui_audio_history_limit: int = DEFAULT_TUI_AUDIO_HISTORY_LIMIT
    web_loopback_daemon_waterfall_max_record_bytes: int | None = None
    web_loopback_daemon_recording_file_max_content_bytes: int | None = None
    tui_audio_metadata: bool = False
    tui_audio_template: str | None = None

    def __post_init__(self) -> None:
        _require_integer(
            self.max_xml_retries,
            label="Maximum XML retries",
            minimum=0,
        )
        _require_integer(
            self.reconnect_attempts,
            label="Reconnect attempts",
            minimum=0,
        )
        _require_integer(
            self.health_history_limit,
            label="Health history limit",
            minimum=1,
        )

        initial_delay = _require_number(
            self.reconnect_initial_delay,
            label="Reconnect initial delay",
            minimum=0.0,
            minimum_inclusive=False,
        )
        multiplier = _require_number(
            self.reconnect_multiplier,
            label="Reconnect multiplier",
            minimum=1.0,
        )
        max_delay = _require_number(
            self.reconnect_max_delay,
            label="Reconnect maximum delay",
            minimum=0.0,
            minimum_inclusive=False,
        )
        if max_delay < initial_delay:
            raise ValueError(
                "Reconnect maximum delay must be at least the initial delay."
            )

        object.__setattr__(self, "reconnect_initial_delay", initial_delay)
        object.__setattr__(self, "reconnect_multiplier", multiplier)
        object.__setattr__(self, "reconnect_max_delay", max_delay)

        if not isinstance(self.color, str):
            raise TypeError("Color mode must be a string.")
        normalized_color = self.color.strip().lower()
        if normalized_color not in _COLOR_MODES:
            choices = ", ".join(_COLOR_MODES)
            raise ValueError(f"Color mode must be one of: {choices}.")
        object.__setattr__(self, "color", normalized_color)

        if not isinstance(self.theme, str):
            raise TypeError("Theme name must be a string.")
        normalized_theme = self.theme.strip().lower()
        if _THEME_NAME_PATTERN.fullmatch(normalized_theme) is None:
            raise ValueError(
                "Theme name must be a lowercase kebab-case identifier."
            )
        object.__setattr__(self, "theme", normalized_theme)

        if self.log_level is not None:
            if not isinstance(self.log_level, str):
                raise TypeError("Log level must be a string or None.")
            normalized_level = self.log_level.strip().upper()
            if normalized_level not in LOG_LEVEL_NAMES:
                choices = ", ".join(LOG_LEVEL_NAMES)
                raise ValueError(f"Log level must be one of: {choices}.")
            object.__setattr__(self, "log_level", normalized_level)

        if self.log_file is not None:
            if not isinstance(self.log_file, (str, Path)):
                raise TypeError("Log file must be a path or None.")
            if isinstance(self.log_file, str) and not self.log_file.strip():
                raise ValueError("Log file path must not be empty.")
            object.__setattr__(self, "log_file", Path(self.log_file))

        if not isinstance(self.tui_startup_view, str):
            raise TypeError("TUI startup view must be a string.")
        normalized_startup_view = self.tui_startup_view.strip().lower()
        if normalized_startup_view not in _TUI_STARTUP_VIEWS:
            choices = ", ".join(_TUI_STARTUP_VIEWS)
            raise ValueError(f"TUI startup view must be one of: {choices}.")
        object.__setattr__(self, "tui_startup_view", normalized_startup_view)

        _require_integer(self.tui_interval_ms, label="TUI PSI interval", minimum=1)
        stale_after = _require_number(
            self.tui_stale_after,
            label="TUI stale threshold",
            minimum=0.0,
            minimum_inclusive=False,
        )
        object.__setattr__(self, "tui_stale_after", stale_after)
        if not isinstance(self.tui_psi_auto_recover, bool):
            raise TypeError("TUI PSI auto-recovery must be boolean.")
        recover_after = _require_number(
            self.tui_psi_recover_after,
            label="TUI PSI recovery threshold",
            minimum=0.0,
            minimum_inclusive=False,
        )
        recovery_cooldown = _require_number(
            self.tui_psi_recovery_cooldown,
            label="TUI PSI recovery cooldown",
            minimum=0.0,
        )
        object.__setattr__(self, "tui_psi_recover_after", recover_after)
        object.__setattr__(self, "tui_psi_recovery_cooldown", recovery_cooldown)

        normalize_web_dashboard_port(self.web_loopback_port)
        if type(self.web_loopback_access_log) is not bool:
            raise TypeError("Web dashboard access-log setting must be boolean.")
        if self.web_loopback_daemon_timeout is not None:
            timeout = _require_number(
                self.web_loopback_daemon_timeout,
                label="Web loopback daemon timeout",
                minimum=0.0,
                minimum_inclusive=False,
            )
            object.__setattr__(self, "web_loopback_daemon_timeout", timeout)
        if self.web_loopback_daemon_max_response_bytes is not None:
            _require_integer(
                self.web_loopback_daemon_max_response_bytes,
                label="Web loopback daemon response byte limit",
                minimum=1,
            )
        if self.web_loopback_daemon_max_event_bytes is not None:
            _require_integer(
                self.web_loopback_daemon_max_event_bytes,
                label="Web loopback daemon event byte limit",
                minimum=1,
            )
        if self.web_loopback_daemon_pcmu_max_endpoint_bytes is not None:
            _require_integer(
                self.web_loopback_daemon_pcmu_max_endpoint_bytes,
                label="Web loopback daemon PCMU endpoint byte limit",
                minimum=1,
            )
        frame_limit = self.web_loopback_daemon_pcmu_max_frame_bytes
        if frame_limit is not None:
            _require_integer(
                frame_limit,
                label="Web loopback daemon PCMU frame byte limit",
                minimum=PCMU_STREAM_HEADER_BYTES,
            )
            if frame_limit > PCMU_STREAM_DEFAULT_MAX_FRAME_BYTES:
                raise ValueError(
                    "Web loopback daemon PCMU frame byte limit must not exceed the browser "
                    f"stream limit of {PCMU_STREAM_DEFAULT_MAX_FRAME_BYTES}."
                )
        waterfall_limit = self.web_loopback_daemon_waterfall_max_record_bytes
        if waterfall_limit is not None:
            _require_integer(
                waterfall_limit,
                label="Web loopback daemon Waterfall record byte limit",
                minimum=1,
            )
            if waterfall_limit > DAEMON_WATERFALL_DEFAULT_MAX_RECORD_BYTES:
                raise ValueError(
                    "--daemon-waterfall-max-record-bytes must not exceed the browser "
                    f"stream limit of {DAEMON_WATERFALL_DEFAULT_MAX_RECORD_BYTES}."
                )
        recording_file_limit = self.web_loopback_daemon_recording_file_max_content_bytes
        if recording_file_limit is not None:
            _require_integer(
                recording_file_limit,
                label="Web loopback daemon recording-file content byte limit",
                minimum=1,
            )

        for field, label in (
            ("asterisk_moh_rtsp_timeout", "Asterisk MOH RTSP timeout"),
            ("asterisk_moh_keepalive_interval", "Asterisk MOH keepalive interval"),
            ("asterisk_moh_buffer_seconds", "Asterisk MOH buffer duration"),
            ("asterisk_moh_stop_timeout", "Asterisk MOH shutdown timeout"),
        ):
            value = _require_number(
                getattr(self, field),
                label=label,
                minimum=0,
                minimum_inclusive=False,
            )
            object.__setattr__(self, field, value)

        _require_integer(self.tui_audio_buffer_ms, label="TUI audio buffer", minimum=1)
        _require_integer(self.tui_audio_history_limit, label="TUI audio history limit", minimum=1)
        if not isinstance(self.tui_audio_metadata, bool):
            raise TypeError("TUI audio metadata setting must be boolean.")
        if self.tui_audio_template is not None:
            if not isinstance(self.tui_audio_template, str):
                raise TypeError("TUI audio filename template must be a string.")
            RecordingPathPolicy(template=self.tui_audio_template)

    @property
    def reconnect_policy(self) -> ReconnectPolicy:
        return ReconnectPolicy(
            initial_delay=self.reconnect_initial_delay,
            multiplier=self.reconnect_multiplier,
            max_delay=self.reconnect_max_delay,
            max_attempts=self.reconnect_attempts or None,
        )


@dataclass(frozen=True, slots=True)
class DaemonPsiConfiguration:
    """Saved timing and automatic recovery settings for the scanner owner."""

    interval_ms: int = 500
    timeout_seconds: float = 3.0
    auto_recover: bool = True
    recover_after_seconds: float = 10.0
    recovery_cooldown_seconds: float = 60.0

    def __post_init__(self) -> None:
        _require_integer(self.interval_ms, label="psi.interval_ms", minimum=1)
        _require_number(
            self.timeout_seconds,
            label="psi.timeout_seconds",
            minimum=0,
            minimum_inclusive=False,
        )
        if not isinstance(self.auto_recover, bool):
            raise TypeError("psi.auto_recover must be a boolean.")
        _require_number(
            self.recover_after_seconds,
            label="psi.recover_after_seconds",
            minimum=0,
            minimum_inclusive=False,
        )
        _require_number(
            self.recovery_cooldown_seconds,
            label="psi.recovery_cooldown_seconds",
            minimum=0,
        )


@dataclass(frozen=True, slots=True)
class DaemonAudioTimingConfiguration:
    """Saved RTSP timing for the daemon's network audio transport."""

    rtsp_timeout_seconds: float = 5.0
    keepalive_interval_seconds: float = 15.0

    def __post_init__(self) -> None:
        _require_number(
            self.rtsp_timeout_seconds,
            label="audio.rtsp_timeout_seconds",
            minimum=0,
            minimum_inclusive=False,
        )
        _require_number(
            self.keepalive_interval_seconds,
            label="audio.keepalive_interval_seconds",
            minimum=0,
            minimum_inclusive=False,
        )


@dataclass(frozen=True, slots=True)
class DaemonApiTimingConfiguration:
    """Saved idle client and worker shutdown limits for the daemon API."""

    client_timeout_seconds: float = DAEMON_API_DEFAULT_CLIENT_TIMEOUT
    shutdown_timeout_seconds: float = DAEMON_API_DEFAULT_SHUTDOWN_TIMEOUT

    def __post_init__(self) -> None:
        _require_number(
            self.client_timeout_seconds,
            label="api.client_timeout_seconds",
            minimum=0,
            minimum_inclusive=False,
        )
        _require_number(
            self.shutdown_timeout_seconds,
            label="api.shutdown_timeout_seconds",
            minimum=0,
            minimum_inclusive=False,
        )


@dataclass(frozen=True, slots=True)
class DaemonRuntimeConfiguration:
    """Timing preferences read from the daemon's explicitly selected file."""

    psi: DaemonPsiConfiguration = dataclass_field(default_factory=DaemonPsiConfiguration)
    audio: DaemonAudioTimingConfiguration = dataclass_field(
        default_factory=DaemonAudioTimingConfiguration
    )
    api: DaemonApiTimingConfiguration = dataclass_field(
        default_factory=DaemonApiTimingConfiguration
    )


@dataclass(frozen=True, slots=True)
class ConfigurationOrigin:
    """Provenance for one resolved configuration value."""

    source: ConfigurationSource
    location: str | None = None

    def __post_init__(self) -> None:
        if self.source not in CONFIGURATION_SOURCE_PRECEDENCE:
            raise ValueError(f"Unsupported configuration source: {self.source!r}")


@dataclass(frozen=True, slots=True)
class ConfigurationLayer:
    """One typed configuration overlay from a single precedence source."""

    source: ConfigurationSource
    values: Mapping[str, object]
    location: str | None = None

    def __post_init__(self) -> None:
        if self.source == "default":
            raise ValueError(
                "Built-in defaults are supplied by ApplicationConfiguration."
            )
        if self.source not in CONFIGURATION_SOURCE_PRECEDENCE:
            raise ValueError(f"Unsupported configuration source: {self.source!r}")
        copied = dict(self.values)
        if any(not isinstance(field, str) for field in copied):
            raise TypeError("Configuration layer field names must be strings.")
        object.__setattr__(
            self,
            "values",
            MappingProxyType(copied),
        )


@dataclass(frozen=True, slots=True)
class ResolvedApplicationConfiguration:
    """Validated values plus immutable per-field provenance."""

    configuration: ApplicationConfiguration
    origins: Mapping[str, ConfigurationOrigin]

    def __post_init__(self) -> None:
        copied = dict(self.origins)
        expected = set(APPLICATION_CONFIGURATION_FIELDS)
        actual = set(copied)
        if actual != expected:
            missing = sorted(expected - actual)
            unexpected = sorted(actual - expected)
            raise ValueError(
                "Configuration provenance fields do not match the application "
                f"configuration; missing={missing!r}, unexpected={unexpected!r}."
            )
        object.__setattr__(self, "origins", MappingProxyType(copied))

    def origin_for(self, field: str) -> ConfigurationOrigin:
        try:
            return self.origins[field]
        except KeyError as exc:
            raise KeyError(f"Unknown application configuration field: {field}") from exc

    def source_for(self, field: str) -> ConfigurationSource:
        return self.origin_for(field).source


def load_daemon_runtime_configuration(path: Path | None) -> DaemonRuntimeConfiguration:
    """Load version 1 of an explicitly selected daemon runtime document."""

    if path is None:
        return DaemonRuntimeConfiguration()

    try:
        with path.open("rb") as stream:
            document = tomllib.load(stream)
    except (OSError, ValueError) as error:
        raise ConfigurationError(
            f"Could not read daemon runtime configuration {path}: {error}"
        ) from error

    section_fields = {
        "psi": DaemonPsiConfiguration.__dataclass_fields__,
        "audio": DaemonAudioTimingConfiguration.__dataclass_fields__,
        "api": DaemonApiTimingConfiguration.__dataclass_fields__,
    }
    unexpected = sorted(document.keys() - {"version", *section_fields})
    if unexpected:
        raise ConfigurationError(
            f"Daemon runtime configuration {path} has unsupported fields: {unexpected!r}."
        )
    version = document.get("version")
    if type(version) is not int or version != 1:
        raise ConfigurationError(f"Daemon runtime configuration {path} version must be 1.")

    for section, fields in section_fields.items():
        table = document.setdefault(section, {})
        if not isinstance(table, dict):
            raise ConfigurationError(
                f"Daemon runtime configuration {path} {section} must be a table."
            )
        unexpected = sorted(table.keys() - fields.keys())
        if unexpected:
            raise ConfigurationError(
                f"Daemon runtime configuration {path} has unsupported {section} fields: "
                f"{unexpected!r}."
            )
    try:
        return DaemonRuntimeConfiguration(
            psi=DaemonPsiConfiguration(**document["psi"]),
            audio=DaemonAudioTimingConfiguration(**document["audio"]),
            api=DaemonApiTimingConfiguration(**document["api"]),
        )
    except (TypeError, ValueError, OverflowError) as error:
        raise ConfigurationError(f"Invalid daemon runtime configuration {path}: {error}") from error


def resolve_configuration_paths(
    *,
    environ: Mapping[str, str] | None = None,
    home: str | Path | None = None,
    system_config_dir: str | Path = DEFAULT_SYSTEM_CONFIG_DIR,
) -> ConfigurationPaths:
    """Resolve paths without reading, creating, or modifying filesystem entries."""

    source = os.environ if environ is None else environ
    home_path = _require_absolute(
        Path.home() if home is None else Path(home),
        label="Home directory",
    )
    resolved_system_dir = _require_absolute(
        Path(system_config_dir),
        label="System configuration directory",
    )

    config_home = _xdg_home(
        source,
        variable="XDG_CONFIG_HOME",
        fallback=home_path / ".config",
    )
    state_home = _xdg_home(
        source,
        variable="XDG_STATE_HOME",
        fallback=home_path / ".local" / "state",
    )
    cache_home = _xdg_home(
        source,
        variable="XDG_CACHE_HOME",
        fallback=home_path / ".cache",
    )

    return ConfigurationPaths(
        system_config_dir=resolved_system_dir,
        user_config_dir=config_home / CONFIG_DIRECTORY_NAME,
        user_state_dir=state_home / CONFIG_DIRECTORY_NAME,
        user_cache_dir=cache_home / CONFIG_DIRECTORY_NAME,
        legacy_user_config_dir=config_home / LEGACY_CONFIG_DIRECTORY_NAME,
    )


def discover_legacy_configuration(
    paths: ConfigurationPaths | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    home: str | Path | None = None,
) -> LegacyConfigurationDiscovery:
    """Detect known legacy paths without creating, moving, or rewriting them."""

    resolved = paths or resolve_configuration_paths(
        environ=environ,
        home=home,
    )
    connection_profiles = resolved.legacy_connection_profiles_file
    remote_audio_profiles = resolved.legacy_remote_audio_profiles_file

    return LegacyConfigurationDiscovery(
        root=resolved.legacy_user_config_dir,
        root_exists=resolved.legacy_user_config_dir.exists(),
        connection_profiles=connection_profiles,
        connection_profiles_exists=connection_profiles.exists(),
        remote_audio_profiles=remote_audio_profiles,
        remote_audio_profiles_exists=remote_audio_profiles.exists(),
    )


def resolve_application_configuration(
    layers: Sequence[ConfigurationLayer] = (),
    *,
    defaults: ApplicationConfiguration | None = None,
) -> ResolvedApplicationConfiguration:
    """Resolve ordered layers using fixed documented precedence."""

    configuration = defaults or ApplicationConfiguration()
    origins: dict[str, ConfigurationOrigin] = {
        field: ConfigurationOrigin("default")
        for field in APPLICATION_CONFIGURATION_FIELDS
    }
    previous_index = 0
    seen_sources: set[ConfigurationSource] = set()

    for layer in layers:
        source_index = CONFIGURATION_SOURCE_PRECEDENCE.index(layer.source)
        if layer.source in seen_sources:
            raise ConfigurationError(
                f"Configuration source {layer.source!r} was supplied more than once."
            )
        if source_index <= previous_index:
            raise ConfigurationError(
                "Configuration layers must follow precedence order: "
                + ", ".join(CONFIGURATION_SOURCE_PRECEDENCE)
                + "."
            )
        seen_sources.add(layer.source)
        previous_index = source_index

        unknown = sorted(
            field
            for field in layer.values
            if field not in APPLICATION_CONFIGURATION_FIELDS
        )
        if unknown:
            location = f" at {layer.location}" if layer.location else ""
            names = ", ".join(repr(field) for field in unknown)
            raise ConfigurationError(
                f"{layer.source} configuration{location} contains unsupported "
                f"field(s): {names}."
            )

        values = {
            field: getattr(configuration, field)
            for field in APPLICATION_CONFIGURATION_FIELDS
        }
        values.update(layer.values)

        try:
            configuration = ApplicationConfiguration(**values)
        except (TypeError, ValueError) as exc:
            location = f" at {layer.location}" if layer.location else ""
            raise ConfigurationError(
                f"Invalid {layer.source} configuration{location}: {exc}"
            ) from exc

        origin = ConfigurationOrigin(layer.source, layer.location)
        for field in layer.values:
            origins[field] = origin

    return ResolvedApplicationConfiguration(configuration, origins)



def load_configuration_file(
    path: str | Path,
    *,
    source: FileConfigurationSource,
) -> ConfigurationLayer | None:
    """Load one optional versioned application configuration document."""

    if source not in {"system", "user"}:
        raise ValueError(f"Unsupported file configuration source: {source!r}")

    config_path = Path(path)
    if not config_path.exists():
        return None

    try:
        document = tomllib.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigurationError(
            f"Could not read {source} configuration file {config_path}: {exc}"
        ) from exc

    unexpected_top_level = sorted(
        str(field)
        for field in document
        if field not in {"version", "application"}
    )
    if unexpected_top_level:
        fields = ", ".join(repr(field) for field in unexpected_top_level)
        raise ConfigurationError(
            f"{source.capitalize()} configuration file {config_path} has "
            f"unsupported top-level field(s): {fields}."
        )

    version = document.get("version")
    if (
        isinstance(version, bool)
        or not isinstance(version, int)
        or version != APPLICATION_CONFIGURATION_VERSION
    ):
        raise ConfigurationError(
            f"{source.capitalize()} configuration file {config_path} version "
            f"must be {APPLICATION_CONFIGURATION_VERSION}; found {version!r}."
        )

    raw_application = document.get("application", {})
    if not isinstance(raw_application, Mapping):
        raise ConfigurationError(
            f"{source.capitalize()} configuration file {config_path} must "
            "contain an [application] table."
        )

    return ConfigurationLayer(
        source,
        dict(raw_application),
        str(config_path),
    )


def load_environment_configuration(
    environ: Mapping[str, str] | None = None,
) -> ConfigurationLayer | None:
    """Load only explicitly present supported SDSCTL environment overrides."""

    source = os.environ if environ is None else environ
    values: dict[str, object] = {}

    for field, variable in ENVIRONMENT_CONFIGURATION_VARIABLES:
        if variable not in source:
            continue
        values[field] = _parse_environment_value(
            field,
            variable,
            source[variable],
        )

    if not values:
        return None
    return ConfigurationLayer("environment", values, "environment")


def load_application_configuration(
    *,
    paths: ConfigurationPaths | None = None,
    environ: Mapping[str, str] | None = None,
    command_line_values: Mapping[str, object] | None = None,
    defaults: ApplicationConfiguration | None = None,
) -> ResolvedApplicationConfiguration:
    """Load and resolve defaults, files, environment, and explicit CLI values."""

    environment = os.environ if environ is None else environ
    resolved_paths = paths or resolve_configuration_paths(environ=environment)
    layers: list[ConfigurationLayer] = []

    file_sources: tuple[tuple[FileConfigurationSource, Path], ...] = (
        ("system", resolved_paths.system_config_file),
        ("user", resolved_paths.user_config_file),
    )
    for source, path in file_sources:
        layer = load_configuration_file(path, source=source)
        if layer is not None:
            layers.append(layer)

    environment_layer = load_environment_configuration(environment)
    if environment_layer is not None:
        layers.append(environment_layer)

    if command_line_values:
        layers.append(
            ConfigurationLayer(
                "command-line",
                command_line_values,
                "command line",
            )
        )

    return resolve_application_configuration(
        layers,
        defaults=defaults,
    )


def _parse_environment_value(
    field: str,
    variable: str,
    raw_value: str,
) -> object:
    integer_fields = {
        "max_xml_retries",
        "reconnect_attempts",
        "health_history_limit",
    }
    number_fields = {
        "reconnect_initial_delay",
        "reconnect_multiplier",
        "reconnect_max_delay",
    }

    if field in integer_fields:
        try:
            return int(raw_value.strip(), 10)
        except ValueError:
            raise ConfigurationError(
                f"Invalid environment configuration in {variable}: "
                "expected an integer."
            ) from None

    if field in number_fields:
        try:
            return float(raw_value.strip())
        except ValueError:
            raise ConfigurationError(
                f"Invalid environment configuration in {variable}: "
                "expected a number."
            ) from None

    if field == "log_file":
        if not raw_value.strip():
            raise ConfigurationError(
                f"Invalid environment configuration in {variable}: "
                "path must not be empty."
            )
        return Path(raw_value)

    if field in {"color", "theme", "log_level"}:
        return raw_value

    raise AssertionError(f"Unsupported environment configuration field: {field}")

def _xdg_home(
    environ: Mapping[str, str],
    *,
    variable: str,
    fallback: Path,
) -> Path:
    value = environ.get(variable)
    if not value:
        return fallback
    return _require_absolute(Path(value), label=variable)


def _require_absolute(path: Path, *, label: str) -> Path:
    if not path.is_absolute():
        raise ValueError(f"{label} must be an absolute path: {path}")
    return path


def _require_integer(value: object, *, label: str, minimum: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{label} must be an integer.")
    if value < minimum:
        raise ValueError(f"{label} must be at least {minimum}.")


def _require_number(
    value: object,
    *,
    label: str,
    minimum: float,
    minimum_inclusive: bool = True,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{label} must be a number.")
    try:
        normalized = float(value)
    except OverflowError as exc:
        raise ValueError(f"{label} must be finite.") from exc
    if not isfinite(normalized):
        raise ValueError(f"{label} must be finite.")
    invalid = (
        normalized < minimum
        if minimum_inclusive
        else normalized <= minimum
    )
    if invalid:
        comparison = "at least" if minimum_inclusive else "greater than"
        raise ValueError(f"{label} must be {comparison} {minimum:g}.")
    return normalized
