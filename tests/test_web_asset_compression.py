from __future__ import annotations

import gzip
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response

from sds200.favorites_profile_store import FavoritesProfileStore
from sds200.web_auth import WEB_DASHBOARD_AUTH_COOKIE, WebDashboardAuthentication
from sds200.web_dashboard import (
    WEB_DASHBOARD_HOME_ASSISTANT_INGRESS_CLIENT,
    create_web_dashboard_app,
)

ORIGIN = "https://dashboard.example"
DASHBOARD_SCRIPT = "/assets/dashboard.js"
GZIP = {"Accept-Encoding": "gzip"}


def _no_daemon() -> None:
    raise AssertionError("Asset requests must not open a daemon connection")


def _get_raw(
    client: TestClient,
    path: str,
    accept_encoding: str | None,
) -> tuple[Response, bytes]:
    request = client.build_request("GET", path)
    if accept_encoding is None:
        request.headers.pop("accept-encoding", None)
    else:
        request.headers["Accept-Encoding"] = accept_encoding
    response = client.send(request, stream=True)
    try:
        return response, b"".join(response.iter_raw())
    finally:
        response.close()


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (None, "identity"),
        ("", "identity"),
        ("br", "identity"),
        ("gzip", "gzip"),
        ("GZip;Q=0.500, identity;q=0.8", "identity"),
        ("gzip;q=0.9, identity;q=0.3", "gzip"),
        ("br, gzip;q=0", "identity"),
        ("gzip;q=0, *;q=1", "identity"),
        ("*;q=0.75, identity;q=0", "gzip"),
        ("*;q=0, identity;q=1", "identity"),
        ("gzip;q=1.1", "identity"),
        ("gzip;q=1, gzip;q=0", "identity"),
        ("gzip;q=0, identity;q=0", None),
        ("*;q=0", None),
    ],
)
def test_stock_dashboard_asset_negotiation(header: str | None, expected: str | None) -> None:
    with TestClient(create_web_dashboard_app(_no_daemon)) as client:
        identity, original = _get_raw(client, DASHBOARD_SCRIPT, "identity")
        response, encoded = _get_raw(client, DASHBOARD_SCRIPT, header)

    assert response.status_code == (406 if expected is None else 200)
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["vary"].lower() == "accept-encoding"
    assert response.headers["content-type"] == identity.headers["content-type"]
    assert (
        response.headers["content-security-policy"] == identity.headers["content-security-policy"]
    )
    assert int(response.headers["content-length"]) == len(encoded)
    if expected == "gzip":
        assert response.headers["content-encoding"] == "gzip"
        assert gzip.decompress(encoded) == original
    else:
        assert "content-encoding" not in response.headers
        assert encoded == (original if expected == "identity" else b"")


def test_dashboard_asset_encoding_respects_stock_route_boundaries() -> None:
    app = create_web_dashboard_app(_no_daemon)
    with TestClient(app) as client:
        for path in (
            "/assets/dashboard.css?sdsctl_source=1",
            "/assets/dashboard-viewport.css",
            "/assets/themes/system/theme.css",
            "/assets/matrix-rain.js",
        ):
            response, raw = _get_raw(client, path, "gzip")
            assert response.status_code == 200
            assert response.headers["content-encoding"] == "gzip"
            assert gzip.decompress(raw) == client.get(path).content
        for path in (
            "/",
            "/healthz",
            "/assets/dashboard.css",
            "/assets/theme-bootstrap.js",
            "/assets/system-palettes.css",
            "/assets/mimic-sds.js",
            "/assets/audio-worklet.js",
            "/assets/favicon.svg",
        ):
            response = client.get(path, headers=GZIP)
            assert response.status_code == 200
            assert "content-encoding" not in response.headers
        for path in (
            "/assets/dashboard.css?sdsctl_source=missing",
            "/assets/themes/system/theme.css?sdsctl_source=1",
        ):
            response = client.get(path, headers=GZIP)
            assert response.status_code == 404
            assert "content-encoding" not in response.headers


def test_native_favorites_asset_aliases_preserve_admission_and_headers(tmp_path: Path) -> None:
    auth = WebDashboardAuthentication(
        "synthetic operator password",
        ORIGIN,
        display_password="synthetic display password",
    )
    app = create_web_dashboard_app(
        _no_daemon,
        lan_authentication=auth,
        favorites_profile_store=FavoritesProfileStore(tmp_path / "profiles"),
    )
    with TestClient(app, base_url=ORIGIN) as client:
        for path in ("/favorites-workspace.css", "/assets/favorites-workspace.css"):
            response = client.get(path, headers={"Accept-Encoding": "*;q=0"})
            assert response.status_code == 401
            assert "content-encoding" not in response.headers

        client.cookies.set(WEB_DASHBOARD_AUTH_COOKIE, auth.issue_session())
        for name in ("favorites-workspace.css", "favorites-appearance.js", "favorites-profiles.js"):
            plain, original = _get_raw(client, "/" + name, "identity")
            for path in ("/" + name, "/assets/" + name):
                response, raw = _get_raw(client, path, "gzip")
                assert response.status_code == 200
                assert response.headers["content-encoding"] == "gzip"
                assert response.headers["vary"].lower() == "accept-encoding"
                assert "content-length" not in response.headers
                for header in (
                    "cache-control",
                    "content-security-policy",
                    "permissions-policy",
                    "cross-origin-resource-policy",
                    "strict-transport-security",
                    "x-content-type-options",
                ):
                    assert response.headers[header] == plain.headers[header]
                assert gzip.decompress(raw) == original
        assert "content-encoding" not in client.get("/favorites", headers=GZIP).headers

        client.cookies.set(WEB_DASHBOARD_AUTH_COOKIE, auth.issue_session(display_only=True))
        assert client.get("/favorites-workspace.css", headers=GZIP).status_code == 403
        assert client.get("/api/v1/audio", headers=GZIP).status_code == 403
        response, raw = _get_raw(client, DASHBOARD_SCRIPT, "gzip")
        assert response.headers["content-encoding"] == "gzip"
        assert "content-length" not in response.headers
        assert gzip.decompress(raw) == client.get(DASHBOARD_SCRIPT).content


def test_ingress_asset_compression_keeps_ingress_admission_and_csp() -> None:
    app = create_web_dashboard_app(_no_daemon, home_assistant_ingress=True)
    with TestClient(app) as client:
        forbidden = client.get(DASHBOARD_SCRIPT, headers={"Accept-Encoding": "*;q=0"})
        assert forbidden.status_code == 403
        assert "content-encoding" not in forbidden.headers

    with TestClient(app, client=(WEB_DASHBOARD_HOME_ASSISTANT_INGRESS_CLIENT, 50000)) as client:
        response, raw = _get_raw(client, DASHBOARD_SCRIPT, "gzip")
        assert response.status_code == 200
        assert response.headers["content-encoding"] == "gzip"
        assert int(response.headers["content-length"]) == len(raw)
        assert "frame-ancestors 'self'" in response.headers["content-security-policy"]
        assert "x-frame-options" not in response.headers
        assert gzip.decompress(raw) == client.get(DASHBOARD_SCRIPT).content
