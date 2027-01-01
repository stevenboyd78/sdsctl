from __future__ import annotations

import asyncio
import json
import re
import threading
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Self

import pytest
from fastapi.testclient import TestClient
from starlette.requests import ClientDisconnect
from starlette.types import Message, Scope
from textual.theme import BUILTIN_THEMES

import sds200.web_dashboard as web_dashboard
from sds200 import __version__
from sds200.daemon_api import DaemonApiOperation
from sds200.daemon_events import DaemonEvent, DaemonEventKind
from sds200.daemon_recording_file_client import DaemonRecordingFileRequestError
from sds200.daemon_recording_file_protocol import RecordingFileResponseStatus
from sds200.daemon_waterfall_protocol import (
    DaemonWaterfallRecord,
    DaemonWaterfallRecordKind,
)
from sds200.exceptions import (
    DaemonDisconnectedError,
    DaemonRequestError,
    DaemonUnavailableError,
)
from sds200.front_panel_keys import FrontPanelKey, front_panel_inventory_snapshot
from sds200.pcmu import PcmuPacket
from sds200.pcmu_protocol import encode_pcmu_delivery
from sds200.pcmu_subscriptions import PcmuPacketDelivery, PcmuPublication
from sds200.web_auth import WebDashboardAuthentication
from sds200.web_dashboard import (
    WEB_DASHBOARD_API_PROTOCOL,
    WEB_DASHBOARD_API_VERSION,
    WEB_DASHBOARD_UNAVAILABLE_DETAIL,
    create_web_dashboard_app,
)
from sds200.web_themes import BUILT_IN_WEB_THEME_IDS, built_in_web_theme_registry


class FakeDaemonApiClient:
    def remote_clients(self) -> dict[str, object]:
        assert self.hello_calls == 1
        return {"active": True, "clients": [{"client_id": "private-display"}]}

    def __init__(
        self,
        *,
        hello: Mapping[str, object] | None = None,
        snapshot: Mapping[str, object] | None = None,
        error: BaseException | None = None,
        recording_error: BaseException | None = None,
        control_error: BaseException | None = None,
        front_panel: Mapping[str, object] | None = None,
    ) -> None:
        self.hello_result = dict(hello or {})
        self.snapshot_result = dict(snapshot or {})
        self.error = error
        self.recording_error = recording_error
        self.control_error = control_error
        self.front_panel_result = dict(
            front_panel or front_panel_inventory_snapshot("SDS200")
        )
        self.entered = False
        self.closed = False
        self.hello_calls = 0
        self.snapshot_calls = 0
        self.front_panel_calls = 0
        self.recording_status_calls = 0
        self.recording_start_calls = 0
        self.recording_stop_calls = 0
        self.recordings_list_calls = 0
        self.control_calls: list[tuple[object, ...]] = []

    def __enter__(self) -> Self:
        self.entered = True
        return self

    def __exit__(
        self,
        exception_type: type[BaseException] | None,
        exception: BaseException | None,
        traceback: object,
    ) -> None:
        del exception_type, exception, traceback
        self.closed = True

    def hello(self) -> dict[str, object]:
        self.hello_calls += 1
        if self.error is not None:
            raise self.error
        return dict(self.hello_result)

    def runtime_snapshot(self) -> dict[str, object]:
        self.snapshot_calls += 1
        if self.error is not None:
            raise self.error
        return dict(self.snapshot_result)

    def front_panel_inventory(self) -> dict[str, object]:
        self.front_panel_calls += 1
        if self.error is not None:
            raise self.error
        return dict(self.front_panel_result)

    def press_front_panel(
        self,
        key: FrontPanelKey,
        *,
        timeout: float = 2.0,
    ) -> dict[str, object]:
        self.control_calls.append(("press_front_panel", key, timeout))
        self._raise_control_error()
        return self._control_result("scanner.front_panel.press")

    def recording_status(self) -> dict[str, object]:
        self.recording_status_calls += 1
        self._raise_recording_error()
        return {"status": "idle", "active": False}

    def recording_start(self) -> dict[str, object]:
        self.recording_start_calls += 1
        self._raise_recording_error()
        return {"status": "recording", "active": True}

    def recording_stop(self) -> dict[str, object]:
        self.recording_stop_calls += 1
        self._raise_recording_error()
        return {"status": "stopped", "active": False}

    def recordings_list(self) -> dict[str, object]:
        self.recordings_list_calls += 1
        self._raise_recording_error()
        return {
            "limit": 50,
            "total_entries": 1,
            "summary": {"managed_units": 1},
            "issues": [],
            "entries": [{"audio": "2026/test.wav"}],
        }

    def hold_state(
        self,
        scope: str,
        held: bool,
        *,
        timeout: float = 4.0,
    ) -> dict[str, object]:
        self.control_calls.append(("hold_state", scope, held, timeout))
        self._raise_control_error()
        return self._control_result("scanner.hold_state")

    def next(
        self,
        target: str,
        first: str | int | None = None,
        second: str | int | None = None,
        *,
        count: int = 1,
        timeout: float = 2.0,
    ) -> dict[str, object]:
        self.control_calls.append(
            ("next", target, first, second, count, timeout)
        )
        self._raise_control_error()
        return self._control_result("scanner.next")

    def previous(
        self,
        target: str,
        first: str | int | None = None,
        second: str | int | None = None,
        *,
        count: int = 1,
        timeout: float = 2.0,
    ) -> dict[str, object]:
        self.control_calls.append(
            ("previous", target, first, second, count, timeout)
        )
        self._raise_control_error()
        return self._control_result("scanner.previous")

    def reconnect(self, *, timeout: float = 2.0) -> dict[str, object]:
        self.control_calls.append(("reconnect", timeout))
        self._raise_control_error()
        return self._control_result("scanner.reconnect")

    def _control_result(self, operation: str) -> dict[str, object]:
        return {
            "sequence": len(self.control_calls),
            "operation": operation,
            "started_at": "2026-08-08T00:00:00+00:00",
            "completed_at": "2026-08-08T00:00:00+00:00",
            "snapshot": dict(self.snapshot_result),
        }

    def _raise_control_error(self) -> None:
        if self.control_error is not None:
            raise self.control_error

    def _raise_recording_error(self) -> None:
        if self.recording_error is not None:
            raise self.recording_error


class FakeDaemonRecordingFileDownload:
    def __init__(self, payload: bytes) -> None:
        self.content_length = len(payload)
        self._payload = payload
        self._offset = 0
        self.closed = False

    def read(self, size: int = -1) -> bytes:
        if self.closed:
            raise ValueError("closed")
        if size < 0:
            size = len(self._payload) - self._offset
        end = min(len(self._payload), self._offset + size)
        payload = self._payload[self._offset:end]
        self._offset = end
        if self._offset == len(self._payload):
            self.closed = True
        return payload

    def close(self) -> None:
        self.closed = True


class FakeDaemonRecordingFileClient:
    def __init__(
        self,
        *,
        payload: bytes = b"RIFFtest",
        error: BaseException | None = None,
    ) -> None:
        self.payload = payload
        self.error = error
        self.identifiers: list[str] = []
        self.downloads: list[FakeDaemonRecordingFileDownload] = []

    def open(self, identifier: str) -> FakeDaemonRecordingFileDownload:
        self.identifiers.append(identifier)
        if self.error is not None:
            raise self.error
        download = FakeDaemonRecordingFileDownload(self.payload)
        self.downloads.append(download)
        return download


class FakeDaemonEventClient:
    def __init__(
        self,
        *,
        events: list[DaemonEvent] | None = None,
        error: BaseException | None = None,
    ) -> None:
        self.events = list(events or [])
        self.error = error
        self.receive_calls = 0
        self.closed = False

    def receive(self) -> DaemonEvent:
        self.receive_calls += 1
        if self.error is not None:
            raise self.error
        if self.events:
            return self.events.pop(0)
        raise DaemonDisconnectedError("test event stream completed")

    def close(self) -> None:
        self.closed = True


class BlockingDaemonEventClient:
    def __init__(self) -> None:
        self.receive_started = threading.Event()
        self.release_receive = threading.Event()
        self.closed = False

    def receive(self) -> DaemonEvent:
        self.receive_started.set()
        self.release_receive.wait(timeout=5.0)
        raise DaemonDisconnectedError("test event stream cancelled")

    def close(self) -> None:
        self.closed = True
        self.release_receive.set()


class FakeDaemonPcmuClient:
    def __init__(
        self,
        *,
        deliveries: list[PcmuPacketDelivery] | None = None,
        connect_error: BaseException | None = None,
    ) -> None:
        self.deliveries = list(deliveries or [])
        self.connect_error = connect_error
        self.max_endpoint_bytes = 4096
        self.max_frame_bytes = 128 * 1024
        self.connect_calls = 0
        self.receive_calls = 0
        self.closed = False

    def connect(self) -> object:
        self.connect_calls += 1
        if self.connect_error is not None:
            raise self.connect_error
        return self

    def receive(self) -> PcmuPacketDelivery:
        self.receive_calls += 1
        if self.deliveries:
            return self.deliveries.pop(0)
        raise DaemonDisconnectedError("test PCMU stream completed")

    def close(self) -> None:
        self.closed = True


class BlockingDaemonPcmuClient:
    def __init__(self) -> None:
        self.max_endpoint_bytes = 4096
        self.max_frame_bytes = 128 * 1024
        self.receive_started = threading.Event()
        self.release_receive = threading.Event()
        self.closed = False

    def connect(self) -> object:
        return self

    def receive(self) -> PcmuPacketDelivery:
        self.receive_started.set()
        self.release_receive.wait(timeout=5.0)
        raise DaemonDisconnectedError("test PCMU stream cancelled")

    def close(self) -> None:
        self.closed = True
        self.release_receive.set()


class FakeDaemonWaterfallClient:
    def __init__(
        self,
        *,
        records: list[DaemonWaterfallRecord] | None = None,
        error: BaseException | None = None,
    ) -> None:
        self.records = list(records or [])
        self.error = error
        self.receive_calls = 0
        self.closed = False

    def receive(self) -> DaemonWaterfallRecord:
        self.receive_calls += 1
        if self.error is not None:
            raise self.error
        if self.records:
            return self.records.pop(0)
        raise DaemonDisconnectedError("test waterfall stream completed")

    def close(self) -> None:
        self.closed = True


class BlockingDaemonWaterfallClient:
    def __init__(self) -> None:
        self.receive_started = threading.Event()
        self.release_receive = threading.Event()
        self.closed = False

    def receive(self) -> DaemonWaterfallRecord:
        self.receive_started.set()
        self.release_receive.wait(timeout=5.0)
        raise DaemonDisconnectedError("test waterfall stream cancelled")

    def close(self) -> None:
        self.closed = True
        self.release_receive.set()


def waterfall_record(
    sequence: int,
    kind: DaemonWaterfallRecordKind,
    payload: Mapping[str, object],
) -> DaemonWaterfallRecord:
    return DaemonWaterfallRecord(
        sequence=sequence,
        observed_at=datetime(2026, 8, 28, tzinfo=UTC),
        kind=kind,
        payload=payload,
    )


def pcmu_delivery(
    stream_sequence: int,
    payload: bytes,
    *,
    packets_dropped: int = 0,
    payload_bytes_dropped: int = 0,
    overflows: int = 0,
) -> PcmuPacketDelivery:
    return PcmuPacketDelivery(
        publication=PcmuPublication(
            stream_sequence=stream_sequence,
            packet=PcmuPacket(
                endpoint="rtsp://192.0.2.25/au:scanner.au",
                sequence=stream_sequence,
                timestamp=stream_sequence * 160,
                ssrc=7,
                payload=payload,
            ),
        ),
        packets_dropped=packets_dropped,
        payload_bytes_dropped=payload_bytes_dropped,
        overflows=overflows,
    )


def test_web_dashboard_requires_callable_client_factory() -> None:
    with pytest.raises(
        TypeError,
        match="Daemon API client factory must be callable",
    ):
        create_web_dashboard_app(None)  # type: ignore[arg-type]


def test_web_dashboard_requires_callable_event_client_factory() -> None:
    with pytest.raises(
        TypeError,
        match="Daemon event client factory must be callable or None",
    ):
        create_web_dashboard_app(
            FakeDaemonApiClient,
            object(),  # type: ignore[arg-type]
        )


def test_web_dashboard_requires_callable_pcmu_client_factory() -> None:
    with pytest.raises(
        TypeError,
        match="Daemon PCMU client factory must be callable or None",
    ):
        create_web_dashboard_app(
            FakeDaemonApiClient,
            FakeDaemonEventClient,
            object(),  # type: ignore[arg-type]
        )


def test_web_dashboard_requires_callable_recording_file_client_factory() -> None:
    with pytest.raises(
        TypeError,
        match="Daemon recording-file client factory must be callable or None",
    ):
        create_web_dashboard_app(
            FakeDaemonApiClient,
            FakeDaemonEventClient,
            FakeDaemonPcmuClient,
            object(),  # type: ignore[arg-type]
        )


def test_web_dashboard_requires_callable_waterfall_client_factory() -> None:
    with pytest.raises(
        TypeError,
        match="Daemon waterfall client factory must be callable or None",
    ):
        create_web_dashboard_app(
            FakeDaemonApiClient,
            FakeDaemonEventClient,
            FakeDaemonPcmuClient,
            FakeDaemonRecordingFileClient,
            object(),  # type: ignore[arg-type]
        )


def test_web_dashboard_rejects_non_boolean_home_assistant_ingress() -> None:
    with pytest.raises(
        TypeError,
        match="Home Assistant Ingress setting must be boolean",
    ):
        create_web_dashboard_app(
            FakeDaemonApiClient,
            home_assistant_ingress=1,  # type: ignore[arg-type]
        )


def test_web_dashboard_rejects_invalid_display_audio_configuration() -> None:
    with pytest.raises(TypeError, match="Display-only audio setting must be boolean"):
        create_web_dashboard_app(
            FakeDaemonApiClient,
            display_audio=1,  # type: ignore[arg-type]
        )
    with pytest.raises(
        ValueError,
        match="Display-only audio requires authenticated LAN admission",
    ):
        create_web_dashboard_app(FakeDaemonApiClient, display_audio=True)
    authentication = WebDashboardAuthentication(
        "another fictional operator password",
        "https://scanner.example:8443",
    )
    with pytest.raises(
        ValueError,
        match="Display-only audio requires a display password or browser-device identity",
    ):
        create_web_dashboard_app(
            FakeDaemonApiClient,
            lan_authentication=authentication,
            display_audio=True,
        )


def test_web_dashboard_home_assistant_ingress_rejects_other_clients() -> None:
    def forbidden_factory() -> FakeDaemonApiClient:
        raise AssertionError("rejected ingress request must not reach daemon")

    app = create_web_dashboard_app(
        forbidden_factory,
        home_assistant_ingress=True,
    )

    with TestClient(
        app,
        client=("172.30.32.3", 50000),
    ) as client:
        response = client.get("/api/v1/status")

    assert response.status_code == 403
    assert response.json() == {
        "detail": (
            web_dashboard.WEB_DASHBOARD_HOME_ASSISTANT_INGRESS_FORBIDDEN_DETAIL
        )
    }
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_web_dashboard_home_assistant_ingress_allows_supervisor_client() -> None:
    def forbidden_factory() -> FakeDaemonApiClient:
        raise AssertionError("dashboard shell must not connect to daemon")

    app = create_web_dashboard_app(
        forbidden_factory,
        home_assistant_ingress=True,
    )

    with TestClient(
        app,
        client=(
            web_dashboard.WEB_DASHBOARD_HOME_ASSISTANT_INGRESS_CLIENT,
            50000,
        ),
    ) as client:
        shell = client.get("/")
        stylesheet = client.get("/assets/dashboard.css")
        docs = client.get("/api/v1/docs")

    for response in (shell, stylesheet, docs):
        assert response.status_code == 200
        assert "x-frame-options" not in response.headers
        content_security_policy = response.headers[
            "content-security-policy"
        ]
        assert "frame-ancestors 'self'" in content_security_policy
        assert "frame-ancestors 'none'" not in content_security_policy


def test_connected_clients_only_available_through_trusted_ingress() -> None:
    api = FakeDaemonApiClient()
    app = create_web_dashboard_app(lambda: api, home_assistant_ingress=True)
    path = "/api/v1/home-assistant/connected-clients"
    with TestClient(app) as untrusted:
        assert untrusted.get(path).status_code == 403
    assert api.entered is False
    with TestClient(app, client=(
        web_dashboard.WEB_DASHBOARD_HOME_ASSISTANT_INGRESS_CLIENT, 50000,
    )) as ingress:
        response = ingress.get(path)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["clients"] == [{"client_id": "private-display"}]
        assert 'id="connected-clients-panel"' in ingress.get("/").text
    assert api.closed is True
    with TestClient(create_web_dashboard_app(lambda: api)) as standalone:
        assert standalone.get(path).status_code == 404
        assert 'id="connected-clients-panel"' not in standalone.get("/").text


def test_web_dashboard_shell_does_not_connect_to_daemon() -> None:
    def forbidden_factory() -> FakeDaemonApiClient:
        raise AssertionError("dashboard shell must not connect to the daemon")

    app = create_web_dashboard_app(forbidden_factory)

    with TestClient(app) as client:
        response = client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert "default-src 'none'" in response.headers["content-security-policy"]
    assert "'unsafe-inline'" not in response.headers["content-security-policy"]
    assert "<title>sdsctl scanner dashboard</title>" in response.text
    assert 'id="main-content"' in response.text
    assert 'id="status-badge"' in response.text
    assert 'id="audio-play"' in response.text
    assert 'id="audio-stop"' in response.text
    assert 'id="recording-start"' in response.text
    assert 'id="recording-stop"' in response.text
    assert 'id="recordings-list"' in response.text
    assert 'id="saved-recording-player"' in response.text
    assert 'id="scanner-control-status"' in response.text
    assert "<h3>Hold / release</h3>" in response.text
    assert 'id="front-panel-title"' in response.text
    assert '<details class="scanner-control-group front-panel-group">' in response.text
    assert 'id="front-panel-status"' in response.text
    assert 'id="front-panel-key-grid"' in response.text
    assert 'aria-label="Scanner front-panel key inventory"' in response.text
    assert 'id="scanner-hold-channel"' in response.text
    assert 'id="scanner-hold-system-state"' in response.text
    assert 'id="scanner-hold-department-state"' in response.text
    assert 'id="scanner-hold-site-state"' in response.text
    assert 'id="scanner-hold-channel-state"' in response.text
    for scope in ("system", "department", "site", "channel"):
        current = response.text.index(f'id="scanner-current-{scope}"')
        hold_button = response.text.index(f'id="scanner-hold-{scope}"')
        hold_state = response.text.index(
            f'id="scanner-hold-{scope}-state"', hold_button
        )
        hold_state_end = response.text.index("</span>", hold_state)
        assert current < hold_button < hold_state
        assert "Unavailable" in response.text[current:hold_button]
        assert (
            f'aria-describedby="scanner-current-{scope} '
            f'scanner-hold-{scope}-state"'
        ) in response.text[hold_button:hold_state]
        assert 'aria-pressed="false"' in response.text[hold_button:hold_state]
        assert 'data-state="unknown"' in response.text[hold_state:hold_state_end]
        assert "Unknown" in response.text[hold_state:hold_state_end]
        assert "Unavailable" not in response.text[hold_state:hold_state_end]
    for scope in ("system", "department", "site", "channel"):
        suffix = "" if scope == "channel" else f"-{scope}"
        assert f'id="scanner-previous{suffix}"' in response.text
        assert f'id="scanner-next{suffix}"' in response.text
        assert f'aria-label="Previous {scope}"' in response.text
        assert f'aria-label="Next {scope}"' in response.text
    assert 'id="scanner-reconnect"' in response.text
    for pane in (
        "scanner",
        "waterfall",
        "controls",
        "recordings",
        "diagnostics",
    ):
        assert f'data-workspace-tab="{pane}"' in response.text
        assert f'data-workspace-pane="{pane}"' in response.text
    assert response.text.count('role="tab"') == 5
    assert response.text.count('role="tabpanel"') == 5
    assert 'id="waterfall-spectrum"' in response.text
    assert 'id="waterfall-history"' in response.text
    assert response.text.count('role="img" tabindex="-1"') == 2
    assert 'id="waterfall-pause"' in response.text
    assert 'id="waterfall-clear"' in response.text
    assert 'id="waterfall-history-policy"' in response.text
    assert 'id="waterfall-pointer"' in response.text
    assert 'id="waterfall-pointer-frequency"' in response.text
    assert 'id="waterfall-fullscreen"' in response.text
    assert "Relative, uncalibrated scanner values" in response.text
    assert 'class="scanner-display-hierarchy"' in response.text
    for scope in ("system", "department", "site", "channel"):
        assert (
            f'data-hold-scope="{scope}" data-hold-state="unknown"'
            in response.text
        )
    assert 'id="radio-view-auto"' in response.text
    assert 'id="radio-scan-fallback-select"' in response.text
    assert "media-src 'self'" in response.headers["content-security-policy"]
    assert "Milestone 20.2" not in response.text
    assert 'href="assets/favicon.svg"' in response.text
    assert 'type="image/svg+xml"' in response.text
    assert 'id="theme-select"' in response.text
    assert 'class="theme-picker-controls"' in response.text
    assert '<summary aria-label="Theme rotation settings">Rotation</summary>' in (
        response.text
    )
    assert 'id="theme-rotation-enabled" type="checkbox"' in response.text
    assert 'id="theme-rotation-interval"' in response.text
    assert 'min="5"' in response.text
    assert 'max="1440"' in response.text
    assert 'id="theme-rotation-mode"' in response.text
    assert '<option value="sequential">Sequential</option>' in response.text
    assert '<option value="shuffle">Shuffle</option>' in response.text
    assert 'id="theme-rotation-themes"' in response.text
    assert 'id="theme-rotation-status"' in response.text
    assert 'id="theme-effects-select"' in response.text
    assert '<option value="full" selected>Full</option>' in response.text
    assert 'id="theme-effects-description"' in response.text
    assert 'id="system-palette-select"' in response.text
    assert '<option value="auto">Follow device</option>' in response.text
    for palette_name in sorted(BUILTIN_THEMES):
        assert (
            f'<option value="{palette_name}">{palette_name}</option>'
            in response.text
        )
    assert response.text.index('class="brand"') < response.text.index(
        'id="status-badge"'
    ) < response.text.index('class="header-actions"')
    assert '<option value="system">System</option>' in response.text
    assert '<option value="lcars">LCARS</option>' in response.text
    assert '<option value="matrix">Matrix-inspired</option>' in response.text
    assert '<option value="first-responder">First Responder</option>' in response.text
    assert '<option value="amateur-radio">Amateur Radio</option>' in response.text
    assert (
        '<option value="pip-boy-inspired">Pip-Boy-inspired</option>'
        in response.text
    )
    picker = response.text.split('id="theme-select"', 1)[1].split("</select>", 1)[0]
    options = re.findall(r'<option value="([^"]+)">([^<]+)</option>', picker)
    assert options == [
        (theme.identifier, theme.label)
        for theme in sorted(
            built_in_web_theme_registry().themes,
            key=lambda theme: theme.label.casefold(),
        )
    ]
    assert 'src="assets/theme-bootstrap.js"' in response.text
    assert 'href="assets/dashboard.css"' in response.text
    assert 'href="assets/system-palettes.css"' in response.text
    for theme in BUILT_IN_WEB_THEME_IDS:
        url = f"assets/themes/{theme}/theme.css"
        eager = f'<link rel="stylesheet" href="{url}">'
        if theme == "system":
            assert eager in response.text
        else:
            assert eager not in response.text
            assert (
                '<link rel="stylesheet" media="not all" '
                f'data-sdsctl-built-in-theme="{theme}" '
                f'data-sdsctl-built-in-theme-href="{url}">'
            ) in response.text
    assert response.text.index('href="assets/dashboard.css"') < response.text.index(
        'href="assets/themes/system/theme.css"'
    )
    assert response.text.index('href="assets/themes/pip-boy-inspired/theme.css"') < (
        response.text.index('href="assets/system-palettes.css"')
    )
    assert response.text.index(
        'href="assets/themes/cinematic-tactical-field/theme.css"'
    ) < response.text.index('href="assets/system-palettes.css"')
    assert response.text.index('href="assets/system-palettes.css"') < (
        response.text.index('href="assets/dashboard-viewport.css"')
    )
    assert response.text.index('href="assets/dashboard-viewport.css"') < (
        response.text.index('src="assets/theme-artwork.js"')
    )
    assert response.text.index('src="assets/theme-artwork.js"') < (
        response.text.index('src="assets/theme-bootstrap.js"')
    )
    assert 'src="assets/matrix-rain.js"' in response.text
    assert response.text.index('src="assets/theme-bootstrap.js"') < (
        response.text.index('src="assets/matrix-rain.js"')
    ) < response.text.index('src="assets/dashboard.js"')
    assert 'src="assets/dashboard.js"' in response.text
    assert 'src="dashboard-file-preview.js"' not in response.text
    assert "<style" not in response.text
    assert "<script>" not in response.text


def test_raw_dashboard_source_has_truthful_static_file_preview() -> None:
    repository_root = Path(__file__).resolve().parents[1]
    asset_root = repository_root / "src" / "sds200" / "web_assets"
    dashboard = (asset_root / "dashboard.html").read_text(encoding="utf-8")
    preview = (asset_root / "dashboard-file-preview.js").read_text(
        encoding="utf-8",
    )

    assert 'src="dashboard-file-preview.js"' in dashboard
    assert 'class="matrix-rain-canvas" aria-hidden="true"' in dashboard
    for control in (
        "matrix-rain-speed",
        "matrix-rain-density",
        "matrix-rain-transparency",
        "matrix-rain-trail",
        "matrix-rain-reset",
    ):
        assert f'id="{control}"' in dashboard
    assert "Live scanner values descend as brighter" in dashboard
    assert 'data-state="loading"' in dashboard
    assert 'aria-atomic="true"' in dashboard
    assert 'globalThis.location?.protocol !== "file:"' in preview
    assert 'dataset.previewMode = "static"' in preview
    assert "SAMPLE DATA — no live scanner connected" in preview
    assert '"scanner-connected": "Static fixture"' in preview
    assert '"scanner-endpoint": "No live endpoint"' in preview
    assert "function initializeStaticPreviewMenu()" in preview
    assert 'trigger.id = "native-menu-toggle"' in preview
    assert 'dialog.id = "native-menu"' in preview
    assert 'document.getElementById("theme-effects-controls")' in preview
    assert 'document.querySelector(".overview").hidden = true' in preview
    assert 'document.getElementById("dashboard-message")' in preview
    assert "dialog.showModal()" in preview
    assert 'event.key !== "Tab"' in preview
    assert "fetch(" not in preview


def test_static_file_preview_lists_each_cinematic_theme_once() -> None:
    web_assets = Path(web_dashboard.__file__).resolve().parent / "web_assets"
    source = (web_assets / "dashboard-file-preview.js").read_text(encoding="utf-8")
    cinematic_ids = re.findall(r'^ {4}"(cinematic-[a-z0-9-]+)":', source, re.MULTILINE)
    expected = {theme for theme in BUILT_IN_WEB_THEME_IDS if theme.startswith("cinematic-")}

    assert len(cinematic_ids) == len(set(cinematic_ids))
    assert set(cinematic_ids) == expected


def _theme_css_rules(stylesheet: str) -> dict[tuple[str, ...], set[str]]:
    """Read rule headers and declaration text, including media and container scope."""
    tokens = re.compile(r"""(?:"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|/\*.*?\*/|[{};])""", re.S)
    stylesheet = tokens.sub(
        lambda token: " " if token[0].startswith("/*") else token[0], stylesheet
    )
    scopes: list[str] = []
    declarations: list[set[str]] = []
    rules: dict[tuple[str, ...], set[str]] = {}
    start = 0
    for token in tokens.finditer(stylesheet):
        if token[0] not in ("{", "}", ";"):
            continue
        text = " ".join(stylesheet[start : token.start()].split())
        start = token.end()
        if token[0] == "{":
            scopes.append(text)
            declarations.append(set())
        elif scopes:
            name, colon, value = text.partition(":")
            if colon and re.fullmatch(r"[a-z-]+", name, re.I):
                declarations[-1].add(f"{name.lower()}: {value.strip()}")
            if token[0] == "}":
                rule = declarations.pop()
                if rule:
                    rules.setdefault(tuple(scopes), set()).update(rule)
                scopes.pop()
    assert not scopes
    return rules


def _assert_bounded_theme_scrolling(theme: str, stylesheet: str) -> None:
    """Require each theme-owned vertical scrollport to have a reviewed owner and scope."""
    rules = _theme_css_rules(stylesheet)
    layer = "@layer sdsctl-viewport-contract"
    root = f':root[data-theme="{theme}"]'
    ranger = "cinematic-national-parks"
    noir = "cinematic-noir-detective"
    wizarding = "cinematic-wizarding-archive"
    activity = f"{root} #radio-activity-panel"
    activity_rows = "grid-template-rows: auto auto auto auto minmax(min-content, 1fr) !important"
    visible_children = "overflow: visible !important"
    ranger_scope = (
        layer,
        "@media (min-width: 1280px) and (height < 720px) and (forced-colors: none)",
    )
    noir_scope = (
        layer,
        (
            "@media (width >= 1280px) and ((height < 720px) or (aspect-ratio < 3 / 2) "
            "or (forced-colors: active))"
        ),
    )
    archive_scope = (
        layer,
        "@media (min-width: 1280px) and (min-height: 28rem) and (min-aspect-ratio: 3/2)",
    )
    library_scope = (layer, "@media (1000px <= width <= 1400px)")
    library_container = (*library_scope, "@container wizarding-recordings (width < 44em)")
    ranger_activity = f'{activity}[data-active-radio-group="special"]'
    noir_activity = (
        f'{activity}:is([data-active-radio-group="identity"], [data-active-radio-group="special"])'
    )
    archive_activity = (
        f'{activity}:is([data-active-radio-group="rf"], [data-active-radio-group="special"])'
    )
    library = f"{root} .recording-library-panel"
    children = " :is(.radio-field-groups, .radio-field-group)"
    contracts = {
        (ranger, (*ranger_scope, ranger_activity)): (
            ((*ranger_scope, ranger_activity), activity_rows),
            ((*ranger_scope, ranger_activity + children), visible_children),
        ),
        (noir, (*noir_scope, noir_activity)): (
            ((*noir_scope, noir_activity), activity_rows),
            ((*noir_scope, noir_activity + children), visible_children),
        ),
        (wizarding, (*archive_scope, archive_activity)): (
            ((*archive_scope, "@media (height > 38rem)", archive_activity), activity_rows),
        ),
        (wizarding, (*library_container, library)): (
            (
                (*library_scope, f"{root} .workspace-deck:has(> #pane-recordings:not([hidden]))"),
                "container: wizarding-recordings / inline-size",
            ),
            ((*library_container, library), "grid-template-rows: auto max-content !important"),
            (
                (*library_container, library + " :is(.recording-library, .recording-list)"),
                visible_children,
            ),
        ),
    }
    for scope, declarations in rules.items():
        for declaration in declarations:
            property_name, value = declaration.split(": ", 1)
            if property_name not in ("overflow", "overflow-y"):
                continue
            terms = re.sub(r"\s*!\s*important$", "", value.lower()).split()
            if not terms or terms[-1] not in ("auto", "scroll"):
                continue
            assert (theme, scope) in contracts, (theme, scope, declaration)
            assert declaration == "overflow-y: auto !important", (theme, scope, declaration)
            assert {
                item for item in declarations if item.startswith(("overflow: ", "overflow-y: "))
            } == {
                declaration,
            }, (theme, scope)
            for required_scope, required in contracts[theme, scope]:
                name = required.split(":", 1)[0]
                properties = (name + ": ", "overflow-y: ") if name == "overflow" else (name + ": ",)
                related = {
                    item for item in rules.get(required_scope, set()) if item.startswith(properties)
                }
                assert related == {required}, (theme, required_scope, required, related)
def test_web_dashboard_serves_packaged_static_assets() -> None:
    def forbidden_factory() -> FakeDaemonApiClient:
        raise AssertionError("static assets must not connect to the daemon")

    app = create_web_dashboard_app(forbidden_factory)

    with TestClient(app) as client:
        shell = client.get("/")
        stylesheet = client.get("/assets/dashboard.css")
        stylesheet_source = client.get("/assets/dashboard.css?sdsctl_source=1")
        viewport_stylesheet = client.get("/assets/dashboard-viewport.css")
        system_palette_stylesheet = client.get("/assets/system-palettes.css")
        theme_stylesheets = {
            theme: client.get(f"/assets/themes/{theme}/theme.css")
            for theme in BUILT_IN_WEB_THEME_IDS
        }
        theme_bootstrap = client.get("/assets/theme-bootstrap.js")
        theme_artwork = client.get("/assets/theme-artwork.js")
        matrix_rain = client.get("/assets/matrix-rain.js")
        script = client.get("/assets/dashboard.js")
        audio_worklet = client.get("/assets/audio-worklet.js")
        favicon = client.get("/assets/favicon.svg")
        artwork_names = (
            "art-deco-radio-cabinet",
            "cold-war-radar-console",
            "comic-radio-city",
            "desert-empire-observatory",
            "dieselpunk-dispatch-board",
            "fantasy-cartographer-atlas",
            "gothic-cathedral-nave",
            "mecha-service-cockpit",
            "motorsport-pit-wall-booth",
            "national-parks-ranger-station",
            "solarpunk-greenhouse-relay",
            "noir-detective-office",
            "retro-arcade-cabinet",
            "steampunk-telegraph-desk",
            "y2k-media-receiver",
        )
        photographs = [
            client.get(f"/assets/themes/{name}.webp") for name in artwork_names
        ]
        vectors = [
            client.get(f"/assets/themes/{name}.svg") for name in artwork_names
        ]
        unrelated_art = [
            client.get(f"/assets/themes/other-cabinet.{extension}")
            for extension in ("webp", "svg")
        ]

    assert shell.status_code == 200
    assert 'src="assets/theme-artwork.js"' in shell.text
    assert '<label for="theme-artwork-select">Artwork</label>' in shell.text
    assert theme_artwork.status_code == 200
    assert theme_artwork.headers["content-type"].startswith("application/javascript")
    for artwork in photographs:
        assert artwork.status_code == 200
        assert artwork.headers["content-type"] == "image/webp"
        assert artwork.content[:4] == b"RIFF"
        assert artwork.content[8:12] == b"WEBP"
    for artwork in vectors:
        assert artwork.status_code == 200
        assert artwork.headers["content-type"] == "image/svg+xml"
        assert artwork.content.startswith(b"<svg ")
        assert b'viewBox="0 0 1600 900"' in artwork.content
    assert all(response.status_code == 404 for response in unrelated_art)
    assert stylesheet.status_code == 200
    assert stylesheet.headers["content-type"].startswith("text/css")
    assert stylesheet.headers["cache-control"] == "no-store"
    assert stylesheet_source.status_code == 200
    assert viewport_stylesheet.status_code == 200
    assert system_palette_stylesheet.status_code == 200
    assert system_palette_stylesheet.headers["content-type"].startswith("text/css")
    assert system_palette_stylesheet.headers["cache-control"] == "no-store"
    for palette_name, palette in BUILTIN_THEMES.items():
        selector = f'[data-system-palette="{palette_name}"]'
        assert selector in system_palette_stylesheet.text
        if not palette.ansi:
            generated = palette.to_color_system().generate()
            for color_name in (
                "background",
                "surface",
                "panel",
                "foreground",
                "foreground-muted",
                "border",
                "primary",
                "secondary",
                "warning",
                "error",
                "success",
                "accent",
            ):
                assert generated[color_name] in system_palette_stylesheet.text
    assert (
        '@import url("dashboard.css?sdsctl_source=1") layer(sdsctl-shared)'
        in stylesheet.text
    )
    assert all(response.status_code == 200 for response in theme_stylesheets.values())
    assert all(
        response.headers["content-type"].startswith("text/css")
        for response in theme_stylesheets.values()
    )
    assert all(
        response.headers["cache-control"] == "no-store"
        for response in theme_stylesheets.values()
    )
    all_stylesheets = "\n".join(
        [
            stylesheet_source.text,
            viewport_stylesheet.text,
            *(response.text for response in theme_stylesheets.values()),
        ]
    )
    assert ':root[data-theme=' not in stylesheet_source.text
    for hook in (
        ".workspace-shell",
        ".workspace-tabs",
        ".workspace-deck.dashboard-grid",
        ".workspace-pane",
        ".scanner-display-hierarchy",
        ".radio-view-controls",
        ".recordings-layout",
        ".diagnostics-layout",
        ".waterfall-panel",
        ".waterfall-visuals",
        ".waterfall-telemetry",
        ".recordings-pagination",
    ):
        assert hook in stylesheet_source.text
        assert hook in viewport_stylesheet.text
    assert "[hidden]" in stylesheet_source.text
    assert "display: none !important" in stylesheet_source.text
    assert "grid-template-columns: repeat(6, minmax(0, 1fr))" in (
        stylesheet_source.text
    )
    assert "grid-template-rows: auto minmax(0, 1fr)" in stylesheet_source.text
    # A fixed phone capture/library split clips LCARS row actions when the
    # library header wraps above the native and explicit saved-player controls.
    # Keep the shared rule and the higher-priority viewport override aligned;
    # the real-browser acceptance matrix verifies actual control containment.
    for text in (stylesheet_source.text, viewport_stylesheet.text):
        assert "minmax(0, 0.7fr) minmax(0, 1.3fr)" not in text
    assert "grid-template-rows: auto minmax(0, 1fr) !important" in viewport_stylesheet.text
    # Give the phone title its own full-width row below the kicker/Refresh row.
    # This must not depend on the developer host's system-ui font metrics.
    for text in (stylesheet_source.text, viewport_stylesheet.text):
        assert ".recording-library-header > div {" in text
        assert ".recording-library-header h2 {" in text
        assert ".recording-library-header .panel-kicker {" in text
        assert ".recording-telemetry > .recording-file-status {" in text
        assert "grid-template-columns: minmax(0, 1fr) auto" in text
    assert "minmax(19rem, 0.42fr)" in viewport_stylesheet.text
    assert "grid-template-columns: max-content minmax(0, 1fr)" in (
        viewport_stylesheet.text
    )
    assert "white-space: nowrap !important" in viewport_stylesheet.text
    assert "grid-area: auto" in stylesheet_source.text
    assert ".diagnostics-layout > .panel" in stylesheet_source.text
    assert "grid-area: auto !important" in viewport_stylesheet.text
    assert "height: 100dvh" in stylesheet_source.text
    assert "overflow: hidden" in stylesheet_source.text
    assert "grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr)" in (
        stylesheet_source.text
    )
    assert (
        ':root[data-theme]:not([data-theme="system"]) .overview'
        in stylesheet_source.text
    )
    assert (
        ':root[data-theme]:not([data-theme="system"]) .dashboard-message'
        in viewport_stylesheet.text
    )
    assert "justify-self: end" in stylesheet_source.text
    assert "justify-self: center" in stylesheet_source.text
    assert "justify-items: end" in stylesheet_source.text
    assert "padding: clamp(0.35rem, 1.2vh, 0.85rem) !important" in (
        viewport_stylesheet.text
    )
    assert "@media (max-height: 27.99rem), (max-width: 21.99rem)" in (
        stylesheet_source.text
    )
    assert "overflow: visible" in stylesheet_source.text
    assert "@media (forced-colors: active)" in stylesheet_source.text
    assert "@layer sdsctl-viewport-contract" in viewport_stylesheet.text
    for forced_color_contract in (
        "forced-color-adjust: auto !important",
        "-webkit-text-fill-color: currentColor !important",
        "color: ButtonText !important",
        "background: ButtonFace !important",
        "color: FieldText !important",
        "background: Field !important",
        "color: HighlightText !important",
        "background: Highlight !important",
        "transition: none !important",
    ):
        assert forced_color_contract in viewport_stylesheet.text

    theme_text = {
        identifier: response.text
        for identifier, response in theme_stylesheets.items()
    }
    for identifier, text in theme_text.items():
        assert f':root[data-theme="{identifier}"]' in text
        for hook in (
            ".workspace-shell",
            ".workspace-tabs",
            ".workspace-deck",
            "[data-workspace-pane]",
            ".radio-view-controls",
        ):
            assert hook in text
        assert "@media (prefers-reduced-motion: reduce)" in text
        assert "@media (forced-colors: active)" in text
        assert ".dashboard-grid > .panel" not in text
        assert ".panel:nth-child" not in text
        _assert_bounded_theme_scrolling(identifier, text)
        assert "height: 100dvh" not in text

    for decorative_text in (
        'content: "> "',
        'content: "01 10 01"',
        'content: "▰ "',
        'content: "● "',
    ):
        assert decorative_text not in all_stylesheets

    assert "--scanner-display:" in theme_text["system"]
    assert "--scanner-display-ink:" in theme_text["system"]
    assert "--scanner-display: #eef4fb;" in theme_text["system"]
    assert "--scanner-display: #111b2b;" in theme_text["system"]
    assert (
        ':root[data-theme="system"] '
        ".recordings-pagination button:hover:not(:disabled)"
        in theme_text["system"]
    )
    assert "color: var(--background);" in stylesheet_source.text
    assert "color: var(--background);" in theme_text["system"]
    assert "--lcars-v2-rail:" in theme_text["lcars"]
    lcars = theme_text["lcars"]
    for telemetry_contract in (
        '[data-theme-effects="subtle"][data-theme-rssi-state="available"]',
        '[data-theme-effects="subtle"][data-theme-signal-state="available"]',
        '[data-theme-effects="full"][data-theme-rssi-state="available"]',
        '[data-theme-effects="full"][data-theme-signal-state="available"]',
        '[data-theme-activity="active"]',
        "--theme-signal-normalized",
        "--theme-rssi-normalized",
        "lcars-telemetry-pulse",
        ".site-header::after",
        ".workspace-deck::after",
    ):
        assert telemetry_contract in lcars
    assert "--term-accent:" in theme_text["matrix"]
    for matrix_glass_contract in (
        "--matrix-glass-underlay: rgb(2 10 5 / 0.26);",
        "--matrix-glass-panel: rgb(2 10 5 / 0.42);",
        "--matrix-glass-control: rgb(6 17 11 / 0.76);",
        "--matrix-glass-emphasis: rgb(10 26 16 / 0.82);",
        "opacity: var(--matrix-rain-opacity, 0.72);",
        "opacity: var(--matrix-rain-reduced-opacity, 0.48);",
    ):
        assert matrix_glass_contract in theme_text["matrix"]
    assert (
        ':root[data-theme="matrix"] .workspace-deck {'
        in theme_text["matrix"]
    )
    assert "background: transparent;" in theme_text["matrix"]
    assert "--dispatch-accent:" in theme_text["first-responder"]
    assert "--radio-accent:" in theme_text["amateur-radio"]
    assert "--terminal-green:" in theme_text["pip-boy-inspired"]
    assert "--terminal-amber:" in theme_text["pip-boy-inspired"]
    assert "@import" not in theme_text["pip-boy-inspired"]
    assert "url(" not in theme_text["pip-boy-inspired"]
    mission_control = theme_text["cinematic-mission-control"]
    for telemetry_contract in (
        '[data-theme-effects="full"][data-theme-signal-state="available"]',
        '[data-theme-effects="full"][data-theme-rssi-state="available"]',
        '[data-theme-effects="subtle"][data-theme-signal-state="available"]',
        '[data-theme-effects="subtle"][data-theme-rssi-state="available"]',
        "--theme-signal-normalized",
        "--theme-rssi-normalized",
        ".mission-needle-a",
        ".mission-needle-b",
    ):
        assert telemetry_contract in mission_control
    first_responder = theme_text["first-responder"]
    for telemetry_contract in (
        '[data-theme-effects="subtle"]',
        '[data-theme-effects="full"]',
        '[data-theme-activity="active"]',
        "--theme-signal-normalized",
        "--theme-rssi-normalized",
        "--theme-activity-level",
        "dispatch-beacon-pulse",
        "#radio-activity-panel::before",
        "#radio-activity-panel::after",
    ):
        assert telemetry_contract in first_responder
    amateur_radio = theme_text["amateur-radio"]
    for telemetry_contract in (
        '[data-theme-effects="subtle"][data-theme-signal-state="available"]',
        '[data-theme-effects="full"][data-theme-signal-state="available"]',
        '[data-theme-effects="full"][data-theme-activity="active"]',
        "--theme-signal-normalized",
        "--theme-rssi-normalized",
        "#radio-activity-panel .panel-header::before",
        "#radio-activity-panel .panel-header::after",
    ):
        assert telemetry_contract in amateur_radio
    pip_boy = theme_text["pip-boy-inspired"]
    for telemetry_contract in (
        '[data-theme-effects="subtle"][data-theme-signal-state="available"]',
        '[data-theme-effects="full"][data-theme-signal-state="available"]',
        '[data-theme-rssi-state="available"]',
        '[data-theme-activity="active"]',
        "--theme-signal-normalized",
        "--theme-rssi-normalized",
        "pip-boy-telemetry-roll",
        ".workspace-deck::after",
    ):
        assert telemetry_contract in pip_boy
    motorsport = theme_text["cinematic-motorsport-pit-wall"]
    for telemetry_contract in (
        '[data-theme-effects="subtle"][data-theme-rssi-state="available"]',
        '[data-theme-effects="subtle"][data-theme-signal-state="available"]',
        '[data-theme-effects="full"][data-theme-rssi-state="available"]',
        '[data-theme-effects="full"][data-theme-signal-state="available"]',
        '[data-theme-activity="active"]',
        "--theme-signal-normalized",
        "--theme-rssi-normalized",
        "motorsport-pit-telemetry-sweep",
        ".workspace-deck::after",
    ):
        assert telemetry_contract in motorsport
    cold_war_radar = theme_text["cinematic-cold-war-radar"]
    for telemetry_contract in (
        '[data-theme-effects="subtle"][data-theme-rssi-state="available"]',
        '[data-theme-effects="subtle"][data-theme-signal-state="available"]',
        '[data-theme-effects="full"][data-theme-rssi-state="available"]',
        '[data-theme-effects="full"][data-theme-signal-state="available"]',
        '[data-theme-activity="active"]',
        "--theme-signal-normalized",
        "--theme-rssi-normalized",
        "cold-war-radar-telemetry-sweep",
        ".radio-field-groups::before",
    ):
        assert telemetry_contract in cold_war_radar
    cyberpunk_night = theme_text["cinematic-cyberpunk-night"]
    for telemetry_contract in (
        '[data-theme-effects="subtle"][data-theme-rssi-state="available"]',
        '[data-theme-effects="subtle"][data-theme-signal-state="available"]',
        '[data-theme-effects="full"][data-theme-rssi-state="available"]',
        '[data-theme-effects="full"][data-theme-signal-state="available"]',
        '[data-theme-activity="active"]',
        "--theme-signal-normalized",
        "--theme-rssi-normalized",
        "cyberpunk-telemetry-glitch",
        ".radio-field-groups::before",
    ):
        assert telemetry_contract in cyberpunk_night
    synthwave = theme_text["cinematic-synthwave"]
    for telemetry_contract in (
        '[data-theme-effects="subtle"][data-theme-rssi-state="available"]',
        '[data-theme-effects="subtle"][data-theme-signal-state="available"]',
        '[data-theme-effects="full"][data-theme-rssi-state="available"]',
        '[data-theme-effects="full"][data-theme-signal-state="available"]',
        '[data-theme-activity="active"]',
        "--theme-signal-normalized",
        "--theme-rssi-normalized",
        "--theme-activity-level",
        ".synthwave-equalizer rect",
        ".synthwave-horizon",
        ".synthwave-road-dashes",
    ):
        assert telemetry_contract in synthwave
    galactic_operations = theme_text["cinematic-galactic-operations"]
    for telemetry_contract in (
        '[data-theme-effects="subtle"][data-theme-rssi-state="available"]',
        '[data-theme-effects="subtle"][data-theme-signal-state="available"]',
        '[data-theme-effects="full"][data-theme-rssi-state="available"]',
        '[data-theme-effects="full"][data-theme-signal-state="available"]',
        '[data-theme-activity="active"]',
        "--theme-signal-normalized",
        "--theme-rssi-normalized",
        "--theme-activity-level",
        ".galactic-ring-a",
        ".galactic-planet",
        ".galactic-sweep",
        ".galactic-tactical",
    ):
        assert telemetry_contract in galactic_operations
    carrier_air_wing = theme_text["cinematic-carrier-air-wing"]
    for telemetry_contract in (
        '[data-theme-effects="subtle"][data-theme-rssi-state="available"]',
        '[data-theme-effects="subtle"][data-theme-signal-state="available"]',
        '[data-theme-effects="full"][data-theme-rssi-state="available"]',
        '[data-theme-effects="full"][data-theme-signal-state="available"]',
        '[data-theme-activity="active"]',
        "--theme-signal-normalized",
        "--theme-rssi-normalized",
        "--theme-activity-level",
        ".carrier-hud-ring-inner",
        ".carrier-signal-trace",
        ".carrier-radar-sweep",
        ".carrier-deck-lights",
    ):
        assert telemetry_contract in carrier_air_wing
    tactical_field = theme_text["cinematic-tactical-field"]
    for telemetry_contract in (
        '[data-theme-effects="subtle"][data-theme-rssi-state="available"]',
        '[data-theme-effects="subtle"][data-theme-signal-state="available"]',
        '[data-theme-effects="full"][data-theme-rssi-state="available"]',
        '[data-theme-effects="full"][data-theme-signal-state="available"]',
        '[data-theme-activity="active"]',
        "--theme-signal-normalized",
        "--theme-rssi-normalized",
        "--theme-activity-level",
        ".tactical-contact",
        ".tactical-route-line",
        ".tactical-sweep",
    ):
        assert telemetry_contract in tactical_field
    wizarding_archive = theme_text["cinematic-wizarding-archive"]
    assert (
        ':root[data-theme="cinematic-wizarding-archive"] .workspace-tabs {\n'
        "      grid-template-columns: repeat(5, minmax(0, 1fr)) !important;"
    ) in viewport_stylesheet.text
    assert (
        ':root[data-theme="cinematic-wizarding-archive"] '
        ".workspace-tabs-with-home-assistant {\n"
        "      grid-template-columns: repeat(6, minmax(0, 1fr)) !important;"
    ) in viewport_stylesheet.text
    for telemetry_contract in (
        '[data-theme-effects="subtle"][data-theme-rssi-state="available"]',
        '[data-theme-effects="subtle"][data-theme-signal-state="available"]',
        '[data-theme-effects="full"][data-theme-rssi-state="available"]',
        '[data-theme-effects="full"][data-theme-signal-state="available"]',
        '[data-theme-activity="active"]',
        "--theme-signal-normalized",
        "--theme-rssi-normalized",
        "--theme-activity-level",
        ".archive-orrery-ring-a",
        ".archive-orrery-ring-b",
        ".archive-stars",
        ".archive-candlelight",
    ):
        assert telemetry_contract in wizarding_archive
    art_deco_radio = theme_text["cinematic-art-deco-radio"]
    for telemetry_contract in (
        '[data-theme-effects="subtle"][data-theme-rssi-state="available"]',
        '[data-theme-effects="subtle"][data-theme-signal-state="available"]',
        '[data-theme-effects="full"][data-theme-rssi-state="available"]',
        '[data-theme-effects="full"][data-theme-signal-state="available"]',
        '[data-theme-activity="active"]',
        "--theme-signal-normalized",
        "--theme-rssi-normalized",
        "--theme-activity-level",
        "art-deco-radio-on-air",
        "#radio-activity-panel .panel-header::before",
        "#radio-activity-panel .panel-header::after",
    ):
        assert telemetry_contract in art_deco_radio

    assert "theme-stage" in shell.text
    assert 'aria-hidden="true"' in shell.text
    assert "theme-stage-h" in shell.text
    assert ".theme-stage {" in all_stylesheets

    assert theme_bootstrap.status_code == 200
    assert theme_bootstrap.headers["content-type"].startswith(
        "application/javascript"
    )
    assert theme_bootstrap.headers["cache-control"] == "no-store"
    assert '"sdsctl.web.theme"' in theme_bootstrap.text
    assert '"system"' in theme_bootstrap.text
    assert '"lcars"' in theme_bootstrap.text
    assert '"matrix"' in theme_bootstrap.text
    assert '"first-responder"' in theme_bootstrap.text
    assert '"amateur-radio"' in theme_bootstrap.text
    for theme in BUILT_IN_WEB_THEME_IDS:
        assert json.dumps(theme) in theme_bootstrap.text
    assert "localStorage.getItem" in theme_bootstrap.text
    assert "localStorage.setItem" in theme_bootstrap.text
    assert "root.dataset.theme" in theme_bootstrap.text
    assert "innerHTML" not in theme_bootstrap.text
    assert "__SDSCTL_WEB_THEME_MANIFESTS__" not in theme_bootstrap.text

    assert matrix_rain.status_code == 200
    assert matrix_rain.headers["content-type"].startswith(
        "application/javascript"
    )
    assert matrix_rain.headers["cache-control"] == "no-store"
    for contract in (
        "requestAnimationFrame",
        "cancelAnimationFrame",
        "(prefers-reduced-motion: reduce)",
        "(forced-colors: active)",
        "document.hidden",
        "MutationObserver",
        "ResizeObserver",
        'normalize("NFKD")',
        'dataset.matrixRain = "ready"',
        "FRAME_INTERVAL_MS = 1000 / 24",
        "MAX_COLUMNS = 192",
        "MAX_TELEMETRY_PACKETS = 32",
        "MAX_DEVICE_PIXEL_RATIO = 2",
        "STATIC_CELL_BUDGET = 4200",
        ".slice(0, 48)",
        'RAIN_SETTING_STORAGE_PREFIX = "sdsctl.web.matrix-rain."',
        "function drawTelemetryPacket(packet, y",
        'const text = `> ${sequence}`',
        'dataset.matrixRainSpeed = String(rainSettings.speed)',
        'dataset.matrixRainDensity = String(rainSettings.density)',
        'dataset.matrixRainTransparency = String(rainSettings.transparency)',
        'dataset.matrixRainTrail = String(rainSettings.trail)',
        'dataset.matrixRainPacketCount = String(telemetryPackets.length)',
        "sequence !== liveSequences[index]",
        "telemetryPackets = survivors",
        'root.style.setProperty("--matrix-rain-opacity"',
    ):
        assert contract in matrix_rain.text
    assert "packet.sequenceIndex" not in matrix_rain.text
    assert "% liveSequences.length" not in matrix_rain.text
    for identifier in (
        "radio-system",
        "radio-department",
        "radio-channel",
        "radio-site",
        "radio-signal",
        "radio-rssi",
    ):
        assert identifier in matrix_rain.text
    assert "innerHTML" not in matrix_rain.text
    assert ".matrix-rain-canvas" in stylesheet_source.text
    assert '.theme-stage' in theme_text["matrix"]
    assert '.matrix-rain-canvas' in theme_text["matrix"]

    assert script.status_code == 200
    assert script.headers["content-type"].startswith("application/javascript")
    assert script.headers["cache-control"] == "no-store"
    assert 'dashboardFetch(webUrl("api/v1/status")' in script.text
    assert 'new EventSource(webUrl("api/v1/events"))' in script.text
    assert "FALLBACK_REFRESH_INTERVAL_MS" in script.text
    assert "RECONCILE_INTERVAL_MS" in script.text
    assert 'dashboardFetch(webUrl("api/v1/audio")' in script.text
    assert 'dashboardFetch(webUrl("api/v1/waterfall")' in script.text
    assert "WATERFALL_BIN_COUNT = 240" in script.text
    assert "WATERFALL_HISTORY_CAPACITY = 240" in script.text
    assert "Waterfall record sequence is not contiguous" in script.text
    assert "stopWaterfallStream" in script.text
    assert "ResizeObserver" in script.text
    assert "MutationObserver" in script.text
    assert 'audioWorklet.addModule(' in script.text
    assert 'webUrl("assets/audio-worklet.js")' in script.text
    assert "new AudioWorkletNode" in script.text
    assert "context.audioWorklet !== undefined" in script.text
    assert 'typeof context.createScriptProcessor === "function"' in script.text
    assert "class PcmuScriptProcessor" in script.text
    assert "new AbortController" in script.text
    assert 'THEME_EFFECTS_STORAGE_KEY = "sdsctl.web.theme-effects.v1"' in script.text
    assert 'THEME_EFFECTS_DEFAULT = "full"' in script.text
    assert 'THEME_TELEMETRY_EVENT = "sdsctl:theme-telemetry"' in script.text
    assert "THEME_TELEMETRY_VERSION = 1" in script.text
    assert "function updateThemeTelemetry(radio" in script.text
    assert 'dataset.themeTelemetry = "paused"' in script.text
    assert '"--theme-signal-normalized"' in script.text
    assert '"--theme-rssi-normalized"' in script.text
    assert "new CustomEvent(THEME_TELEMETRY_EVENT, {detail})" in script.text
    assert "getBigUint64" in script.text
    assert "PCMU stream gap does not match daemon queue-loss counters" in script.text
    assert 'dashboardFetch(webUrl("api/v1/recording")' in script.text
    assert 'dashboardFetch(webUrl("api/v1/recordings")' in script.text
    assert 'dashboardFetch(webUrl("api/v1/scanner/front-panel")' in script.text
    assert "decodeFrontPanelInventory" in script.text
    assert "FRONT_PANEL_CODES" in script.text
    assert (
        'clearFrontPanelInventory("Front-panel controls are hidden in display-only mode.")'
        in script.text
    )
    assert "button.disabled = true" in script.text
    assert 'button.setAttribute("aria-describedby", "front-panel-status")' in script.text
    assert "label.textContent = entry.label" in script.text
    assert '"front-panel/menu"' in script.text
    assert '"Qualified Menu press"' in script.text
    assert 'daemonControlSupported("scanner.front_panel.press")' in script.text
    assert 'performRecordingAction("start")' in script.text
    assert 'performRecordingAction("stop")' in script.text
    assert 'performScannerHoldState("channel")' in script.text
    assert "scannerNavigationControlId" in script.text
    assert "`${direction}/${scope}`" in script.text
    assert 'performScannerControl("reconnect", "Reconnect scanner")' in script.text
    assert 'daemonControlSupported("scanner.hold_state")' in script.text
    assert "setScannerHoldControl" in script.text
    assert "setScannerFieldHoldState" in script.text
    for scope in ("system", "department", "site", "channel"):
        assert f'setScannerFieldHoldState("{scope}",' in script.text
    assert 'radio.channel_hold === "On"' in script.text
    assert "button.disabled = !available" in script.text
    assert 'button.setAttribute("aria-pressed"' in script.text
    assert "JSON.stringify(body)" in script.text
    assert "setScannerCurrentSelection" in script.text
    assert 'setScannerCurrentSelection("system", radio.system)' in script.text
    assert 'setScannerCurrentSelection("channel", radio.channel)' in script.text
    assert '!known ? "Unknown" : held ? "Held" : "Not held"' in script.text
    assert 'held ? "Held" : "Not held"' in script.text
    assert 'held ? "held" : "released"' in script.text
    assert "indicator.hidden = !held" not in script.text
    assert '"scanner-hold-active"' not in script.text
    assert "scannerControlMutationInProgress" in script.text
    assert "initializeThemeControl" in script.text
    assert 'element("theme-select")' in script.text
    assert "controller.select(select.value)" in script.text
    assert 'THEME_ROTATION_STORAGE_KEY = "sdsctl.web.theme-rotation.v1"' in (
        script.text
    )
    assert "THEME_ROTATION_MINUTES_MIN = 5" in script.text
    assert "THEME_ROTATION_MINUTES_MAX = 1440" in script.text
    assert "controller.preview(nextRotationTheme())" in script.text
    assert "rotationSettings.open" in script.text
    assert "window.sdsctlThemeRotation = Object.freeze" in script.text
    assert "manualTheme: controller.manual" in script.text
    assert (
        ".theme-rotation-settings:not([open]) > .theme-rotation-controls"
        in stylesheet_source.text
    )
    assert "control.snapshot" in script.text
    assert "daemonEventGeneration" in script.text
    assert "eventGenerationAtStart" in script.text
    assert "reconcileStatusAfterControl" in script.text
    assert "fetchStatusPayload" in script.text
    assert "The scanner control has already completed successfully." in script.text
    assert "daemonEventGeneration === eventGenerationAtStart" in script.text
    assert "value < 0xffffffff" in script.text
    assert 'kind === "recording.state"' in script.text
    assert "recordingStatusAvailable" in script.text
    assert "recording: payload" in script.text
    assert '["idle", "stopped", "failed"].includes(status)' in script.text
    assert "RECORDING_REFRESH_INTERVAL_MS" in script.text
    assert "recordingFileUrl" in script.text
    assert "encodeURIComponent" in script.text
    assert "document.createElement" in script.text
    assert "saved-recording-player" in script.text
    assert "textContent" in script.text
    assert "innerHTML" not in script.text

    assert audio_worklet.status_code == 200
    assert audio_worklet.headers["content-type"].startswith(
        "application/javascript"
    )
    assert audio_worklet.headers["cache-control"] == "no-store"
    assert 'registerProcessor("sds200-pcmu"' in audio_worklet.text
    assert "decodeMulaw" in audio_worklet.text
    assert "AudioWorkletProcessor" in audio_worklet.text
    assert "innerHTML" not in audio_worklet.text

    assert favicon.status_code == 200
    assert favicon.headers["content-type"].startswith("image/svg+xml")
    assert favicon.headers["cache-control"] == "no-store"
    assert "<svg" in favicon.text
    assert 'aria-hidden="true"' in favicon.text


def test_web_dashboard_rejects_unknown_theme_assets_with_security_headers() -> None:
    app = create_web_dashboard_app(FakeDaemonApiClient)

    with TestClient(app) as client:
        unknown_theme = client.get("/assets/themes/unknown/theme.css")
        unknown_asset = client.get("/assets/themes/system/theme.js")

    assert unknown_theme.status_code == 404
    assert unknown_theme.json() == {"detail": "Theme not found."}
    assert unknown_asset.status_code == 404
    assert unknown_asset.json() == {"detail": "Theme asset not found."}
    for response in (unknown_theme, unknown_asset):
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["x-content-type-options"] == "nosniff"
        assert "default-src 'none'" in response.headers["content-security-policy"]


def test_web_dashboard_health_does_not_connect_to_daemon() -> None:
    def forbidden_factory() -> FakeDaemonApiClient:
        raise AssertionError("health endpoint must not connect to the daemon")

    app = create_web_dashboard_app(forbidden_factory)

    with TestClient(app) as client:
        response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": {
            "name": "sdsctl-web",
            "package_version": __version__,
            "protocol": WEB_DASHBOARD_API_PROTOCOL,
            "version": WEB_DASHBOARD_API_VERSION,
        },
    }


def test_web_dashboard_api_index_advertises_endpoints() -> None:
    app = create_web_dashboard_app(FakeDaemonApiClient)

    with TestClient(app) as client:
        response = client.get("/api/v1")

    assert response.status_code == 200
    assert response.json()["links"] == {
        "audio": "/api/v1/audio",
        "dashboard": "/",
        "display_frame": "/api/v1/display-frame",
        "docs": "/api/v1/docs",
        "events": "/api/v1/events",
        "health": "/healthz",
        "openapi": "/api/v1/openapi.json",
        "recording": "/api/v1/recording",
        "recordings": "/api/v1/recordings",
        "recording_file": "/api/v1/recordings/file/{identifier}",
        "redoc": "/api/v1/redoc",
        "scanner_hold": "/api/v1/scanner/hold/{scope}",
        "scanner_next": "/api/v1/scanner/next",
        "scanner_next_scope": "/api/v1/scanner/next/{scope}",
        "scanner_previous": "/api/v1/scanner/previous",
        "scanner_previous_scope": "/api/v1/scanner/previous/{scope}",
        "scanner_reconnect": "/api/v1/scanner/reconnect",
        "scanner_front_panel": "/api/v1/scanner/front-panel",
        "scanner_front_panel_menu": "/api/v1/scanner/front-panel/menu",
        "snapshot": "/api/v1/snapshot",
        "status": "/api/v1/status",
        "waterfall": "/api/v1/waterfall",
    }


def test_web_dashboard_front_panel_is_read_only_and_parameterless() -> None:
    daemon_client = FakeDaemonApiClient(
        hello={
            "operations": [
                DaemonApiOperation.SCANNER_FRONT_PANEL_INVENTORY.value,
            ]
        },
        snapshot={"scanner_model": "private model value"},
    )
    app = create_web_dashboard_app(lambda: daemon_client)

    with TestClient(app) as client:
        response = client.get("/api/v1/scanner/front-panel")
        rejected = client.get("/api/v1/scanner/front-panel?key=M")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "protocol": WEB_DASHBOARD_API_PROTOCOL,
        "version": WEB_DASHBOARD_API_VERSION,
        "front_panel": front_panel_inventory_snapshot("SDS200"),
    }
    assert daemon_client.hello_calls == 1
    assert daemon_client.front_panel_calls == 1
    assert daemon_client.snapshot_calls == 0
    assert "private model value" not in response.text
    assert rejected.status_code == 422
    assert rejected.json() == {
        "detail": "Front-panel inventory does not accept parameters."
    }


def test_web_dashboard_dispatches_only_exact_bodyless_menu_control() -> None:
    daemon_client = FakeDaemonApiClient(
        hello=_web_control_hello("scanner.front_panel.press"),
        snapshot=_web_control_snapshot(),
        front_panel=front_panel_inventory_snapshot(
            "SDS200",
            qualified_menu=True,
        ),
    )
    app = create_web_dashboard_app(lambda: daemon_client)

    with TestClient(app) as client:
        accepted = client.post("/api/v1/scanner/front-panel/menu")
        body = client.post("/api/v1/scanner/front-panel/menu", json={})
        query = client.post("/api/v1/scanner/front-panel/menu?key=M")
        unqualified = client.post("/api/v1/scanner/front-panel/enter")

    assert accepted.status_code == 200
    assert accepted.json()["control"]["operation"] == "scanner.front_panel.press"
    assert body.status_code == 400
    assert query.status_code == 400
    assert unqualified.status_code == 404
    assert daemon_client.control_calls == [
        ("press_front_panel", FrontPanelKey.MENU, 2.0),
    ]


def test_web_dashboard_status_negotiates_and_returns_snapshot() -> None:
    daemon_client = FakeDaemonApiClient(
        hello={"protocol": "sdsctl.daemon", "selected_version": 1},
        snapshot={
            "scanner_endpoint": "192.168.0.251",
            "scanner_connected": True,
        },
    )
    app = create_web_dashboard_app(lambda: daemon_client)

    with TestClient(app) as client:
        response = client.get("/api/v1/status")

    assert response.status_code == 200
    assert response.json() == {
        "protocol": WEB_DASHBOARD_API_PROTOCOL,
        "version": WEB_DASHBOARD_API_VERSION,
        "daemon": {
            "hello": {
                "protocol": "sdsctl.daemon",
                "selected_version": 1,
            },
            "snapshot": {
                "scanner_endpoint": "192.168.0.251",
                "scanner_connected": True,
            },
        },
    }
    assert daemon_client.entered is True
    assert daemon_client.closed is True
    assert daemon_client.hello_calls == 1
    assert daemon_client.snapshot_calls == 1


def test_web_dashboard_snapshot_negotiates_before_snapshot() -> None:
    daemon_client = FakeDaemonApiClient(
        hello={"selected_version": 1},
        snapshot={"scanner_connected": False},
    )
    app = create_web_dashboard_app(lambda: daemon_client)

    with TestClient(app) as client:
        response = client.get("/api/v1/snapshot")

    assert response.status_code == 200
    assert response.json() == {
        "protocol": WEB_DASHBOARD_API_PROTOCOL,
        "version": WEB_DASHBOARD_API_VERSION,
        "snapshot": {"scanner_connected": False},
    }
    assert daemon_client.hello_calls == 1
    assert daemon_client.snapshot_calls == 1
    assert daemon_client.closed is True


def test_web_dashboard_streams_ordered_daemon_events_as_sse() -> None:
    observed_at = datetime(2026, 8, 6, 18, 30, tzinfo=UTC)
    snapshot = DaemonEvent.create(
        7,
        DaemonEventKind.SNAPSHOT,
        {"state": "running", "scanner_connected": True},
        observed_at=observed_at,
    )
    connection = DaemonEvent.create(
        8,
        DaemonEventKind.SCANNER_CONNECTION,
        {
            "endpoint": "udp://192.0.2.25:50536",
            "connected": False,
        },
        observed_at=observed_at,
    )
    event_client = FakeDaemonEventClient(events=[snapshot, connection])
    app = create_web_dashboard_app(
        FakeDaemonApiClient,
        lambda: event_client,
    )

    with TestClient(app) as client:
        response = client.get("/api/v1/events")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-accel-buffering"] == "no"
    assert response.headers["x-content-type-options"] == "nosniff"

    lines = response.text.splitlines()
    assert [line for line in lines if line.startswith("id: ")] == [
        "id: 7",
        "id: 8",
    ]

    payloads = [
        json.loads(line.removeprefix("data: "))
        for line in lines
        if line.startswith("data: ")
    ]
    assert payloads == [snapshot.as_dict(), connection.as_dict()]
    assert event_client.receive_calls == 3
    assert event_client.closed is True


def test_web_dashboard_event_stream_cancellation_closes_daemon_client() -> None:
    observed_at = datetime(2026, 8, 7, 16, 0, tzinfo=UTC)
    snapshot = DaemonEvent.create(
        41,
        DaemonEventKind.SNAPSHOT,
        {"state": "running", "scanner_connected": True},
        observed_at=observed_at,
    )
    event_client = BlockingDaemonEventClient()

    async def exercise() -> None:
        iterator = web_dashboard._iter_daemon_events(event_client, snapshot)
        first = await anext(iterator)
        assert first.startswith(b"id: 41\n")

        pending = asyncio.create_task(anext(iterator))
        receive_started = await asyncio.to_thread(
            event_client.receive_started.wait,
            1.0,
        )
        assert receive_started is True

        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending

    asyncio.run(exercise())

    assert event_client.closed is True


def test_web_dashboard_redacts_initial_event_stream_failures() -> None:
    event_client = FakeDaemonEventClient(
        error=DaemonUnavailableError(
            "Daemon event socket was not found: /private/sdsctl/events.sock"
        )
    )
    app = create_web_dashboard_app(
        FakeDaemonApiClient,
        lambda: event_client,
    )

    with TestClient(app) as client:
        response = client.get("/api/v1/events")

    assert response.status_code == 503
    assert response.json() == {"detail": WEB_DASHBOARD_UNAVAILABLE_DETAIL}
    assert "/private/sdsctl/events.sock" not in response.text
    assert event_client.closed is True


def test_web_dashboard_events_require_configured_factory() -> None:
    app = create_web_dashboard_app(FakeDaemonApiClient)

    with TestClient(app) as client:
        response = client.get("/api/v1/events")

    assert response.status_code == 503
    assert response.json() == {"detail": WEB_DASHBOARD_UNAVAILABLE_DETAIL}


def test_web_dashboard_streams_validated_daemon_waterfall_records() -> None:
    checkpoint = waterfall_record(
        17,
        DaemonWaterfallRecordKind.SESSION_CHECKPOINT,
        {
            "state": "running",
            "gwf_poll_failures": 0,
            "waterfall_status": {
                "lower_frequency": "1540000",
                "center_frequency": "1550000",
                "upper_frequency": "1560000",
                "marker_frequency": "1555500",
                "marker_position": "120",
            },
        },
    )
    frame = waterfall_record(
        18,
        DaemonWaterfallRecordKind.GWF,
        {
            "source_sequence": 1,
            "values": [str(index) for index in range(240)],
            "responses_dropped": 0,
            "overflows": 0,
            "source_received_at": "2026-08-28T00:00:00+00:00",
        },
    )
    waterfall_client = FakeDaemonWaterfallClient(
        records=[checkpoint, frame]
    )
    app = create_web_dashboard_app(
        FakeDaemonApiClient,
        waterfall_client_factory=lambda: waterfall_client,
    )

    with TestClient(app) as client:
        response = client.get("/api/v1/waterfall")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith(
        "application/x-ndjson"
    )
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-accel-buffering"] == "no"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert [json.loads(line) for line in response.text.splitlines()] == [
        checkpoint.as_dict(),
        frame.as_dict(),
    ]
    assert waterfall_client.receive_calls == 3
    assert waterfall_client.closed is True


def test_web_dashboard_streams_waterfall_records_as_server_sent_events() -> None:
    checkpoint = waterfall_record(
        17,
        DaemonWaterfallRecordKind.SESSION_CHECKPOINT,
        {"state": "running"},
    )
    frame = waterfall_record(
        18,
        DaemonWaterfallRecordKind.GWF,
        {
            "source_sequence": 1,
            "values": [str(index) for index in range(240)],
            "responses_dropped": 0,
            "overflows": 0,
            "source_received_at": "2026-08-28T00:00:00+00:00",
        },
    )
    waterfall_client = FakeDaemonWaterfallClient(
        records=[checkpoint, frame]
    )
    app = create_web_dashboard_app(
        FakeDaemonApiClient,
        waterfall_client_factory=lambda: waterfall_client,
    )

    with TestClient(app) as client:
        response = client.get(
            "/api/v1/waterfall",
            headers={"Accept": "text/event-stream"},
        )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.text == (
        f"id: 17\ndata: {checkpoint.to_json_line().decode()}\n"
        f"id: 18\ndata: {frame.to_json_line().decode()}\n"
    )
    assert waterfall_client.receive_calls == 3
    assert waterfall_client.closed is True


def test_web_dashboard_waterfall_cancellation_releases_daemon_demand() -> None:
    checkpoint = waterfall_record(
        41,
        DaemonWaterfallRecordKind.SESSION_CHECKPOINT,
        {"state": "running"},
    )
    waterfall_client = BlockingDaemonWaterfallClient()

    async def exercise() -> None:
        iterator = web_dashboard._iter_daemon_waterfall(
            waterfall_client,
            checkpoint,
        )
        assert await anext(iterator) == checkpoint.to_json_line()
        pending = asyncio.create_task(anext(iterator))
        receive_started = await asyncio.to_thread(
            waterfall_client.receive_started.wait,
            1.0,
        )
        assert receive_started is True
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending

    asyncio.run(exercise())

    assert waterfall_client.closed is True


def test_web_dashboard_redacts_initial_waterfall_connection_failures() -> None:
    waterfall_client = FakeDaemonWaterfallClient(
        error=DaemonUnavailableError(
            "Daemon waterfall socket was not found: "
            "/private/sdsctl/waterfall.sock"
        )
    )
    app = create_web_dashboard_app(
        FakeDaemonApiClient,
        waterfall_client_factory=lambda: waterfall_client,
    )

    with TestClient(app) as client:
        response = client.get("/api/v1/waterfall")

    assert response.status_code == 503
    assert response.json() == {"detail": WEB_DASHBOARD_UNAVAILABLE_DETAIL}
    assert "/private/sdsctl/waterfall.sock" not in response.text
    assert waterfall_client.closed is True


def test_web_dashboard_waterfall_requires_configured_factory() -> None:
    app = create_web_dashboard_app(FakeDaemonApiClient)

    with TestClient(app) as client:
        response = client.get("/api/v1/waterfall")

    assert response.status_code == 503
    assert response.json() == {"detail": WEB_DASHBOARD_UNAVAILABLE_DETAIL}


def test_web_dashboard_streams_validated_daemon_pcmu_frames() -> None:
    first = pcmu_delivery(11, b"\xff\x7f\x00")
    second = pcmu_delivery(
        12,
        b"\x10\x20",
        packets_dropped=1,
        payload_bytes_dropped=3,
        overflows=1,
    )
    pcmu_client = FakeDaemonPcmuClient(deliveries=[first, second])
    app = create_web_dashboard_app(
        FakeDaemonApiClient,
        FakeDaemonEventClient,
        lambda: pcmu_client,
    )

    with TestClient(app) as client:
        response = client.get("/api/v1/audio")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/octet-stream")
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-accel-buffering"] == "no"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.content == (
        encode_pcmu_delivery(first) + encode_pcmu_delivery(second)
    )
    assert pcmu_client.connect_calls == 1
    assert pcmu_client.receive_calls == 3
    assert pcmu_client.closed is True


def test_web_dashboard_audio_stream_cancellation_closes_daemon_client() -> None:
    pcmu_client = BlockingDaemonPcmuClient()

    async def exercise() -> None:
        iterator = web_dashboard._iter_daemon_audio(pcmu_client)
        pending = asyncio.create_task(anext(iterator))
        receive_started = await asyncio.to_thread(
            pcmu_client.receive_started.wait,
            1.0,
        )
        assert receive_started is True

        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending

    asyncio.run(exercise())

    assert pcmu_client.closed is True


def test_web_dashboard_redacts_initial_pcmu_connection_failures() -> None:
    pcmu_client = FakeDaemonPcmuClient(
        connect_error=DaemonUnavailableError(
            "Daemon PCMU socket was not found: /private/sdsctl/pcmu.sock"
        )
    )
    app = create_web_dashboard_app(
        FakeDaemonApiClient,
        FakeDaemonEventClient,
        lambda: pcmu_client,
    )

    with TestClient(app) as client:
        response = client.get("/api/v1/audio")

    assert response.status_code == 503
    assert response.json() == {"detail": WEB_DASHBOARD_UNAVAILABLE_DETAIL}
    assert "/private/sdsctl/pcmu.sock" not in response.text
    assert pcmu_client.connect_calls == 1
    assert pcmu_client.receive_calls == 0
    assert pcmu_client.closed is True


def test_web_dashboard_audio_requires_configured_factory() -> None:
    app = create_web_dashboard_app(FakeDaemonApiClient)

    with TestClient(app) as client:
        response = client.get("/api/v1/audio")

    assert response.status_code == 503
    assert response.json() == {"detail": WEB_DASHBOARD_UNAVAILABLE_DETAIL}


def test_web_dashboard_redacts_daemon_failures() -> None:
    daemon_client = FakeDaemonApiClient(
        error=DaemonUnavailableError(
            "Daemon socket was not found: /private/sdsctl/daemon.sock"
        )
    )
    app = create_web_dashboard_app(lambda: daemon_client)

    with TestClient(app) as client:
        response = client.get("/api/v1/status")

    assert response.status_code == 503
    assert response.json() == {"detail": WEB_DASHBOARD_UNAVAILABLE_DETAIL}
    assert "/private/sdsctl/daemon.sock" not in response.text
    assert daemon_client.closed is True



def _web_control_hello(*operations: str) -> dict[str, object]:
    return {
        "read_only": False,
        "control_operations": list(operations),
    }


def _web_control_snapshot() -> dict[str, object]:
    return {
        "state": "running",
        "scanner_connected": True,
        "radio_state": {
            "system_index": 100,
            "system_hold": "Off",
            "department_index": 200,
            "department_hold": "On",
            "site_index": 300,
            "site_hold": "Off",
            "channel_index": 400,
            "channel_kind": "TGID",
            "channel_hold": "On",
        },
    }


def test_web_dashboard_scanner_controls_resolve_current_snapshot() -> None:
    daemon_client = FakeDaemonApiClient(
        hello=_web_control_hello(
            "scanner.hold_state",
            "scanner.next",
            "scanner.previous",
            "scanner.reconnect",
        ),
        snapshot=_web_control_snapshot(),
    )
    app = create_web_dashboard_app(lambda: daemon_client)

    with TestClient(app) as client:
        system = client.post(
            "/api/v1/scanner/hold/system",
            json={"held": True},
        )
        department = client.post(
            "/api/v1/scanner/hold/department",
            json={"held": False},
        )
        site = client.post(
            "/api/v1/scanner/hold/site",
            json={"held": True},
        )
        channel = client.post(
            "/api/v1/scanner/hold/channel",
            json={"held": False},
        )
        previous_scopes = [
            client.post(f"/api/v1/scanner/previous/{scope}")
            for scope in ("system", "department", "site", "channel")
        ]
        next_scopes = [
            client.post(f"/api/v1/scanner/next/{scope}")
            for scope in ("system", "department", "site", "channel")
        ]
        previous = client.post("/api/v1/scanner/previous")
        next_response = client.post("/api/v1/scanner/next")
        reconnect = client.post("/api/v1/scanner/reconnect")

    for response in (
        system,
        department,
        site,
        channel,
        *previous_scopes,
        *next_scopes,
        previous,
        next_response,
        reconnect,
    ):
        assert response.status_code == 200
        assert response.json()["control"]["snapshot"] == _web_control_snapshot()

    assert daemon_client.control_calls == [
        ("hold_state", "system", True, 4.0),
        ("hold_state", "department", False, 4.0),
        ("hold_state", "site", True, 4.0),
        ("hold_state", "channel", False, 4.0),
        ("previous", "SYS", 100, None, 1, 2.0),
        ("previous", "DEPT", 200, 100, 1, 2.0),
        ("previous", "SITE", 300, None, 1, 2.0),
        ("previous", "TGID", 400, None, 1, 2.0),
        ("next", "SYS", 100, None, 1, 2.0),
        ("next", "DEPT", 200, 100, 1, 2.0),
        ("next", "SITE", 300, None, 1, 2.0),
        ("next", "TGID", 400, None, 1, 2.0),
        ("previous", "TGID", 400, None, 1, 2.0),
        ("next", "TGID", 400, None, 1, 2.0),
        ("reconnect", 2.0),
    ]
    assert daemon_client.hello_calls == 15
    assert daemon_client.snapshot_calls == 10


def test_web_dashboard_rejects_unadvertised_scanner_control() -> None:
    daemon_client = FakeDaemonApiClient(
        hello=_web_control_hello("scanner.reconnect"),
        snapshot=_web_control_snapshot(),
    )
    app = create_web_dashboard_app(lambda: daemon_client)

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/scanner/hold/channel",
            json={"held": True},
        )

    assert response.status_code == 409
    assert response.json() == {
        "detail": web_dashboard.WEB_DASHBOARD_CONTROL_UNAVAILABLE_DETAIL,
    }
    assert daemon_client.snapshot_calls == 0
    assert daemon_client.control_calls == []


@pytest.mark.parametrize(
    "payload",
    [
        None,
        {},
        {"held": "true"},
        {"held": True, "extra": 1},
    ],
)
def test_web_dashboard_rejects_invalid_hold_state_body(
    payload: object,
) -> None:
    daemon_client = FakeDaemonApiClient(
        hello=_web_control_hello("scanner.hold_state"),
        snapshot=_web_control_snapshot(),
    )
    app = create_web_dashboard_app(lambda: daemon_client)

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/scanner/hold/system",
            json=payload,
        )

    assert response.status_code == 400
    assert response.json() == {
        "detail": web_dashboard.WEB_DASHBOARD_CONTROL_INVALID_DETAIL,
    }
    assert daemon_client.hello_calls == 0
    assert daemon_client.control_calls == []


def test_web_dashboard_rejects_unavailable_current_selection() -> None:
    snapshot = _web_control_snapshot()
    snapshot["radio_state"] = {
        "channel_index": 400,
        "channel_kind": "SrchFrequency",
    }
    daemon_client = FakeDaemonApiClient(
        hello=_web_control_hello("scanner.next"),
        snapshot=snapshot,
    )
    app = create_web_dashboard_app(lambda: daemon_client)

    with TestClient(app) as client:
        response = client.post("/api/v1/scanner/next")

    assert response.status_code == 409
    assert response.json() == {
        "detail": (
            web_dashboard.WEB_DASHBOARD_CONTROL_SELECTION_UNAVAILABLE_DETAIL
        ),
    }
    assert daemon_client.control_calls == []


@pytest.mark.parametrize(
    ("code", "status_code", "detail"),
    [
        (
            "control_busy",
            409,
            web_dashboard.WEB_DASHBOARD_CONTROL_BUSY_DETAIL,
        ),
        (
            "control_unavailable",
            409,
            web_dashboard.WEB_DASHBOARD_CONTROL_UNAVAILABLE_DETAIL,
        ),
        (
            "unsupported_operation",
            409,
            web_dashboard.WEB_DASHBOARD_CONTROL_UNAVAILABLE_DETAIL,
        ),
        (
            "control_timeout",
            504,
            web_dashboard.WEB_DASHBOARD_CONTROL_TIMEOUT_DETAIL,
        ),
        (
            "control_rejected",
            409,
            web_dashboard.WEB_DASHBOARD_CONTROL_REJECTED_DETAIL,
        ),
        (
            "invalid_parameters",
            400,
            web_dashboard.WEB_DASHBOARD_CONTROL_INVALID_DETAIL,
        ),
        (
            "control_failed",
            503,
            web_dashboard.WEB_DASHBOARD_CONTROL_FAILED_DETAIL,
        ),
    ],
)
def test_web_dashboard_maps_scanner_control_errors(
    code: str,
    status_code: int,
    detail: str,
) -> None:
    daemon_client = FakeDaemonApiClient(
        hello=_web_control_hello("scanner.reconnect"),
        snapshot=_web_control_snapshot(),
        control_error=DaemonRequestError(
            code,
            "secret daemon detail /private/control.sock",
            request_id="control-web-1",
        ),
    )
    app = create_web_dashboard_app(lambda: daemon_client)

    with TestClient(app) as client:
        response = client.post("/api/v1/scanner/reconnect")

    assert response.status_code == status_code
    assert response.json() == {"detail": detail}
    assert "secret" not in response.text
    assert "/private/control.sock" not in response.text


def test_web_dashboard_redacts_scanner_control_connection_failures() -> None:
    daemon_client = FakeDaemonApiClient(
        error=DaemonUnavailableError("/private/sdsctl/daemon.sock"),
    )
    app = create_web_dashboard_app(lambda: daemon_client)

    with TestClient(app) as client:
        response = client.post("/api/v1/scanner/reconnect")

    assert response.status_code == 503
    assert response.json() == {
        "detail": web_dashboard.WEB_DASHBOARD_CONTROL_UNAVAILABLE_DETAIL,
    }
    assert "/private/sdsctl/daemon.sock" not in response.text
    assert daemon_client.control_calls == []


def test_web_dashboard_semantic_release_does_not_depend_on_cached_index() -> None:
    unavailable = (1 << 32) - 1
    daemon_client = FakeDaemonApiClient(
        hello=_web_control_hello(
            "scanner.hold_state",
            "scanner.next",
            "scanner.previous",
        ),
        snapshot={
            "state": "running",
            "scanner_connected": True,
            "radio_state": {
                "channel_kind": "TGID",
                "channel_index": unavailable,
                "channel_hold": "On",
            },
        },
    )
    app = create_web_dashboard_app(lambda: daemon_client)

    with TestClient(app) as client:
        channel_release = client.post(
            "/api/v1/scanner/hold/channel",
            json={"held": False},
        )
        next_channel = client.post("/api/v1/scanner/next")
        previous_channel = client.post("/api/v1/scanner/previous")

    assert channel_release.status_code == 200
    for response in (next_channel, previous_channel):
        assert response.status_code == 409
        assert response.json() == {
            "detail": (
                web_dashboard.WEB_DASHBOARD_CONTROL_SELECTION_UNAVAILABLE_DETAIL
            ),
        }
    assert daemon_client.control_calls == [
        ("hold_state", "channel", False, 4.0),
    ]


def test_web_dashboard_recording_routes_proxy_daemon_api() -> None:
    daemon_client = FakeDaemonApiClient()
    app = create_web_dashboard_app(lambda: daemon_client)

    with TestClient(app) as client:
        status = client.get("/api/v1/recording")
        started = client.post("/api/v1/recording/start")
        stopped = client.post("/api/v1/recording/stop")
        recordings = client.get("/api/v1/recordings")

    assert status.status_code == 200
    assert status.json()["recording"]["status"] == "idle"
    assert started.status_code == 200
    assert started.json()["recording"]["status"] == "recording"
    assert stopped.status_code == 200
    assert stopped.json()["recording"]["status"] == "stopped"
    assert recordings.status_code == 200
    assert recordings.json()["recordings"]["total_entries"] == 1
    assert daemon_client.recording_status_calls == 1
    assert daemon_client.recording_start_calls == 1
    assert daemon_client.recording_stop_calls == 1
    assert daemon_client.recordings_list_calls == 1


@pytest.mark.parametrize(
    ("code", "status_code", "detail"),
    [
        ("recording_busy", 409, web_dashboard.WEB_DASHBOARD_RECORDING_BUSY_DETAIL),
        (
            "recording_unavailable",
            503,
            web_dashboard.WEB_DASHBOARD_RECORDING_UNAVAILABLE_DETAIL,
        ),
        (
            "recording_failed",
            503,
            web_dashboard.WEB_DASHBOARD_RECORDING_FAILED_DETAIL,
        ),
    ],
)
def test_web_dashboard_maps_recording_api_errors(
    code: str,
    status_code: int,
    detail: str,
) -> None:
    daemon_client = FakeDaemonApiClient(
        recording_error=DaemonRequestError(
            code,
            "secret daemon detail /private/recordings",
            request_id="recording-web-1",
        )
    )
    app = create_web_dashboard_app(lambda: daemon_client)

    with TestClient(app) as client:
        response = client.post("/api/v1/recording/start")

    assert response.status_code == status_code
    assert response.json() == {"detail": detail}
    assert "secret" not in response.text
    assert "/private/recordings" not in response.text


def test_web_dashboard_streams_recording_via_private_daemon_client() -> None:
    def forbidden_pcmu_factory() -> FakeDaemonPcmuClient:
        raise AssertionError("saved recording playback must not open daemon PCMU")

    recording_file_client = FakeDaemonRecordingFileClient(
        payload=b"RIFF" + (b"\x00" * 32)
    )
    app = create_web_dashboard_app(
        FakeDaemonApiClient,
        FakeDaemonEventClient,
        forbidden_pcmu_factory,
        lambda: recording_file_client,
    )

    with TestClient(app) as client:
        response = client.get(
            "/api/v1/recordings/file/2026/08/test.wav"
        )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("audio/wav")
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-length"] == "36"
    assert response.content == b"RIFF" + (b"\x00" * 32)
    assert recording_file_client.identifiers == ["2026/08/test.wav"]
    assert recording_file_client.downloads[0].closed is True


@pytest.mark.parametrize(
    ("status", "status_code", "detail"),
    [
        (
            RecordingFileResponseStatus.INVALID_IDENTIFIER,
            400,
            web_dashboard.WEB_DASHBOARD_RECORDING_INVALID_IDENTIFIER_DETAIL,
        ),
        (
            RecordingFileResponseStatus.NOT_FOUND,
            404,
            web_dashboard.WEB_DASHBOARD_RECORDING_NOT_FOUND_DETAIL,
        ),
        (
            RecordingFileResponseStatus.NOT_PLAYABLE,
            409,
            web_dashboard.WEB_DASHBOARD_RECORDING_NOT_PLAYABLE_DETAIL,
        ),
        (
            RecordingFileResponseStatus.UNAVAILABLE,
            409,
            web_dashboard.WEB_DASHBOARD_RECORDING_UNAVAILABLE_DETAIL,
        ),
        (
            RecordingFileResponseStatus.FAILED,
            503,
            web_dashboard.WEB_DASHBOARD_RECORDING_FAILED_DETAIL,
        ),
    ],
)
def test_web_dashboard_maps_recording_file_errors(
    status: RecordingFileResponseStatus,
    status_code: int,
    detail: str,
) -> None:
    recording_file_client = FakeDaemonRecordingFileClient(
        error=DaemonRecordingFileRequestError(status)
    )
    app = create_web_dashboard_app(
        FakeDaemonApiClient,
        FakeDaemonEventClient,
        FakeDaemonPcmuClient,
        lambda: recording_file_client,
    )

    with TestClient(app) as client:
        response = client.get(
            "/api/v1/recordings/file/private/secret.wav"
        )

    assert response.status_code == status_code
    assert response.json() == {"detail": detail}
    assert "private/secret.wav" not in response.text


def test_web_dashboard_recording_file_requires_configured_factory() -> None:
    app = create_web_dashboard_app(FakeDaemonApiClient)

    with TestClient(app) as client:
        response = client.get("/api/v1/recordings/file/test.wav")

    assert response.status_code == 503
    assert response.json() == {
        "detail": web_dashboard.WEB_DASHBOARD_RECORDING_UNAVAILABLE_DETAIL
    }


def test_web_dashboard_redacts_recording_file_connection_failures() -> None:
    recording_file_client = FakeDaemonRecordingFileClient(
        error=DaemonUnavailableError(
            "Daemon recording-file socket was not found: "
            "/private/sdsctl/recordings.sock"
        )
    )
    app = create_web_dashboard_app(
        FakeDaemonApiClient,
        FakeDaemonEventClient,
        FakeDaemonPcmuClient,
        lambda: recording_file_client,
    )

    with TestClient(app) as client:
        response = client.get("/api/v1/recordings/file/test.wav")

    assert response.status_code == 503
    assert response.json() == {
        "detail": web_dashboard.WEB_DASHBOARD_RECORDING_UNAVAILABLE_DETAIL
    }
    assert "/private/sdsctl/recordings.sock" not in response.text


def test_web_dashboard_serves_local_interactive_docs_without_daemon() -> None:
    def forbidden_factory() -> FakeDaemonApiClient:
        raise AssertionError("API documentation must not connect to the daemon")

    app = create_web_dashboard_app(forbidden_factory)

    with TestClient(app) as client:
        swagger_response = client.get("/api/v1/docs")
        redoc_response = client.get("/api/v1/redoc")
        swagger_css = client.get("/assets/api-docs/swagger-ui.css")
        swagger_bundle = client.get("/assets/api-docs/swagger-ui-bundle.js")
        swagger_init = client.get("/assets/api-docs/swagger-ui-init.js")
        redoc_bundle = client.get("/assets/api-docs/redoc.standalone.js")
        redoc_init = client.get("/assets/api-docs/redoc-init.js")
        legacy_docs_response = client.get("/docs")
        legacy_redoc_response = client.get("/redoc")
        openapi_response = client.get("/api/v1/openapi.json")

    assert swagger_response.status_code == 200
    assert swagger_response.headers["content-type"].startswith("text/html")
    assert swagger_response.headers["cache-control"] == "no-store"
    swagger_csp = swagger_response.headers["content-security-policy"]
    assert "default-src 'none'" in swagger_csp
    assert "style-src 'self' 'unsafe-inline'" in swagger_csp
    assert "script-src 'self'" in swagger_csp
    assert "connect-src 'self'" in swagger_csp
    assert "https:" not in swagger_csp
    assert 'href="../../assets/api-docs/swagger-ui.css"' in swagger_response.text
    assert (
        'src="../../assets/api-docs/swagger-ui-bundle.js"'
        in swagger_response.text
    )
    assert 'src="../../assets/api-docs/swagger-ui-init.js"' in swagger_response.text
    assert "https://" not in swagger_response.text
    assert "http://" not in swagger_response.text
    assert "<style" not in swagger_response.text
    assert "<script>" not in swagger_response.text

    assert redoc_response.status_code == 200
    assert redoc_response.headers["content-type"].startswith("text/html")
    assert redoc_response.headers["cache-control"] == "no-store"
    redoc_csp = redoc_response.headers["content-security-policy"]
    assert "style-src 'self' 'unsafe-inline'" in redoc_csp
    assert "script-src 'self'" in redoc_csp
    assert "connect-src 'self'" in redoc_csp
    assert "https:" not in redoc_csp
    assert 'src="../../assets/api-docs/redoc.standalone.js"' in redoc_response.text
    assert 'src="../../assets/api-docs/redoc-init.js"' in redoc_response.text
    assert "https://" not in redoc_response.text
    assert "http://" not in redoc_response.text
    assert "<style" not in redoc_response.text
    assert "<script>" not in redoc_response.text

    assert swagger_css.status_code == 200
    assert swagger_css.headers["content-type"].startswith("text/css")
    assert len(swagger_css.content) == 178977

    assert swagger_bundle.status_code == 200
    assert swagger_bundle.headers["content-type"].startswith(
        "application/javascript"
    )
    assert len(swagger_bundle.content) == 1551729

    assert swagger_init.status_code == 200
    assert swagger_init.headers["content-type"].startswith(
        "application/javascript"
    )
    assert 'url: "openapi.json"' in swagger_init.text
    assert "validatorUrl: null" in swagger_init.text
    assert "https://" not in swagger_init.text
    assert "http://" not in swagger_init.text

    assert redoc_bundle.status_code == 200
    assert redoc_bundle.headers["content-type"].startswith(
        "application/javascript"
    )
    assert len(redoc_bundle.content) == 1097271

    assert redoc_init.status_code == 200
    assert redoc_init.headers["content-type"].startswith(
        "application/javascript"
    )
    assert '"openapi.json"' in redoc_init.text
    assert "https://" not in redoc_init.text
    assert "http://" not in redoc_init.text

    assert legacy_docs_response.status_code == 404
    assert legacy_redoc_response.status_code == 404
    assert openapi_response.status_code == 200
    assert openapi_response.json()["info"]["version"] == __version__
    assert "/api/v1/docs" not in openapi_response.json()["paths"]
    assert "/api/v1/redoc" not in openapi_response.json()["paths"]
    assert "/api/v1/events" in openapi_response.json()["paths"]
    assert "/api/v1/audio" in openapi_response.json()["paths"]
    assert "/api/v1/waterfall" in openapi_response.json()["paths"]
    assert "/api/v1/recording" in openapi_response.json()["paths"]
    assert "/api/v1/scanner/hold/{scope}" in openapi_response.json()["paths"]
    assert "/api/v1/scanner/next" in openapi_response.json()["paths"]
    assert "/api/v1/scanner/next/{scope}" in openapi_response.json()["paths"]
    assert "/api/v1/scanner/previous" in openapi_response.json()["paths"]
    assert (
        "/api/v1/scanner/previous/{scope}"
        in openapi_response.json()["paths"]
    )
    assert "/api/v1/scanner/reconnect" in openapi_response.json()["paths"]
    assert "/api/v1/scanner/front-panel" in openapi_response.json()["paths"]
    assert "/api/v1/recordings" in openapi_response.json()["paths"]
    assert (
        "/api/v1/recordings/file/{identifier}"
        in openapi_response.json()["paths"]
    )

def test_dashboard_layout_uses_dedicated_recording_library_panel() -> None:
    repository_root = Path(__file__).resolve().parents[1]
    dashboard = (
        repository_root
        / "src"
        / "sds200"
        / "web_assets"
        / "dashboard.html"
    ).read_text(encoding="utf-8")

    assert dashboard.count('id="scanner-reconnect"') == 1

    diagnostics_start = dashboard.index('id="pane-diagnostics"')
    scanner_start = dashboard.index('id="pane-scanner"', diagnostics_start)
    controls_start = dashboard.index('id="pane-controls"', scanner_start)
    recordings_start = dashboard.index('id="pane-recordings"', controls_start)
    deck_end = dashboard.index("</div>\n    </div>\n  </main>", recordings_start)

    diagnostics_pane = dashboard[diagnostics_start:scanner_start]
    scanner_pane = dashboard[scanner_start:controls_start]
    controls_pane = dashboard[controls_start:recordings_start]
    recordings_pane = dashboard[recordings_start:deck_end]

    assert 'id="runtime-title"' in diagnostics_pane
    assert 'id="daemon-state"' in diagnostics_pane
    assert 'class="panel daemon-runtime-section"' in diagnostics_pane
    assert 'class="panel browser-audio-diagnostics"' in diagnostics_pane
    assert 'id="audio-playback-controls"' in diagnostics_pane
    assert 'id="audio-source"' in diagnostics_pane
    assert 'id="scanner-reconnect"' not in diagnostics_pane
    assert 'id="pane-audio"' not in dashboard
    assert 'id="pane-tab-audio"' not in dashboard
    assert 'id="radio-activity-panel"' in scanner_pane
    assert 'id="scanner-reconnect"' in controls_pane
    assert 'id="front-panel-title"' in controls_pane
    assert 'id="front-panel-status"' in controls_pane
    assert 'id="front-panel-key-grid"' in controls_pane
    assert 'id="runtime-title"' not in controls_pane
    assert 'class="recordings-layout"' in recordings_pane
    assert 'class="panel recording-capture-panel"' in recordings_pane
    assert 'class="panel recording-library-panel"' in recordings_pane
    assert 'id="recordings-title"' in recordings_pane
    assert 'id="recordings-previous-page"' in recordings_pane
    assert 'id="recordings-next-page"' in recordings_pane


def test_universal_dashboard_menu_contract() -> None:
    asset_root = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "sds200"
        / "web_assets"
    )
    script = (asset_root / "dashboard.js").read_text(encoding="utf-8")
    viewport = (asset_root / "dashboard-viewport.css").read_text(encoding="utf-8")

    assert "let nativeMenuController = null" in script
    assert "function initializeNativeMenu(logout, logoutButton)" in script
    assert "nativeMenuController = initializeNativeMenu(logout, button)" in script
    menu_initialization = script.index(
        "nativeMenuController = initializeNativeMenu(logout, button)"
    )
    assert menu_initialization < script.index("if (!nativeAccessMode) return;", menu_initialization)
    assert "if (displayOnly) initializeDisplayNavigation(nativeMenuController)" in script
    assert 'trigger.id = "native-menu-toggle"' in script
    assert 'const trigger = make("button")' in script
    assert 'make("span", "Menu", "native-menu-label")' in script
    assert 'make("span", "☰", "native-menu-icon")' in script
    assert 'triggerIcon.setAttribute("aria-hidden", "true")' in script
    assert 'title.id = "native-menu-title"' in script
    assert 'sessionSummary.id = "native-session-summary"' in script
    assert 'dialog.id = "native-menu"' in script
    assert 'document.createComment("native drawer control position")' in script
    assert "appearance.append(node)" in script
    assert 'element("matrix-rain-controls")' in script
    assert 'element("theme-effects-controls")' in script
    assert 'const presentation = make("section", null, "native-menu-presentation")' in script
    assert 'document.createComment("native drawer presentation position")' in script
    assert "presentation.append(mimicToolbar)" in script
    assert 'const audio = make("section", null, "native-menu-audio")' in script
    assert "const displayAudioAllowed = !displayOnly ||" in script
    assert 'document.documentElement.dataset.displayAudio === "enabled"' in script
    assert "if (displayOnly && displayAudioAllowed)" in script
    assert 'automaticAudio.id = "display-audio-auto-start"' in script
    assert "Start live audio automatically in this display profile" in script
    assert "if (!displayAudioAllowed)" in script
    start_audio = script.split("async function startAudioPlayback(", 1)[1].split(
        "function initializeAudioPlayback()", 1
    )[0]
    assert "if (!displayAudioAllowed || authenticationRequired) return;" in start_audio
    assert "if (displayOnly || authenticationRequired) return;" not in start_audio
    assert "setTimeout" not in start_audio
    assert "Automatic playback stopped:" in start_audio
    assert "Use Play audio to retry." in start_audio
    initialize_audio = script.split("function initializeAudioPlayback()", 1)[1].split(
        "function homeAssistantIntegrationPanelAvailable()", 1
    )[0]
    assert 'readStoredValue(DISPLAY_AUDIO_AUTO_START_STORAGE_KEY) === "enabled"' in initialize_audio
    assert (
        'readSessionValue(DISPLAY_AUDIO_AUTO_SUPPRESSION_KEY) !== "suppressed"'
        in initialize_audio
    )
    assert "void startAudioPlayback({automatic: true})" in initialize_audio
    assert 'writeSessionValue(DISPLAY_AUDIO_AUTO_SUPPRESSION_KEY, "suppressed")' in script
    assert "stopAudioPlayback({suppressAutomatic: true})" in script
    assert 'element("audio-playback-controls")' in script
    assert 'document.createComment("native drawer audio playback position")' in script
    assert "audio.append(audioPlayback)" in script
    assert 'audioPlayback.hidden = true' in script
    assert 'element("dashboard-page-identity")' in script
    assert 'element("dashboard-status-details")' in script
    assert 'document.querySelector(".header-actions").append(dashboardMessage)' in script
    assert 'document.querySelector(".overview").hidden = true' in script
    assert 'banner.setAttribute("role", "alert")' in script
    assert 'banner.setAttribute("aria-live", "assertive")' in script
    assert "banner.hidden = true" in script
    assert 'displayOnly ? "auth/display/login" : "auth/login"' in script
    assert "nativeMenuController?.invalidate()" in script
    assert "if (logoutButton !== null) logoutButton.disabled = true" in script
    assert "if (logout !== null) logout.hidden = true" in script
    assert 'close({restoreFocus: false})' in script
    close_source = script.split("const close = ({restoreFocus = true} = {}) => {", 1)[1].split(
        "const open = () => {", 1
    )[0]
    expanded_reset = 'trigger.setAttribute("aria-expanded", "false")'
    assert close_source.index(expanded_reset) < close_source.index(
        "if (dialog.open) dialog.close()"
    )
    close_event_source = script.split('dialog.addEventListener("close", () => {', 1)[1].split(
        "});", 1
    )[0]
    assert expanded_reset in close_event_source
    assert (
        '"a[href], button, input, select, textarea, summary, '
        "[tabindex]:not([tabindex='-1'])\""
    ) in script
    assert 'dialog.addEventListener("pointerdown"' in script
    assert 'dialog.addEventListener("pointercancel"' in script
    assert 'backdropPointerStartedOutside && event.target === dialog' in script

    assert "#native-menu[open]" in viewport
    assert "env(safe-area-inset-top)" in viewport
    assert "100dvh" in viewport
    assert "overflow-x: hidden !important" in viewport
    assert "overflow-y: auto !important" in viewport
    assert "overscroll-behavior: contain !important" in viewport
    assert "scrollbar-gutter: stable !important" in viewport
    assert ".native-menu-presentation" in viewport
    assert ".native-menu-audio" in viewport
    assert 'html[data-access-mode="display"]:not([data-display-audio="enabled"])' in viewport
    assert ".native-menu-page" in viewport
    assert ".native-menu-status-details" in viewport
    assert "#native-menu .mimic-toolbar:not([hidden])" in viewport
    assert "#native-menu-toggle .native-menu-label { display: none !important; }" in viewport
    assert "#native-menu-toggle .native-menu-icon" in viewport
    assert "grid-template-columns: 44px minmax(0, 1fr) !important" in viewport
    assert "font-size: min(1.2rem, 5vw) !important" in viewport
    assert "[tabindex]:not([tabindex=\"-1\"])" in viewport
    assert "min-height: 44px !important" in viewport
    assert 'html[data-access-mode][data-session-state="login-required"] .dashboard' in viewport
    assert "html[data-access-mode] .dashboard {" not in viewport
    assert "@media (forced-colors: active)" in viewport


@pytest.mark.parametrize("disconnect", ["start", "body", "event"])
def test_recording_file_download_closes_when_dashboard_client_disconnects(
    disconnect: str,
) -> None:
    client = FakeDaemonRecordingFileClient(payload=b"RIFF" + b"\0" * (80 * 1024))
    app = create_web_dashboard_app(
        FakeDaemonApiClient,
        FakeDaemonEventClient,
        None,
        lambda: client,
    )

    async def exercise() -> None:
        started = asyncio.Event()

        async def send(message: Message) -> None:
            if message["type"] == "http.response.start":
                assert message["status"] == 200
                started.set()
                if disconnect == "start":
                    raise BrokenPipeError("fixture closed before reading the response")
                if disconnect == "event":
                    await asyncio.Future()
            if message["type"] == "http.response.body" and disconnect == "body":
                assert message["body"]
                raise BrokenPipeError("fixture closed during the recording body")

        async def receive() -> Message:
            await started.wait()
            return {"type": "http.disconnect"}

        path = "/api/v1/recordings/file/2026/08/test.wav"
        scope: Scope = {
            "type": "http", "method": "GET", "scheme": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3" if disconnect == "event" else "2.4"},
            "http_version": "1.1", "path": path, "raw_path": path.encode(),
            "headers": [(b"host", b"localhost")], "query_string": b"", "root_path": "",
            "server": ("127.0.0.1", 8170), "client": ("127.0.0.1", 40000),
        }
        try:
            if disconnect == "event":
                await asyncio.wait_for(app(scope, receive, send), timeout=2)
            else:
                with pytest.raises(ClientDisconnect):
                    await asyncio.wait_for(app(scope, receive, send), timeout=2)
            assert len(client.downloads) == 1
            assert client.downloads[0].closed
        finally:
            for download in client.downloads:
                if not download.closed:
                    download.close()

    asyncio.run(exercise())
