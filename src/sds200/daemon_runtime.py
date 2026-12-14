from __future__ import annotations

import logging
import threading
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from math import isfinite
from time import monotonic
from typing import Protocol, Self, cast

from . import __version__
from .audio_sinks import (
    AudioFanoutSession,
    AudioFanoutSnapshot,
    PcmSink,
    PcmSinkRouter,
    PcmSinkRouterSnapshot,
)
from .daemon_display_read_research import (
    DisplayReadResearchAttempt,
    DisplayReadResearchPolicy,
    DisplayReadResearchResult,
    _DisplayResearchScanner,
    display_read_timeout,
)
from .daemon_front_panel_control import (
    QualifiedMenuControlPolicy,
    QualifiedMenuScanner,
    execute_qualified_menu_press,
)
from .daemon_front_panel_research import (
    FrontPanelResearchAttempt,
    FrontPanelResearchPolicy,
    FrontPanelResearchResult,
    _FrontPanelResearchScanner,
    front_panel_research_timeout,
)
from .daemon_system_status_research import (
    SystemStatusResearchAttempt,
    SystemStatusResearchPolicy,
    SystemStatusResearchResult,
    _ResearchScanner,
    research_timeout,
)
from .events import EventBus
from .exceptions import (
    CommandRejectedError,
    CommandTimeoutError,
    DaemonControlBusyError,
    DaemonControlUnavailableError,
    UnsupportedScannerFeatureError,
)
from .models import ScannerInfo
from .radio import SDSScanner, _PsiActivityObservation
from .state import RadioStateSnapshot
from .waterfall_session import WaterfallSessionState

logger = logging.getLogger(__name__)


class DaemonRuntimeState(StrEnum):
    """Lifecycle state for one renderer-neutral ownership runtime."""

    IDLE = "idle"
    STARTING = "starting"
    RUNNING = "running"
    STOPPING = "stopping"
    STOPPED = "stopped"
    FAILED = "failed"


class DaemonControlOperation(StrEnum):
    """Capability-checked scanner controls owned by one daemon runtime."""

    HOLD = "scanner.hold"
    HOLD_STATE = "scanner.hold_state"
    NEXT = "scanner.next"
    PREVIOUS = "scanner.previous"
    RECONNECT = "scanner.reconnect"
    VOLUME_SET = "scanner.volume_set"
    SQUELCH_SET = "scanner.squelch_set"
    FRONT_PANEL_PRESS = "scanner.front_panel.press"


DAEMON_HOLD_STATE_DEFAULT_TIMEOUT = 4.0
_HOLD_STATE_FIELDS = {
    "system": "system_hold",
    "department": "department_hold",
    "site": "site_hold",
    "channel": "channel_hold",
}
_HOLD_STATE_INDEX_FIELDS = {
    "system": "system_index",
    "department": "department_index",
    "site": "site_index",
    "channel": "channel_index",
}
_HOLD_STATE_KEYS = {
    "system": ("A",),
    "department": ("B",),
    "site": ("F", "B"),
    "channel": ("C",),
}
_SCANNER_INDEX_UNAVAILABLE = (1 << 32) - 1


class _RadioStateLike(Protocol):
    @property
    def snapshot(self) -> RadioStateSnapshot: ...


class _ScannerLike(Protocol):
    @property
    def endpoint(self) -> str: ...

    @property
    def connected(self) -> bool: ...

    @property
    def psi_active(self) -> bool: ...

    @property
    def supports_bounded_reconnect(self) -> bool: ...

    @property
    def state(self) -> _RadioStateLike: ...

    def on_psi(
        self,
        callback: Callable[[ScannerInfo], None],
    ) -> Callable[[], None]: ...

    def on_state(
        self,
        callback: Callable[[RadioStateSnapshot], None],
    ) -> Callable[[], None]: ...

    def on_connection(
        self,
        callback: Callable[[bool], None],
    ) -> Callable[[], None]: ...

    def get_model(self, *, timeout: float = 2.0) -> str: ...

    def get_firmware(self, *, timeout: float = 2.0) -> str: ...

    def get_scanner_info(
        self,
        *,
        timeout: float = 3.0,
    ) -> ScannerInfo: ...

    def press_hold_key(
        self,
        key_code: str,
        *,
        timeout: float = 2.0,
    ) -> None: ...

    def set_volume(self, level: int, *, timeout: float = 2.0) -> None: ...

    def set_squelch(self, level: int, *, timeout: float = 2.0) -> None: ...

    def get_volume(self, *, timeout: float = 2.0) -> int: ...

    def get_squelch(self, *, timeout: float = 2.0) -> int: ...

    def hold(
        self,
        target: str,
        first: str | int | None = None,
        second: str | int | None = None,
        *,
        timeout: float = 2.0,
    ) -> None: ...

    def next(
        self,
        target: str,
        first: str | int | None = None,
        second: str | int | None = None,
        *,
        count: int = 1,
        timeout: float = 2.0,
    ) -> None: ...

    def previous(
        self,
        target: str,
        first: str | int | None = None,
        second: str | int | None = None,
        *,
        count: int = 1,
        timeout: float = 2.0,
    ) -> None: ...

    def reconnect(self, *, timeout: float = 2.0) -> None: ...

    def connect(self) -> None: ...

    def start_scanner_info_push(
        self,
        interval_ms: int = 500,
        *,
        timeout: float = 3.0,
    ) -> object: ...

    def stop_scanner_info_push(self) -> None: ...

    def close(self) -> None: ...


class _WaterfallSessionLike(Protocol):
    @property
    def state(self) -> WaterfallSessionState: ...

    def recover(self, *, timeout: float | None = None) -> None: ...

    def poll(self) -> bool: ...


@dataclass(frozen=True, slots=True)
class DaemonRuntimeSnapshot:
    """Immutable operational state for one single-owner runtime."""

    state: DaemonRuntimeState
    scanner_endpoint: str
    scanner_model: str | None
    scanner_firmware: str | None
    scanner_connected: bool
    psi_interval_ms: int
    psi_active: bool
    radio_state: RadioStateSnapshot
    audio: AudioFanoutSnapshot
    router: PcmSinkRouterSnapshot
    started_at: datetime | None
    stopped_at: datetime | None
    state_changed_at: datetime
    transition_sequence: int
    last_failure_at: datetime | None
    last_error: str | None

    @property
    def active(self) -> bool:
        return self.state in {
            DaemonRuntimeState.STARTING,
            DaemonRuntimeState.RUNNING,
            DaemonRuntimeState.STOPPING,
        }

    def as_dict(self) -> dict[str, object]:
        return {
            "application_version": __version__,
            "state": self.state.value,
            "scanner_endpoint": self.scanner_endpoint,
            "scanner_model": self.scanner_model,
            "scanner_firmware": self.scanner_firmware,
            "scanner_connected": self.scanner_connected,
            "psi_interval_ms": self.psi_interval_ms,
            "psi_active": self.psi_active,
            "radio_state": asdict(self.radio_state),
            "audio": asdict(self.audio),
            "router": self.router.as_dict(),
            "started_at": (
                self.started_at.isoformat()
                if self.started_at is not None
                else None
            ),
            "stopped_at": (
                self.stopped_at.isoformat()
                if self.stopped_at is not None
                else None
            ),
            "state_changed_at": self.state_changed_at.isoformat(),
            "transition_sequence": self.transition_sequence,
            "last_failure_at": (
                self.last_failure_at.isoformat()
                if self.last_failure_at is not None
                else None
            ),
            "last_error": self.last_error,
        }


@dataclass(frozen=True, slots=True)
class DaemonControlResult:
    """Immutable authoritative completion of one daemon-owned scanner control."""

    sequence: int
    operation: DaemonControlOperation
    started_at: datetime
    completed_at: datetime
    snapshot: DaemonRuntimeSnapshot

    def __post_init__(self) -> None:
        if self.sequence <= 0:
            raise ValueError("Daemon control sequence must be greater than zero.")
        _require_aware_datetime(self.started_at)
        _require_aware_datetime(self.completed_at)
        if self.completed_at < self.started_at:
            raise ValueError(
                "Daemon control completion cannot precede its start time."
            )

    def as_dict(self) -> dict[str, object]:
        return {
            "sequence": self.sequence,
            "operation": self.operation.value,
            "started_at": self.started_at.isoformat(),
            "completed_at": self.completed_at.isoformat(),
            "snapshot": self.snapshot.as_dict(),
        }


@dataclass(frozen=True, slots=True)
class DaemonRuntimeTransition:
    """One ordered immutable runtime lifecycle transition."""

    sequence: int
    observed_at: datetime
    previous_state: DaemonRuntimeState
    state: DaemonRuntimeState
    snapshot: DaemonRuntimeSnapshot

    def as_dict(self) -> dict[str, object]:
        return {
            "sequence": self.sequence,
            "observed_at": self.observed_at.isoformat(),
            "previous_state": self.previous_state.value,
            "state": self.state.value,
            "snapshot": self.snapshot.as_dict(),
        }


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _require_aware_datetime(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Daemon runtime timestamps must be timezone-aware.")
    return value


def _require_positive_control_timeout(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError("Daemon control timeout must be a number.")
    normalized = float(value)
    if not isfinite(normalized) or normalized <= 0:
        raise ValueError(
            "Daemon control timeout must be finite and greater than zero."
        )
    return normalized


def _redacted_error_type(error: BaseException) -> str:
    return error.__class__.__name__


class DaemonRuntime:
    """Own serialized scanner controls, PSI, audio, and dynamic PCM sinks."""

    def __init__(
        self,
        scanner: _ScannerLike,
        audio: AudioFanoutSession,
        router: PcmSinkRouter,
        *,
        psi_interval_ms: int = 500,
        psi_timeout: float = 3.0,
        psi_auto_recover: bool = True,
        allow_degraded_psi_startup: bool = False,
        psi_recover_after: float = 10.0,
        psi_recovery_cooldown: float = 60.0,
        system_status_research: SystemStatusResearchPolicy | None = None,
        display_read_research: DisplayReadResearchPolicy | None = None,
        front_panel_research: FrontPanelResearchPolicy | None = None,
        front_panel_control: QualifiedMenuControlPolicy | None = None,
        clock: Callable[[], float] = monotonic,
        now: Callable[[], datetime] = _utc_now,
    ) -> None:
        if psi_interval_ms <= 0:
            raise ValueError("PSI interval must be greater than zero.")
        if psi_timeout <= 0:
            raise ValueError("PSI timeout must be greater than zero.")
        if type(psi_auto_recover) is not bool:
            raise TypeError("PSI auto recovery must be a boolean.")
        if type(allow_degraded_psi_startup) is not bool:
            raise TypeError(
                "Degraded PSI startup policy must be a boolean."
            )
        if psi_recover_after <= 0:
            raise ValueError(
                "PSI recovery threshold must be greater than zero."
            )
        if psi_recovery_cooldown < 0:
            raise ValueError(
                "PSI recovery cooldown must not be negative."
            )
        if not any(sink is router for sink in audio.sinks):
            raise ValueError(
                "Daemon runtime audio fanout must include its PCM sink router."
            )

        initial_at = _require_aware_datetime(now())
        self.scanner = scanner
        self.audio = audio
        self.router = router
        self.psi_interval_ms = psi_interval_ms
        self.psi_timeout = psi_timeout
        self.psi_auto_recover = psi_auto_recover
        self.allow_degraded_psi_startup = allow_degraded_psi_startup
        self.psi_recover_after = float(psi_recover_after)
        self.psi_recovery_cooldown = float(psi_recovery_cooldown)
        self._clock = clock
        self._now = now
        self._scanner_model: str | None = None
        self._scanner_firmware: str | None = None
        # Internal candidate owner only; never constructed by default startup.
        self._supplemental_acquisition: object | None = None
        self._supplemental_acquisition_used = False

        self.events = EventBus()
        # Sink changes serialize with startup and shutdown independently of
        # the lifecycle lock used by scanner controls.
        self._sink_lifecycle_lock = threading.RLock()
        self._lifecycle_lock = threading.RLock()
        self._control_lock = threading.Lock()
        self._state_lock = threading.RLock()
        self._pending_transitions: deque[DaemonRuntimeTransition] = deque()
        self._emitting_transitions = False
        self._started = False
        self._stopped = False
        self._state = DaemonRuntimeState.IDLE
        self._state_changed_at = initial_at
        self._started_at: datetime | None = None
        self._stopped_at: datetime | None = None
        self._transition_sequence = 0
        self._control_sequence = 0
        self._last_failure_at: datetime | None = None
        self._last_error: str | None = None
        self._psi_unsubscribe: Callable[[], None] | None = None
        self._last_psi_at: float | None = None
        self._last_psi_recovery_at: float | None = None
        if system_status_research is not None and not isinstance(
            system_status_research, SystemStatusResearchPolicy
        ):
            raise TypeError("System Status research requires an explicit policy.")
        self._system_status_research = (
            None if system_status_research is None
            else SystemStatusResearchAttempt(system_status_research)
        )
        if display_read_research is not None and not isinstance(
            display_read_research, DisplayReadResearchPolicy
        ):
            raise TypeError("Display-read research requires an explicit policy.")
        if front_panel_research is not None and not isinstance(
            front_panel_research, FrontPanelResearchPolicy
        ):
            raise TypeError("Front-panel research requires an explicit policy.")
        if front_panel_control is not None and not isinstance(
            front_panel_control, QualifiedMenuControlPolicy
        ):
            raise TypeError("Front-panel control requires an explicit qualified policy.")
        if sum(
            policy is not None
            for policy in (
                system_status_research,
                display_read_research,
                front_panel_research,
            )
        ) > 1:
            raise ValueError("Only one research policy may be enabled per runtime.")
        self._display_read_research = (
            None if display_read_research is None
            else DisplayReadResearchAttempt(display_read_research)
        )
        self._front_panel_research = (
            None if front_panel_research is None
            else FrontPanelResearchAttempt(front_panel_research)
        )
        self._front_panel_control = front_panel_control

    @property
    def running(self) -> bool:
        with self._state_lock:
            return self._state is DaemonRuntimeState.RUNNING

    def snapshot(self) -> DaemonRuntimeSnapshot:
        snapshot, _ = self._capture_snapshot()
        return snapshot

    def _capture_snapshot(
        self, *, include_psi_activity: bool = False,
    ) -> tuple[DaemonRuntimeSnapshot, _PsiActivityObservation | None]:
        """Capture the public snapshot and, when supported, its private PSI observation."""
        with self._state_lock:
            activity = (
                self.scanner._psi_activity_snapshot()
                if include_psi_activity and isinstance(self.scanner, SDSScanner)
                else None
            )
            cached = self._snapshot_locked(psi_activity=activity)
        snapshot = replace(
            cached,
            audio=self.audio.snapshot(),
            router=self.router.snapshot(),
        )
        return snapshot, activity

    @property
    def front_panel_control_available(self) -> bool:
        """Whether the exact qualified Menu capability was explicitly enabled."""

        return self._front_panel_control is not None

    def on_transition(
        self,
        callback: Callable[[DaemonRuntimeTransition], None],
    ) -> Callable[[], None]:
        return self.events.subscribe("transition", callback)

    def poll(self) -> None:
        "Recover interrupted waterfall demand and sustained silent PSI."

        self._recover_interrupted_waterfall()
        self._poll_running_waterfall()

        if not self.psi_auto_recover:
            return

        observed_at = self._clock()
        with self._state_lock:
            if (
                self._state is not DaemonRuntimeState.RUNNING
                or not self.scanner.connected
            ):
                return
            psi_active = self.scanner.psi_active
            last_psi_at = self._last_psi_at
            last_recovery_at = self._last_psi_recovery_at

        if not psi_active:
            if last_psi_at is None:
                if not self.allow_degraded_psi_startup:
                    return
            elif (
                max(0.0, observed_at - last_psi_at)
                < self.psi_recover_after
            ):
                return
            retry_delay = (
                self.psi_recover_after
                if last_psi_at is None
                else self.psi_recovery_cooldown
            )
            if (
                last_recovery_at is not None
                and observed_at - last_recovery_at < retry_delay
            ):
                return
            if self._control_lock.locked():
                return

            logger.warning(
                "daemon PSI stream inactive scanner=%s "
                "attempting_recovery=psi-start",
                self.scanner.endpoint,
            )
            try:
                self._start_inactive_psi()
            except (
                CommandRejectedError,
                CommandTimeoutError,
                DaemonControlUnavailableError,
            ) as error:
                completed_at = self._clock()
                with self._state_lock:
                    self._last_psi_recovery_at = completed_at
                logger.warning(
                    "daemon PSI recovery failed scanner=%s error=%s",
                    self.scanner.endpoint,
                    error.__class__.__name__,
                )
            else:
                completed_at = self._clock()
                with self._state_lock:
                    self._last_psi_recovery_at = completed_at
                logger.info(
                    "daemon PSI recovery completed scanner=%s",
                    self.scanner.endpoint,
                )
            return

        if last_psi_at is None:
            return

        age = max(0.0, observed_at - last_psi_at)
        if age < self.psi_recover_after:
            return
        if (
            last_recovery_at is not None
            and observed_at - last_recovery_at
            < self.psi_recovery_cooldown
        ):
            return

        # Browser/API mutations share this lock through _execute_control().
        # Do not turn a transient busy control plane into a recovery failure.
        if self._control_lock.locked():
            return

        with self._state_lock:
            if self._last_psi_at != last_psi_at:
                return

        recovery_kind = (
            "reconnect"
            if self.scanner.supports_bounded_reconnect
            else "psi-refresh"
        )
        logger.warning(
            "daemon PSI stream stale scanner=%s age_seconds=%.1f "
            "attempting_recovery=%s",
            self.scanner.endpoint,
            age,
            recovery_kind,
        )
        try:
            if self.scanner.supports_bounded_reconnect:
                self.reconnect(timeout=2.0)
            else:
                self._refresh_psi()
        except DaemonControlBusyError:
            return
        except Exception as error:
            completed_at = self._clock()
            with self._state_lock:
                self._last_psi_recovery_at = completed_at
            logger.warning(
                "daemon PSI recovery failed scanner=%s error=%s",
                self.scanner.endpoint,
                error.__class__.__name__,
            )
        else:
            completed_at = self._clock()
            with self._state_lock:
                self._last_psi_recovery_at = completed_at
            logger.info(
                "daemon PSI recovery completed scanner=%s",
                self.scanner.endpoint,
            )

    def _recover_interrupted_waterfall(self) -> None:
        candidate = getattr(self.scanner, "waterfall_session", None)
        if candidate is None:
            return
        session = cast(_WaterfallSessionLike, candidate)

        # Do not read session state while holding runtime state.  Waterfall
        # startup owns the session lock while it waits for the first scanner
        # records, and the scanner receive thread takes runtime state when an
        # interleaved PSI update arrives.  Reversing that order here would
        # prevent the receive thread from reaching the awaited GWF record.
        if session.state is not WaterfallSessionState.INTERRUPTED:
            return
        with self._state_lock:
            if (
                self._state is not DaemonRuntimeState.RUNNING
                or not self.scanner.connected
            ):
                return

        if not self._control_lock.acquire(blocking=False):
            return
        try:
            with self._state_lock:
                runtime_ready = (
                    self._state is DaemonRuntimeState.RUNNING
                    and self.scanner.connected
                )
            if (
                not runtime_ready
                or session.state is not WaterfallSessionState.INTERRUPTED
            ):
                return
            logger.warning(
                "daemon waterfall session interrupted scanner=%s "
                "attempting_recovery=waterfall-publication",
                self.scanner.endpoint,
            )
            try:
                session.recover(timeout=self.psi_timeout)
            except Exception as error:
                logger.warning(
                    "daemon waterfall recovery failed scanner=%s error=%s",
                    self.scanner.endpoint,
                    error.__class__.__name__,
                )
            else:
                logger.info(
                    "daemon waterfall recovery completed scanner=%s",
                    self.scanner.endpoint,
                )
        finally:
            self._control_lock.release()

    def _poll_running_waterfall(self) -> None:
        candidate = getattr(self.scanner, "waterfall_session", None)
        if candidate is None:
            return
        session = cast(_WaterfallSessionLike, candidate)

        if session.state is not WaterfallSessionState.RUNNING:
            return
        with self._state_lock:
            if (
                self._state is not DaemonRuntimeState.RUNNING
                or not self.scanner.connected
            ):
                return

        if not self._control_lock.acquire(blocking=False):
            return
        try:
            with self._state_lock:
                runtime_ready = (
                    self._state is DaemonRuntimeState.RUNNING
                    and self.scanner.connected
                )
            if (
                not runtime_ready
                or session.state is not WaterfallSessionState.RUNNING
            ):
                return
            try:
                session.poll()
            except Exception as error:
                logger.warning(
                    "daemon waterfall polling failed scanner=%s error=%s",
                    self.scanner.endpoint,
                    error.__class__.__name__,
                )
        finally:
            self._control_lock.release()

    def _observe_psi(self, info: ScannerInfo) -> None:
        del info
        with self._state_lock:
            self._last_psi_at = self._clock()

    def hold_state(
        self,
        scope: str,
        held: bool,
        *,
        timeout: float = DAEMON_HOLD_STATE_DEFAULT_TIMEOUT,
    ) -> DaemonControlResult:
        if not isinstance(scope, str):
            raise TypeError("Scanner hold scope must be a string.")
        normalized_scope = scope.strip().lower()
        if normalized_scope not in _HOLD_STATE_FIELDS:
            choices = ", ".join(_HOLD_STATE_FIELDS)
            raise ValueError(
                f"Scanner hold scope must be one of: {choices}."
            )
        if type(held) is not bool:
            raise TypeError("Scanner held state must be a boolean.")

        field = _HOLD_STATE_FIELDS[normalized_scope]
        index_field = _HOLD_STATE_INDEX_FIELDS[normalized_scope]
        key_codes = _HOLD_STATE_KEYS[normalized_scope]
        desired = "On" if held else "Off"

        def read_authoritative_state(deadline: float) -> RadioStateSnapshot:
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise CommandTimeoutError(
                    "Daemon hold-state control timed out "
                    "before scanner state read."
                )
            self.scanner.get_scanner_info(timeout=remaining)
            return self.scanner.state.snapshot

        def apply_with_deadline(remaining: float) -> None:
            deadline = monotonic() + remaining
            initial = read_authoritative_state(deadline)
            current = getattr(initial, field)
            if current not in {"On", "Off"}:
                raise DaemonControlUnavailableError(
                    f"Daemon {normalized_scope} hold state is unavailable."
                )
            if current == desired:
                return

            if held:
                index = getattr(initial, index_field)
                if (
                    type(index) is not int
                    or not 0 <= index < _SCANNER_INDEX_UNAVAILABLE
                ):
                    raise DaemonControlUnavailableError(
                        f"Daemon {normalized_scope} selection is unavailable."
                    )

            for key_code in key_codes:
                key_remaining = deadline - monotonic()
                if key_remaining <= 0:
                    raise CommandTimeoutError(
                        "Daemon hold-state control timed out "
                        "before key execution."
                    )
                self.scanner.press_hold_key(
                    key_code,
                    timeout=key_remaining,
                )

            while True:
                observed = read_authoritative_state(deadline)
                if getattr(observed, field) == desired:
                    return

        return self._execute_control(
            DaemonControlOperation.HOLD_STATE,
            timeout,
            apply_with_deadline,
        )

    def hold(
        self,
        target: str,
        first: str | int | None = None,
        second: str | int | None = None,
        *,
        timeout: float = 2.0,
    ) -> DaemonControlResult:
        return self._execute_control(
            DaemonControlOperation.HOLD,
            timeout,
            lambda remaining: self.scanner.hold(
                target,
                first,
                second,
                timeout=remaining,
            ),
        )

    def next(
        self,
        target: str,
        first: str | int | None = None,
        second: str | int | None = None,
        *,
        count: int = 1,
        timeout: float = 2.0,
    ) -> DaemonControlResult:
        return self._execute_control(
            DaemonControlOperation.NEXT,
            timeout,
            lambda remaining: self.scanner.next(
                target,
                first,
                second,
                count=count,
                timeout=remaining,
            ),
        )

    def previous(
        self,
        target: str,
        first: str | int | None = None,
        second: str | int | None = None,
        *,
        count: int = 1,
        timeout: float = 2.0,
    ) -> DaemonControlResult:
        return self._execute_control(
            DaemonControlOperation.PREVIOUS,
            timeout,
            lambda remaining: self.scanner.previous(
                target,
                first,
                second,
                count=count,
                timeout=remaining,
            ),
        )

    def set_volume(
        self,
        level: int,
        *,
        timeout: float = 2.0,
    ) -> DaemonControlResult:
        return self._set_level(
            DaemonControlOperation.VOLUME_SET,
            "volume",
            level,
            timeout=timeout,
            setter=self.scanner.set_volume,
            getter=self.scanner.get_volume,
        )

    def set_squelch(
        self,
        level: int,
        *,
        timeout: float = 2.0,
    ) -> DaemonControlResult:
        return self._set_level(
            DaemonControlOperation.SQUELCH_SET,
            "squelch",
            level,
            timeout=timeout,
            setter=self.scanner.set_squelch,
            getter=self.scanner.get_squelch,
        )

    def press_front_panel(
        self,
        key: object,
        *,
        timeout: float = 2.0,
    ) -> DaemonControlResult:
        """Press the one qualified key after fresh server-side preflights."""

        from .front_panel_keys import FrontPanelKey

        if type(key) is not FrontPanelKey or key is not FrontPanelKey.MENU:
            raise ValueError("Only the qualified Menu key is available.")
        policy = self._front_panel_control
        if policy is None:
            raise UnsupportedScannerFeatureError(
                "Qualified Menu control is not enabled."
            )
        return self._execute_control(
            DaemonControlOperation.FRONT_PANEL_PRESS,
            timeout,
            lambda remaining: execute_qualified_menu_press(
                cast(QualifiedMenuScanner, self.scanner),
                policy,
                timeout=remaining,
                clock=self._clock,
            ),
        )

    def _set_level(
        self,
        operation: DaemonControlOperation,
        field: str,
        level: int,
        *,
        timeout: float,
        setter: Callable[..., None],
        getter: Callable[..., int],
    ) -> DaemonControlResult:
        if type(level) is not int:
            raise TypeError(f"Scanner {field} level must be an integer.")

        def apply_and_confirm(remaining: float) -> None:
            deadline = monotonic() + remaining
            setter(level, timeout=remaining)
            while True:
                confirmation_timeout = deadline - monotonic()
                if confirmation_timeout <= 0:
                    raise CommandTimeoutError(
                        f"Daemon {field} control timed out before state confirmation."
                    )
                observed = getter(timeout=confirmation_timeout)
                if observed == level:
                    return

        return self._execute_control(
            operation,
            timeout,
            apply_and_confirm,
        )

    def _start_inactive_psi(self) -> None:
        """Start an inactive PSI push without reopening scanner control."""

        with self._control_lock:
            if not self.scanner.connected:
                raise DaemonControlUnavailableError(
                    "Daemon PSI start requires a connected scanner."
                )
            if self.scanner.psi_active:
                return

            self.scanner.start_scanner_info_push(
                self.psi_interval_ms,
                timeout=self.psi_timeout,
            )

    def _refresh_psi(self) -> None:
        """Restart only the active PSI push without reopening scanner control."""

        with self._control_lock:
            if not self.scanner.connected:
                raise DaemonControlUnavailableError(
                    "Daemon PSI refresh requires a connected scanner."
                )
            if not self.scanner.psi_active:
                raise DaemonControlUnavailableError(
                    "Daemon PSI refresh requires an active PSI stream."
                )

            self.scanner.stop_scanner_info_push()
            self.scanner.start_scanner_info_push(
                self.psi_interval_ms,
                timeout=self.psi_timeout,
            )

    def reconnect(
        self,
        *,
        timeout: float = 2.0,
    ) -> DaemonControlResult:
        def reconnect_with_deadline(remaining: float) -> None:
            if not self.scanner.supports_bounded_reconnect:
                raise UnsupportedScannerFeatureError(
                    "Daemon reconnect requires a directly owned bounded "
                    "network control transport."
                )
            self.scanner.reconnect(timeout=remaining)

        return self._execute_control(
            DaemonControlOperation.RECONNECT,
            timeout,
            reconnect_with_deadline,
            requires_connection=False,
        )

    def start(self) -> None:
        caught: BaseException | None = None

        with self._runtime_lifecycle():
            with self._state_lock:
                if self._started:
                    if self._stopped:
                        raise RuntimeError(
                            "Daemon runtimes can only be started once."
                        )
                    return
                self._started = True
                self._transition_locked(DaemonRuntimeState.STARTING)

            scanner_attempted = False
            psi_attempted = False
            audio_attempted = False

            try:
                scanner_attempted = True
                self.scanner.connect()
                self._probe_scanner_identity()
                self._psi_unsubscribe = self.scanner.on_psi(
                    self._observe_psi
                )

                psi_attempted = True
                try:
                    self.scanner.start_scanner_info_push(
                        self.psi_interval_ms,
                        timeout=self.psi_timeout,
                    )
                except (
                    CommandRejectedError,
                    CommandTimeoutError,
                ) as error:
                    if not self.allow_degraded_psi_startup:
                        raise
                    with self._state_lock:
                        self._last_psi_recovery_at = self._clock()
                    logger.warning(
                        "daemon PSI startup deferred scanner=%s error=%s",
                        self.scanner.endpoint,
                        error.__class__.__name__,
                    )
                else:
                    with self._state_lock:
                        self._last_psi_at = self._clock()

                audio_attempted = True
                self.audio.start()
            except BaseException as error:
                caught = error
                cleanup_failures: list[BaseException] = []

                if audio_attempted:
                    self._cleanup_step(
                        "audio fanout",
                        self.audio.stop,
                        cleanup_failures,
                    )
                if psi_attempted and self.scanner.psi_active:
                    self._cleanup_step(
                        "PSI stream",
                        self.scanner.stop_scanner_info_push,
                        cleanup_failures,
                    )
                psi_unsubscribe = self._psi_unsubscribe
                self._psi_unsubscribe = None
                if psi_unsubscribe is not None:
                    self._cleanup_step(
                        "PSI observer",
                        psi_unsubscribe,
                        cleanup_failures,
                    )
                if scanner_attempted:
                    self._cleanup_step(
                        "scanner control",
                        self.scanner.close,
                        cleanup_failures,
                    )

                observed_at = _require_aware_datetime(self._now())
                with self._state_lock:
                    self._stopped = True
                    self._stopped_at = observed_at
                    self._last_failure_at = observed_at
                    self._last_error = _redacted_error_type(error)
                    self._transition_locked(
                        DaemonRuntimeState.FAILED,
                        observed_at=observed_at,
                    )
            else:
                observed_at = _require_aware_datetime(self._now())
                with self._state_lock:
                    self._started_at = observed_at
                    self._transition_locked(
                        DaemonRuntimeState.RUNNING,
                        observed_at=observed_at,
                    )

        self._emit_pending_transitions()
        if caught is not None:
            raise caught

        logger.info(
            "daemon runtime started scanner=%s audio=%s psi_interval_ms=%d",
            self.scanner.endpoint,
            self.audio.lifecycle_snapshot().endpoint,
            self.psi_interval_ms,
        )

    def _probe_scanner_identity(self) -> None:
        model = self._probe_scanner_identity_value(
            "model",
            self.scanner.get_model,
        )
        firmware = self._probe_scanner_identity_value(
            "firmware",
            self.scanner.get_firmware,
        )
        with self._state_lock:
            self._scanner_model = model
            self._scanner_firmware = firmware

    def _probe_scanner_identity_value(
        self,
        name: str,
        operation: Callable[..., object],
    ) -> str | None:
        try:
            value = str(operation()).strip()
        except Exception as error:
            logger.warning(
                "daemon scanner identity probe failed scanner=%s "
                "field=%s error=%s",
                self.scanner.endpoint,
                name,
                error.__class__.__name__,
            )
            return None
        if value:
            return value
        logger.warning(
            "daemon scanner identity probe returned an empty value "
            "scanner=%s field=%s",
            self.scanner.endpoint,
            name,
        )
        return None

    def stop(self) -> None:
        failures: list[BaseException] = []

        with self._runtime_lifecycle():
            with self._state_lock:
                if not self._started or self._stopped:
                    return
                self._transition_locked(DaemonRuntimeState.STOPPING)

            self._cleanup_step("audio fanout", self.audio.stop, failures)
            if self.scanner.psi_active:
                self._cleanup_step(
                    "PSI stream",
                    self.scanner.stop_scanner_info_push,
                    failures,
                )
            psi_unsubscribe = self._psi_unsubscribe
            self._psi_unsubscribe = None
            if psi_unsubscribe is not None:
                self._cleanup_step(
                    "PSI observer",
                    psi_unsubscribe,
                    failures,
                )
            self._cleanup_step("scanner control", self.scanner.close, failures)

            observed_at = _require_aware_datetime(self._now())
            with self._state_lock:
                self._stopped = True
                self._stopped_at = observed_at
                if failures:
                    self._last_failure_at = observed_at
                    self._last_error = _redacted_error_type(failures[0])
                    terminal_state = DaemonRuntimeState.FAILED
                else:
                    terminal_state = DaemonRuntimeState.STOPPED
                self._transition_locked(
                    terminal_state,
                    observed_at=observed_at,
                )

        self._emit_pending_transitions()

        with self._state_lock:
            snapshot = self._snapshot_locked()
        logger.info(
            "daemon runtime stopped scanner=%s state=%s",
            snapshot.scanner_endpoint,
            snapshot.state.value,
        )
        if failures:
            raise failures[0]

    def close(self) -> None:
        self.stop()

    @contextmanager
    def _runtime_lifecycle(self) -> Iterator[None]:
        while True:
            with self._sink_lifecycle_lock:
                if self._lifecycle_lock.acquire(blocking=False):
                    try:
                        yield
                    finally:
                        self._lifecycle_lock.release()
                    return

            # A scanner control can synchronously dispatch a listener that
            # changes sinks. Leave the sink lock free while that control runs.
            with self._lifecycle_lock:
                pass

    def attach_sink(self, sink: PcmSink) -> None:
        with self._sink_lifecycle_lock:
            with self._state_lock:
                if self._stopped:
                    raise RuntimeError(
                        "Cannot attach a sink to a stopped daemon runtime."
                    )
            self.router.attach(sink)

    def detach_sink(
        self,
        sink: PcmSink,
        *,
        stop: bool = True,
        raise_on_failure: bool = False,
    ) -> None:
        with self._sink_lifecycle_lock:
            self.router.detach(
                sink,
                stop=stop,
                raise_on_failure=raise_on_failure,
            )

    def __enter__(self) -> Self:
        self.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.stop()

    def _execute_control(
        self,
        operation: DaemonControlOperation,
        timeout: float,
        action: Callable[[float], None],
        *,
        requires_connection: bool = True,
    ) -> DaemonControlResult:
        with self._control_scope(timeout, requires_connection=requires_connection) as remaining:
            started_at = _require_aware_datetime(self._now())
            action(remaining)
            completed_at = _require_aware_datetime(self._now())
            with self._state_lock:
                self._control_sequence += 1
                return DaemonControlResult(
                    sequence=self._control_sequence,
                    operation=operation,
                    started_at=started_at,
                    completed_at=completed_at,
                    snapshot=self._snapshot_locked(),
                )

    def run_system_status_research(
        self, *, operator_ready: bool, timeout: float = 6.0
    ) -> SystemStatusResearchResult:
        """Internal opt-in qualification, never advertised as a daemon control.

        The research policy must have been explicitly supplied at construction;
        ordinary CLI/config/API startup never supplies one. This does not manage
        the ongoing analysis mode or implement a remote return-to-scan action.
        """
        if self._system_status_research is None:
            raise UnsupportedScannerFeatureError("System Status research is disabled.")
        normalized = research_timeout(timeout)
        with self._control_scope(normalized) as remaining:
            return self._system_status_research.run(
                cast(_ResearchScanner, self.scanner),
                operator_ready=operator_ready,
                timeout=remaining,
            )

    def run_display_read_research(
        self, *, operator_ready: bool, timeout: float = 6.0
    ) -> DisplayReadResearchResult:
        """One opt-in GET qualification; not a public daemon control or poller."""
        if self._display_read_research is None:
            raise UnsupportedScannerFeatureError("Display-read research is disabled.")
        normalized = display_read_timeout(timeout)
        with self._control_scope(normalized) as remaining:
            return self._display_read_research.run(
                cast(_DisplayResearchScanner, self.scanner),
                operator_ready=operator_ready,
                timeout=remaining,
            )

    def run_front_panel_research(
        self, *, operator_ready: bool, timeout: float = 6.0
    ) -> FrontPanelResearchResult:
        """One opt-in key qualification; never a public daemon control."""
        if self._front_panel_research is None:
            raise UnsupportedScannerFeatureError("Front-panel research is disabled.")
        normalized = front_panel_research_timeout(timeout)
        with self._control_scope(normalized) as remaining:
            return self._front_panel_research.run(
                cast(_FrontPanelResearchScanner, self.scanner),
                operator_ready=operator_ready,
                timeout=remaining,
            )

    @contextmanager
    def _supplemental_read_scope(self, scanner: object) -> Iterator[bool]:
        """Internal optional reader gate; not a daemon API control or startup hook."""
        from .daemon_supplemental_reads import supplemental_read_scope

        with supplemental_read_scope(self, scanner) as ready:
            yield ready

    @contextmanager
    def _control_scope(
        self, timeout: float, *, requires_connection: bool = True
    ) -> Iterator[float]:
        normalized_timeout = _require_positive_control_timeout(timeout)
        deadline = monotonic() + normalized_timeout

        if not self._control_lock.acquire(blocking=False):
            raise DaemonControlBusyError(
                "Another daemon scanner control is already in progress."
            )

        lifecycle_acquired = False
        try:
            remaining = deadline - monotonic()
            if remaining <= 0 or not self._lifecycle_lock.acquire(
                timeout=max(0.0, remaining)
            ):
                raise CommandTimeoutError(
                    "Daemon scanner control timed out before execution."
                )
            lifecycle_acquired = True

            with self._state_lock:
                if self._state is not DaemonRuntimeState.RUNNING:
                    raise DaemonControlUnavailableError(
                        "Daemon scanner controls require a running runtime."
                    )
                if requires_connection and not self.scanner.connected:
                    raise DaemonControlUnavailableError(
                        "Daemon scanner controls require a connected scanner."
                    )

            remaining = deadline - monotonic()
            if remaining <= 0:
                raise CommandTimeoutError(
                    "Daemon scanner control timed out before execution."
                )

            yield remaining
        finally:
            if lifecycle_acquired:
                self._lifecycle_lock.release()
            self._control_lock.release()

    def _cleanup_step(
        self,
        name: str,
        action: Callable[[], None],
        failures: list[BaseException],
    ) -> None:
        try:
            action()
        except BaseException as error:
            failures.append(error)
            logger.exception("Daemon runtime cleanup failed component=%s", name)

    def _transition_locked(
        self,
        state: DaemonRuntimeState,
        *,
        observed_at: datetime | None = None,
    ) -> DaemonRuntimeTransition | None:
        if state is self._state:
            return None

        timestamp = _require_aware_datetime(
            self._now() if observed_at is None else observed_at
        )
        previous_state = self._state
        self._transition_sequence += 1
        self._state = state
        self._state_changed_at = timestamp

        transition = DaemonRuntimeTransition(
            sequence=self._transition_sequence,
            observed_at=timestamp,
            previous_state=previous_state,
            state=state,
            snapshot=self._snapshot_locked(),
        )
        self._pending_transitions.append(transition)
        return transition

    def _emit_pending_transitions(self) -> None:
        with self._state_lock:
            if self._emitting_transitions:
                return
            self._emitting_transitions = True

        while True:
            with self._state_lock:
                if not self._pending_transitions:
                    self._emitting_transitions = False
                    return
                transition = self._pending_transitions.popleft()

            try:
                self.events.emit("transition", transition)
            except BaseException:
                with self._state_lock:
                    self._emitting_transitions = False
                raise

    def _snapshot_locked(
        self, *, psi_activity: _PsiActivityObservation | None = None,
    ) -> DaemonRuntimeSnapshot:
        return DaemonRuntimeSnapshot(
            state=self._state,
            scanner_endpoint=self.scanner.endpoint,
            scanner_model=self._scanner_model,
            scanner_firmware=self._scanner_firmware,
            scanner_connected=self.scanner.connected,
            psi_interval_ms=self.psi_interval_ms,
            psi_active=self.scanner.psi_active if psi_activity is None else psi_activity.active,
            radio_state=self.scanner.state.snapshot,
            audio=self.audio.lifecycle_snapshot(),
            router=self.router.lifecycle_snapshot(),
            started_at=self._started_at,
            stopped_at=self._stopped_at,
            state_changed_at=self._state_changed_at,
            transition_sequence=self._transition_sequence,
            last_failure_at=self._last_failure_at,
            last_error=self._last_error,
        )
