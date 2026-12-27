"""Daemon-backed HTTP application and browser dashboard shell."""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass
from functools import cache
from html import escape
from importlib.resources import files
from pathlib import Path
from typing import Annotated, Literal, Protocol, TypeAlias

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import __version__
from .browser_device_http import BrowserDeviceHTTP
from .browser_device_ingress import (
    BROWSER_ADMIN_PATH,
    BrowserDeviceIngress,
    BrowserDeviceIngressMiddleware,
)
from .browser_device_sessions import BrowserDeviceSessions
from .daemon_api import DaemonApiOperation
from .daemon_events import DaemonEvent
from .daemon_recording_file_client import (
    DaemonRecordingFileDownload,
    DaemonRecordingFileRequestError,
)
from .daemon_recording_file_protocol import RecordingFileResponseStatus
from .daemon_waterfall_protocol import DaemonWaterfallRecord
from .exceptions import DaemonRequestError, SDS200Error
from .favorites_profile_browser import (
    FAVORITES_PROFILE_BROWSER_PATH,
    attach_favorites_profile_browser_routes,
)
from .favorites_profile_http import attach_favorites_profile_read_routes
from .favorites_profile_import import FavoritesFtpProfileSource
from .favorites_profile_preview_http import (
    FAVORITES_PROFILE_PREVIEW_OWNER_STATE,
    FavoritesProfilePreviewHTTP,
    favorites_profile_editing_available,
)
from .favorites_profile_store import FavoritesProfileStore
from .front_panel_keys import FrontPanelKey
from .home_assistant_app_advanced_ingress import (
    home_assistant_app_advanced_ingress_status,
    issue_home_assistant_app_advanced_ingress_client,
    read_home_assistant_app_advanced_ingress_certificate,
    rotate_home_assistant_app_advanced_ingress_dashboard_password,
    rotate_home_assistant_app_advanced_ingress_identity,
    set_home_assistant_app_advanced_ingress_client_revoked,
)
from .home_assistant_integration_ingress import (
    HomeAssistantIntegrationAction,
    execute_home_assistant_integration_ingress_action,
    home_assistant_integration_ingress_status,
    reveal_home_assistant_integration_bridge_key,
    rotate_home_assistant_integration_ingress_bridge_key,
)
from .pcmu_protocol import encode_pcmu_delivery
from .pcmu_subscriptions import PcmuPacketDelivery
from .scanner_display_http_trace import MimicRequestTimingMiddleware, mark_display_handler
from .scanner_display_ingress import (
    DISPLAY_PROFILE_ADMIN_PATH,
    ScannerDisplayIngress,
    ScannerDisplayIngressMiddleware,
)
from .state import RadioStateSnapshot
from .tui_controls import HoldScope, hold_selection
from .web_asset_compression import packaged_asset_response
from .web_auth import (
    WebDashboardAuthentication,
    WebDashboardAuthenticationMiddleware,
)
from .web_supplemental import attach_supplemental_routes
from .web_theme_runtime import (
    WebThemeRuntimeRegistry,
    build_web_theme_runtime,
    read_web_theme_stylesheet,
)
from .web_themes import WebThemeError
from .web_typography import WEB_TYPOGRAPHY_FONTS

WEB_DASHBOARD_API_PROTOCOL = "sdsctl.web"
WEB_DASHBOARD_API_VERSION = 1
WEB_DASHBOARD_UNAVAILABLE_DETAIL = "The scanner daemon is unavailable."
WEB_DASHBOARD_HOME_ASSISTANT_INGRESS_CLIENT = "172.30.32.2"
WEB_DASHBOARD_HOME_ASSISTANT_INGRESS_FORBIDDEN_DETAIL = (
    "Home Assistant Ingress access is required."
)

_WEB_ASSET_PACKAGE = "sds200.web_assets"
_WEB_THEME_ARTWORK = {
    "noir-detective-office.webp": "image/webp",
    "noir-detective-office.svg": "image/svg+xml",
    "art-deco-radio-cabinet.webp": "image/webp",
    "art-deco-radio-cabinet.svg": "image/svg+xml",
    "cold-war-radar-console.webp": "image/webp",
    "cold-war-radar-console.svg": "image/svg+xml",
    "comic-radio-city.webp": "image/webp",
    "comic-radio-city.svg": "image/svg+xml",
    "desert-empire-observatory.webp": "image/webp",
    "desert-empire-observatory.svg": "image/svg+xml",
    "dieselpunk-dispatch-board.webp": "image/webp",
    "dieselpunk-dispatch-board.svg": "image/svg+xml",
    "fantasy-cartographer-atlas.webp": "image/webp",
    "fantasy-cartographer-atlas.svg": "image/svg+xml",
    "gothic-cathedral-nave.webp": "image/webp",
    "gothic-cathedral-nave.svg": "image/svg+xml",
    "steampunk-telegraph-desk.webp": "image/webp",
    "steampunk-telegraph-desk.svg": "image/svg+xml",
    "retro-arcade-cabinet.webp": "image/webp",
    "retro-arcade-cabinet.svg": "image/svg+xml",
    "y2k-media-receiver.webp": "image/webp",
    "y2k-media-receiver.svg": "image/svg+xml",
    "mecha-service-cockpit.webp": "image/webp",
    "mecha-service-cockpit.svg": "image/svg+xml",
    "motorsport-pit-wall-booth.webp": "image/webp",
    "motorsport-pit-wall-booth.svg": "image/svg+xml",
    "national-parks-ranger-station.webp": "image/webp",
    "national-parks-ranger-station.svg": "image/svg+xml",
    "solarpunk-greenhouse-relay.webp": "image/webp",
    "solarpunk-greenhouse-relay.svg": "image/svg+xml",
}
_WEB_STYLESHEET_CASCADE_LAYERS = (
    "sdsctl-viewport-contract, sdsctl-shared, sdsctl-managed-theme"
)
_WEB_RESPONSE_HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": (
        "default-src 'none'; "
        "style-src 'self'; "
        "script-src 'self'; "
        "connect-src 'self'; "
        "media-src 'self'; "
        "img-src 'self'; "
        "font-src 'self'; "
        "base-uri 'none'; "
        "form-action 'none'; "
        "frame-ancestors 'none'"
    ),
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
}


@dataclass(frozen=True, slots=True)
class _SystemPalette:
    identifier: str
    label: str
    dark: bool
    background: str
    surface: str
    panel: str
    foreground: str
    muted: str
    border: str
    primary: str
    secondary: str
    warning: str
    error: str
    success: str
    accent: str


def _required_system_palette_text(
    entry: Mapping[str, object],
    field: str,
) -> str:
    value = entry.get(field)
    if not isinstance(value, str) or not value:
        raise ValueError(f"System palette {field!r} must be non-empty text.")
    return value


def _palette_rgb(color: str) -> tuple[float, float, float]:
    return (
        int(color[1:3], 16) / 255,
        int(color[3:5], 16) / 255,
        int(color[5:7], 16) / 255,
    )


def _palette_luminance(color: str) -> float:
    channels = tuple(
        channel / 12.92
        if channel <= 0.04045
        else ((channel + 0.055) / 1.055) ** 2.4
        for channel in _palette_rgb(color)
    )
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def _palette_contrast(first: str, second: str) -> float:
    lighter, darker = sorted(
        (_palette_luminance(first), _palette_luminance(second)),
        reverse=True,
    )
    return (lighter + 0.05) / (darker + 0.05)


def _palette_mix(color: str, target: str, amount: float) -> str:
    source_channels = _palette_rgb(color)
    target_channels = _palette_rgb(target)
    channels = tuple(
        round((source + (destination - source) * amount) * 255)
        for source, destination in zip(source_channels, target_channels, strict=True)
    )
    return "#" + "".join(f"{channel:02X}" for channel in channels)


def _accessible_palette_color(
    color: str,
    backgrounds: tuple[str, ...],
    *,
    minimum: float = 5.0,
) -> str:
    opaque = color[:7]

    def minimum_contrast(candidate: str) -> float:
        return min(_palette_contrast(candidate, background) for background in backgrounds)

    if minimum_contrast(opaque) >= minimum:
        return opaque
    target = max(("#000000", "#FFFFFF"), key=minimum_contrast)
    for step in range(1, 101):
        candidate = _palette_mix(opaque, target, step / 100)
        if minimum_contrast(candidate) >= minimum:
            return candidate
    return target


_API_DOCS_RESPONSE_HEADERS = {
    **_WEB_RESPONSE_HEADERS,
    "Content-Security-Policy": (
        "default-src 'none'; "
        "style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; "
        "connect-src 'self'; "
        "img-src 'self' data:; "
        "font-src 'self' data:; "
        "base-uri 'none'; "
        "form-action 'none'; "
        "frame-ancestors 'none'"
    ),
}
_EVENT_STREAM_RESPONSE_HEADERS = {
    "Cache-Control": "no-store",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
    "X-Content-Type-Options": "nosniff",
}
_AUDIO_STREAM_RESPONSE_HEADERS = {
    "Cache-Control": "no-store",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
    "X-Content-Type-Options": "nosniff",
}
_WATERFALL_STREAM_RESPONSE_HEADERS = {
    "Cache-Control": "no-store",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
    "X-Content-Type-Options": "nosniff",
}
_RECORDING_FILE_RESPONSE_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
}

WEB_DASHBOARD_RECORDING_BUSY_DETAIL = (
    "A daemon recording is already active or awaiting finalization."
)
WEB_DASHBOARD_RECORDING_UNAVAILABLE_DETAIL = (
    "Daemon recording is currently unavailable."
)
WEB_DASHBOARD_RECORDING_FAILED_DETAIL = (
    "The daemon recording operation could not be completed."
)
WEB_DASHBOARD_RECORDING_INVALID_IDENTIFIER_DETAIL = (
    "The recording identifier is invalid."
)
WEB_DASHBOARD_RECORDING_NOT_FOUND_DETAIL = "The recording was not found."
WEB_DASHBOARD_RECORDING_NOT_PLAYABLE_DETAIL = (
    "The recording is not playable."
)
WEB_DASHBOARD_CONTROL_BUSY_DETAIL = (
    "Another scanner control is already in progress."
)
WEB_DASHBOARD_CONTROL_UNAVAILABLE_DETAIL = (
    "Scanner control is currently unavailable."
)
WEB_DASHBOARD_CONTROL_SELECTION_UNAVAILABLE_DETAIL = (
    "The current scanner selection is unavailable for this control."
)
WEB_DASHBOARD_CONTROL_TIMEOUT_DETAIL = "The scanner control timed out."
WEB_DASHBOARD_CONTROL_REJECTED_DETAIL = "The scanner rejected the control."
WEB_DASHBOARD_CONTROL_INVALID_DETAIL = "The scanner control request is invalid."
WEB_DASHBOARD_CONTROL_FAILED_DETAIL = (
    "The scanner control could not be completed."
)

logger = logging.getLogger(__name__)


class DaemonApiClientLike(Protocol):
    """Minimum daemon API client contract required by the web service."""

    def hello(self) -> Mapping[str, object]:
        """Return negotiated daemon capabilities."""

    def runtime_snapshot(self) -> Mapping[str, object]:
        """Return one authoritative daemon runtime snapshot."""

    def front_panel_inventory(self) -> Mapping[str, object]:
        """Return the daemon's validated fail-closed front-panel inventory."""

    def press_front_panel(
        self,
        key: FrontPanelKey,
        *,
        timeout: float = 2.0,
    ) -> Mapping[str, object]:
        """Press the one exact server-qualified front-panel key."""

    def display_frame(self) -> Mapping[str, object]:
        """Return the configured daemon's read-only Mimic-SDS presentations."""

    def display_supplemental_context(self) -> Mapping[str, object]:
        """Negotiate an explicitly enabled supplemental owner context."""

    def display_supplemental_frame(self, context: object) -> Mapping[str, object]:
        """Read one cached supplemental bundle bound to that context."""

    def display_supplemental_demand(
        self, context: object, renewal_id: str
    ) -> Mapping[str, object]:
        """Renew only an explicitly enabled bounded observational lease."""

    def remote_clients(self) -> Mapping[str, object]:
        """Return the local operator's remote-connection inventory."""

    def hold_state(
        self,
        scope: str,
        held: bool,
        *,
        timeout: float = 4.0,
    ) -> Mapping[str, object]:
        """Set one daemon-owned semantic scanner hold state."""

    def next(
        self,
        target: str,
        first: str | int | None = None,
        second: str | int | None = None,
        *,
        count: int = 1,
        timeout: float = 2.0,
    ) -> Mapping[str, object]:
        """Move forward through one daemon-owned scanner selection list."""

    def previous(
        self,
        target: str,
        first: str | int | None = None,
        second: str | int | None = None,
        *,
        count: int = 1,
        timeout: float = 2.0,
    ) -> Mapping[str, object]:
        """Move backward through one daemon-owned scanner selection list."""

    def reconnect(
        self,
        *,
        timeout: float = 2.0,
    ) -> Mapping[str, object]:
        """Complete one bounded daemon-owned scanner reconnect."""

    def recording_status(self) -> Mapping[str, object]:
        """Return the daemon-owned recording state."""

    def recording_start(self) -> Mapping[str, object]:
        """Start one daemon-owned recording."""

    def recording_stop(self) -> Mapping[str, object]:
        """Stop and finalize the active daemon-owned recording."""

    def recordings_list(self) -> Mapping[str, object]:
        """Return the finalized daemon recording inventory."""


class DaemonApiClientContext(Protocol):
    """Context-managed daemon API client."""

    def __enter__(self) -> DaemonApiClientLike:
        """Open and return the daemon client."""

    def __exit__(
        self,
        exception_type: type[BaseException] | None,
        exception: BaseException | None,
        traceback: object,
    ) -> None:
        """Close the daemon client."""


class DaemonEventClientLike(Protocol):
    """Minimum ordered daemon event-client contract required by the web service."""

    def receive(self) -> DaemonEvent:
        """Receive one validated ordered daemon event."""

    def close(self) -> None:
        """Close the daemon event connection."""


class DaemonPcmuClientLike(Protocol):
    """Minimum daemon PCMU client contract required by the web service."""

    max_endpoint_bytes: int
    max_frame_bytes: int

    def connect(self) -> object:
        """Connect to the daemon PCMU service without waiting for audio."""

    def receive(self) -> PcmuPacketDelivery:
        """Receive one validated PCMU delivery."""

    def close(self) -> None:
        """Close the daemon PCMU connection."""


class DaemonRecordingFileClientLike(Protocol):
    """Minimum daemon recording-file client contract for the web service."""

    def open(self, identifier: str) -> DaemonRecordingFileDownload:
        """Open one finalized recording by inventory-relative identifier."""


class DaemonWaterfallClientLike(Protocol):
    """Minimum validated daemon waterfall client contract for the web service."""

    def receive(self) -> DaemonWaterfallRecord:
        """Receive one validated, ordered daemon waterfall record."""

    def close(self) -> None:
        """Close the daemon waterfall connection and release its demand."""


DaemonApiClientFactory: TypeAlias = Callable[[], DaemonApiClientContext]
DaemonEventClientFactory: TypeAlias = Callable[[], DaemonEventClientLike]
DaemonPcmuClientFactory: TypeAlias = Callable[[], DaemonPcmuClientLike]
DaemonRecordingFileClientFactory: TypeAlias = Callable[
    [],
    DaemonRecordingFileClientLike,
]
DaemonWaterfallClientFactory: TypeAlias = Callable[
    [],
    DaemonWaterfallClientLike,
]
_DaemonQuery: TypeAlias = Callable[
    [DaemonApiClientLike],
    Mapping[str, object],
]


class _HomeAssistantIngressMiddleware:
    "Restrict and frame-enable the explicit Home Assistant Ingress mode."

    def __init__(self, app: ASGIApp, *, preview_owner_secret: bytes) -> None:
        if not isinstance(preview_owner_secret, bytes) or len(preview_owner_secret) < 32:
            raise TypeError("Home Assistant Ingress preview owner secret is invalid.")
        self._app = app
        self._preview_owner_secret = preview_owner_secret

    async def __call__(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        client = scope.get("client")
        if (
            client is None
            or client[0] != WEB_DASHBOARD_HOME_ASSISTANT_INGRESS_CLIENT
        ):
            response = JSONResponse(
                {
                    "detail": (
                        WEB_DASHBOARD_HOME_ASSISTANT_INGRESS_FORBIDDEN_DETAIL
                    )
                },
                status_code=403,
                headers={
                    "Cache-Control": "no-store",
                    "X-Content-Type-Options": "nosniff",
                },
            )
            await response(scope, receive, send)
            return

        scope.setdefault("state", {})[
            FAVORITES_PROFILE_PREVIEW_OWNER_STATE
        ] = self._preview_owner_secret

        async def ingress_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(raw=message["headers"])
                if "x-frame-options" in headers:
                    del headers["x-frame-options"]
                content_security_policy = headers.get(
                    "content-security-policy"
                )
                if content_security_policy is not None:
                    headers["content-security-policy"] = (
                        content_security_policy.replace(
                            "frame-ancestors 'none'",
                            "frame-ancestors 'self'",
                        )
                    )
            await send(message)

        await self._app(scope, receive, ingress_send)


def create_web_dashboard_app(
    api_client_factory: DaemonApiClientFactory,
    event_client_factory: DaemonEventClientFactory | None = None,
    pcmu_client_factory: DaemonPcmuClientFactory | None = None,
    recording_file_client_factory: (
        DaemonRecordingFileClientFactory | None
    ) = None,
    waterfall_client_factory: DaemonWaterfallClientFactory | None = None,
    *,
    home_assistant_ingress: bool = False,
    lan_authentication: WebDashboardAuthentication | None = None,
    display_audio: bool = False,
    browser_device_sessions: BrowserDeviceSessions | None = None,
    browser_device_admin_ingress: BrowserDeviceIngress | None = None,
    scanner_display_admin_ingress: ScannerDisplayIngress | None = None,
    managed_theme_root: Path | None = None,
    supplemental_delivery: bool = False,
    supplemental_demand: bool = False,
    supplemental_consumer: bool = False,
    favorites_profile_store: FavoritesProfileStore | None = None,
    favorites_profile_editing: bool = False,
    favorites_profile_ftp_source: FavoritesFtpProfileSource | None = None,
) -> FastAPI:
    """Create the daemon-backed web application without scanner ownership."""

    if not callable(api_client_factory):
        raise TypeError("Daemon API client factory must be callable.")
    if event_client_factory is not None and not callable(event_client_factory):
        raise TypeError("Daemon event client factory must be callable or None.")
    if pcmu_client_factory is not None and not callable(pcmu_client_factory):
        raise TypeError("Daemon PCMU client factory must be callable or None.")
    if (
        recording_file_client_factory is not None
        and not callable(recording_file_client_factory)
    ):
        raise TypeError(
            "Daemon recording-file client factory must be callable or None."
        )
    if (
        waterfall_client_factory is not None
        and not callable(waterfall_client_factory)
    ):
        raise TypeError(
            "Daemon waterfall client factory must be callable or None."
        )
    if type(home_assistant_ingress) is not bool:
        raise TypeError(
            "Home Assistant Ingress setting must be boolean."
        )
    if type(display_audio) is not bool:
        raise TypeError("Display-only audio setting must be boolean.")
    if display_audio and lan_authentication is None:
        raise ValueError("Display-only audio requires authenticated LAN admission.")
    if type(supplemental_delivery) is not bool:
        raise TypeError("Supplemental delivery opt-in must be boolean.")
    if type(supplemental_demand) is not bool:
        raise TypeError("Supplemental demand opt-in must be boolean.")
    if supplemental_demand and not supplemental_delivery:
        raise ValueError("Supplemental demand requires explicit supplemental delivery.")
    if type(supplemental_consumer) is not bool:
        raise TypeError("Supplemental consumer opt-in must be boolean.")
    if supplemental_consumer and not supplemental_delivery:
        raise ValueError("Supplemental consumer requires explicit supplemental delivery.")
    if supplemental_delivery and not (home_assistant_ingress or lan_authentication is not None):
        raise ValueError("Supplemental delivery requires authenticated dashboard admission.")
    if favorites_profile_store is not None and not isinstance(
        favorites_profile_store,
        FavoritesProfileStore,
    ):
        raise TypeError("Favorites profile store must be FavoritesProfileStore or None.")
    if favorites_profile_store is not None and not (
        home_assistant_ingress or lan_authentication is not None
    ):
        raise ValueError(
            "Favorites profile summary reads require authenticated dashboard admission."
        )
    if type(favorites_profile_editing) is not bool:
        raise TypeError("Favorites profile editing setting must be boolean.")
    if favorites_profile_editing and (
        favorites_profile_store is None or lan_authentication is None or home_assistant_ingress
    ):
        raise ValueError(
            "Favorites profile editing requires a saved profile store and native HTTPS."
        )
    if favorites_profile_ftp_source is not None:
        if not isinstance(favorites_profile_ftp_source, FavoritesFtpProfileSource):
            raise TypeError("Favorites FTP import requires a configured read-only source.")
        if not favorites_profile_editing:
            raise ValueError("Favorites FTP import requires native HTTPS profile editing.")
    if lan_authentication is not None and not isinstance(
        lan_authentication,
        WebDashboardAuthentication,
    ):
        raise TypeError(
            "LAN authentication must be WebDashboardAuthentication or None."
        )
    if (
        display_audio
        and lan_authentication is not None
        and not lan_authentication.display_enabled
        and browser_device_sessions is None
    ):
        raise ValueError(
            "Display-only audio requires a display password or browser-device identity."
        )

    web_theme_runtime = build_web_theme_runtime(managed_theme_root)
    if web_theme_runtime.ignored_managed_entries:
        logger.warning(
            "Ignored %d invalid or unavailable managed theme entries.",
            web_theme_runtime.ignored_managed_entries,
        )
    if home_assistant_ingress and lan_authentication is not None:
        raise ValueError(
            "Home Assistant Ingress and LAN authentication are mutually exclusive."
        )
    if browser_device_sessions is not None and (
        lan_authentication is None or home_assistant_ingress
    ):
        raise ValueError("Experimental browser devices require native HTTPS authentication.")
    if browser_device_admin_ingress is not None and (
        not home_assistant_ingress
        or not isinstance(browser_device_admin_ingress, BrowserDeviceIngress)
    ):
        raise ValueError(
            "Experimental browser administration requires explicit Ingress configuration.")

    app = FastAPI(
        title="sdsctl web dashboard",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/v1/openapi.json",
    )
    favorites_profile_previews = (
        FavoritesProfilePreviewHTTP(
            favorites_profile_store,
            editing=favorites_profile_editing,
            ftp_source=favorites_profile_ftp_source,
            operator_session_active=(
                lan_authentication.operator_session_active
                if favorites_profile_editing and lan_authentication is not None
                else None
            ),
        )
        if favorites_profile_store is not None
        else None
    )
    # Added first so authentication/Ingress middleware wraps this diagnostic.
    app.add_middleware(MimicRequestTimingMiddleware)
    if scanner_display_admin_ingress is not None and (
        not home_assistant_ingress
        or not isinstance(scanner_display_admin_ingress, ScannerDisplayIngress)
    ):
        raise ValueError("Profile administration requires explicit private Ingress configuration.")
    if home_assistant_ingress:
        if scanner_display_admin_ingress is not None:
            app.add_middleware(ScannerDisplayIngressMiddleware,
                               configuration=scanner_display_admin_ingress)
        if browser_device_admin_ingress is not None:
            app.add_middleware(BrowserDeviceIngressMiddleware,
                               configuration=browser_device_admin_ingress)
        app.add_middleware(
            _HomeAssistantIngressMiddleware,
            preview_owner_secret=secrets.token_bytes(32),
        )
    if lan_authentication is not None:
        display_theme_paths = frozenset(
            "/" + asset.manifest.stylesheet_url for asset in web_theme_runtime.assets
        ) | {f"/assets/themes/{artwork}" for artwork in _WEB_THEME_ARTWORK}
        if supplemental_consumer:
            display_theme_paths |= {"/assets/mimic-supplemental.js"}
        if browser_device_sessions is not None:
            app.add_middleware(BrowserDeviceHTTP, devices=browser_device_sessions,
                               authentication=lan_authentication,
                               display_theme_paths=display_theme_paths,
                               display_audio=display_audio,
                               supplemental_demand=supplemental_demand,
                               session_revoked=(
                                   favorites_profile_previews.discard_owner
                                   if favorites_profile_previews is not None
                                   else None
                               ))
        else:
            app.add_middleware(WebDashboardAuthenticationMiddleware,
                               authentication=lan_authentication,
                               display_theme_paths=display_theme_paths,
                               display_audio=display_audio,
                               supplemental_demand=supplemental_demand,
                               session_revoked=(
                                   favorites_profile_previews.discard_owner
                                   if favorites_profile_previews is not None
                                   else None
                               ))

    if supplemental_delivery:
        attach_supplemental_routes(app, api_client_factory, demand=supplemental_demand)
    if favorites_profile_store is not None:
        attach_favorites_profile_read_routes(app, favorites_profile_store)
        assert favorites_profile_previews is not None
        favorites_profile_previews.attach(app)
        app.router.add_event_handler("shutdown", favorites_profile_previews.close)
        attach_favorites_profile_browser_routes(app, editing=favorites_profile_editing)

    @app.get(
        "/",
        include_in_schema=False,
        response_class=HTMLResponse,
    )
    def index(request: Request) -> HTMLResponse:
        shell = _dashboard_shell(web_theme_runtime, home_assistant_ingress)
        if supplemental_consumer:
            mode = "demand" if supplemental_demand else "cached"
            shell = shell.replace(
                '<html lang="en"', f'<html data-sdsctl-supplemental="{mode}" lang="en"', 1,
            ).replace(
                '  <script src="assets/mimic-sds.js" defer></script>',
                '  <script src="assets/mimic-supplemental.js" defer></script>\n'
                '  <script src="assets/mimic-sds.js" defer></script>',
                1,
            )
        if lan_authentication is not None:
            display_only = request.scope.get("state", {}).get("sdsctl_display_only") is True
            mode = "display" if display_only else "operator"
            shell = shell.replace(
                '<html ', f'<html data-access-mode="{mode}" ', 1,
            )
            if display_only and display_audio:
                shell = shell.replace(
                    '<html ', '<html data-display-audio="enabled" ', 1,
                )
        if favorites_profile_editing and favorites_profile_editing_available(request):
            editor_path = FAVORITES_PROFILE_BROWSER_PATH.removeprefix("/")
            shell = shell.replace(
                '<html ', f'<html data-favorites-editor-path="{editor_path}" ', 1,
            )
        return HTMLResponse(
            content=shell,
            headers=dict(_WEB_RESPONSE_HEADERS),
        )

    @app.get(
        "/assets/dashboard.css",
        include_in_schema=False,
        response_class=Response,
    )
    def stylesheet(request: Request, sdsctl_source: str | None = None) -> Response:
        if sdsctl_source is None:
            return Response(
                content=(
                    f"@layer {_WEB_STYLESHEET_CASCADE_LAYERS};\n"
                    '@import url("dashboard.css?sdsctl_source=1") '
                    "layer(sdsctl-shared);\n"
                ),
                media_type="text/css",
                headers=dict(_WEB_RESPONSE_HEADERS),
            )
        if sdsctl_source != "1":
            raise HTTPException(
                status_code=404,
                detail="Stylesheet source not found.",
                headers=dict(_WEB_RESPONSE_HEADERS),
            )
        return _asset_response("dashboard.css", media_type="text/css", request=request)

    @app.get(
        "/assets/dashboard-viewport.css",
        include_in_schema=False,
        response_class=Response,
    )
    def viewport_stylesheet(request: Request) -> Response:
        return _asset_response("dashboard-viewport.css", media_type="text/css", request=request)

    @app.get("/assets/lcars-v2.css", include_in_schema=False, response_class=Response)
    def lcars_v2_stylesheet(request: Request) -> Response:
        return _asset_response("lcars-v2.css", media_type="text/css", request=request)

    @app.get("/assets/lcars-v2.js", include_in_schema=False, response_class=Response)
    def lcars_v2_script(request: Request) -> Response:
        return _asset_response("lcars-v2.js", media_type="application/javascript", request=request)

    @app.get("/assets/fonts/antonio-variable.ttf", include_in_schema=False)
    def lcars_v2_font() -> Response:
        return Response(
            content=files(_WEB_ASSET_PACKAGE).joinpath("fonts/antonio-variable.ttf").read_bytes(),
            media_type="font/ttf", headers=dict(_WEB_RESPONSE_HEADERS),
        )

    @app.get("/assets/fonts/antonio-OFL.txt", include_in_schema=False)
    def lcars_v2_font_license() -> Response:
        return _asset_response("fonts/antonio-OFL.txt", media_type="text/plain")

    @app.get("/assets/theme-typography.css", include_in_schema=False)
    def theme_typography_stylesheet(request: Request) -> Response:
        return _asset_response("theme-typography.css", media_type="text/css", request=request)

    @app.get("/assets/theme-typography.js", include_in_schema=False)
    def theme_typography_script(request: Request) -> Response:
        return _asset_response(
            "theme-typography.js",
            media_type="application/javascript",
            request=request,
        )

    @app.get("/assets/fonts/{name}", include_in_schema=False)
    def theme_typography_font(name: str) -> Response:
        if name not in WEB_TYPOGRAPHY_FONTS:
            raise HTTPException(status_code=404, detail="Font asset not found.")
        return Response(
            content=files(_WEB_ASSET_PACKAGE).joinpath(f"fonts/{name}").read_bytes(),
            media_type="font/ttf" if name.endswith(".ttf") else "text/plain",
            headers=dict(_WEB_RESPONSE_HEADERS),
        )

    @app.get("/assets/mimic-sds.css", include_in_schema=False, response_class=Response)
    def mimic_stylesheet(request: Request) -> Response:
        return _asset_response("mimic-sds.css", media_type="text/css", request=request)

    @app.get("/assets/mimic-sds.js", include_in_schema=False, response_class=Response)
    def mimic_script() -> Response:
        from .scanner_display_web import scanner_display_browser_contract

        return Response(
            content=_read_web_asset("mimic-sds.js").replace(
                "__SDSCTL_MIMIC_CONTRACT__", json.dumps(scanner_display_browser_contract())
            ),
            media_type="application/javascript", headers=dict(_WEB_RESPONSE_HEADERS),
        )

    if supplemental_consumer:

        @app.get("/assets/mimic-supplemental.js", include_in_schema=False)
        def supplemental_script() -> Response:
            return _asset_response("mimic-supplemental.js", media_type="application/javascript")

    @app.get(
        "/assets/system-palettes.css",
        include_in_schema=False,
        response_class=Response,
    )
    def system_palette_stylesheet() -> Response:
        return Response(
            content=_system_palette_stylesheet(),
            media_type="text/css",
            headers=dict(_WEB_RESPONSE_HEADERS),
        )

    @app.get(
        "/assets/theme-bootstrap.js",
        include_in_schema=False,
        response_class=Response,
    )
    def theme_bootstrap_script() -> Response:
        return Response(
            content=_theme_bootstrap_script(web_theme_runtime),
            media_type="application/javascript",
            headers=dict(_WEB_RESPONSE_HEADERS),
        )

    @app.get("/assets/theme-artwork.js", include_in_schema=False, response_class=Response)
    def theme_artwork_script() -> Response:
        return _asset_response("theme-artwork.js", media_type="application/javascript")

    @app.get("/assets/themes/{artwork}", include_in_schema=False, response_class=Response)
    def theme_artwork(artwork: str) -> Response:
        media_type = _WEB_THEME_ARTWORK.get(artwork)
        if media_type is None:
            raise HTTPException(
                status_code=404,
                detail="Theme asset not found.",
                headers=dict(_WEB_RESPONSE_HEADERS),
            )
        return Response(
            content=files("sds200.themes.web").joinpath(artwork).read_bytes(),
            media_type=media_type,
            headers=dict(_WEB_RESPONSE_HEADERS),
        )

    @app.get(
        "/assets/themes/{theme_id}/{asset_name}",
        include_in_schema=False,
        response_class=Response,
    )
    def theme_stylesheet(
        request: Request,
        theme_id: str,
        asset_name: str,
        sdsctl_source: str | None = None,
    ) -> Response:
        try:
            asset = web_theme_runtime.require_asset(theme_id)
        except WebThemeError as exc:
            raise HTTPException(
                status_code=404,
                detail="Theme not found.",
                headers=dict(_WEB_RESPONSE_HEADERS),
            ) from exc
        if asset_name != asset.manifest.stylesheet:
            raise HTTPException(
                status_code=404,
                detail="Theme asset not found.",
                headers=dict(_WEB_RESPONSE_HEADERS),
            )
        try:
            content = read_web_theme_stylesheet(asset)
        except WebThemeError as exc:
            raise HTTPException(
                status_code=404,
                detail="Theme asset not found.",
                headers=dict(_WEB_RESPONSE_HEADERS),
            ) from exc
        if asset.origin == "built-in":
            if sdsctl_source is not None:
                raise HTTPException(
                    status_code=404,
                    detail="Theme asset not found.",
                    headers=dict(_WEB_RESPONSE_HEADERS),
                )
            return packaged_asset_response(
                request, content, media_type="text/css", headers=_WEB_RESPONSE_HEADERS,
            )
        if asset.package_sha256 is None:
            raise HTTPException(
                status_code=404,
                detail="Theme asset not found.",
                headers=dict(_WEB_RESPONSE_HEADERS),
            )
        if sdsctl_source is None:
            response_content: str | bytes = (
                f"@layer {_WEB_STYLESHEET_CASCADE_LAYERS};\n"
                f'@import url("{asset_name}?sdsctl_source='
                f'{asset.package_sha256}") layer(sdsctl-managed-theme);\n'
            )
        elif sdsctl_source == asset.package_sha256:
            response_content = content
        else:
            raise HTTPException(
                status_code=404,
                detail="Theme asset not found.",
                headers=dict(_WEB_RESPONSE_HEADERS),
            )
        return Response(
            content=response_content,
            media_type="text/css",
            headers=dict(_WEB_RESPONSE_HEADERS),
        )

    @app.get(
        "/assets/matrix-rain.js",
        include_in_schema=False,
        response_class=Response,
    )
    def matrix_rain_script(request: Request) -> Response:
        return _asset_response(
            "matrix-rain.js",
            media_type="application/javascript",
            request=request,
        )

    @app.get(
        "/assets/dashboard.js",
        include_in_schema=False,
        response_class=Response,
    )
    def script(request: Request) -> Response:
        return _asset_response(
            "dashboard.js",
            media_type="application/javascript",
            request=request,
        )

    @app.get(
        "/assets/audio-worklet.js",
        include_in_schema=False,
        response_class=Response,
    )
    def audio_worklet_script() -> Response:
        return _asset_response(
            "audio-worklet.js",
            media_type="application/javascript",
        )

    @app.get(
        "/assets/favicon.svg",
        include_in_schema=False,
        response_class=Response,
    )
    def favicon() -> Response:
        return _asset_response(
            "favicon.svg",
            media_type="image/svg+xml",
        )

    @app.get(
        "/api/v1/docs",
        include_in_schema=False,
        response_class=HTMLResponse,
    )
    def swagger_ui() -> HTMLResponse:
        return _api_docs_response("api-docs-swagger.html")

    @app.get(
        "/api/v1/redoc",
        include_in_schema=False,
        response_class=HTMLResponse,
    )
    def redoc() -> HTMLResponse:
        return _api_docs_response("api-docs-redoc.html")

    @app.get(
        "/assets/api-docs/swagger-ui.css",
        include_in_schema=False,
        response_class=Response,
    )
    def swagger_ui_stylesheet() -> Response:
        return _asset_response(
            "vendor/swagger-ui-5.32.11/swagger-ui.css",
            media_type="text/css",
        )

    @app.get(
        "/assets/api-docs/swagger-ui-bundle.js",
        include_in_schema=False,
        response_class=Response,
    )
    def swagger_ui_bundle() -> Response:
        return _asset_response(
            "vendor/swagger-ui-5.32.11/swagger-ui-bundle.js",
            media_type="application/javascript",
        )

    @app.get(
        "/assets/api-docs/swagger-ui-init.js",
        include_in_schema=False,
        response_class=Response,
    )
    def swagger_ui_init() -> Response:
        return _asset_response(
            "api-docs-swagger.js",
            media_type="application/javascript",
        )

    @app.get(
        "/assets/api-docs/redoc.standalone.js",
        include_in_schema=False,
        response_class=Response,
    )
    def redoc_bundle() -> Response:
        return _asset_response(
            "vendor/redoc-2.5.3/redoc.standalone.js",
            media_type="application/javascript",
        )

    @app.get(
        "/assets/api-docs/redoc-init.js",
        include_in_schema=False,
        response_class=Response,
    )
    def redoc_init() -> Response:
        return _asset_response(
            "api-docs-redoc.js",
            media_type="application/javascript",
        )

    @app.get("/api/v1")
    def api_index() -> dict[str, object]:
        links = {
            "audio": "/api/v1/audio",
            "dashboard": "/",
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
            "display_frame": "/api/v1/display-frame",
            "status": "/api/v1/status",
            "waterfall": "/api/v1/waterfall",
        }
        if home_assistant_ingress:
            links["home_assistant_integration"] = (
                "/api/v1/home-assistant/integration"
            )
            links["home_assistant_advanced_access"] = (
                "/api/v1/home-assistant/advanced-access"
            )
            if browser_device_admin_ingress is not None:
                links["home_assistant_browser_devices"] = BROWSER_ADMIN_PATH
            if scanner_display_admin_ingress is not None:
                links["home_assistant_scanner_display_profile"] = DISPLAY_PROFILE_ADMIN_PATH
        return {
            "service": _service_metadata(),
            "links": links,
        }

    @app.get("/healthz")
    def health() -> dict[str, object]:
        return {
            "status": "ok",
            "service": _service_metadata(),
        }

    if home_assistant_ingress:

        @app.get("/api/v1/home-assistant/connected-clients")
        def home_assistant_connected_clients() -> JSONResponse:
            def query(client: DaemonApiClientLike) -> Mapping[str, object]:
                client.hello()
                return client.remote_clients()

            return JSONResponse(
                _query_daemon(api_client_factory, query),
                headers={"Cache-Control": "no-store"},
            )

        @app.get("/api/v1/home-assistant/integration")
        def home_assistant_integration_status() -> JSONResponse:
            return _home_assistant_integration_response(
                home_assistant_integration_ingress_status,
            )

        @app.post("/api/v1/home-assistant/integration/{action}")
        def home_assistant_integration_action(
            action: HomeAssistantIntegrationAction,
            payload: Annotated[object, Body()],
        ) -> JSONResponse:
            confirmation = _home_assistant_integration_confirmation(payload)
            return _home_assistant_integration_response(
                lambda: execute_home_assistant_integration_ingress_action(
                    action,
                    confirmation_digest=confirmation,
                ),
            )

        @app.post("/api/v1/home-assistant/integration/bridge-key/reveal")
        def home_assistant_integration_bridge_key_reveal() -> JSONResponse:
            return _home_assistant_integration_response(
                reveal_home_assistant_integration_bridge_key,
            )

        @app.post("/api/v1/home-assistant/integration/bridge-key/rotate")
        def home_assistant_integration_bridge_key_rotate(
            payload: Annotated[object, Body()],
        ) -> JSONResponse:
            confirmation = _home_assistant_integration_confirmation(payload)
            return _home_assistant_integration_response(
                lambda: rotate_home_assistant_integration_ingress_bridge_key(
                    confirmation_digest=confirmation,
                ),
            )

        @app.get("/api/v1/home-assistant/advanced-access")
        def home_assistant_advanced_access_status() -> JSONResponse:
            return _home_assistant_integration_response(
                home_assistant_app_advanced_ingress_status,
            )

        @app.post("/api/v1/home-assistant/advanced-access/identity/rotate")
        def home_assistant_advanced_access_identity_rotate(
            payload: Annotated[object, Body()],
        ) -> JSONResponse:
            confirmation = _home_assistant_integration_confirmation(payload)
            return _home_assistant_integration_response(
                lambda: rotate_home_assistant_app_advanced_ingress_identity(
                    confirmation,
                ),
            )

        @app.post("/api/v1/home-assistant/advanced-access/password/rotate")
        def home_assistant_advanced_access_password_rotate(
            payload: Annotated[object, Body()],
        ) -> JSONResponse:
            confirmation = _home_assistant_integration_confirmation(payload)
            return _home_assistant_integration_response(
                lambda: (
                    rotate_home_assistant_app_advanced_ingress_dashboard_password(
                        confirmation,
                    )
                ),
            )

        @app.post("/api/v1/home-assistant/advanced-access/display-password/rotate")
        def home_assistant_advanced_access_display_password_rotate(
            payload: Annotated[object, Body()],
        ) -> JSONResponse:
            confirmation = _home_assistant_integration_confirmation(payload)
            return _home_assistant_integration_response(
                lambda: rotate_home_assistant_app_advanced_ingress_dashboard_password(
                    confirmation, display_only=True,
                ),
            )

        @app.post("/api/v1/home-assistant/advanced-access/clients")
        def home_assistant_advanced_access_client_issue(
            payload: Annotated[object, Body()],
        ) -> JSONResponse:
            document = _home_assistant_advanced_access_payload(
                payload,
                schema={
                    "client_id": str,
                    "control": bool,
                    "replace": bool,
                    "confirm": str,
                },
            )
            return _home_assistant_integration_response(
                lambda: issue_home_assistant_app_advanced_ingress_client(
                    client_id=document.get("client_id"),
                    control=document.get("control"),
                    replace=document.get("replace"),
                    confirmation=document.get("confirm"),
                ),
            )

        @app.post(
            "/api/v1/home-assistant/advanced-access/clients/{client_id}/revoked"
        )
        def home_assistant_advanced_access_client_revoked(
            client_id: str,
            payload: Annotated[object, Body()],
        ) -> JSONResponse:
            document = _home_assistant_advanced_access_payload(
                payload,
                schema={"revoked": bool, "confirm": str},
            )
            return _home_assistant_integration_response(
                lambda: set_home_assistant_app_advanced_ingress_client_revoked(
                    client_id=client_id,
                    revoked=document.get("revoked"),
                    confirmation=document.get("confirm"),
                ),
            )

        @app.get("/api/v1/home-assistant/advanced-access/certificate")
        def home_assistant_advanced_access_certificate() -> Response:
            try:
                certificate = read_home_assistant_app_advanced_ingress_certificate()
            except (OSError, SDS200Error, ValueError) as error:
                raise HTTPException(
                    status_code=409,
                    detail=str(error),
                    headers=dict(_WEB_RESPONSE_HEADERS),
                ) from error
            return Response(
                certificate,
                media_type="application/x-pem-file",
                headers={
                    **_WEB_RESPONSE_HEADERS,
                    "Content-Disposition": (
                        'attachment; filename="sdsctl-remote-server.crt"'
                    ),
                },
            )

    @app.get("/api/v1/status")
    def status() -> dict[str, object]:
        return {
            **_api_envelope(),
            "daemon": _query_daemon(api_client_factory, _daemon_status),
        }

    @app.get("/api/v1/snapshot")
    def snapshot() -> dict[str, object]:
        return {
            **_api_envelope(),
            "snapshot": _query_daemon(api_client_factory, _daemon_snapshot),
        }

    @app.get("/api/v1/scanner/front-panel")
    def scanner_front_panel(
        request: Request,
        response: Response,
    ) -> dict[str, object]:
        response.headers["Cache-Control"] = "no-store"
        if request.query_params:
            raise HTTPException(
                status_code=422,
                detail="Front-panel inventory does not accept parameters.",
            )
        return {
            **_api_envelope(),
            "front_panel": _query_daemon(
                api_client_factory,
                _daemon_front_panel_inventory,
            ),
        }

    @app.post("/api/v1/scanner/front-panel/menu")
    def scanner_front_panel_menu(
        request: Request,
        payload: Annotated[object | None, Body()] = None,
    ) -> dict[str, object]:
        if request.query_params or payload is not None:
            raise HTTPException(
                status_code=400,
                detail=WEB_DASHBOARD_CONTROL_INVALID_DETAIL,
            )
        return {
            **_api_envelope(),
            "control": _query_scanner_control(
                api_client_factory,
                DaemonApiOperation.SCANNER_FRONT_PANEL_PRESS,
                lambda client: client.press_front_panel(FrontPanelKey.MENU),
            ),
        }

    @app.get("/api/v1/display-frame")
    def display_frame(request: Request, response: Response) -> dict[str, object]:
        mark_display_handler(request.scope)
        response.headers["Cache-Control"] = "no-store"
        if request.query_params:
            raise HTTPException(status_code=422, detail="Display frames do not accept parameters.")
        return {
            **_api_envelope(),
            "display": _query_daemon(api_client_factory, _daemon_display_frame),
        }

    @app.post("/api/v1/scanner/hold/{scope}")
    def scanner_hold(
        scope: Literal["system", "department", "site", "channel"],
        payload: Annotated[object | None, Body()] = None,
    ) -> dict[str, object]:
        held = _web_hold_state_held(payload)
        return {
            **_api_envelope(),
            "control": _query_scanner_control(
                api_client_factory,
                DaemonApiOperation.SCANNER_HOLD_STATE,
                lambda client: client.hold_state(scope, held),
            ),
        }

    @app.post("/api/v1/scanner/next")
    def scanner_next() -> dict[str, object]:
        return _scanner_navigation_response(
            api_client_factory,
            "next",
            "channel",
        )

    @app.post("/api/v1/scanner/next/{scope}")
    def scanner_next_scope(scope: HoldScope) -> dict[str, object]:
        return _scanner_navigation_response(api_client_factory, "next", scope)

    @app.post("/api/v1/scanner/previous")
    def scanner_previous() -> dict[str, object]:
        return _scanner_navigation_response(
            api_client_factory,
            "previous",
            "channel",
        )

    @app.post("/api/v1/scanner/previous/{scope}")
    def scanner_previous_scope(scope: HoldScope) -> dict[str, object]:
        return _scanner_navigation_response(api_client_factory, "previous", scope)

    @app.post("/api/v1/scanner/reconnect")
    def scanner_reconnect() -> dict[str, object]:
        return {
            **_api_envelope(),
            "control": _query_scanner_control(
                api_client_factory,
                DaemonApiOperation.SCANNER_RECONNECT,
                lambda client: client.reconnect(),
            ),
        }

    @app.get("/api/v1/recording")
    def recording_status() -> dict[str, object]:
        return {
            **_api_envelope(),
            "recording": _query_recording_daemon(
                api_client_factory,
                lambda client: client.recording_status(),
            ),
        }

    @app.post("/api/v1/recording/start")
    def recording_start() -> dict[str, object]:
        return {
            **_api_envelope(),
            "recording": _query_recording_daemon(
                api_client_factory,
                lambda client: client.recording_start(),
            ),
        }

    @app.post("/api/v1/recording/stop")
    def recording_stop() -> dict[str, object]:
        return {
            **_api_envelope(),
            "recording": _query_recording_daemon(
                api_client_factory,
                lambda client: client.recording_stop(),
            ),
        }

    @app.get("/api/v1/recordings")
    def recordings() -> dict[str, object]:
        return {
            **_api_envelope(),
            "recordings": _query_recording_daemon(
                api_client_factory,
                lambda client: client.recordings_list(),
            ),
        }

    @app.get(
        "/api/v1/recordings/file/{identifier:path}",
        responses={
            200: {
                "content": {"audio/wav": {}},
                "description": "Finalized daemon recording",
            },
        },
    )
    def recording_file(identifier: str) -> StreamingResponse:
        return _recording_file_response(
            recording_file_client_factory,
            identifier,
        )

    @app.get(
        "/api/v1/events",
        responses={
            200: {
                "content": {"text/event-stream": {}},
                "description": "Ordered daemon events",
            },
        },
    )
    def events() -> StreamingResponse:
        return _event_stream_response(event_client_factory)

    @app.get(
        "/api/v1/audio",
        responses={
            200: {
                "content": {"application/octet-stream": {}},
                "description": "Daemon-owned PCMU audio frames",
            },
        },
    )
    def audio() -> StreamingResponse:
        return _audio_stream_response(pcmu_client_factory)

    @app.get(
        "/api/v1/waterfall",
        responses={
            200: {
                "content": {
                    "application/x-ndjson": {},
                    "text/event-stream": {},
                },
                "description": "Validated ordered daemon waterfall records",
            },
        },
    )
    def waterfall(request: Request) -> StreamingResponse:
        return _waterfall_stream_response(
            waterfall_client_factory,
            server_sent_events=(
                "text/event-stream"
                in request.headers.get("accept", "").lower()
            ),
        )

    return app


@cache
def _read_web_asset(name: str) -> str:
    return (
        files(_WEB_ASSET_PACKAGE)
        .joinpath(*name.split("/"))
        .read_text(encoding="utf-8")
    )


@cache
def _system_palettes() -> tuple[_SystemPalette, ...]:
    document = json.loads(_read_web_asset("system-palettes.json"))
    if not isinstance(document, list) or not document:
        raise ValueError("System palette registry must be a non-empty list.")

    palettes: list[_SystemPalette] = []
    for entry in document:
        if not isinstance(entry, dict):
            raise ValueError("System palette entries must be objects.")

        identifier = _required_system_palette_text(entry, "id")
        if (
            not identifier.replace("-", "").isalnum()
            or identifier.lower() != identifier
        ):
            raise ValueError(f"Invalid System palette identifier: {identifier!r}.")
        dark = entry.get("dark")
        if not isinstance(dark, bool):
            raise ValueError(f"System palette {identifier!r} must declare dark mode.")

        colors = {
            field: _required_system_palette_text(entry, field)
            for field in (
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
            )
        }
        for field, color in colors.items():
            if len(color) not in {7, 9} or not color.startswith("#"):
                raise ValueError(
                    f"System palette {identifier!r} has an invalid {field} color."
                )
            try:
                int(color[1:], 16)
            except ValueError as exc:
                raise ValueError(
                    f"System palette {identifier!r} has an invalid {field} color."
                ) from exc

        palettes.append(
            _SystemPalette(
                identifier=identifier,
                label=_required_system_palette_text(entry, "label"),
                dark=dark,
                background=colors["background"],
                surface=colors["surface"],
                panel=colors["panel"],
                foreground=colors["foreground"],
                muted=colors["foreground-muted"],
                border=colors["border"],
                primary=colors["primary"],
                secondary=colors["secondary"],
                warning=colors["warning"],
                error=colors["error"],
                success=colors["success"],
                accent=colors["accent"],
            )
        )

    identifiers = tuple(palette.identifier for palette in palettes)
    if identifiers != tuple(sorted(identifiers)) or len(set(identifiers)) != len(
        identifiers
    ):
        raise ValueError("System palettes must use unique deterministic order.")
    return tuple(palettes)


@cache
def _system_palette_stylesheet() -> str:
    blocks: list[str] = []
    for palette in _system_palettes():
        color_scheme = "dark" if palette.dark else "light"
        surfaces = (palette.background, palette.surface, palette.panel)
        text = _accessible_palette_color(palette.foreground, surfaces)
        muted = _accessible_palette_color(palette.muted, surfaces)
        accent_text = _accessible_palette_color(palette.accent, surfaces)
        success = _accessible_palette_color(palette.success, surfaces)
        warning = _accessible_palette_color(palette.warning, surfaces)
        danger = _accessible_palette_color(palette.error, surfaces)
        focus = _accessible_palette_color(palette.secondary, surfaces)
        on_accent = (
            "#000000"
            if _palette_contrast("#000000", palette.primary)
            >= _palette_contrast("#FFFFFF", palette.primary)
            else "#FFFFFF"
        )
        sheen = (
            "rgb(255 255 255 / 0.025)"
            if palette.dark
            else "rgb(255 255 255 / 0.32)"
        )
        shadow = "rgb(0 0 0 / 0.3)" if palette.dark else "rgb(23 32 51 / 0.12)"
        blocks.append(
            "\n".join(
                (
                    f':root[data-theme="system"][data-system-palette="{palette.identifier}"] {{',
                    f"  color-scheme: {color_scheme};",
                    f"  --tui-background: {palette.background};",
                    f"  --tui-surface: {palette.surface};",
                    f"  --tui-panel: {palette.panel};",
                    f"  --tui-foreground: {palette.foreground};",
                    f"  --tui-foreground-muted: {palette.muted};",
                    f"  --tui-border: {palette.border};",
                    f"  --tui-primary: {palette.primary};",
                    f"  --tui-secondary: {palette.secondary};",
                    f"  --tui-warning: {palette.warning};",
                    f"  --tui-error: {palette.error};",
                    f"  --tui-success: {palette.success};",
                    f"  --tui-accent: {palette.accent};",
                    f"  --background: {palette.background};",
                    f"  --surface: {palette.surface};",
                    f"  --surface-emphasis: {palette.panel};",
                    f"  --text: {text};",
                    f"  --muted: {muted};",
                    f"  --border: {palette.border};",
                    f"  --accent: {palette.primary};",
                    f"  --accent-strong: {accent_text};",
                    f"  --on-accent: {on_accent};",
                    f"  --success: {success};",
                    f"  --warning: {warning};",
                    f"  --danger: {danger};",
                    f"  --focus: {focus};",
                    f"  --shadow: 0 0.75rem 2rem {shadow};",
                    f"  --system-surface-sheen: {sheen};",
                    f"  --waterfall-background: {palette.background};",
                    f"  --waterfall-grid: {palette.border};",
                    f"  --waterfall-spectrum: {palette.primary};",
                    f"  --waterfall-marker: {palette.warning};",
                    f"  --waterfall-history: {palette.secondary};",
                    f"  --scanner-bezel: {palette.background};",
                    f"  --scanner-bezel-edge: {palette.border};",
                    f"  --scanner-display: {palette.surface};",
                    f"  --scanner-display-emphasis: {palette.panel};",
                    f"  --scanner-display-ink: {text};",
                    f"  --scanner-display-muted: {muted};",
                    f"  --scanner-display-rule: {palette.border};",
                    f"  --scanner-key: {palette.panel};",
                    "}",
                )
            )
        )
    return "\n\n".join(blocks) + "\n"


def _asset_response(
    name: str, *, media_type: str, request: Request | None = None,
) -> Response:
    content = _read_web_asset(name)
    if request is not None:
        return packaged_asset_response(
            request, content, media_type=media_type, headers=_WEB_RESPONSE_HEADERS,
        )
    return Response(
        content=content,
        media_type=media_type,
        headers=dict(_WEB_RESPONSE_HEADERS),
    )


def _home_assistant_integration_confirmation(payload: object) -> str:
    if not isinstance(payload, dict) or set(payload) != {"confirm"}:
        raise HTTPException(
            status_code=422,
            detail="An exact confirmation digest is required.",
            headers=dict(_WEB_RESPONSE_HEADERS),
        )
    confirmation = payload.get("confirm")
    if not isinstance(confirmation, str):
        raise HTTPException(
            status_code=422,
            detail="An exact confirmation digest is required.",
            headers=dict(_WEB_RESPONSE_HEADERS),
        )
    return confirmation


def _home_assistant_advanced_access_payload(
    payload: object,
    *,
    schema: Mapping[str, type[object]],
) -> Mapping[str, object]:
    if (
        not isinstance(payload, Mapping)
        or set(payload) != set(schema)
        or any(
            type(payload.get(field)) is not expected
            for field, expected in schema.items()
        )
    ):
        raise HTTPException(
            status_code=422,
            detail="An advanced-access request object is required.",
            headers=dict(_WEB_RESPONSE_HEADERS),
        )
    return payload


def _home_assistant_integration_response(
    operation: Callable[[], dict[str, object]],
) -> JSONResponse:
    try:
        payload = operation()
    except (OSError, SDS200Error, ValueError) as error:
        raise HTTPException(
            status_code=409,
            detail=str(error),
            headers=dict(_WEB_RESPONSE_HEADERS),
        ) from error
    return JSONResponse(
        payload,
        headers=dict(_WEB_RESPONSE_HEADERS),
    )


@cache
def _home_assistant_integration_tab() -> str:
    return """        <button
          id="pane-tab-home-assistant"
          type="button"
          role="tab"
          aria-selected="false"
          aria-controls="pane-home-assistant"
          tabindex="-1"
          data-workspace-tab="home-assistant"
        >Home Assistant</button>"""


@cache
def _home_assistant_integration_panel() -> str:
    return """      <section
        class="panel home-assistant-integration-panel"
        aria-labelledby="home-assistant-integration-title"
      >
        <header class="panel-header">
          <p class="panel-kicker">Optional Home Assistant Core integration</p>
          <h2 id="home-assistant-integration-title">Scanner audio in Home Assistant</h2>
        </header>

        <p class="home-assistant-setup-intro">
          Set up scanner audio for Home Assistant's Media browser and media
          players. For audio in the scanner dashboard, use Menu → Live audio
          playback.
        </p>

        <div class="home-assistant-guided-grid">
          <ol class="home-assistant-setup-steps" aria-label="Home Assistant setup steps">
            <li>
              <span class="setup-step-number" aria-hidden="true">1</span>
              <span>
                <strong>Install the integration</strong>
                <small id="home-assistant-integration-state">
                  Checking installed files.
                </small>
              </span>
            </li>
            <li>
              <span class="setup-step-number" aria-hidden="true">2</span>
              <span>
                <strong>Restart Home Assistant Core</strong>
                <small>
                  Use Settings → System → Restart after an install, update,
                  rollback, or removal.
                </small>
              </span>
            </li>
            <li>
              <span class="setup-step-number" aria-hidden="true">3</span>
              <span>
                <strong>Add the scanner audio integration</strong>
                <small>
                  Open Settings → Devices &amp; services → Add integration and
                  choose sdsctl live scanner audio. Enter the sds200 App's
                  internal DNS alias, keep port 8100, and use the key below.
                </small>
              </span>
            </li>
          </ol>

          <section
            class="home-assistant-next-step"
            aria-labelledby="home-assistant-next-step-title"
          >
            <p class="panel-kicker">Recommended next step</p>
            <h3 id="home-assistant-next-step-title">Checking setup</h3>
            <p id="home-assistant-next-step-copy">
              Reading the packaged and installed integration versions.
            </p>
            <p
              id="home-assistant-integration-version-summary"
              class="technical-summary"
            >Checking versions</p>
            <div class="home-assistant-integration-actions">
              <button id="home-assistant-integration-recommended" type="button" disabled>
                Checking
              </button>
              <button id="home-assistant-integration-refresh" type="button">
                Refresh status
              </button>
            </div>
          </section>
        </div>

        <p
          id="home-assistant-integration-message"
          class="home-assistant-integration-message"
          role="status"
          aria-live="polite"
        >Loading integration lifecycle status.</p>

        <details
          id="home-assistant-integration-maintenance"
          class="home-assistant-detail-disclosure"
        >
          <summary>
            <span>Advanced integration maintenance</span>
            <small>Versions, exact identities, rollback, removal, and key rotation</small>
          </summary>
          <div class="home-assistant-detail-content">
        <dl class="status-list status-list-compact">
          <div>
            <dt>Packaged version</dt>
            <dd id="home-assistant-integration-artifact-version">Checking</dd>
          </div>
          <div>
            <dt>Packaged digest</dt>
            <dd
              id="home-assistant-integration-artifact-digest"
              class="technical-value"
            >Checking</dd>
          </div>
          <div>
            <dt>Installed version</dt>
            <dd id="home-assistant-integration-current-version">Checking</dd>
          </div>
          <div>
            <dt>Installed digest</dt>
            <dd
              id="home-assistant-integration-current-digest"
              class="technical-value"
            >Checking</dd>
          </div>
          <div>
            <dt>Rollback version</dt>
            <dd id="home-assistant-integration-rollback-version">Checking</dd>
          </div>
          <div>
            <dt>Rollback digest</dt>
            <dd
              id="home-assistant-integration-rollback-digest"
              class="technical-value"
            >Checking</dd>
          </div>
          <div>
            <dt>Bridge-key digest</dt>
            <dd
              id="home-assistant-integration-bridge-digest"
              class="technical-value"
            >Checking</dd>
          </div>
        </dl>

        <div class="home-assistant-integration-confirmation">
          <label for="home-assistant-integration-confirm">
            Exact SHA-256 confirmation
          </label>
          <input
            id="home-assistant-integration-confirm"
            class="technical-value"
            type="text"
            inputmode="text"
            autocomplete="off"
            autocapitalize="none"
            spellcheck="false"
          >
          <div class="home-assistant-integration-confirmation-choices">
            <button
              id="home-assistant-integration-use-artifact"
              type="button"
              disabled
            >Use packaged</button>
            <button
              id="home-assistant-integration-use-current"
              type="button"
              disabled
            >Use installed</button>
            <button
              id="home-assistant-integration-use-rollback"
              type="button"
              disabled
            >Use rollback</button>
            <button
              id="home-assistant-integration-use-bridge"
              type="button"
              disabled
            >Use bridge key</button>
          </div>
        </div>

        <div
          class="home-assistant-integration-actions"
          role="group"
          aria-label="Home Assistant integration lifecycle"
        >
          <button
            id="home-assistant-integration-install"
            type="button"
            data-home-assistant-integration-action="install"
          >Install</button>
          <button
            id="home-assistant-integration-update"
            type="button"
            data-home-assistant-integration-action="update"
          >Update</button>
          <button
            id="home-assistant-integration-rollback"
            type="button"
            data-home-assistant-integration-action="rollback"
          >Rollback</button>
          <button
            id="home-assistant-integration-remove"
            type="button"
            data-home-assistant-integration-action="remove"
          >Remove</button>
          <button
            id="home-assistant-integration-discard-rollback"
            type="button"
            data-home-assistant-integration-action="discard-rollback"
          >Discard rollback</button>
          <button
            id="home-assistant-integration-rotate-key"
            type="button"
          >Rotate bridge key</button>
        </div>
          </div>
        </details>

        <section
          class="home-assistant-integration-secret"
          aria-labelledby="home-assistant-bridge-key-title"
        >
          <h3 id="home-assistant-bridge-key-title">Home Assistant connection key</h3>
          <p>
            Use Reveal key and Copy when Home Assistant asks for the private
            bridge key during setup or after a key rotation. The value clears
            from this page after 60 seconds.
          </p>
          <label
            class="visually-hidden"
            for="home-assistant-integration-bridge-key"
          >Home Assistant connection key</label>
          <input
            id="home-assistant-integration-bridge-key"
            class="technical-value"
            type="password"
            value=""
            readonly
            autocomplete="off"
          >
          <div class="home-assistant-integration-actions">
            <button id="home-assistant-integration-reveal-key" type="button">
              Reveal key
            </button>
            <button
              id="home-assistant-integration-show-key"
              type="button"
              disabled
            >Show</button>
            <button
              id="home-assistant-integration-copy-key"
              type="button"
              disabled
            >Copy</button>
          </div>
        </section>

        <p class="home-assistant-integration-guidance">
          sdsctl never restarts Home Assistant Core automatically. Existing
          scanner and App configuration is not changed by viewing this page.
        </p>
      </section>"""


@cache
def _home_assistant_advanced_access_panel() -> str:
    return """      <section
        class="panel home-assistant-integration-panel advanced-access-panel"
        aria-labelledby="home-assistant-advanced-title"
      >
        <header class="panel-header">
          <p class="panel-kicker">Optional private LAN</p>
          <h2 id="home-assistant-advanced-title">Advanced remote access</h2>
        </header>

        <p class="home-assistant-setup-intro">
          Most Home Assistant users do not need this. Use it only for a native
          dashboard or a separate sdsctl client on a trusted private network.
        </p>

        <div class="home-assistant-configuration-boundary" role="note">
          <div>
            <strong>Set in App Configuration</strong>
            <span>
              Open Home Assistant Settings → Apps → sds200 → Configuration.
              Set service enable switches, the private server name, host
              address, and Network host ports there.
            </span>
          </div>
          <div>
            <strong>Created here after restart</strong>
            <span>Server identity, one-time dashboard passwords, and revocable client files.</span>
          </div>
        </div>

        <p class="home-assistant-integration-guidance">
          Leave the advanced App options and Network mappings disabled unless a
          private-LAN client or native dashboard needs them.
        </p>

        <details
          id="home-assistant-advanced-access-details"
          class="home-assistant-detail-disclosure"
        >
          <summary>
            <span>Configure advanced private-LAN access</span>
            <small>Identity, passwords, clients, certificate, and readiness</small>
          </summary>
          <div class="home-assistant-detail-content">

        <p
          id="home-assistant-advanced-message"
          class="home-assistant-integration-message"
          role="status"
          aria-live="polite"
        >Loading advanced-access status.</p>

        <dl class="status-list status-list-compact">
          <div>
            <dt>Remote daemon</dt>
            <dd id="home-assistant-advanced-remote">Checking</dd>
          </div>
          <div>
            <dt>Remote port</dt>
            <dd id="home-assistant-advanced-remote-port">Disabled</dd>
          </div>
          <div>
            <dt>Native dashboard</dt>
            <dd id="home-assistant-advanced-dashboard">Checking</dd>
          </div>
          <div>
            <dt>Dashboard port</dt>
            <dd id="home-assistant-advanced-dashboard-port">Disabled</dd>
          </div>
          <div>
            <dt>Server identity</dt>
            <dd
              id="home-assistant-advanced-identity"
              class="technical-value"
            >Checking</dd>
          </div>
          <div>
            <dt>Active clients</dt>
            <dd id="home-assistant-advanced-client-count">0</dd>
          </div>
          <div>
            <dt>Operator password</dt>
            <dd id="home-assistant-advanced-password-state">Checking</dd>
          </div>
          <div>
            <dt>Display password</dt>
            <dd id="home-assistant-advanced-display-password-state">Checking</dd>
          </div>
        </dl>

        <div class="advanced-access-grid">
          <section class="advanced-access-group">
            <h3>1. Server identity</h3>
            <label for="home-assistant-advanced-confirm">
              Exact confirmation
            </label>
            <input
              id="home-assistant-advanced-confirm"
              class="technical-value"
              type="text"
              autocomplete="off"
              autocapitalize="none"
              spellcheck="false"
            >
            <div class="home-assistant-integration-actions">
              <button id="home-assistant-advanced-use-identity" type="button">
                Use current identity
              </button>
              <button id="home-assistant-advanced-rotate-identity" type="button">
                Initialize identity
              </button>
              <a
                id="home-assistant-advanced-download-certificate"
                class="recording-action"
                href="api/v1/home-assistant/advanced-access/certificate"
                download="sdsctl-remote-server.crt"
              >Download certificate</a>
            </div>
          </section>

          <section class="advanced-access-group">
            <h3>2. Native dashboard passwords</h3>
            <p>Operator login permits controls. Display login permits status and Waterfall only.
              Each password is separate; save the one-time value before restarting this App.</p>
            <input
              id="home-assistant-advanced-password"
              class="technical-value"
              type="password"
              value=""
              readonly
              autocomplete="off"
            >
            <div class="home-assistant-integration-actions">
              <button id="home-assistant-advanced-rotate-password" type="button">
                Create or rotate operator password
              </button>
              <button id="home-assistant-advanced-rotate-display-password" type="button">
                Create or rotate display password
              </button>
              <button id="home-assistant-advanced-show-password" type="button" disabled>
                Show
              </button>
              <button id="home-assistant-advanced-copy-password" type="button" disabled>
                Copy
              </button>
            </div>
          </section>

          <section class="advanced-access-group advanced-access-client-group">
            <h3>3. Remote client</h3>
            <div class="advanced-access-client-fields">
              <label for="home-assistant-advanced-client-id">Client ID</label>
              <input
                id="home-assistant-advanced-client-id"
                class="technical-value"
                type="text"
                maxlength="64"
                autocomplete="off"
                autocapitalize="none"
                spellcheck="false"
                placeholder="pi-display"
              >
              <label for="home-assistant-advanced-client-scope">Access</label>
              <select id="home-assistant-advanced-client-scope">
                <option value="observe">Display only</option>
                <option value="control">Display and controls</option>
              </select>
            </div>
            <div class="home-assistant-integration-actions">
              <button id="home-assistant-advanced-issue-client" type="button">
                Add client
              </button>
              <button id="home-assistant-advanced-rotate-client" type="button">
                Rotate selected client
              </button>
            </div>
          </section>

          <section class="advanced-access-group advanced-access-one-time">
            <h3>One-time client files</h3>
            <label for="home-assistant-advanced-client-credential">
              Credential
            </label>
            <input
              id="home-assistant-advanced-client-credential"
              class="technical-value"
              type="password"
              value=""
              readonly
              autocomplete="off"
            >
            <label for="home-assistant-advanced-client-profile">Profile</label>
            <textarea
              id="home-assistant-advanced-client-profile"
              class="technical-value"
              rows="5"
              readonly
              autocomplete="off"
            ></textarea>
            <div class="home-assistant-integration-actions">
              <button id="home-assistant-advanced-copy-credential" type="button" disabled>
                Copy credential
              </button>
              <button id="home-assistant-advanced-copy-profile" type="button" disabled>
                Copy profile
              </button>
              <button id="home-assistant-advanced-download-client" type="button" disabled>
                Download client files
              </button>
              <button id="home-assistant-advanced-clear-client" type="button" disabled>
                Clear
              </button>
            </div>
          </section>
        </div>

        <section class="advanced-access-group">
          <h3>Configured clients</h3>
          <div id="home-assistant-advanced-clients" class="advanced-access-clients">
            No clients configured.
          </div>
        </section>

        <p class="advanced-access-technical-guidance">
          In Home Assistant Settings → Apps → sds200 → Configuration, set the
          private server name, enable only the service you need, and assign its
          private-LAN Network host port. Save and restart this App; an
          unprepared listener remains safely withheld.
          Return here to create its identity, password, or client, save every
          one-time value, and restart once more to activate it. Home Assistant
          publishes enabled ports on all host interfaces; restrict them to
          trusted private clients with your firewall. Internet exposure, router
          forwarding, and reverse proxies are unsupported.
        </p>
          </div>
        </details>
      </section>"""


@cache
def _home_assistant_integration_pane() -> str:
    return f"""        <section
          id="pane-home-assistant"
          class="workspace-pane"
          role="tabpanel"
          aria-labelledby="pane-tab-home-assistant"
          data-workspace-pane="home-assistant"
          hidden
        >
          <div class="home-assistant-workspace">
{_home_assistant_integration_panel()}
{_home_assistant_advanced_access_panel()}
          </div>
        </section>"""


@cache
def _dashboard_shell(
    runtime: WebThemeRuntimeRegistry,
    home_assistant_ingress: bool,
) -> str:
    theme_stylesheet_links = "\n".join(
        (
            f'  <link rel="stylesheet" href="{asset.manifest.stylesheet_url}">'
            if asset.manifest.identifier == "system"
            else (
                '  <link rel="stylesheet" media="not all" '
                f'data-sdsctl-built-in-theme="{asset.manifest.identifier}" '
                'data-sdsctl-built-in-theme-href="'
                f'{asset.manifest.stylesheet_url}">'
            )
            if asset.origin == "built-in"
            else (
                '  <link rel="stylesheet" media="not all" '
                f'data-sdsctl-managed-theme="{asset.manifest.identifier}" '
                'data-sdsctl-managed-theme-href="'
                f'{asset.manifest.stylesheet_url}">'
            )
        )
        for asset in runtime.assets
    )
    stylesheet_links = (
        f"{theme_stylesheet_links}\n"
        '  <link rel="stylesheet" href="assets/system-palettes.css">\n'
        '  <link rel="stylesheet" href="assets/dashboard-viewport.css">'
    )
    options = "\n".join(
        (
            f'          <option value="{theme.identifier}">'
            f"{escape(theme.label)}</option>"
        )
        for theme in sorted(runtime.registry.themes, key=lambda item: item.label.casefold())
    )
    system_palette_options = "\n".join(
        (
            f'          <option value="{palette.identifier}">'
            f"{escape(palette.label)}</option>"
        )
        for palette in _system_palettes()
    )
    return (
        _read_web_asset("dashboard.html")
        .replace('  <script src="dashboard-file-preview.js"></script>\n', "")
        .replace(
            '  <script src="assets/theme-bootstrap.js"></script>\n'
            '  <script src="assets/theme-artwork.js"></script>\n',
            '  <script src="assets/theme-artwork.js"></script>\n'
            '  <script src="assets/theme-bootstrap.js"></script>\n',
        )
        .replace(
            'class="workspace-tabs"',
            (
                'class="workspace-tabs workspace-tabs-with-home-assistant"'
                if home_assistant_ingress
                else 'class="workspace-tabs"'
            ),
            1,
        )
        .replace("  <!-- SDSCTL_THEME_STYLES -->", stylesheet_links)
        .replace(
            "      <!-- SDSCTL_CONNECTED_CLIENTS_PANEL -->",
            _connected_clients_panel() if home_assistant_ingress else "",
        )
        .replace("          <!-- SDSCTL_THEME_OPTIONS -->", options)
        .replace(
            "          <!-- SDSCTL_SYSTEM_PALETTE_OPTIONS -->",
            system_palette_options,
        )
        .replace(
            "        <!-- SDSCTL_HOME_ASSISTANT_TAB -->",
            (
                _home_assistant_integration_tab()
                if home_assistant_ingress
                else ""
            ),
        )
        .replace(
            "        <!-- SDSCTL_HOME_ASSISTANT_PANE -->",
            (
                _home_assistant_integration_pane()
                if home_assistant_ingress
                else ""
            ),
        )
    )


def _connected_clients_panel() -> str:
    return """<section class="panel connected-clients-panel"
      id="connected-clients-panel" aria-labelledby="connected-clients-title">
      <header class="panel-header">
        <p class="panel-kicker">Advanced access</p>
        <h2 id="connected-clients-title">Connected remote clients</h2>
      </header>
      <p class="muted">Live remote-daemon sessions, not enrolled credentials.
        One client may use several service connections. Browser and Ingress
        sessions are not included. Lost connections disappear after detection.</p>
      <p id="connected-clients-status" role="status">Open Diagnostics to refresh.</p>
      <div id="connected-clients-list"></div>
    </section>"""


@cache
def _theme_bootstrap_script(runtime: WebThemeRuntimeRegistry) -> str:
    system_palettes = [
        {"id": palette.identifier, "dark": palette.dark}
        for palette in _system_palettes()
    ]
    return (
        _read_web_asset("theme-bootstrap.js")
        .replace(
            "__SDSCTL_WEB_THEME_MANIFESTS__",
            runtime.registry.browser_json(),
        )
        .replace(
            "__SDSCTL_MANAGED_WEB_THEME_IDS__",
            json.dumps(
                runtime.managed_identifiers,
                ensure_ascii=True,
                separators=(",", ":"),
            ),
        )
        .replace(
            "__SDSCTL_SYSTEM_PALETTES__",
            json.dumps(
                system_palettes,
                ensure_ascii=True,
                separators=(",", ":"),
            ),
        )
    )


def _api_docs_response(name: str) -> HTMLResponse:
    return HTMLResponse(
        content=_read_web_asset(name),
        headers=dict(_API_DOCS_RESPONSE_HEADERS),
    )


def _service_metadata() -> dict[str, object]:
    return {
        "name": "sdsctl-web",
        "package_version": __version__,
        "protocol": WEB_DASHBOARD_API_PROTOCOL,
        "version": WEB_DASHBOARD_API_VERSION,
    }


def _api_envelope() -> dict[str, object]:
    return {
        "protocol": WEB_DASHBOARD_API_PROTOCOL,
        "version": WEB_DASHBOARD_API_VERSION,
    }


def _query_daemon(
    api_client_factory: DaemonApiClientFactory,
    query: _DaemonQuery,
) -> dict[str, object]:
    try:
        with api_client_factory() as client:
            return dict(query(client))
    except (SDS200Error, OSError) as error:
        logger.warning(
            "web dashboard daemon request failed error_type=%s",
            error.__class__.__name__,
        )
        raise HTTPException(
            status_code=503,
            detail=WEB_DASHBOARD_UNAVAILABLE_DETAIL,
        ) from None


class _WebControlUnavailableError(RuntimeError):
    pass


class _WebControlSelectionError(RuntimeError):
    pass


def _query_scanner_control(
    api_client_factory: DaemonApiClientFactory,
    operation: DaemonApiOperation,
    query: _DaemonQuery,
) -> dict[str, object]:
    try:
        with api_client_factory() as client:
            _require_web_control_capability(client.hello(), operation)
            return dict(query(client))
    except _WebControlSelectionError:
        raise HTTPException(
            status_code=409,
            detail=WEB_DASHBOARD_CONTROL_SELECTION_UNAVAILABLE_DETAIL,
        ) from None
    except _WebControlUnavailableError:
        raise HTTPException(
            status_code=409,
            detail=WEB_DASHBOARD_CONTROL_UNAVAILABLE_DETAIL,
        ) from None
    except DaemonRequestError as error:
        status_code, detail = _control_request_error_response(error)
        logger.warning(
            "web dashboard scanner control request failed "
            "error_type=%s code=%s",
            error.__class__.__name__,
            error.code,
        )
        raise HTTPException(
            status_code=status_code,
            detail=detail,
        ) from None
    except (SDS200Error, OSError) as error:
        logger.warning(
            "web dashboard scanner control connection failed error_type=%s",
            error.__class__.__name__,
        )
        raise HTTPException(
            status_code=503,
            detail=WEB_DASHBOARD_CONTROL_UNAVAILABLE_DETAIL,
        ) from None


def _web_hold_state_held(payload: object) -> bool:
    if not isinstance(payload, Mapping) or set(payload) != {"held"}:
        raise HTTPException(
            status_code=400,
            detail=WEB_DASHBOARD_CONTROL_INVALID_DETAIL,
        )
    held = payload.get("held")
    if held is True:
        return True
    if held is False:
        return False
    raise HTTPException(
        status_code=400,
        detail=WEB_DASHBOARD_CONTROL_INVALID_DETAIL,
    )


def _require_web_control_capability(
    hello: Mapping[str, object],
    operation: DaemonApiOperation,
) -> None:
    operations = hello.get("control_operations")
    if (
        hello.get("read_only") is not False
        or not isinstance(operations, list)
        or operation.value not in operations
    ):
        raise _WebControlUnavailableError


def _control_radio_state(
    snapshot: Mapping[str, object],
) -> RadioStateSnapshot:
    radio = snapshot.get("radio_state")
    if not isinstance(radio, Mapping):
        raise _WebControlSelectionError
    return RadioStateSnapshot(
        system_index=_control_index(radio.get("system_index")),
        department_index=_control_index(radio.get("department_index")),
        site_index=_control_index(radio.get("site_index")),
        channel_index=_control_index(radio.get("channel_index")),
        channel_kind=_control_text(radio.get("channel_kind")),
    )


def _control_index(value: object) -> int | None:
    if value is None:
        return None
    if type(value) is not int or value < 0:
        raise _WebControlSelectionError
    return value


def _control_text(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise _WebControlSelectionError
    return value


def _next_current_selection(
    client: DaemonApiClientLike,
    scope: HoldScope,
) -> Mapping[str, object]:
    selection = hold_selection(
        _control_radio_state(client.runtime_snapshot()),
        scope,
    )
    if selection is None:
        raise _WebControlSelectionError
    return client.next(selection.target, selection.first, selection.second)


def _previous_current_selection(
    client: DaemonApiClientLike,
    scope: HoldScope,
) -> Mapping[str, object]:
    selection = hold_selection(
        _control_radio_state(client.runtime_snapshot()),
        scope,
    )
    if selection is None:
        raise _WebControlSelectionError
    return client.previous(selection.target, selection.first, selection.second)


def _scanner_navigation_response(
    api_client_factory: DaemonApiClientFactory,
    direction: Literal["next", "previous"],
    scope: HoldScope,
) -> dict[str, object]:
    if direction == "next":
        operation = DaemonApiOperation.SCANNER_NEXT
        resolver = _next_current_selection
    else:
        operation = DaemonApiOperation.SCANNER_PREVIOUS
        resolver = _previous_current_selection

    def control(client: DaemonApiClientLike) -> Mapping[str, object]:
        return resolver(client, scope)

    return {
        **_api_envelope(),
        "control": _query_scanner_control(
            api_client_factory,
            operation,
            control,
        ),
    }


def _control_request_error_response(
    error: DaemonRequestError,
) -> tuple[int, str]:
    if error.code == "control_busy":
        return 409, WEB_DASHBOARD_CONTROL_BUSY_DETAIL
    if error.code in {"control_unavailable", "unsupported_operation"}:
        return 409, WEB_DASHBOARD_CONTROL_UNAVAILABLE_DETAIL
    if error.code == "control_timeout":
        return 504, WEB_DASHBOARD_CONTROL_TIMEOUT_DETAIL
    if error.code == "control_rejected":
        return 409, WEB_DASHBOARD_CONTROL_REJECTED_DETAIL
    if error.code == "invalid_parameters":
        return 400, WEB_DASHBOARD_CONTROL_INVALID_DETAIL
    return 503, WEB_DASHBOARD_CONTROL_FAILED_DETAIL


def _query_recording_daemon(
    api_client_factory: DaemonApiClientFactory,
    query: _DaemonQuery,
) -> dict[str, object]:
    try:
        with api_client_factory() as client:
            return dict(query(client))
    except DaemonRequestError as error:
        status_code, detail = _recording_request_error_response(error)
        logger.warning(
            "web dashboard daemon recording request failed error_type=%s code=%s",
            error.__class__.__name__,
            error.code,
        )
        raise HTTPException(
            status_code=status_code,
            detail=detail,
        ) from None
    except (SDS200Error, OSError) as error:
        logger.warning(
            "web dashboard daemon recording connection failed error_type=%s",
            error.__class__.__name__,
        )
        raise HTTPException(
            status_code=503,
            detail=WEB_DASHBOARD_RECORDING_UNAVAILABLE_DETAIL,
        ) from None


def _recording_request_error_response(
    error: DaemonRequestError,
) -> tuple[int, str]:
    if error.code == "recording_busy":
        return 409, WEB_DASHBOARD_RECORDING_BUSY_DETAIL
    if error.code == "recording_unavailable":
        return 503, WEB_DASHBOARD_RECORDING_UNAVAILABLE_DETAIL
    if error.code == "recording_failed":
        return 503, WEB_DASHBOARD_RECORDING_FAILED_DETAIL
    return 503, WEB_DASHBOARD_RECORDING_FAILED_DETAIL


class _RecordingFileStreamingResponse(StreamingResponse):
    """Own a download even if the recording body is never iterated."""

    def __init__(self, download: DaemonRecordingFileDownload) -> None:
        super().__init__(
            content=_iter_recording_file(download),
            media_type="audio/wav",
            headers={
                **_RECORDING_FILE_RESPONSE_HEADERS,
                "Content-Length": str(download.content_length),
            },
        )
        self._download = download

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            await asyncio.shield(asyncio.to_thread(self._download.close))


def _recording_file_response(
    recording_file_client_factory: (
        DaemonRecordingFileClientFactory | None
    ),
    identifier: str,
) -> StreamingResponse:
    if recording_file_client_factory is None:
        raise HTTPException(
            status_code=503,
            detail=WEB_DASHBOARD_RECORDING_UNAVAILABLE_DETAIL,
        )

    try:
        client = recording_file_client_factory()
        download = client.open(identifier)
    except DaemonRecordingFileRequestError as error:
        status_code, detail = _recording_file_error_response(error.status)
        logger.warning(
            "web dashboard recording-file request failed error_type=%s status=%s",
            error.__class__.__name__,
            error.status.name,
        )
        raise HTTPException(status_code=status_code, detail=detail) from None
    except (SDS200Error, OSError) as error:
        logger.warning(
            "web dashboard recording-file connection failed error_type=%s",
            error.__class__.__name__,
        )
        raise HTTPException(
            status_code=503,
            detail=WEB_DASHBOARD_RECORDING_UNAVAILABLE_DETAIL,
        ) from None

    return _RecordingFileStreamingResponse(download)


def _recording_file_error_response(
    status: RecordingFileResponseStatus,
) -> tuple[int, str]:
    if status is RecordingFileResponseStatus.INVALID_IDENTIFIER:
        return 400, WEB_DASHBOARD_RECORDING_INVALID_IDENTIFIER_DETAIL
    if status is RecordingFileResponseStatus.NOT_FOUND:
        return 404, WEB_DASHBOARD_RECORDING_NOT_FOUND_DETAIL
    if status is RecordingFileResponseStatus.NOT_PLAYABLE:
        return 409, WEB_DASHBOARD_RECORDING_NOT_PLAYABLE_DETAIL
    if status is RecordingFileResponseStatus.UNAVAILABLE:
        return 409, WEB_DASHBOARD_RECORDING_UNAVAILABLE_DETAIL
    return 503, WEB_DASHBOARD_RECORDING_FAILED_DETAIL


def _event_stream_response(
    event_client_factory: DaemonEventClientFactory | None,
) -> StreamingResponse:
    if event_client_factory is None:
        raise HTTPException(
            status_code=503,
            detail=WEB_DASHBOARD_UNAVAILABLE_DETAIL,
        )

    client: DaemonEventClientLike | None = None
    try:
        client = event_client_factory()
        first_event = client.receive()
    except (SDS200Error, OSError) as error:
        if client is not None:
            client.close()
        logger.warning(
            "web dashboard daemon event connection failed error_type=%s",
            error.__class__.__name__,
        )
        raise HTTPException(
            status_code=503,
            detail=WEB_DASHBOARD_UNAVAILABLE_DETAIL,
        ) from None

    return StreamingResponse(
        content=_iter_daemon_events(client, first_event),
        media_type="text/event-stream",
        headers=dict(_EVENT_STREAM_RESPONSE_HEADERS),
    )


def _audio_stream_response(
    pcmu_client_factory: DaemonPcmuClientFactory | None,
) -> StreamingResponse:
    if pcmu_client_factory is None:
        raise HTTPException(
            status_code=503,
            detail=WEB_DASHBOARD_UNAVAILABLE_DETAIL,
        )

    client: DaemonPcmuClientLike | None = None
    try:
        client = pcmu_client_factory()
        client.connect()
    except (SDS200Error, OSError) as error:
        if client is not None:
            client.close()
        logger.warning(
            "web dashboard daemon PCMU connection failed error_type=%s",
            error.__class__.__name__,
        )
        raise HTTPException(
            status_code=503,
            detail=WEB_DASHBOARD_UNAVAILABLE_DETAIL,
        ) from None

    return StreamingResponse(
        content=_iter_daemon_audio(client),
        media_type="application/octet-stream",
        headers=dict(_AUDIO_STREAM_RESPONSE_HEADERS),
    )


def _waterfall_stream_response(
    waterfall_client_factory: DaemonWaterfallClientFactory | None,
    *,
    server_sent_events: bool = False,
) -> StreamingResponse:
    if waterfall_client_factory is None:
        raise HTTPException(
            status_code=503,
            detail=WEB_DASHBOARD_UNAVAILABLE_DETAIL,
        )

    client: DaemonWaterfallClientLike | None = None
    try:
        client = waterfall_client_factory()
        first_record = client.receive()
    except (SDS200Error, OSError) as error:
        if client is not None:
            client.close()
        logger.warning(
            "web dashboard daemon waterfall connection failed error_type=%s",
            error.__class__.__name__,
        )
        raise HTTPException(
            status_code=503,
            detail=WEB_DASHBOARD_UNAVAILABLE_DETAIL,
        ) from None

    return StreamingResponse(
        content=_iter_daemon_waterfall(
            client,
            first_record,
            server_sent_events=server_sent_events,
        ),
        media_type=(
            "text/event-stream"
            if server_sent_events
            else "application/x-ndjson"
        ),
        headers=dict(_WATERFALL_STREAM_RESPONSE_HEADERS),
    )


async def _iter_recording_file(
    download: DaemonRecordingFileDownload,
) -> AsyncIterator[bytes]:
    try:
        while not download.closed:
            payload = await asyncio.to_thread(download.read, 64 * 1024)
            if not payload:
                return
            yield payload
    except (SDS200Error, OSError, ValueError) as error:
        logger.warning(
            "web dashboard recording-file stream ended error_type=%s",
            error.__class__.__name__,
        )


async def _iter_daemon_events(
    client: DaemonEventClientLike,
    first_event: DaemonEvent,
) -> AsyncIterator[bytes]:
    try:
        yield _encode_server_sent_event(first_event)
        while True:
            event = await asyncio.to_thread(client.receive)
            yield _encode_server_sent_event(event)
    except (SDS200Error, OSError) as error:
        logger.warning(
            "web dashboard daemon event stream ended error_type=%s",
            error.__class__.__name__,
        )
    finally:
        client.close()


async def _iter_daemon_audio(
    client: DaemonPcmuClientLike,
) -> AsyncIterator[bytes]:
    try:
        while True:
            delivery = await asyncio.to_thread(client.receive)
            yield encode_pcmu_delivery(
                delivery,
                max_endpoint_bytes=client.max_endpoint_bytes,
                max_frame_bytes=client.max_frame_bytes,
            )
    except (SDS200Error, OSError) as error:
        logger.warning(
            "web dashboard daemon PCMU stream ended error_type=%s",
            error.__class__.__name__,
        )
    finally:
        client.close()


async def _iter_daemon_waterfall(
    client: DaemonWaterfallClientLike,
    first_record: DaemonWaterfallRecord,
    *,
    server_sent_events: bool = False,
) -> AsyncIterator[bytes]:
    def encode(record: DaemonWaterfallRecord) -> bytes:
        if not server_sent_events:
            return record.to_json_line()
        return (
            f"id: {record.sequence}\ndata: ".encode()
            + record.to_json_line()
            + b"\n"
        )

    try:
        yield encode(first_record)
        while True:
            record = await asyncio.to_thread(client.receive)
            yield encode(record)
    except (SDS200Error, OSError) as error:
        logger.warning(
            "web dashboard daemon waterfall stream ended error_type=%s",
            error.__class__.__name__,
        )
    finally:
        client.close()


def _encode_server_sent_event(event: DaemonEvent) -> bytes:
    payload = json.dumps(
        event.as_dict(),
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    return f"id: {event.sequence}\ndata: {payload}\n\n".encode()


def _daemon_status(client: DaemonApiClientLike) -> Mapping[str, object]:
    return {
        "hello": dict(client.hello()),
        "snapshot": dict(client.runtime_snapshot()),
    }


def _daemon_snapshot(client: DaemonApiClientLike) -> Mapping[str, object]:
    client.hello()
    return client.runtime_snapshot()


def _daemon_front_panel_inventory(
    client: DaemonApiClientLike,
) -> Mapping[str, object]:
    client.hello()
    return client.front_panel_inventory()


def _daemon_display_frame(client: DaemonApiClientLike) -> Mapping[str, object]:
    client.hello()
    return client.display_frame()


__all__ = [
    "DaemonApiClientContext",
    "DaemonApiClientFactory",
    "DaemonApiClientLike",
    "DaemonEventClientFactory",
    "DaemonEventClientLike",
    "DaemonPcmuClientFactory",
    "DaemonPcmuClientLike",
    "DaemonRecordingFileClientFactory",
    "DaemonRecordingFileClientLike",
    "DaemonWaterfallClientFactory",
    "DaemonWaterfallClientLike",
    "WEB_DASHBOARD_API_PROTOCOL",
    "WEB_DASHBOARD_API_VERSION",
    "WEB_DASHBOARD_UNAVAILABLE_DETAIL",
    "create_web_dashboard_app",
]
