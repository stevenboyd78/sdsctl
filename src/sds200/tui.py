from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Mapping
from contextlib import AbstractContextManager, suppress
from dataclasses import dataclass, replace
from datetime import datetime
from math import isfinite
from threading import Event, Thread, current_thread
from time import monotonic
from typing import ClassVar, Protocol

from rich.text import Text
from textual.app import App, ComposeResult, SystemCommand
from textual.binding import Binding, BindingType
from textual.containers import VerticalScroll
from textual.events import Resize
from textual.screen import Screen
from textual.timer import Timer
from textual.widgets import Footer, Static

from . import __version__
from .application_metadata import reported_application_version
from .audio_session import (
    AudioRecordingSession,
    AudioSessionSnapshot,
    AudioSessionStatus,
)
from .commands import NavigationTarget
from .configuration import TuiStartupView
from .presentation import ScannerPresentation, present_radio_state
from .rich_cli import rich_style
from .scanner import capabilities_for_model
from .scanner_display_reader import DisplayFrameReader, DisplayFrameSource
from .scanner_display_supplemental_reader import SupplementalFrameReader, SupplementalFrameSource
from .scanner_display_tui import MimicScreen, safe_terminal_text
from .state import RadioStateSnapshot, ScannerScreenKind
from .theme import (
    DEFAULT_DARK_THEME,
    DEFAULT_LIGHT_THEME,
    PresentationThemeRoles,
    ThemePalette,
    ThemeRole,
    theme_roles_for,
)
from .transport import TransportDiagnostic
from .tui_audio import SavedPlaybackStatus, TuiAudioSession
from .tui_clock import ScannerTuiHeader, local_timestamp
from .tui_controls import (
    ControlRequest,
    ControlWorker,
    HoldScope,
    channel_navigation,
)
from .tui_details import ScannerDetailsScreen, scanner_details
from .tui_logging import (
    TUI_LOG_VISIBLE_LINES,
    TUI_SHORT_LOG_DRAWER_VISIBLE_LINES,
    TUI_SHORT_LOG_VISIBLE_LINES,
    TuiLogBuffer,
)
from .tui_themes import built_in_tui_theme_stylesheets
from .tui_waterfall import TuiWaterfallClientFactory, WaterfallScreen

Unsubscribe = Callable[[], None]
Clock = Callable[[], float]
WallClock = Callable[[], datetime]
TerminalFailureSubscribe = Callable[
    [Callable[[BaseException], None]],
    Unsubscribe,
]
logger = logging.getLogger(__name__)
AUTO_PSI_RECOVERY_LABEL = "Recover stale PSI"
TUI_WATERFALL_AUTO_SWITCH_DELAY = 0.75
TUI_WATERFALL_AUTO_RETURN_DELAY = 1.25


def _local_now() -> datetime:
    return datetime.now().astimezone()


KEY_HELP_TEXT = """Keyboard controls
Q        Quit
T        Toggle dark/light theme
C        Reconnect scanner
R        Start / stop audio recording
A        Toggle live scanner playback
L        Show or hide saved recordings
G        Show or hide operational logs
X        Open read-only scanner details
↑ / ↓    Select a saved recording
Enter    Play the selected recording
Space    Pause / resume saved playback
Esc      Stop saved playback and close the library
H        Hold current channel
S / D    Hold current system / department
I        Hold current site
N / P    Next / previous channel
+ / -    Raise / lower volume
] / [    Raise / lower squelch
^p       Command Palette
?        Show or hide this help
"""


NO_AUDIO_KEY_HELP_TEXT = """Keyboard controls
Q        Quit
T        Toggle dark/light theme
C        Reconnect scanner
G        Show or hide operational logs
X        Open read-only scanner details
H        Hold current channel
S / D    Hold current system / department
I        Hold current site
N / P    Next / previous channel
+ / -    Raise / lower volume
] / [    Raise / lower squelch
^p       Command Palette
?        Show or hide this help
"""


COMPACT_FOOTER_TEXT = (
    "Q Quit | A Audio | R Record | C Reconnect | G Logs | ? Keys"
)
NO_AUDIO_COMPACT_FOOTER_TEXT = "Q Quit | C Reconnect | G Logs | ? Keys"


class ScannerTuiRadio(Protocol):
    """Radio operations required by the live Textual adapter."""

    @property
    def connected(self) -> bool: ...

    def reconnect(self) -> None: ...

    def hold(
        self,
        target: NavigationTarget | str,
        first: str | int | None = None,
        second: str | int | None = None,
        *,
        timeout: float = 2.0,
    ) -> None: ...

    def hold_state(
        self,
        scope: str,
        held: bool,
        *,
        timeout: float = 4.0,
    ) -> None: ...

    def next(
        self,
        target: NavigationTarget | str,
        first: str | int | None = None,
        second: str | int | None = None,
        *,
        count: int = 1,
        timeout: float = 2.0,
    ) -> None: ...

    def previous(
        self,
        target: NavigationTarget | str,
        first: str | int | None = None,
        second: str | int | None = None,
        *,
        count: int = 1,
        timeout: float = 2.0,
    ) -> None: ...

    def set_volume(self, level: int, *, timeout: float = 2.0) -> None: ...

    def set_squelch(self, level: int, *, timeout: float = 2.0) -> None: ...

    def on_state(
        self,
        callback: Callable[[RadioStateSnapshot], None],
    ) -> Unsubscribe: ...

    def on_connection(self, callback: Callable[[bool], None]) -> Unsubscribe: ...

    def on_diagnostic(
        self,
        callback: Callable[[TransportDiagnostic], None],
    ) -> Unsubscribe: ...

    def radio_state_push(
        self,
        interval_ms: int = 500,
        *,
        timeout: float = 3.0,
    ) -> AbstractContextManager[RadioStateSnapshot]: ...


@dataclass(frozen=True, slots=True)
class ScannerIdentity:
    """Stable scanner identity displayed by the Textual shell."""

    endpoint: str
    model: str
    firmware: str
    connection_target: str | None = None


def _titled_panel(
    title: str,
    *,
    widget_id: str,
    content: str = "",
) -> Static:
    """Build one consistently configured titled TUI panel."""

    widget = Static(
        content,
        id=widget_id,
        classes="panel",
        markup=False,
    )
    widget.border_title = title
    return widget


class _DaemonConnectionPanel(Static):
    """Reformat the daemon row after its actual content width changes."""

    def __init__(self, refresh_connection: Callable[[], None]) -> None:
        super().__init__(id="connection", classes="panel", markup=False)
        self.border_title = "Connection"
        self._refresh_connection = refresh_connection
        self._content_width = 0

    def on_resize(self) -> None:
        width = self.content_region.width
        if width != self._content_width:
            self._content_width = width
            self._refresh_connection()


_SHARED_TUI_STYLESHEET = """
    #body {
        height: 1fr;
        padding: 1;
    }

    .panel {
        height: auto;
        min-height: 3;
        margin-bottom: 1;
        padding: 0 1;
    }

    #compact-footer {
        display: none;
        dock: bottom;
        height: 1;
        padding: 0 1;
        content-align: center middle;
    }

    Screen.-short #footer {
        display: none;
    }

    Screen.-short #compact-footer {
        display: block;
    }

    #status {
        min-height: 11;
    }

    #logs {
        min-height: 5;
    }

    Screen.-wide.-connection-target #connection {
        min-height: 6;
    }

    Screen.-wide.-tall #connection {
        min-height: 6;
    }

    Screen.-wide.-tall.-connection-target #connection {
        min-height: 7;
    }

    Screen.-wide.-tall #state {
        min-height: 8;
    }

    Screen.hide-logs #logs {
        display: none;
    }

    #audio {
        min-height: 10;
    }

    #keys {
        display: none;
        min-height: 9;
    }

    Screen.show-keys #keys {
        display: block;
    }

    Screen.-compact #body {
        padding: 0;
    }

    Screen.-compact .panel {
        min-height: 1;
        margin-bottom: 0;
        padding: 0 1;
        border: none;
    }

    Screen.-compact #status {
        min-height: 7;
    }

    Screen.-compact #audio {
        min-height: 1;
    }

    Screen.-compact #logs {
        min-height: 1;
    }

    Screen.-short #body {
        padding: 0;
    }

    Screen.-short .panel {
        min-height: 1;
        margin-bottom: 0;
        padding: 0 1;
    }

    Screen.-compact.-short .panel,
    Screen.-standard.-short .panel,
    Screen.-wide.-short .panel {
        border: none;
    }

    Screen.-short #status {
        min-height: 1;
    }

    Screen.-short #audio {
        min-height: 1;
    }

    Screen.-short #logs {
        min-height: 1;
        max-height: 5;
        overflow-x: hidden;
        overflow-y: hidden;
        text-wrap: nowrap;
        text-overflow: ellipsis;
    }

    Screen.-short #identity {
        text-wrap: nowrap;
        text-overflow: ellipsis;
    }

    Screen.-split.-short #body,
    Screen.-wide #body {
        layout: grid;
        grid-size: 2;
        grid-columns: 1fr 1fr;
        grid-rows: auto;
        grid-gutter: 0 1;
    }

    Screen.-split.-short #keys,
    Screen.-wide #keys {
        column-span: 2;
    }

    Screen.-split.-short #logs,
    Screen.-wide #logs {
        column-span: 2;
    }

    Screen.-wide.-tall #audio {
        row-span: 2;
    }

    Screen.-pi-dashboard #system,
    Screen.-pi-dashboard #audio,
    Screen.-pi-dashboard #logs,
    Screen.-pi-dashboard #identity {
        column-span: 2;
    }

    Screen.-pi-dashboard #system {
        text-wrap: nowrap;
        text-overflow: ellipsis;
    }

    Screen.-pi-dashboard #logs {
        height: 7;
        max-height: 7;
    }

    Screen.-pi-dashboard.show-logs #audio {
        display: none;
    }

    Screen.-split.-short.-no-audio #status {
        column-span: 2;
    }
    """


class ScannerTuiApp(App[None]):
    """Full-screen Textual interface for live SDS scanner state."""

    TITLE = f"sdsctl v{__version__}"
    CSS: ClassVar[str] = built_in_tui_theme_stylesheets() + _SHARED_TUI_STYLESHEET
    HORIZONTAL_BREAKPOINTS: list[tuple[int, str]] | None = [
        (0, "-compact"),
        (80, "-standard"),
        (100, "-split"),
        (120, "-wide"),
    ]
    VERTICAL_BREAKPOINTS: list[tuple[int, str]] | None = [
        (0, "-short"),
        (32, "-tall"),
    ]
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("q", "quit", "Quit"),
        Binding("t", "toggle_theme", "Theme"),
        Binding("m", "mimic", "Mimic-SDS", show=False),
        Binding("w", "waterfall", "Waterfall", show=False),
        Binding("x", "scanner_details", "Scanner details", show=False),
        Binding(
            "ctrl+p",
            "command_palette",
            "Command Palette",
            key_display="^p",
            priority=True,
        ),
        Binding("c", "reconnect", "Reconnect"),
        Binding("r", "toggle_audio_recording", "Record"),
        Binding("a", "toggle_audio_playback", "Live audio"),
        Binding("l", "toggle_recording_library", "Recordings"),
        Binding("g", "toggle_logs", "Logs"),
        Binding("up", "recording_library_up", "Previous recording", show=False),
        Binding("down", "recording_library_down", "Next recording", show=False),
        Binding("enter", "play_selected_recording", "Play recording", show=False),
        Binding(
            "space",
            "toggle_saved_playback_pause",
            "Pause recording",
            show=False,
        ),
        Binding(
            "escape",
            "close_recording_library",
            "Close recordings",
            show=False,
        ),
        Binding(
            "question_mark",
            "toggle_key_help",
            "Keys",
            key_display="?",
        ),
        Binding("h", "hold_channel", "Hold channel", show=False),
        Binding("s", "hold_system", "Hold system", show=False),
        Binding("d", "hold_department", "Hold department", show=False),
        Binding("i", "hold_site", "Hold site", show=False),
        Binding("n", "next_channel", "Next", show=False),
        Binding("p", "previous_channel", "Previous", show=False),
        Binding("plus", "volume_up", "Vol +", key_display="+", show=False),
        Binding("minus", "volume_down", "Vol -", key_display="-", show=False),
        Binding(
            "right_square_bracket",
            "squelch_up",
            "SQL +",
            key_display="]",
            show=False,
        ),
        Binding(
            "left_square_bracket",
            "squelch_down",
            "SQL -",
            key_display="[",
            show=False,
        ),
    ]

    def __init__(
        self,
        identity: ScannerIdentity,
        snapshot: RadioStateSnapshot,
        *,
        radio: ScannerTuiRadio | None = None,
        audio_session: AudioRecordingSession | TuiAudioSession | None = None,
        log_buffer: TuiLogBuffer | None = None,
        interval_ms: int = 500,
        stale_after: float = 3.0,
        psi_auto_recover: bool = True,
        psi_recover_after: float = 10.0,
        psi_recovery_cooldown: float = 60.0,
        connected: bool | None = True,
        palette: ThemePalette = DEFAULT_DARK_THEME,
        screen_class: str | None = None,
        managed_stylesheet: str | None = None,
        terminal_failure_subscribe: TerminalFailureSubscribe | None = None,
        display_source: DisplayFrameSource | None = None,
        supplemental_display_source: SupplementalFrameSource | None = None,
        front_panel_inventory: Mapping[str, object] | None = None,
        daemon_version_source: Callable[[], str | None] | None = None,
        daemon_link_since_source: Callable[[], float | None] | None = None,
        waterfall_client_factory: TuiWaterfallClientFactory | None = None,
        startup_view: TuiStartupView = "dashboard",
        clock: Clock = monotonic,
        now: WallClock = _local_now,
    ) -> None:
        if interval_ms <= 0:
            raise ValueError("PSI interval must be greater than zero")
        if stale_after <= 0:
            raise ValueError("Stale-state threshold must be greater than zero")
        if psi_recover_after <= 0:
            raise ValueError("PSI recovery threshold must be greater than zero")
        if psi_recovery_cooldown < 0:
            raise ValueError("PSI recovery cooldown must not be negative")
        if display_source is not None and supplemental_display_source is not None:
            raise ValueError("Choose one Mimic-SDS display source.")
        if startup_view not in {"dashboard", "mimic"}:
            raise ValueError("TUI startup view must be dashboard or mimic.")
        if (
            startup_view == "mimic"
            and display_source is None
            and supplemental_display_source is None
        ):
            raise ValueError(
                "The Mimic-SDS startup view requires a negotiated display source."
            )
        if daemon_version_source is not None and not callable(daemon_version_source):
            raise TypeError("Daemon version source must be a non-blocking callable or None.")
        if daemon_link_since_source is not None and not callable(
            daemon_link_since_source
        ):
            raise TypeError(
                "Daemon link source must be a non-blocking callable or None."
            )
        if waterfall_client_factory is not None and not callable(
            waterfall_client_factory
        ):
            raise TypeError("Waterfall client factory must be callable or None.")

        if managed_stylesheet is not None:
            object.__setattr__(
                self,
                "CSS",
                built_in_tui_theme_stylesheets()
                + managed_stylesheet.rstrip()
                + "\n"
                + _SHARED_TUI_STYLESHEET,
            )
        super().__init__()
        self._identity = identity
        self._snapshot = snapshot
        self._capabilities = capabilities_for_model(identity.model)
        self._radio = radio
        self._daemon_version_source = daemon_version_source
        self._daemon_link_since_source = daemon_link_since_source
        self._audio_session = audio_session
        self._tui_audio_session = (
            audio_session if isinstance(audio_session, TuiAudioSession) else None
        )
        if self._tui_audio_session is not None:
            self._tui_audio_session.update_radio_state(self._snapshot)
        self._audio_snapshot = audio_session.snapshot() if audio_session is not None else None
        self._audio_message = (
            "Waiting for connected live PSI before starting playback"
            if self._tui_audio_session is not None and self._tui_audio_session.live_playback_enabled
            else "Press A to start live playback"
            if self._tui_audio_session is not None
            else "Ready to record"
            if audio_session is not None
            else "Network audio requires an SDS200 --host connection"
        )
        self._audio_pending = False
        self._audio_autostart_scheduled = False
        self._received_live_psi = False
        self._audio_unsubscribe: Unsubscribe | None = None
        self._recording_library_visible = False
        self._recording_library_index = 0
        self._log_buffer = log_buffer or TuiLogBuffer()
        self._log_version = -1
        self._logs_visible = True
        self._interval_ms = interval_ms
        self._stale_after = stale_after
        self._psi_auto_recover = psi_auto_recover
        self._psi_recover_after = max(stale_after, psi_recover_after)
        self._psi_recovery_cooldown = psi_recovery_cooldown
        self._connected = connected
        self._palette = palette
        self._theme_screen_class = (
            "light"
            if screen_class is None and palette.name == DEFAULT_LIGHT_THEME.name
            else screen_class
        )
        self._applied_theme_screen_class: str | None = None
        self._terminal_failure_subscribe = terminal_failure_subscribe
        self._mimic_reader: DisplayFrameReader | SupplementalFrameReader | None = (
            SupplementalFrameReader(supplemental_display_source, clock=clock)
            if supplemental_display_source is not None
            else DisplayFrameReader(display_source, clock=clock)
            if display_source
            else None
        )
        self._mimic_screen: MimicScreen | None = None
        self._startup_view = startup_view
        self._front_panel_inventory = front_panel_inventory
        self._details_screen: ScannerDetailsScreen | None = None
        self._waterfall_client_factory = waterfall_client_factory
        self._waterfall_screen: WaterfallScreen | None = None
        self._waterfall_auto_active = False
        self._waterfall_auto_suppressed = False
        self._waterfall_auto_origin: str | None = None
        self._waterfall_auto_switch_timer: Timer | None = None
        self._waterfall_auto_return_timer: Timer | None = None
        self._details_current = connected is True
        self._mimic_style = "preferred"
        self._mimic_treatment = "strips"
        self._clock = clock
        self._now = now
        self._transition_values: dict[str, str] = {}
        self._transition_since: dict[str, str] = {}
        self._last_state_at = clock()
        self._degraded = False
        self._stale = False
        self._stale_since_at: float | None = None
        self._psi_recovery_in_progress = False
        self._psi_recovery_started_at: float | None = None
        self._last_psi_recovery_at: float | None = None
        self._psi_recovery_attempts = 0
        self._psi_recovery_successes = 0
        self._psi_recovery_failures = 0
        self._stream_mode = "INITIAL SNAPSHOT"
        self._status_message = "Initial scanner information loaded"
        self._control_message = "Ready"
        self._key_help_visible = False
        self._pi_dashboard_layout: bool | None = None
        self._unsubscribers: list[Unsubscribe] = []
        self._psi_stop = Event()
        self._shutdown_started = Event()
        self._poll_timers: list[Timer] = []
        self._psi_thread: Thread | None = None
        self._control_worker = ControlWorker(self._on_control_completed)
        self._audio_worker = ControlWorker(
            self._on_audio_completed,
            thread_name="sds200-tui-audio",
        )

    @property
    def palette(self) -> ThemePalette:
        """Return the active renderer-neutral palette."""

        return self._palette

    @property
    def stale(self) -> bool:
        """Return whether the most recent live state exceeded the age threshold."""

        return self._stale

    @property
    def live_thread_alive(self) -> bool:
        """Return whether the PSI lifecycle thread is currently running."""

        return self._psi_thread is not None and self._psi_thread.is_alive()

    @property
    def control_thread_alive(self) -> bool:
        """Return whether the serialized scanner-control worker is running."""

        return self._control_worker.alive

    @property
    def audio_thread_alive(self) -> bool:
        """Return whether the dedicated audio lifecycle worker is running."""

        return self._audio_worker.alive

    @property
    def audio_controls_available(self) -> bool:
        """Return whether this TUI has a usable network-audio service."""

        return self._audio_session is not None

    @property
    def waterfall_available(self) -> bool:
        """Return whether this daemon-backed TUI can open a waterfall lease."""

        return self._waterfall_client_factory is not None

    @property
    def key_help_visible(self) -> bool:
        """Return whether the in-app keyboard reference is visible."""

        return self._key_help_visible

    @property
    def logs_visible(self) -> bool:
        """Return whether the operational log panel is visible."""

        return self._logs_visible

    def compose(self) -> ComposeResult:
        yield ScannerTuiHeader(self._now)
        with VerticalScroll(id="body"):
            yield _titled_panel(
                "Keyboard Reference",
                widget_id="keys",
                content=(
                    (KEY_HELP_TEXT if self.audio_controls_available else NO_AUDIO_KEY_HELP_TEXT)
                    + ("M        Open Mimic-SDS (read-only)\n" if self._mimic_reader else "")
                    + (
                        "W        Open relative waterfall (read-only)\n"
                        if self.waterfall_available
                        else ""
                    )
                ),
            )
            if self._daemon_version_source is None:
                yield _titled_panel("Connection", widget_id="connection")
            else:
                yield _DaemonConnectionPanel(self._refresh_daemon_link)
            yield _titled_panel("Scanner", widget_id="identity")
            yield _titled_panel("System / Site", widget_id="system")
            yield _titled_panel("Channel", widget_id="channel")
            yield _titled_panel("Scanner State", widget_id="state")
            if self.audio_controls_available:
                yield _titled_panel("Network Audio", widget_id="audio")
            yield _titled_panel("Live PSI / Controls", widget_id="status")
            yield _titled_panel("Operational Logs", widget_id="logs")
        yield Footer(id="footer")
        yield Static(
            (
                COMPACT_FOOTER_TEXT
                if self.audio_controls_available
                else NO_AUDIO_COMPACT_FOOTER_TEXT
            ),
            id="compact-footer",
            markup=False,
        )

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Isolate read-only screens and hide unavailable audio commands."""

        del parameters
        if self._waterfall_screen is not None:
            return action in {"quit", "command_palette"}
        if self._details_screen is not None:
            return action in {"quit", "command_palette"}
        if action == "waterfall":
            return self.waterfall_available
        if action == "mimic":
            return self._mimic_reader is not None and self._mimic_screen is None
        if self._mimic_screen is not None:
            return action in {"quit", "command_palette"}
        return self.audio_controls_available or action not in {
            "toggle_audio_recording",
            "toggle_audio_playback",
            "toggle_recording_library",
            "recording_library_up",
            "recording_library_down",
            "play_selected_recording",
            "toggle_saved_playback_pause",
            "close_recording_library",
        }

    def on_mount(self) -> None:
        self._shutdown_started.clear()
        if self._identity.connection_target is not None:
            self.screen.add_class("-connection-target")
        else:
            self.screen.remove_class("-connection-target")
        if self.audio_controls_available:
            self.screen.remove_class("-no-audio")
        else:
            self.screen.add_class("-no-audio")
        self._apply_responsive_panel_layout()
        self._refresh_view()
        self._poll_timers.append(self.set_interval(0.25, self._poll_log_buffer))
        if self._daemon_link_since_source is not None:
            self._poll_timers.append(
                self.set_interval(1.0, self._refresh_daemon_link)
            )
        if self._terminal_failure_subscribe is not None:
            self._unsubscribers.append(
                self._terminal_failure_subscribe(
                    self._on_terminal_stream_failure
                )
            )
        if self._radio is not None:
            self._control_worker.start()
            check_interval = min(max(self._stale_after / 4, 0.1), 1.0)
            self._poll_timers.append(self.set_interval(check_interval, self.check_stale))
            self._start_live_updates()
        if self._audio_session is not None:
            self._audio_worker.start()
            self._audio_unsubscribe = self._audio_session.on_state(self._on_audio_state)
            self._poll_timers.append(self.set_interval(0.25, self._poll_audio_state))
            if self._tui_audio_session is not None:
                self._submit_audio(
                    ControlRequest(
                        "Start audio stream",
                        self._tui_audio_session.open_audio,
                    )
                )
        if self._startup_view == "mimic":
            self.call_after_refresh(self.action_mimic)
        self.call_after_refresh(self._reconcile_automatic_waterfall)

    def on_resize(self, event: Resize) -> None:
        """Refresh size-dependent summaries after terminal resizing."""

        del event
        if (
            self._mimic_screen is not None
            or self._details_screen is not None
            or self._waterfall_screen is not None
        ):
            return
        self.call_after_refresh(self._refresh_responsive_view)

    def on_unmount(self) -> None:
        self._shutdown_started.set()
        self._stop_automatic_waterfall_timer("switch")
        self._stop_automatic_waterfall_timer("return")
        if self._mimic_reader is not None:
            self._mimic_reader.close()
        for timer in self._poll_timers:
            timer.stop()
        self._poll_timers.clear()
        self.stop_audio()
        self.stop_live_updates()
        self.stop_controls()

    def get_system_commands(self, screen: Screen[None]) -> Iterable[SystemCommand]:
        if self._waterfall_screen is not None:
            waterfall = self._waterfall_screen
            yield SystemCommand(
                "Back to dashboard", "Close relative waterfall", waterfall.action_back
            )
            yield SystemCommand(
                "Pause waterfall", "Pause or resume local history", waterfall.action_pause
            )
            yield SystemCommand(
                "Clear waterfall", "Clear local history", waterfall.action_clear
            )
            yield SystemCommand("Quit", "Quit the TUI", self.action_quit)
            return
        if self._details_screen is not None:
            yield SystemCommand(
                "Back to dashboard", "Close scanner details", self._details_screen.action_back
            )
            yield SystemCommand("Quit", "Quit the TUI", self.action_quit)
            return
        if self._mimic_screen is not None:
            mimic = self._mimic_screen
            yield SystemCommand(
                "Mimic layout", "Cycle profile / Simple / Detail", mimic.action_layout
            )
            yield SystemCommand("Mimic LED", "Switch strips / border", mimic.action_led)
            yield SystemCommand("Mimic runtime", "Show runtime and key help", mimic.action_runtime)
            yield SystemCommand("Quit", "Quit the TUI", self.action_quit)
            return
        yield from super().get_system_commands(screen)
        yield SystemCommand(
            "Scanner details", "Read-only Favorites List, IDs, P25 status and battery (X)",
            self.action_scanner_details,
        )
        if self._mimic_reader is not None:
            yield SystemCommand(
                "Mimic-SDS", "Open the read-only scanner display (M)", self.action_mimic
            )
        if self.waterfall_available:
            yield SystemCommand(
                "Relative waterfall",
                "Open the read-only daemon waterfall (W)",
                self.action_waterfall,
            )

    def action_mimic(self) -> None:
        if (
            self._mimic_reader is None
            or self._mimic_screen is not None
            or self._details_screen is not None
            or self._waterfall_screen is not None
        ):
            return
        mimic = MimicScreen(
            self._mimic_reader,
            self._mimic_runtime,
            self._now,
            self._front_panel_inventory,
        )
        mimic.style, mimic.treatment = self._mimic_style, self._mimic_treatment
        self._mimic_screen = mimic
        self.push_screen(mimic, self._mimic_closed)

    def _scanner_details(self) -> Text:
        return scanner_details(
            self._snapshot, connected=self._connected, current=self._details_current,
            stale=self._stale, degraded=self._degraded,
        )

    def action_scanner_details(self) -> None:
        if (
            self._details_screen is not None
            or self._mimic_screen is not None
            or self._waterfall_screen is not None
        ):
            return
        details = ScannerDetailsScreen(
            self._scanner_details, screen_class=self._theme_screen_class
        )
        self._details_screen = details
        self.push_screen(details, self._details_closed)

    def action_waterfall(self) -> None:
        if (
            self._waterfall_client_factory is None
            or self._waterfall_screen is not None
            or self._mimic_screen is not None
            or self._details_screen is not None
        ):
            return
        self._open_waterfall(mimic=False, automatic=False)

    def _open_waterfall(self, *, mimic: bool, automatic: bool) -> None:
        factory = self._waterfall_client_factory
        if factory is None or self._waterfall_screen is not None:
            return
        waterfall = WaterfallScreen(
            factory,
            screen_class=self._theme_screen_class,
            mimic=mimic,
            on_manual_close=(
                self._manual_close_automatic_waterfall if automatic else None
            ),
        )
        self._waterfall_auto_active = automatic
        self._waterfall_auto_origin = (
            "mimic" if automatic and mimic else "dashboard" if automatic else None
        )
        self._waterfall_screen = waterfall
        self.push_screen(waterfall, self._waterfall_closed)

    def _reconcile_automatic_waterfall(self) -> None:
        if self._shutdown_started.is_set() or not self.waterfall_available:
            return
        is_waterfall = self._snapshot.screen_kind is ScannerScreenKind.WATERFALL
        if is_waterfall:
            self._stop_automatic_waterfall_timer("return")
            if (
                self._waterfall_auto_suppressed
                or self._waterfall_screen is not None
                or self._details_screen is not None
                or self._waterfall_auto_switch_timer is not None
            ):
                return
            self._waterfall_auto_switch_timer = self.set_timer(
                TUI_WATERFALL_AUTO_SWITCH_DELAY,
                self._activate_automatic_waterfall,
            )
            return

        self._waterfall_auto_suppressed = False
        self._stop_automatic_waterfall_timer("switch")
        if not self._waterfall_auto_active:
            return
        if self._waterfall_screen is None:
            self._waterfall_auto_active = False
            self._waterfall_auto_origin = None
            return
        if self._waterfall_auto_return_timer is None:
            self._waterfall_auto_return_timer = self.set_timer(
                TUI_WATERFALL_AUTO_RETURN_DELAY,
                self._deactivate_automatic_waterfall,
            )

    def _activate_automatic_waterfall(self) -> None:
        self._waterfall_auto_switch_timer = None
        if (
            self._shutdown_started.is_set()
            or self._snapshot.screen_kind is not ScannerScreenKind.WATERFALL
            or self._waterfall_auto_suppressed
            or self._waterfall_screen is not None
            or self._details_screen is not None
        ):
            return
        self._open_waterfall(
            mimic=self._mimic_screen is not None,
            automatic=True,
        )

    def _deactivate_automatic_waterfall(self) -> None:
        self._waterfall_auto_return_timer = None
        if self._snapshot.screen_kind is ScannerScreenKind.WATERFALL:
            return
        waterfall = self._waterfall_screen
        self._waterfall_auto_active = False
        self._waterfall_auto_origin = None
        if waterfall is not None:
            waterfall.dismiss()

    def _manual_close_automatic_waterfall(self) -> None:
        self._stop_automatic_waterfall_timer("return")
        self._waterfall_auto_active = False
        self._waterfall_auto_origin = None
        self._waterfall_auto_suppressed = (
            self._snapshot.screen_kind is ScannerScreenKind.WATERFALL
        )

    def _stop_automatic_waterfall_timer(self, timer: str) -> None:
        attribute = (
            "_waterfall_auto_switch_timer"
            if timer == "switch"
            else "_waterfall_auto_return_timer"
        )
        current = getattr(self, attribute)
        if current is not None:
            current.stop()
            setattr(self, attribute, None)

    def _waterfall_closed(self, result: None) -> None:
        del result
        self._waterfall_screen = None
        self._pi_dashboard_layout = None
        self._refresh_view()
        self._reconcile_automatic_waterfall()

    def _details_closed(self, result: None) -> None:
        del result
        self._details_screen = None
        self._pi_dashboard_layout = None
        self._refresh_view()
        self._reconcile_automatic_waterfall()

    def _mimic_closed(self, result: None) -> None:
        del result
        if self._mimic_screen is not None:
            self._mimic_style = self._mimic_screen.style
            self._mimic_treatment = self._mimic_screen.treatment
        self._mimic_screen = None
        self._pi_dashboard_layout = None
        self._refresh_view()
        self._reconcile_automatic_waterfall()

    def _mimic_runtime(self) -> Text:
        rows = [
            "Daemon / TUI runtime — separate from the scanner screen",
            f"Application: sdsctl v{__version__}",
            f"Local time: {local_timestamp(self._now)}",
            f"Endpoint: {self._identity.endpoint}",
            f"Target: {self._identity.connection_target or 'local daemon'}",
            f"Scanner: {self._identity.model} | Firmware: {self._identity.firmware}",
            f"Connected: {self._connected} | TUI state stale: {self._stale}",
            f"Stream: {self._stream_mode} | Status: {self._status_message}",
        ]
        if self._daemon_version_source is not None:
            rows.insert(2, f"Daemon: {self._daemon_version_text()}")
        if self._daemon_link_since_source is not None:
            rows.insert(
                3,
                f"Daemon event link for: {self._daemon_link_duration_text()}",
            )
        if self._audio_snapshot is not None:
            rows.append(f"Client audio/recording: {self._audio_snapshot.status.value}")
            rows.append(self._audio_message)
        rows.append("\nOperational logs — latest 20 lines, newest last")
        rows.extend(line[:512] for line in self._log_buffer.snapshot().lines[-20:])
        return Text(safe_terminal_text("\n".join(rows)))

    def _daemon_version_text(self) -> str:
        # The explicit source is an in-memory, lock-protected daemon snapshot
        # getter. Never fetch a hello/snapshot on the Textual rendering thread.
        source = self._daemon_version_source
        value = reported_application_version(source()) if source is not None else None
        return value or "Unavailable"

    def _daemon_link_duration_text(self) -> str:
        """Render elapsed time for this client's current daemon event link."""

        source = self._daemon_link_since_source
        if source is None:
            return "Unavailable"
        try:
            started_at = source()
            observed_at = self._clock()
        except Exception:
            return "Unavailable"
        if (
            isinstance(started_at, bool)
            or not isinstance(started_at, (int, float))
            or isinstance(observed_at, bool)
            or not isinstance(observed_at, (int, float))
        ):
            return "Unavailable"
        start = float(started_at)
        now = float(observed_at)
        if not isfinite(start) or not isfinite(now) or now < start:
            return "Unavailable"
        whole_seconds = int(now - start)
        if whole_seconds and now < start + whole_seconds:
            whole_seconds -= 1
        elif now >= start + (whole_seconds + 1):
            whole_seconds += 1
        days, remainder = divmod(whole_seconds, 86_400)
        hours, remainder = divmod(remainder, 3_600)
        minutes, seconds = divmod(remainder, 60)
        clock_text = f"{hours:02d}:{minutes:02d}:{seconds:02d}"
        return f"{days}d {clock_text}" if days else clock_text

    def action_toggle_theme(self) -> None:
        """Toggle between the built-in semantic light and dark palettes."""

        if self._palette.name == DEFAULT_DARK_THEME.name:
            self._palette = DEFAULT_LIGHT_THEME
            self._theme_screen_class = "light"
        else:
            self._palette = DEFAULT_DARK_THEME
            self._theme_screen_class = None
        self._refresh_view()

    def action_toggle_key_help(self) -> None:
        """Show or hide the full keyboard reference."""

        self._key_help_visible = not self._key_help_visible
        if self._key_help_visible:
            if not self._uses_wide_dashboard_layout():
                self._set_logs_visible(False)
            self.screen.add_class("show-keys")
            self._control_message = "Keyboard help shown"
        else:
            self.screen.remove_class("show-keys")
            self._control_message = "Keyboard help hidden"
        self._refresh_view()

    def action_toggle_logs(self) -> None:
        """Show or hide the bounded operational log panel."""

        show_logs = not self._logs_visible
        if show_logs:
            if not self._uses_wide_dashboard_layout():
                self._key_help_visible = False
                self.screen.remove_class("show-keys")
            self._set_logs_visible(True)
            self._control_message = "Operational logs shown"
        else:
            self._set_logs_visible(False)
            self._control_message = "Operational logs hidden"
        self._refresh_log_panel(force=True)
        self._refresh_view()

    def _set_logs_visible(self, visible: bool) -> None:
        self._logs_visible = visible
        if visible:
            self.screen.remove_class("hide-logs")
            self.screen.add_class("show-logs")
        else:
            self.screen.add_class("hide-logs")
            self.screen.remove_class("show-logs")

    def _refresh_responsive_view(self) -> None:
        if (
            not self._can_refresh_view()
            or self._mimic_screen is not None
            or self._details_screen is not None
            or self._waterfall_screen is not None
        ):
            return
        self._apply_responsive_panel_layout()
        self._refresh_view()

    def _uses_wide_dashboard_layout(self) -> bool:
        return self.screen.size.width >= 120 and not self._uses_short_layout()

    def _uses_pi_dashboard_layout(self) -> bool:
        return (
            self._uses_short_layout()
            and 100 <= self.screen.size.width < 120
            and self._snapshot.screen_kind
            not in {
                ScannerScreenKind.SEARCH,
                ScannerScreenKind.CLOSE_CALL,
                ScannerScreenKind.WEATHER,
                ScannerScreenKind.TONE_OUT,
            }
        )

    def _apply_responsive_panel_layout(self) -> None:
        use_pi_layout = self._uses_pi_dashboard_layout()
        # Keep the small-screen drawer rule when resizing from a wide display
        # where Keyboard Reference and Operational Logs may both be open.
        if self._key_help_visible and not self._uses_wide_dashboard_layout():
            self._set_logs_visible(False)
        if use_pi_layout:
            self.screen.add_class("-pi-dashboard")
        else:
            self.screen.remove_class("-pi-dashboard")
        if self._pi_dashboard_layout is use_pi_layout:
            return

        panel_ids = (
            (
                "keys",
                "connection",
                "channel",
                "system",
                "state",
                "status",
                "audio",
                "logs",
                "identity",
            )
            if use_pi_layout
            else (
                "keys",
                "connection",
                "identity",
                "system",
                "channel",
                "state",
                "audio",
                "status",
                "logs",
            )
        )
        body = self.query_one("#body", VerticalScroll)
        panels = [
            panel
            for panel_id in panel_ids
            if (panel := self.query_one_optional(f"#{panel_id}", Static)) is not None
        ]
        for previous, panel in zip(panels, panels[1:], strict=False):
            body.move_child(panel, after=previous)
        self._pi_dashboard_layout = use_pi_layout
        self._set_logs_visible(
            not use_pi_layout
            and (not self._key_help_visible or self._uses_wide_dashboard_layout())
        )

    def action_reconnect(self) -> None:
        """Restart the scanner transport and resume the active PSI stream."""
        radio = self._radio
        if radio is None:
            self._control_unavailable("No live scanner connection")
            return
        if self._identity.endpoint.startswith("replay://"):
            self._control_unavailable("Replay sessions cannot reconnect")
            return
        logger.info("manual scanner reconnect requested endpoint=%s", self._identity.endpoint)
        self._submit_control(
            ControlRequest("Reconnect scanner", radio.reconnect),
            requires_connection=False,
        )

    def action_toggle_audio_recording(self) -> None:
        """Start or stop the configured network-audio recording."""
        session = self._audio_session
        if session is None:
            self._control_unavailable(
                "Start the TUI with --audio-directory or --audio-output to enable recording"
            )
            return
        managed = self._tui_audio_session
        if managed is not None and not managed.recording_enabled:
            self._audio_message = (
                "Recording unavailable: configure --audio-directory or --audio-output"
            )
            self._refresh_view()
            return
        if self._audio_pending:
            self._audio_message = "Audio operation already queued"
            self._refresh_view()
            return

        snapshot = session.snapshot()
        if snapshot.active:
            self._submit_audio(ControlRequest("Stop recording", session.stop))
            return
        if snapshot.status is AudioSessionStatus.IDLE or (
            managed is not None
            and managed.repeatable
            and snapshot.status in {AudioSessionStatus.STOPPED, AudioSessionStatus.FAILED}
        ):
            self._submit_audio(ControlRequest("Start recording", session.start))
            return

        self._audio_message = "Explicit recording completed; use --audio-directory for another file"
        self._refresh_view()

    def action_toggle_audio_playback(self) -> None:
        """Enable or disable live local scanner playback."""
        session = self._tui_audio_session
        if session is None:
            self._audio_message = "Live playback is unavailable"
            self._refresh_view()
            return
        if self._audio_pending:
            self._audio_message = "Audio operation already queued"
            self._refresh_view()
            return
        if session.live_playback_enabled and not session.live_playback_active:
            session.request_live_playback(False)
            self._audio_autostart_scheduled = False
            self._audio_message = "Live playback auto-start cancelled"
            self._refresh_view()
            return
        if not session.live_playback_active:
            self._submit_audio(ControlRequest("Start live playback", session.start_live_playback))
            return
        self._submit_audio(ControlRequest("Toggle live playback", session.toggle_live_playback))

    def action_toggle_recording_library(self) -> None:
        """Show or hide the newest compatible recordings."""
        session = self._tui_audio_session
        if session is None:
            return
        self._recording_library_visible = not self._recording_library_visible
        if self._recording_library_visible:
            session.refresh_recordings()
            self._recording_library_index = min(
                self._recording_library_index,
                max(0, len(session.recordings) - 1),
            )
            self._audio_message = "Recording library opened"
        else:
            self._audio_message = "Recording library closed"
        self._refresh_view()

    def action_recording_library_up(self) -> None:
        if not self._recording_library_visible:
            return
        self._recording_library_index = max(0, self._recording_library_index - 1)
        self._refresh_view()

    def action_recording_library_down(self) -> None:
        session = self._tui_audio_session
        if session is None or not self._recording_library_visible:
            return
        self._recording_library_index = min(
            max(0, len(session.recordings) - 1),
            self._recording_library_index + 1,
        )
        self._refresh_view()

    def action_play_selected_recording(self) -> None:
        session = self._tui_audio_session
        if session is None or not self._recording_library_visible:
            return
        entries = session.recordings
        if not entries:
            self._audio_message = "No compatible recordings found"
            self._refresh_view()
            return
        entry = entries[self._recording_library_index]
        self._submit_audio(
            ControlRequest(
                "Play saved recording",
                lambda: session.play_recording(entry.path),
            )
        )

    def action_toggle_saved_playback_pause(self) -> None:
        session = self._tui_audio_session
        if session is None or not self._recording_library_visible:
            return
        self._submit_audio(
            ControlRequest(
                "Pause or resume saved playback",
                session.toggle_saved_playback_pause,
            )
        )

    def action_close_recording_library(self) -> None:
        session = self._tui_audio_session
        if session is None or not self._recording_library_visible:
            return
        self._recording_library_visible = False
        if session.saved_playback_status in {
            SavedPlaybackStatus.PLAYING,
            SavedPlaybackStatus.PAUSED,
        }:
            self._submit_audio(ControlRequest("Stop saved playback", session.stop_saved_playback))
        else:
            self._audio_message = "Recording library closed"
            self._refresh_view()

    def action_hold_channel(self) -> None:
        """Hold the indexed channel reported by the current PSI snapshot."""

        self._queue_hold("channel")

    def action_hold_system(self) -> None:
        """Hold the indexed system reported by the current PSI snapshot."""

        self._queue_hold("system")

    def action_hold_department(self) -> None:
        """Hold the indexed department reported by the current PSI snapshot."""

        self._queue_hold("department")

    def action_hold_site(self) -> None:
        """Hold the indexed site reported by the current PSI snapshot."""

        self._queue_hold("site")

    def action_next_channel(self) -> None:
        """Move to the next indexed channel without blocking the UI thread."""

        radio = self._radio
        if radio is None:
            self._control_unavailable("No live scanner connection")
            return
        self._queue_navigation(
            "Next channel",
            lambda target, index: radio.next(target, index),
        )

    def action_previous_channel(self) -> None:
        """Move to the previous indexed channel without blocking the UI thread."""

        radio = self._radio
        if radio is None:
            self._control_unavailable("No live scanner connection")
            return
        self._queue_navigation(
            "Previous channel",
            lambda target, index: radio.previous(target, index),
        )

    def action_volume_up(self) -> None:
        self._queue_volume(1)

    def action_volume_down(self) -> None:
        self._queue_volume(-1)

    def action_squelch_up(self) -> None:
        self._queue_squelch(1)

    def action_squelch_down(self) -> None:
        self._queue_squelch(-1)

    def _queue_hold(self, scope: HoldScope) -> None:
        radio = self._radio
        if radio is None:
            self._control_unavailable("No live scanner connection")
            return
        field = f"{scope}_hold"
        current = getattr(self._snapshot, field)
        if current not in {"On", "Off"}:
            self._control_unavailable(
                f"Current PSI state does not provide a {scope} hold state"
            )
            return
        held = current != "On"
        label = f"{'Hold' if held else 'Release'} {scope}"
        self._submit_control(
            ControlRequest(
                label,
                lambda: radio.hold_state(scope, held),
            )
        )

    def _queue_navigation(
        self,
        label: str,
        operation: Callable[[NavigationTarget, int], None],
    ) -> None:
        if not self._capabilities.navigation_control:
            self._control_unavailable("Navigation is not supported by this scanner")
            return
        selection = channel_navigation(self._snapshot)
        if selection is None:
            self._control_unavailable(
                "Current PSI state does not provide a controllable channel index"
            )
            return
        target, index = selection
        self._submit_control(ControlRequest(label, lambda: operation(target, index)))

    def _queue_volume(self, adjustment: int) -> None:
        radio = self._radio
        current = self._snapshot.volume
        if radio is None or current is None:
            self._control_unavailable("Current volume is unavailable")
            return
        target = min(
            self._capabilities.maximum_volume,
            max(0, current + adjustment),
        )
        if target == current:
            self._control_unavailable(f"Volume is already {current}")
            return
        self._submit_control(
            ControlRequest(
                f"Volume {target}",
                lambda: radio.set_volume(target),
            )
        )

    def _queue_squelch(self, adjustment: int) -> None:
        radio = self._radio
        current = self._snapshot.squelch
        if radio is None or current is None:
            self._control_unavailable("Current squelch is unavailable")
            return
        target = min(
            self._capabilities.maximum_squelch,
            max(0, current + adjustment),
        )
        if target == current:
            self._control_unavailable(f"Squelch is already {current}")
            return
        self._submit_control(
            ControlRequest(
                f"Squelch {target}",
                lambda: radio.set_squelch(target),
            )
        )

    def update_snapshot(
        self,
        snapshot: RadioStateSnapshot,
        *,
        connected: bool | None,
        degraded: bool = False,
    ) -> None:
        """Replace the displayed state from the Textual event-loop thread."""

        observed_at = self._clock()
        if self._stale_since_at is not None:
            outage_seconds = max(0.0, observed_at - self._stale_since_at)
            if self._psi_recovery_started_at is not None:
                self._psi_recovery_successes += 1
                logger.info(
                    "PSI stream recovered endpoint=%s outage_seconds=%.1f attempt=%d",
                    self._identity.endpoint,
                    outage_seconds,
                    self._psi_recovery_attempts,
                )
            else:
                logger.info(
                    "PSI stream resumed endpoint=%s outage_seconds=%.1f",
                    self._identity.endpoint,
                    outage_seconds,
                )
        self._stale_since_at = None
        self._psi_recovery_started_at = None
        self._psi_recovery_in_progress = False
        self._snapshot = snapshot
        self._details_current = connected is True
        if self._tui_audio_session is not None:
            self._tui_audio_session.update_radio_state(snapshot)
        self._connected = connected
        self._degraded = degraded
        self._stale = False
        self._last_state_at = observed_at
        self._stream_mode = "LIVE PSI"
        self._status_message = "Live PSI update received"
        self._refresh_view()
        self._reconcile_automatic_waterfall()

    def check_stale(self) -> None:
        """Update freshness after comparing the last PSI update with the threshold."""

        if (
            self._radio is None
            or self._connected is not True
            or self._identity.endpoint.startswith("replay://")
        ):
            return
        now = self._clock()
        age = max(0.0, now - self._last_state_at)
        stale = age >= self._stale_after
        if stale != self._stale:
            self._stale = stale
            if stale:
                if self._stale_since_at is None:
                    self._stale_since_at = self._last_state_at
                self._status_message = f"No PSI update for {age:.1f} seconds"
                logger.warning(
                    "PSI stream stale endpoint=%s age_seconds=%.1f",
                    self._identity.endpoint,
                    age,
                )
            self._refresh_view()

        if stale and self._psi_auto_recover and age >= self._psi_recover_after:
            self._request_psi_recovery(now=now, age=age)

    def _request_psi_recovery(self, *, now: float, age: float) -> None:
        radio = self._radio
        if radio is None or self._psi_recovery_in_progress:
            return
        if (
            self._last_psi_recovery_at is not None
            and now - self._last_psi_recovery_at < self._psi_recovery_cooldown
        ):
            return

        if self._psi_recovery_started_at is not None:
            self._psi_recovery_failures += 1
            logger.warning(
                "previous PSI recovery did not restore state endpoint=%s attempt=%d",
                self._identity.endpoint,
                self._psi_recovery_attempts,
            )

        self._psi_recovery_attempts += 1
        self._psi_recovery_in_progress = True
        self._psi_recovery_started_at = now
        self._last_psi_recovery_at = now
        logger.warning(
            "PSI recovery requested endpoint=%s age_seconds=%.1f attempt=%d",
            self._identity.endpoint,
            age,
            self._psi_recovery_attempts,
        )
        submitted = self._submit_control(
            ControlRequest(AUTO_PSI_RECOVERY_LABEL, radio.reconnect),
            requires_connection=False,
        )
        if submitted:
            return
        self._psi_recovery_in_progress = False
        self._psi_recovery_started_at = None
        self._psi_recovery_failures += 1
        logger.error(
            "PSI recovery could not be queued endpoint=%s attempt=%d",
            self._identity.endpoint,
            self._psi_recovery_attempts,
        )

    def stop_live_updates(self) -> None:
        """Stop PSI streaming and remove every radio callback subscription."""

        self._psi_stop.set()
        for unsubscribe in tuple(self._unsubscribers):
            unsubscribe()
        self._unsubscribers.clear()

        thread = self._psi_thread
        if thread is not None and thread is not current_thread():
            thread.join(timeout=2.0)
        if thread is not None and not thread.is_alive():
            self._psi_thread = None

    def stop_controls(self) -> None:
        """Stop the serialized command worker after its active request returns."""

        self._control_worker.stop()

    def stop_audio(self) -> None:
        """Finalize recording and stop saved, live, and network audio."""
        session = self._audio_session
        unsubscribe, self._audio_unsubscribe = self._audio_unsubscribe, None
        if unsubscribe is not None:
            unsubscribe()
        self._audio_worker.stop()
        if session is None:
            return
        with suppress(Exception):
            session.close()
        self._audio_snapshot = session.snapshot()

    def _start_live_updates(self) -> None:
        assert self._radio is not None
        if self.live_thread_alive:
            return
        self._connected = self._radio.connected
        self._stream_mode = "STARTING PSI"
        self._status_message = "Starting live scanner-information updates"
        self._unsubscribers.extend(
            (
                self._radio.on_state(self._on_radio_state),
                self._radio.on_connection(self._on_radio_connection),
                self._radio.on_diagnostic(self._on_radio_diagnostic),
            )
        )
        self._psi_stop.clear()
        self._psi_thread = Thread(
            target=self._run_psi_stream,
            name="sds200-tui-psi",
            daemon=True,
        )
        self._psi_thread.start()
        self._refresh_view()

    def _run_psi_stream(self) -> None:
        assert self._radio is not None
        try:
            with self._radio.radio_state_push(self._interval_ms) as first:
                self._dispatch_from_radio(self._apply_radio_state, first)
                self._psi_stop.wait()
        except Exception as exc:
            if not self._psi_stop.is_set():
                self._dispatch_from_radio(self._apply_stream_error, str(exc))

    def _on_radio_state(self, snapshot: RadioStateSnapshot) -> None:
        self._dispatch_from_radio(self._apply_radio_state, snapshot)

    def _on_radio_connection(self, connected: bool) -> None:
        self._dispatch_from_radio(self._apply_connection, connected)

    def _on_radio_diagnostic(self, diagnostic: TransportDiagnostic) -> None:
        self._dispatch_from_radio(self._apply_diagnostic, diagnostic)

    def _on_terminal_stream_failure(self, error: BaseException) -> None:
        del error
        self._dispatch_from_radio(self._exit_after_terminal_stream_failure)

    def _exit_after_terminal_stream_failure(self) -> None:
        if self._shutdown_started.is_set():
            return
        self._stream_mode = "REMOTE STREAM ENDED"
        self._status_message = "Managed display service recovery requested"
        self._refresh_view()
        self.exit()

    def _on_audio_state(self, snapshot: AudioSessionSnapshot) -> None:
        self._dispatch_from_radio(self._apply_audio_state, snapshot)

    def _poll_audio_state(self) -> None:
        if self._shutdown_started.is_set():
            return
        session = self._audio_session
        if session is None:
            return
        snapshot = session.snapshot()
        if snapshot == self._audio_snapshot:
            return
        self._audio_snapshot = snapshot
        self._refresh_view()

    def _poll_log_buffer(self) -> None:
        if self._shutdown_started.is_set():
            return
        self._refresh_log_panel()

    def _refresh_log_panel(self, *, force: bool = False) -> None:
        if not self._can_refresh_view():
            return
        snapshot = self._log_buffer.snapshot()
        if not force and snapshot.version == self._log_version:
            return
        self._log_version = snapshot.version
        if self._uses_pi_dashboard_layout():
            visible_limit = TUI_SHORT_LOG_DRAWER_VISIBLE_LINES
        elif self.screen.size.height < 32:
            visible_limit = TUI_SHORT_LOG_VISIBLE_LINES
        else:
            visible_limit = TUI_LOG_VISIBLE_LINES
        visible = snapshot.lines[-visible_limit:]
        lines = [
            (
                f"{len(snapshot.lines)} retained; newest last; "
                f"G {'closes' if self._logs_visible else 'opens'}"
            ),
        ]
        if visible:
            lines.extend(visible)
        else:
            lines.append("No records at the current log level")
        logs = self.query_one_optional("#logs", Static)
        if logs is None:
            return
        logs.update("\n".join(lines))

    def _dispatch_from_radio(
        self,
        callback: Callable[..., None],
        *args: object,
    ) -> None:
        if self._shutdown_started.is_set():
            return
        try:
            self.call_from_thread(callback, *args)
        except RuntimeError:
            # The app may have completed between a radio callback and dispatch.
            return

    def _submit_audio(self, request: ControlRequest) -> None:
        try:
            self._audio_worker.submit(request)
        except RuntimeError as exc:
            self._audio_message = f"Unavailable: {exc}"
            self._refresh_view()
            return
        self._audio_pending = True
        self._audio_message = f"Queued: {request.label}"
        self._refresh_view()

    def _submit_control(
        self,
        request: ControlRequest,
        *,
        requires_connection: bool = True,
    ) -> bool:
        if requires_connection and self._connected is not True:
            self._control_unavailable("Controls are unavailable while disconnected")
            return False
        try:
            self._control_worker.submit(request)
        except RuntimeError as exc:
            self._control_unavailable(str(exc))
            return False
        self._control_message = f"Queued: {request.label}"
        self._refresh_view()
        return True

    def _control_unavailable(self, message: str) -> None:
        self._control_message = f"Unavailable: {message}"
        self._refresh_view()

    def _on_control_completed(
        self,
        request: ControlRequest,
        error: Exception | None,
    ) -> None:
        self._dispatch_from_radio(self._apply_control_result, request, error)

    def _apply_control_result(
        self,
        request: ControlRequest,
        error: Exception | None,
    ) -> None:
        if request.label == AUTO_PSI_RECOVERY_LABEL:
            self._psi_recovery_in_progress = False
            if error is None:
                logger.info(
                    "PSI reconnect completed endpoint=%s attempt=%d waiting_for_state=true",
                    self._identity.endpoint,
                    self._psi_recovery_attempts,
                )
            else:
                self._psi_recovery_started_at = None
                self._psi_recovery_failures += 1
                logger.error(
                    "PSI recovery failed endpoint=%s attempt=%d error=%s",
                    self._identity.endpoint,
                    self._psi_recovery_attempts,
                    error,
                )
        if error is not None:
            self._control_message = f"Failed: {request.label}: {error}"
        else:
            if request.on_success is not None:
                request.on_success()
            self._control_message = f"Completed: {request.label}"
        self._refresh_view()

    def _on_audio_completed(
        self,
        request: ControlRequest,
        error: Exception | None,
    ) -> None:
        self._dispatch_from_radio(self._apply_audio_result, request, error)

    def _apply_audio_result(
        self,
        request: ControlRequest,
        error: Exception | None,
    ) -> None:
        self._audio_pending = False
        session = self._audio_session
        if session is not None:
            self._audio_snapshot = session.snapshot()
        managed = self._tui_audio_session
        if error is not None:
            if request.label == "Start live playback" and managed is not None:
                managed.request_live_playback(False)
            self._audio_message = f"Failed: {request.label}: {error}"
        elif request.label == "Start audio stream" and managed is not None:
            self._audio_message = (
                "Waiting for connected live PSI before starting playback"
                if managed.live_playback_enabled and not self._received_live_psi
                else "Audio stream ready"
            )
        elif request.label == "Start live playback" and managed is not None:
            self._audio_message = "Live playback active"
        elif request.label == "Toggle live playback" and managed is not None:
            self._audio_message = (
                "Live playback enabled"
                if managed.live_playback_enabled
                else "Live playback disabled"
            )
        elif request.label == "Play saved recording":
            self._audio_message = "Saved recording playing"
        elif request.label == "Pause or resume saved playback" and managed is not None:
            self._audio_message = (
                "Saved playback paused"
                if managed.saved_playback_status is SavedPlaybackStatus.PAUSED
                else "Saved recording playing"
            )
        elif request.label == "Stop saved playback":
            self._audio_message = "Saved playback stopped"
        elif (
            self._audio_snapshot is not None
            and self._audio_snapshot.status is AudioSessionStatus.RECORDING
        ):
            self._audio_message = "Recording in progress"
        elif (
            self._audio_snapshot is not None
            and self._audio_snapshot.status is AudioSessionStatus.STOPPED
        ):
            self._audio_message = self._recording_completed_message()
        else:
            self._audio_message = f"Completed: {request.label}"
        self._refresh_view()
        if error is None and request.label == "Start audio stream":
            self._schedule_live_playback_autostart()

    def _apply_audio_state(self, snapshot: AudioSessionSnapshot) -> None:
        self._audio_snapshot = snapshot
        managed = self._tui_audio_session
        if snapshot.error is not None:
            self._audio_message = f"Failed: {snapshot.error}"
        elif managed is not None and managed.saved_playback_status is SavedPlaybackStatus.FAILED:
            self._audio_message = f"Saved playback failed: {managed.saved_playback_error}"
        elif managed is not None and managed.saved_playback_status is SavedPlaybackStatus.PLAYING:
            self._audio_message = "Saved recording playing"
        elif managed is not None and managed.saved_playback_status is SavedPlaybackStatus.PAUSED:
            self._audio_message = "Saved playback paused"
        elif snapshot.status is AudioSessionStatus.RECORDING:
            self._audio_message = "Recording in progress"
        elif snapshot.status is AudioSessionStatus.STOPPING:
            self._audio_message = "Finalizing WAV recording"
        elif snapshot.status is AudioSessionStatus.STOPPED:
            self._audio_message = self._recording_completed_message()
        self._refresh_view()

    def _recording_completed_message(self) -> str:
        managed = self._tui_audio_session
        if managed is not None and managed.last_metadata_path is not None:
            return f"Recording and metadata completed: {managed.last_metadata_path.name}"
        return "Recording completed"

    def _set_snapshot_volume(self, value: int) -> None:
        self._snapshot = replace(self._snapshot, volume=value)

    def _set_snapshot_squelch(self, value: int) -> None:
        self._snapshot = replace(self._snapshot, squelch=value)

    def _set_hold_scope(self, scope: HoldScope) -> None:
        mode = self._snapshot.mode
        if mode is not None and "hold" not in mode.casefold():
            mode = f"{mode} Hold"
        if scope == "system":
            self._snapshot = replace(self._snapshot, mode=mode, system_hold="On")
        elif scope == "department":
            self._snapshot = replace(self._snapshot, mode=mode, department_hold="On")
        elif scope == "site":
            self._snapshot = replace(self._snapshot, mode=mode, site_hold="On")
        else:
            self._snapshot = replace(self._snapshot, mode=mode, channel_hold="On")

    def _apply_radio_state(self, snapshot: RadioStateSnapshot) -> None:
        self._received_live_psi = True
        self.update_snapshot(snapshot, connected=True)
        self._schedule_live_playback_autostart()

    def _schedule_live_playback_autostart(self) -> None:
        session = self._tui_audio_session
        if (
            session is None
            or not session.live_playback_enabled
            or session.live_playback_active
            or not session.open
            or self._connected is not True
            or not self._received_live_psi
            or self._audio_pending
            or self._audio_autostart_scheduled
        ):
            return
        self._audio_autostart_scheduled = True
        self.call_after_refresh(self._start_scheduled_live_playback)

    def _start_scheduled_live_playback(self) -> None:
        self._audio_autostart_scheduled = False
        session = self._tui_audio_session
        if (
            session is None
            or not session.live_playback_enabled
            or session.live_playback_active
            or not session.open
            or self._connected is not True
            or not self._received_live_psi
            or self._audio_pending
        ):
            return
        self._submit_audio(ControlRequest("Start live playback", session.start_live_playback))

    def _apply_connection(self, connected: bool) -> None:
        self._details_current = False
        self._connected = connected
        self._degraded = False
        self._stale = False
        self._last_state_at = self._clock()
        if connected:
            self._stream_mode = "WAITING FOR PSI"
            self._status_message = "Transport connected; waiting for scanner state"
            self._control_message = "Ready"
        else:
            self._stream_mode = "RECONNECTING"
            self._status_message = "Transport disconnected; waiting to reconnect"
            self._control_message = "Unavailable: scanner disconnected"
        self._refresh_view()

    def _apply_diagnostic(self, diagnostic: TransportDiagnostic) -> None:
        kind = diagnostic.kind.casefold()
        recovered = kind.endswith(("succeeded", "recovered"))
        self._degraded = False if recovered else self._connected is True
        self._stream_mode = _state_label(diagnostic.kind)
        self._status_message = diagnostic.message
        self._refresh_view()

    def _apply_stream_error(self, message: str) -> None:
        self._degraded = self._connected is True
        self._stream_mode = "PSI ERROR"
        self._status_message = message
        self._refresh_view()

    def _refresh_daemon_link(self) -> None:
        if (
            not self._can_refresh_view()
            or self._mimic_screen is not None
            or self._details_screen is not None
            or self._waterfall_screen is not None
        ):
            return
        presentation = present_radio_state(
            self._snapshot,
            connected=self._connected,
            degraded=self._degraded,
            stale=self._stale,
        )
        self._refresh_connection_panel(presentation, theme_roles_for(presentation))

    def _can_refresh_view(self) -> bool:
        # Textual stops the app before closing its screens and delivering Unmount.
        return self.is_running and not self._shutdown_started.is_set()

    def _refresh_view(self) -> None:
        if (
            not self._can_refresh_view()
            or self._mimic_screen is not None
            or self._waterfall_screen is not None
        ):
            return
        if self._details_screen is not None:
            if self._details_screen.is_mounted:
                self._details_screen.update_details(self._scanner_details())
            return
        self._apply_responsive_panel_layout()
        presentation = present_radio_state(
            self._snapshot,
            connected=self._connected,
            degraded=self._degraded,
            stale=self._stale,
        )
        roles = theme_roles_for(presentation)
        self._apply_theme_class()

        if not self._refresh_connection_panel(presentation, roles):
            return
        self.query_one("#identity", Static).update(
            self._panel(
                ("Model", self._identity.model, ThemeRole.TEXT_PRIMARY),
                ("Firmware", self._identity.firmware, ThemeRole.TEXT_PRIMARY),
                separator=" | " if self._uses_short_layout() else "\n",
            )
        )
        system_widget = self.query_one("#system", Static)
        channel_widget = self.query_one("#channel", Static)

        if self._snapshot.screen_kind is ScannerScreenKind.SEARCH:
            system_widget.border_title = "Screen Mode"
            channel_widget.border_title = "Quick Search"
        elif self._snapshot.screen_kind is ScannerScreenKind.CLOSE_CALL:
            system_widget.border_title = "Screen Mode"
            channel_widget.border_title = "Close Call"
        elif self._snapshot.screen_kind is ScannerScreenKind.WEATHER:
            system_widget.border_title = "Screen Mode"
            channel_widget.border_title = "Weather"
        elif self._snapshot.screen_kind is ScannerScreenKind.TONE_OUT:
            system_widget.border_title = "Screen Mode"
            channel_widget.border_title = "Tone Out"
        else:
            if self._uses_pi_dashboard_layout():
                system_widget.border_title = "System / Site / Channel"
                channel_widget.border_title = "Channel Details"
            else:
                system_widget.border_title = "System / Site"
                channel_widget.border_title = "Channel"

        system_widget.update(self._system_panel())
        channel_widget.update(self._channel_panel(presentation, roles))
        self.query_one("#state", Static).update(self._state_panel(presentation, roles))
        stream_mode = "STALE" if self._stale else self._stream_mode
        self.query_one("#status", Static).update(
            self._status_panel(presentation, roles, stream_mode)
        )

        audio = self.query_one_optional("#audio", Static)
        if audio is not None:
            audio.update(self._audio_panel())
        self._refresh_log_panel()

    def _refresh_connection_panel(
        self,
        presentation: ScannerPresentation,
        roles: PresentationThemeRoles,
    ) -> bool:
        connection = self.query_one_optional("#connection", Static)
        if connection is None:
            return False
        connection_value = _state_label(presentation.connection.value)
        connection_stamp = self._transition_stamp("connection", connection_value)
        connection_rows = [
            (
                connection_value if self._uses_short_layout() else "Connection",
                connection_stamp
                if self._uses_short_layout() else connection_value,
                ThemeRole.TEXT_PRIMARY if self._uses_short_layout() else roles.connection,
            ),
        ]
        if not self._uses_short_layout():
            connection_rows.append(("Status since", connection_stamp, ThemeRole.TEXT_PRIMARY))
        if self._daemon_version_source is not None:
            # Keep the same row budget on both Pi displays. The endpoint stays
            # beside the reported build; direct scanner identities are unchanged.
            description_width = max(
                1,
                connection.content_region.width - len("Daemon: "),
            )
            if self._uses_short_split_layout():
                # Resize events can arrive before the two-column grid has its
                # new geometry. Cap against the terminal width as well so an
                # old wide content region cannot create a transient wrapped row.
                description_width = min(
                    description_width,
                    max(
                        1,
                        (self.screen.size.width - 1) // 2
                        - len("Daemon: ")
                        - 5,
                    ),
                )
            # The compact 100x30 split already retains the concrete remote
            # address on the Target row.  Once the fixed link-duration suffix
            # is present, omit the redundant symbolic endpoint instead of
            # reducing it to a meaningless one- or two-character fragment.
            # The wide layout and runtime drawer retain the endpoint.
            description = Text(self._daemon_version_text())
            if not (self._uses_short_split_layout() and self._daemon_link_since_source is not None):
                description.append(f" | {self._identity.endpoint}")
            if self._daemon_link_since_source is not None:
                link_text = f" | Link for {self._daemon_link_duration_text()}"
                description.truncate(
                    max(1, description_width - len(link_text)),
                    overflow="ellipsis",
                )
                description.append(link_text)
            description.truncate(description_width, overflow="ellipsis")
            connection_rows.append(("Daemon", description.plain, ThemeRole.TEXT_PRIMARY))
        else:
            connection_rows.append(("Endpoint", self._identity.endpoint, ThemeRole.TEXT_PRIMARY))
        if self._identity.connection_target is not None:
            connection_rows.append(
                (
                    "Target",
                    self._identity.connection_target,
                    ThemeRole.TEXT_PRIMARY,
                )
            )
        connection_text = self._panel(*connection_rows)
        if self._uses_short_layout():
            # Keep even DISCONNECTED plus the full local timestamp on one row
            # at 100x30, preserving both the status color and the remote target.
            connection_text.stylize(rich_style(self._palette.resolve(roles.connection)),
                                    0, len(connection_value))
        connection.update(connection_text)
        return True

    def _uses_short_layout(self) -> bool:
        return self.screen.size.height < 32

    def _uses_short_split_layout(self) -> bool:
        return self._uses_short_layout() and self.screen.size.width >= 100

    def _status_panel(
        self,
        presentation: ScannerPresentation,
        roles: PresentationThemeRoles,
        stream_mode: str,
    ) -> Text:
        availability = _state_label(presentation.availability.value)
        severity = _state_label(presentation.severity.value)
        availability_transition = self._transition_display(
            "availability",
            availability,
        )
        severity_transition = self._transition_display(
            "severity",
            severity,
        )
        volume = _level_display(
            self._snapshot.volume,
            self._capabilities.maximum_volume,
        )
        squelch = _level_display(
            self._snapshot.squelch,
            self._capabilities.maximum_squelch,
        )
        recovery = (
            f"{self._psi_recovery_attempts}/"
            f"{self._psi_recovery_successes}/"
            f"{self._psi_recovery_failures}"
        )

        if self._uses_short_layout():
            status_detail = (
                self._status_message
                if self._control_message == "Ready"
                else f"{self._control_message} | {self._status_message}"
            )
            return self._panel(
                ("Health", f"{availability} / {severity}", roles.severity),
                (
                    "PSI",
                    f"{stream_mode} | recovery {recovery}",
                    ThemeRole.TEXT_PRIMARY,
                ),
                (
                    "Levels",
                    f"VOL {volume} | SQL {squelch}",
                    ThemeRole.TEXT_PRIMARY,
                ),
                ("Status", status_detail, ThemeRole.TEXT_PRIMARY),
            )

        return self._panel(
            (
                "Health" if self._uses_wide_dashboard_layout()
                and self.screen.size.width < 132 else "Availability",
                availability_transition,
                roles.availability,
            ),
            (
                "Severity",
                severity_transition,
                roles.severity,
            ),
            ("Stream", stream_mode, ThemeRole.TEXT_PRIMARY),
            (
                "PSI recovery A/S/F",
                (
                    f"{self._psi_recovery_attempts} / "
                    f"{self._psi_recovery_successes} / "
                    f"{self._psi_recovery_failures}"
                ),
                ThemeRole.TEXT_PRIMARY,
            ),
            ("Volume", volume, ThemeRole.TEXT_PRIMARY),
            ("Squelch", squelch, ThemeRole.TEXT_PRIMARY),
            ("Control", self._control_message, ThemeRole.TEXT_PRIMARY),
            ("Detail", self._status_message, ThemeRole.TEXT_PRIMARY),
        )

    def _system_panel(self) -> Text:
        if self._snapshot.screen_kind in {
            ScannerScreenKind.SEARCH,
            ScannerScreenKind.CLOSE_CALL,
            ScannerScreenKind.WEATHER,
            ScannerScreenKind.TONE_OUT,
        }:
            return self._panel(
                ("Mode", _display(self._snapshot.mode), ThemeRole.TEXT_PRIMARY),
                ("V_Screen", _display(self._snapshot.screen), ThemeRole.TEXT_PRIMARY),
                (
                    "State node",
                    _display(self._snapshot.channel_kind),
                    ThemeRole.TEXT_PRIMARY,
                ),
            )

        rows = [
            ("System", _display(self._snapshot.system), ThemeRole.TEXT_PRIMARY),
            ("Department", _display(self._snapshot.department), ThemeRole.TEXT_PRIMARY),
            ("Site", _display(self._snapshot.site), ThemeRole.TEXT_PRIMARY),
        ]
        if self._uses_pi_dashboard_layout():
            rows.append(
                (
                    "Channel",
                    _display(self._snapshot.channel),
                    ThemeRole.TEXT_PRIMARY,
                )
            )
        return self._panel(*rows)

    def _channel_panel(
        self,
        presentation: ScannerPresentation,
        roles: PresentationThemeRoles,
    ) -> Text:
        screen_kind = self._snapshot.screen_kind
        if screen_kind not in {
            ScannerScreenKind.SEARCH,
            ScannerScreenKind.CLOSE_CALL,
            ScannerScreenKind.WEATHER,
            ScannerScreenKind.TONE_OUT,
        }:
            channel_rows = []
            if not self._uses_pi_dashboard_layout():
                channel_rows.append(
                    (
                        "Channel",
                        _display(self._snapshot.channel),
                        ThemeRole.TEXT_PRIMARY,
                    )
                )
            channel_rows.extend(
                (
                    (
                        "Frequency",
                        _display(self._snapshot.frequency),
                        ThemeRole.TEXT_PRIMARY,
                    ),
                    (
                        "Modulation",
                        _display(self._snapshot.modulation),
                        ThemeRole.TEXT_PRIMARY,
                    ),
                    (
                        "Service",
                        _display(self._snapshot.service_type),
                        ThemeRole.TEXT_PRIMARY,
                    ),
                )
            )
            return self._panel(*channel_rows)

        if screen_kind is ScannerScreenKind.WEATHER:
            weather_channel = _display(self._snapshot.channel)
            if self._snapshot.channel_number is not None:
                prefix = f"WX {self._snapshot.channel_number}"
                weather_channel = (
                    prefix
                    if weather_channel == "-"
                    else f"{prefix}: {weather_channel}"
                )

            return self._panel(
                ("Weather channel", weather_channel, ThemeRole.TEXT_PRIMARY),
                (
                    "Frequency",
                    _display(self._snapshot.frequency),
                    ThemeRole.TEXT_PRIMARY,
                ),
                (
                    "Modulation",
                    _display(self._snapshot.modulation),
                    ThemeRole.TEXT_PRIMARY,
                ),
                (
                    "Weather mode",
                    _display(self._snapshot.weather_mode),
                    roles.activity,
                ),
                (
                    "Hold",
                    (
                        _state_label(self._snapshot.channel_hold)
                        if self._snapshot.channel_hold
                        else "-"
                    ),
                    roles.hold,
                ),
                ("Signal", _signal_display(presentation), roles.signal),
                ("RSSI", _rssi_display(self._snapshot.rssi), ThemeRole.TEXT_PRIMARY),
                (
                    "SAME selection",
                    _display(self._snapshot.weather_same),
                    ThemeRole.TEXT_PRIMARY,
                ),
            )

        if screen_kind is ScannerScreenKind.TONE_OUT:
            tone_out_profile = _display(self._snapshot.channel)
            if self._snapshot.channel_number is not None:
                prefix = f"FTO {self._snapshot.channel_number}"
                tone_out_profile = (
                    prefix
                    if tone_out_profile == "-"
                    else f"{prefix}: {tone_out_profile}"
                )

            return self._panel(
                ("Tone Out profile", tone_out_profile, ThemeRole.TEXT_PRIMARY),
                (
                    "Frequency",
                    _display(self._snapshot.frequency),
                    ThemeRole.TEXT_PRIMARY,
                ),
                (
                    "Modulation",
                    _display(self._snapshot.modulation),
                    ThemeRole.TEXT_PRIMARY,
                ),
                (
                    "Tone A",
                    _display(self._snapshot.tone_out_tone_a),
                    ThemeRole.TEXT_PRIMARY,
                ),
                (
                    "Tone B",
                    _display(self._snapshot.tone_out_tone_b),
                    ThemeRole.TEXT_PRIMARY,
                ),
                (
                    "Hold",
                    (
                        _state_label(self._snapshot.channel_hold)
                        if self._snapshot.channel_hold
                        else "-"
                    ),
                    roles.hold,
                ),
                ("Signal", _signal_display(presentation), roles.signal),
                ("RSSI", _rssi_display(self._snapshot.rssi), ThemeRole.TEXT_PRIMARY),
            )

        rows: list[tuple[str, str, ThemeRole]] = []
        if screen_kind is ScannerScreenKind.SEARCH:
            rows.append(
                (
                    "Search frequency",
                    _display(self._snapshot.frequency),
                    ThemeRole.TEXT_PRIMARY,
                )
            )
        elif self._snapshot.channel_kind == "CcHitsChannel":
            rows.extend(
                (
                    (
                        "Close Call hit",
                        _display(self._snapshot.channel),
                        roles.activity,
                    ),
                    (
                        "Frequency",
                        _display(self._snapshot.frequency),
                        ThemeRole.TEXT_PRIMARY,
                    ),
                )
            )
        else:
            rows.append(
                (
                    "Close Call frequency",
                    _display(self._snapshot.frequency),
                    ThemeRole.TEXT_PRIMARY,
                )
            )

        rows.extend(
            (
                (
                    "Modulation",
                    _display(self._snapshot.modulation),
                    ThemeRole.TEXT_PRIMARY,
                ),
                (
                    "Hold",
                    (
                        _state_label(self._snapshot.channel_hold)
                        if self._snapshot.channel_hold
                        else "-"
                    ),
                    roles.hold,
                ),
                ("Signal", _signal_display(presentation), roles.signal),
                ("RSSI", _rssi_display(self._snapshot.rssi), ThemeRole.TEXT_PRIMARY),
                (
                    "Detected tone / code",
                    _display(self._snapshot.sub_audio_detected),
                    ThemeRole.TEXT_PRIMARY,
                ),
            )
        )
        return self._panel(*rows)

    def _audio_panel(self) -> Text:
        if self._tui_audio_session is not None:
            return self._tui_audio_panel()
        snapshot = self._audio_snapshot
        if snapshot is None:
            return self._panel(
                ("Live playback", "UNAVAILABLE", ThemeRole.TEXT_PRIMARY),
                ("Saved playback", "UNAVAILABLE", ThemeRole.TEXT_PRIMARY),
                ("Audio recording", "UNAVAILABLE", ThemeRole.TEXT_PRIMARY),
                ("Audio control", self._audio_message, ThemeRole.TEXT_PRIMARY),
            )
        reliability = snapshot.reliability
        if snapshot.status is AudioSessionStatus.FAILED:
            status_role = ThemeRole.SEVERITY_ERROR
        elif snapshot.active:
            status_role = ThemeRole.STATE_RECORDING
        else:
            status_role = ThemeRole.TEXT_PRIMARY
        detail = snapshot.error or self._audio_message
        if self._uses_short_layout():
            return self._panel(
                (
                    "Audio recording",
                    _state_label(snapshot.status.value),
                    status_role,
                ),
                (
                    "Timing",
                    (
                        f"{snapshot.elapsed_seconds:.1f}s elapsed | "
                        f"{snapshot.audio_duration_seconds:.1f}s audio"
                    ),
                    ThemeRole.TEXT_PRIMARY,
                ),
                (
                    "Data",
                    (
                        f"{snapshot.packets} packets | "
                        f"{snapshot.samples} samples | "
                        f"loss/dup {reliability.packets_lost}/"
                        f"{reliability.duplicate_packets}"
                    ),
                    ThemeRole.TEXT_PRIMARY,
                ),
                ("Audio status", detail, ThemeRole.TEXT_PRIMARY),
            )

        return self._panel(
            ("Audio recording", _state_label(snapshot.status.value), status_role),
            (
                "Elapsed",
                f"{snapshot.elapsed_seconds:.1f} seconds",
                ThemeRole.TEXT_PRIMARY,
            ),
            ("Output", str(snapshot.output_path), ThemeRole.TEXT_PRIMARY),
            (
                "Packets / samples",
                f"{snapshot.packets} / {snapshot.samples}",
                ThemeRole.TEXT_PRIMARY,
            ),
            (
                "Audio duration",
                f"{snapshot.audio_duration_seconds:.1f} seconds",
                ThemeRole.TEXT_PRIMARY,
            ),
            (
                "RTP loss / duplicate",
                f"{reliability.packets_lost} / {reliability.duplicate_packets}",
                ThemeRole.TEXT_PRIMARY,
            ),
            (
                "RTP late / malformed",
                f"{reliability.late_packets} / {reliability.malformed_packets}",
                ThemeRole.TEXT_PRIMARY,
            ),
            (
                "Source / SSRC",
                (f"{reliability.unexpected_source_packets} / {reliability.ssrc_mismatch_packets}"),
                ThemeRole.TEXT_PRIMARY,
            ),
            (
                "Receive / callback",
                f"{reliability.receive_errors} / {reliability.callback_errors}",
                ThemeRole.TEXT_PRIMARY,
            ),
            (
                "Timestamp gaps",
                str(reliability.timestamp_discontinuities),
                ThemeRole.TEXT_PRIMARY,
            ),
            ("Audio control", detail, ThemeRole.TEXT_PRIMARY),
        )

    def _tui_audio_panel(self) -> Text:
        session = self._tui_audio_session
        snapshot = self._audio_snapshot
        assert session is not None
        assert snapshot is not None
        reliability = snapshot.reliability
        saved_status = session.saved_playback_status
        if saved_status in {SavedPlaybackStatus.PLAYING, SavedPlaybackStatus.PAUSED}:
            live_playback = "SUSPENDED FOR SAVED PLAYBACK"
        elif session.live_playback_active:
            live_playback = "ON"
        elif session.live_playback_enabled:
            live_playback = "WAITING"
        else:
            live_playback = "OFF"
        if saved_status is SavedPlaybackStatus.PLAYING:
            playback_device = "ACTIVE"
        elif saved_status is SavedPlaybackStatus.PAUSED:
            playback_device = "ACTIVE / PAUSED"
        elif session.live_playback_active:
            playback_device = "ACTIVE"
        elif session.playback_prepared:
            playback_device = "READY / MUTED"
        else:
            playback_device = "NOT STARTED"
        saved_path = session.saved_playback_path
        saved_playback = _state_label(saved_status.value)
        if saved_path is not None:
            saved_playback = f"{saved_playback} — {saved_path.name}"
        if snapshot.status is AudioSessionStatus.FAILED:
            status_role = ThemeRole.SEVERITY_ERROR
        elif snapshot.active:
            status_role = ThemeRole.STATE_RECORDING
        else:
            status_role = ThemeRole.TEXT_PRIMARY
        last_completed = session.last_completed
        recording_status = (
            _state_label(snapshot.status.value) if session.recording_enabled else "UNAVAILABLE"
        )
        if self._uses_short_layout() and not self._recording_library_visible:
            audio_detail = snapshot.error or self._audio_message
            if self._uses_short_split_layout():
                return self._panel(
                    (
                        "Live",
                        f"{live_playback} | device {playback_device}",
                        ThemeRole.TEXT_PRIMARY,
                    ),
                    ("Saved playback", saved_playback, ThemeRole.TEXT_PRIMARY),
                    ("Audio recording", recording_status, status_role),
                    (
                        "Session",
                        (
                            f"{snapshot.elapsed_seconds:.1f}s | "
                            f"{snapshot.packets} packets | "
                            f"{session.completed_recordings} completed"
                        ),
                        ThemeRole.TEXT_PRIMARY,
                    ),
                    (
                        "Audio",
                        (
                            f"{audio_detail} | loss/dup "
                            f"{reliability.packets_lost}/"
                            f"{reliability.duplicate_packets}"
                        ),
                        ThemeRole.TEXT_PRIMARY,
                    ),
                )
            return self._panel(
                (
                    "Live",
                    f"{live_playback} | device {playback_device}",
                    ThemeRole.TEXT_PRIMARY,
                ),
                (
                    "Saved / audio recording",
                    f"{saved_playback} | {recording_status}",
                    status_role,
                ),
                (
                    "Session",
                    (
                        f"{snapshot.elapsed_seconds:.1f}s | "
                        f"{snapshot.packets} packets | "
                        f"{session.completed_recordings} completed"
                    ),
                    ThemeRole.TEXT_PRIMARY,
                ),
                (
                    "Audio",
                    (
                        f"{audio_detail} | loss/dup "
                        f"{reliability.packets_lost}/"
                        f"{reliability.duplicate_packets}"
                    ),
                    ThemeRole.TEXT_PRIMARY,
                ),
            )

        rows: list[tuple[str, str, ThemeRole]] = [
            ("Live playback", live_playback, ThemeRole.TEXT_PRIMARY),
            ("Playback device", playback_device, ThemeRole.TEXT_PRIMARY),
            ("Saved playback", saved_playback, ThemeRole.TEXT_PRIMARY),
            ("Audio recording", recording_status, status_role),
            (
                "Elapsed",
                f"{snapshot.elapsed_seconds:.1f} seconds",
                ThemeRole.TEXT_PRIMARY,
            ),
            ("Output", str(snapshot.output_path), ThemeRole.TEXT_PRIMARY),
            (
                "Packets / samples",
                f"{snapshot.packets} / {snapshot.samples}",
                ThemeRole.TEXT_PRIMARY,
            ),
            (
                "Completed this session",
                str(session.completed_recordings),
                ThemeRole.TEXT_PRIMARY,
            ),
            (
                "Last completed",
                last_completed.path.name if last_completed is not None else "-",
                ThemeRole.TEXT_PRIMARY,
            ),
            (
                "RTP loss / duplicate",
                f"{reliability.packets_lost} / {reliability.duplicate_packets}",
                ThemeRole.TEXT_PRIMARY,
            ),
            ("Audio control", snapshot.error or self._audio_message, ThemeRole.TEXT_PRIMARY),
        ]
        playback_statistics = session.playback_statistics
        if playback_statistics is not None:
            rows.append(
                (
                    "Playback underflow / dropped",
                    (
                        f"{playback_statistics.underflows} / "
                        f"{playback_statistics.bytes_dropped} bytes"
                    ),
                    ThemeRole.TEXT_PRIMARY,
                )
            )
        if self._recording_library_visible:
            entries = session.recordings
            self._recording_library_index = min(
                self._recording_library_index,
                max(0, len(entries) - 1),
            )
            rows.append(
                (
                    "Recordings",
                    f"{len(entries)} newest first",
                    ThemeRole.TEXT_PRIMARY,
                )
            )
            if not entries:
                rows.append((">", "No compatible WAV recordings", ThemeRole.TEXT_PRIMARY))
            else:
                start = max(
                    0,
                    min(
                        self._recording_library_index - 2,
                        max(0, len(entries) - 5),
                    ),
                )
                for index in range(start, min(start + 5, len(entries))):
                    entry = entries[index]
                    marker = ">" if index == self._recording_library_index else " "
                    rows.append(
                        (
                            f"{marker} {index + 1}",
                            (
                                f"{entry.recorded_at:%Y-%m-%d %H:%M:%S} | "
                                f"{entry.duration_seconds:.1f}s | "
                                f"{_size_display(entry.size_bytes)} | {entry.path.name}"
                            ),
                            ThemeRole.TEXT_PRIMARY,
                        )
                    )
        return self._panel(*rows)

    def _state_panel(
        self,
        presentation: ScannerPresentation,
        roles: PresentationThemeRoles,
    ) -> Text:
        muted_role = roles.muted or ThemeRole.TEXT_PRIMARY
        recording_role = roles.recording or ThemeRole.TEXT_PRIMARY
        return self._panel(
            ("Activity", _state_label(presentation.activity.value), roles.activity),
            ("Signal", _signal_display(presentation), roles.signal),
            ("Hold", _hold_display(self._snapshot, presentation), roles.hold),
            ("Mute", _boolean_state(presentation.muted, "MUTED", "UNMUTED"), muted_role),
            (
                "Scanner recording",
                _boolean_state(presentation.recording, "RECORDING", "OFF"),
                recording_role,
            ),
        )

    def _transition_display(self, key: str, value: str) -> str:
        return f"{value} @ {self._transition_stamp(key, value)}"

    def _transition_stamp(self, key: str, value: str) -> str:
        """When this TUI observed the displayed label, not measured link uptime."""
        if self._transition_values.get(key) != value:
            self._transition_values[key] = value
            # Freeze the observation even when the clock is unavailable: a
            # later refresh cannot invent a start time for an unchanged label.
            self._transition_since[key] = local_timestamp(self._now)
        return self._transition_since[key]

    def _panel(
        self, *rows: tuple[str, str, ThemeRole], separator: str = "\n"
    ) -> Text:
        output = Text()
        label_style = rich_style(self._palette.resolve(ThemeRole.TEXT_MUTED))
        for index, (label, value, role) in enumerate(rows):
            if index:
                output.append(separator)
            output.append(f"{label}: ", style=label_style)
            output.append(value, style=rich_style(self._palette.resolve(role)))
        return output

    def _apply_theme_class(self) -> None:
        if self._applied_theme_screen_class is not None:
            self.screen.remove_class(self._applied_theme_screen_class)
        if self._theme_screen_class is not None:
            self.screen.add_class(self._theme_screen_class)
        self._applied_theme_screen_class = self._theme_screen_class


def run_tui(
    *,
    endpoint: str,
    model: str,
    firmware: str,
    connection_target: str | None = None,
    snapshot: RadioStateSnapshot,
    radio: ScannerTuiRadio,
    audio_session: AudioRecordingSession | TuiAudioSession | None = None,
    interval_ms: int,
    stale_after: float,
    psi_auto_recover: bool = True,
    psi_recover_after: float = 10.0,
    psi_recovery_cooldown: float = 60.0,
    connected: bool | None,
    palette: ThemePalette,
    screen_class: str | None = None,
    managed_stylesheet: str | None = None,
    terminal_failure_subscribe: TerminalFailureSubscribe | None = None,
    display_source: DisplayFrameSource | None = None,
    supplemental_display_source: SupplementalFrameSource | None = None,
    front_panel_inventory: Mapping[str, object] | None = None,
    daemon_version_source: Callable[[], str | None] | None = None,
    daemon_link_since_source: Callable[[], float | None] | None = None,
    waterfall_client_factory: TuiWaterfallClientFactory | None = None,
    startup_view: TuiStartupView = "dashboard",
    log_buffer: TuiLogBuffer | None = None,
) -> None:
    """Launch the Textual interface from one renderer-neutral initial snapshot."""

    app = ScannerTuiApp(
        ScannerIdentity(
            endpoint=endpoint,
            model=model,
            firmware=firmware,
            connection_target=connection_target,
        ),
        snapshot,
        radio=radio,
        daemon_version_source=daemon_version_source,
        daemon_link_since_source=daemon_link_since_source,
        audio_session=audio_session,
        log_buffer=log_buffer,
        interval_ms=interval_ms,
        stale_after=stale_after,
        psi_auto_recover=psi_auto_recover,
        psi_recover_after=psi_recover_after,
        psi_recovery_cooldown=psi_recovery_cooldown,
        connected=connected,
        palette=palette,
        screen_class=screen_class,
        managed_stylesheet=managed_stylesheet,
        terminal_failure_subscribe=terminal_failure_subscribe,
        display_source=display_source,
        supplemental_display_source=supplemental_display_source,
        front_panel_inventory=front_panel_inventory,
        waterfall_client_factory=waterfall_client_factory,
        startup_view=startup_view,
    )
    try:
        app.run()
    finally:
        app._shutdown_started.set()
        app.stop_audio()
        app.stop_live_updates()
        app.stop_controls()
        if app._mimic_reader is not None:
            app._mimic_reader.close(wait=True)
        if app._waterfall_screen is not None:
            app._waterfall_screen.reader.close(wait=True)


def _display(value: object | None) -> str:
    return "-" if value is None or str(value).strip() == "" else str(value)


def _signal_display(presentation: ScannerPresentation) -> str:
    signal = _state_label(presentation.signal.value)
    if presentation.raw_signal is not None:
        signal = f"{signal} ({presentation.raw_signal})"
    return signal


def _rssi_display(value: float | None) -> str:
    return "-" if value is None else f"{value:g}"


def _level_display(value: int | None, maximum: int) -> str:
    if value is None:
        return "-"
    return f"{value}/{maximum}"


def _size_display(value: int) -> str:
    if value < 1024:
        return f"{value} B"
    if value < 1024 * 1024:
        return f"{value / 1024:.1f} KiB"
    return f"{value / (1024 * 1024):.1f} MiB"


def _state_label(value: str) -> str:
    return value.replace("_", " ").upper()


def _hold_display(
    snapshot: RadioStateSnapshot,
    presentation: ScannerPresentation,
) -> str:
    scopes = tuple(
        label
        for label, value in (
            ("SYSTEM", snapshot.system_hold),
            ("DEPARTMENT", snapshot.department_hold),
            ("SITE", snapshot.site_hold),
            ("CHANNEL", snapshot.channel_hold),
        )
        if value is not None and value.strip().casefold() == "on"
    )
    if scopes:
        return " + ".join(scopes)
    return _state_label(presentation.hold.value)


def _boolean_state(value: bool | None, true_text: str, false_text: str) -> str:
    if value is None:
        return "UNKNOWN"
    return true_text if value else false_text
