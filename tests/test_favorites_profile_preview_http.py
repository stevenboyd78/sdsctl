from __future__ import annotations

import hashlib
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

import sds200.web_auth as web_auth
from sds200.favorites_profile_preview_http import (
    FAVORITES_PROFILE_PREVIEW_OWNER_STATE,
    FAVORITES_PROFILE_PREVIEW_PATH,
    FavoritesProfilePreviewHTTP,
)
from sds200.favorites_profile_store import (
    FavoritesProfileCompatibility,
    FavoritesProfileStore,
)
from sds200.favorites_storage import FavoritesStorageDocument, FavoritesStorageSnapshot
from sds200.web_auth import WebDashboardAuthentication
from sds200.web_dashboard import (
    WEB_DASHBOARD_HOME_ASSISTANT_INGRESS_CLIENT,
    create_web_dashboard_app,
)

ORIGIN = "https://scanner.example:8443"
OPERATOR_PASSWORD = "operator preview password"
DISPLAY_PASSWORD = "display preview password"
PROFILE_ID = "profile_identifier_000001"
_FIXTURE_ROOT = Path(__file__).parent / "fixtures" / "favorites"
_CREATION_HEADERS = {
    "Content-Type": "application/json",
    "Origin": ORIGIN,
    "Sec-Fetch-Site": "same-origin",
    "X-SDSCTL-Favorites-Preview": "1",
}


def _fast_password_key(password: bytes, salt: bytes) -> bytes:
    return hashlib.scrypt(
        password,
        salt=salt,
        n=2,
        r=1,
        p=1,
        maxmem=1024 * 1024,
        dklen=32,
    )


@pytest.fixture(autouse=True)
def _use_fast_password_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(web_auth, "_derive_password_key", _fast_password_key)


@pytest.fixture
def profile_store(tmp_path: Path) -> Iterator[FavoritesProfileStore]:
    store = FavoritesProfileStore(
        tmp_path / "profiles",
        clock=iter((100, 200)).__next__,
        token_factory=iter((PROFILE_ID,)).__next__,
    )
    store.create_profile(
        "Portable",
        FavoritesProfileCompatibility.SDS100,
        FavoritesStorageSnapshot(
            catalog_bytes=b"F-List\tPortable\tf_000001.hpd\r\n",
            documents=(
                FavoritesStorageDocument(
                    filename="f_000001.hpd",
                    content=(_FIXTURE_ROOT / "synthetic-favorites.hpd").read_bytes(),
                ),
            ),
        ),
    )
    yield store
    store.close()


def _authentication() -> WebDashboardAuthentication:
    return WebDashboardAuthentication(
        OPERATOR_PASSWORD,
        ORIGIN,
        display_password=DISPLAY_PASSWORD,
    )


def _login(client: TestClient, *, display: bool = False) -> None:
    response = client.post(
        "/auth/display/login" if display else "/auth/login",
        data={"password": DISPLAY_PASSWORD if display else OPERATOR_PASSWORD},
        headers={"Origin": ORIGIN},
        follow_redirects=False,
    )
    assert response.status_code == 303


def _open(client: TestClient, *, revision: int = 1):
    return client.post(
        FAVORITES_PROFILE_PREVIEW_PATH,
        headers=_CREATION_HEADERS,
        json={"profile_id": PROFILE_ID, "profile_revision": revision},
    )


def test_preview_routes_are_exact_and_expose_no_mutation_surface(
    profile_store: FavoritesProfileStore,
) -> None:
    app = create_web_dashboard_app(
        lambda: None,
        lan_authentication=_authentication(),
        favorites_profile_store=profile_store,
    )

    routes = {
        route.path: route.methods
        for route in app.routes
        if route.path.startswith(FAVORITES_PROFILE_PREVIEW_PATH)
    }
    assert routes == {
        FAVORITES_PROFILE_PREVIEW_PATH: {"POST"},
        f"{FAVORITES_PROFILE_PREVIEW_PATH}/{{workspace_id}}": {"GET"},
        (f"{FAVORITES_PROFILE_PREVIEW_PATH}/{{workspace_id}}/revisions/{{revision}}/nodes"): {
            "GET"
        },
    }
    assert all(
        method not in {"PUT", "PATCH", "DELETE"}
        for methods in routes.values()
        for method in methods
    )


def test_operator_opens_exact_path_free_preview_and_navigation(
    profile_store: FavoritesProfileStore,
) -> None:
    app = create_web_dashboard_app(
        lambda: None,
        lan_authentication=_authentication(),
        favorites_profile_store=profile_store,
    )
    with TestClient(app, base_url=ORIGIN) as client:
        assert _open(client).status_code == 401
        _login(client)
        assert (
            client.post(
                FAVORITES_PROFILE_PREVIEW_PATH,
                headers={"Origin": ORIGIN},
                json={"profile_id": PROFILE_ID, "profile_revision": 1},
            ).status_code
            == 403
        )
        opened = _open(client)
        workspace_id = opened.json()["preview"]["workspace_id"]
        summary = client.get(f"{FAVORITES_PROFILE_PREVIEW_PATH}/{workspace_id}")
        nodes = client.get(f"{FAVORITES_PROFILE_PREVIEW_PATH}/{workspace_id}/revisions/0/nodes")
        replacement = _open(client)
        replaced = client.get(f"{FAVORITES_PROFILE_PREVIEW_PATH}/{workspace_id}")

    assert opened.status_code == 201
    preview = opened.json()["preview"]
    assert preview["source_label"] == PROFILE_ID
    assert preview["source_revision"] == 1
    assert preview["read_only"] is True
    assert preview["revision"] == 0
    assert summary.status_code == nodes.status_code == 200
    assert replacement.status_code == 201
    assert replacement.json()["preview"]["workspace_id"] != workspace_id
    assert replaced.status_code == 404
    refreshed = summary.json()["preview"]
    assert {key: value for key, value in refreshed.items() if key != "idle_expires_at"} == {
        key: value for key, value in preview.items() if key != "idle_expires_at"
    }
    assert refreshed["idle_expires_at"] >= preview["idle_expires_at"]
    assert any(node["name"] == "Synthetic Channel" for node in nodes.json()["nodes"])
    assert all(
        operations == {"rename": False, "duplicate": False, "delete": False}
        for operations in (node["operations"] for node in nodes.json()["nodes"])
    )
    encoded = opened.text + summary.text + nodes.text
    assert "f_000001.hpd" not in encoded
    assert str(profile_store.database) not in encoded
    for response in (opened, summary, nodes):
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["cross-origin-resource-policy"] == "same-origin"
        assert response.headers["x-content-type-options"] == "nosniff"


def test_preview_owner_is_session_isolated_and_logout_discards_it(
    profile_store: FavoritesProfileStore,
) -> None:
    app = create_web_dashboard_app(
        lambda: None,
        lan_authentication=_authentication(),
        favorites_profile_store=profile_store,
    )
    with (
        TestClient(app, base_url=ORIGIN) as first,
        TestClient(app, base_url=ORIGIN) as second,
    ):
        _login(first)
        _login(second)
        workspace_id = _open(first).json()["preview"]["workspace_id"]
        assert second.get(f"{FAVORITES_PROFILE_PREVIEW_PATH}/{workspace_id}").status_code == 404
        logout = first.post(
            "/auth/logout",
            headers={"Origin": ORIGIN},
            follow_redirects=False,
        )
        assert logout.status_code == 303
        _login(first)
        assert first.get(f"{FAVORITES_PROFILE_PREVIEW_PATH}/{workspace_id}").status_code == 404


def test_owner_cleanup_cannot_race_past_an_inflight_open(
    profile_store: FavoritesProfileStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = FastAPI()
    adapter = FavoritesProfilePreviewHTTP(profile_store)
    owner = b"o" * 32

    @app.middleware("http")
    async def admit(request: Request, call_next):
        request.scope.setdefault("state", {})[
            FAVORITES_PROFILE_PREVIEW_OWNER_STATE
        ] = owner
        return await call_next(request)

    adapter.attach(app)
    open_started = threading.Event()
    allow_open = threading.Event()
    original_open = adapter._previews.open

    def blocking_open(*args, **kwargs):
        open_started.set()
        assert allow_open.wait(2)
        return original_open(*args, **kwargs)

    monkeypatch.setattr(adapter._previews, "open", blocking_open)
    opened: dict[str, object] = {}

    with TestClient(app) as client:
        request_thread = threading.Thread(
            target=lambda: opened.setdefault("response", _open(client)),
            daemon=True,
        )
        request_thread.start()
        assert open_started.wait(2)

        cleanup_started = threading.Event()
        cleanup_finished = threading.Event()

        def cleanup() -> None:
            cleanup_started.set()
            adapter.discard_owner(owner)
            cleanup_finished.set()

        cleanup_thread = threading.Thread(target=cleanup, daemon=True)
        cleanup_thread.start()
        assert cleanup_started.wait(2)
        assert not cleanup_finished.wait(0.1)
        allow_open.set()
        request_thread.join(2)
        cleanup_thread.join(2)
        assert not request_thread.is_alive()
        assert not cleanup_thread.is_alive()
        assert cleanup_finished.is_set()

        response = opened["response"]
        assert response.status_code == 201
        workspace_id = response.json()["preview"]["workspace_id"]
        assert client.get(f"{FAVORITES_PROFILE_PREVIEW_PATH}/{workspace_id}").status_code == 404


def test_display_identity_and_malformed_creation_fail_closed(
    profile_store: FavoritesProfileStore,
) -> None:
    app = create_web_dashboard_app(
        lambda: None,
        lan_authentication=_authentication(),
        favorites_profile_store=profile_store,
    )
    with TestClient(app, base_url=ORIGIN) as client:
        _login(client, display=True)
        assert _open(client).status_code == 403
    app = create_web_dashboard_app(
        lambda: None,
        lan_authentication=_authentication(),
        favorites_profile_store=profile_store,
    )
    with TestClient(app, base_url=ORIGIN) as client:
        _login(client)
        duplicate = client.post(
            FAVORITES_PROFILE_PREVIEW_PATH,
            headers=_CREATION_HEADERS,
            content=(
                '{"profile_id":"profile_identifier_000001",'
                '"profile_id":"profile_identifier_000001","profile_revision":1}'
            ),
        )
        oversized = client.post(
            FAVORITES_PROFILE_PREVIEW_PATH,
            headers=_CREATION_HEADERS,
            content=b"{" + b" " * 2048 + b"}",
        )
        stale = _open(client, revision=2)

    assert duplicate.status_code == oversized.status_code == 422
    assert stale.status_code == 409
    assert PROFILE_ID not in duplicate.text + oversized.text + stale.text


def test_trusted_ingress_uses_same_origin_csrf_guard(
    profile_store: FavoritesProfileStore,
) -> None:
    untrusted_app = create_web_dashboard_app(
        lambda: None,
        home_assistant_ingress=True,
        favorites_profile_store=profile_store,
    )
    with TestClient(untrusted_app) as untrusted:
        assert _open(untrusted).status_code == 403
    trusted_app = create_web_dashboard_app(
        lambda: None,
        home_assistant_ingress=True,
        favorites_profile_store=profile_store,
    )
    with TestClient(
        trusted_app,
        client=(WEB_DASHBOARD_HOME_ASSISTANT_INGRESS_CLIENT, 50000),
    ) as trusted:
        assert (
            trusted.post(
                FAVORITES_PROFILE_PREVIEW_PATH,
                json={"profile_id": PROFILE_ID, "profile_revision": 1},
            ).status_code
            == 403
        )
        opened = _open(trusted)
        workspace_id = opened.json()["preview"]["workspace_id"]
        nodes = trusted.get(f"{FAVORITES_PROFILE_PREVIEW_PATH}/{workspace_id}/revisions/0/nodes")

    assert opened.status_code == 201
    assert nodes.status_code == 200
