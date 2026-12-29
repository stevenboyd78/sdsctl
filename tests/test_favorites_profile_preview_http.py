from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import threading
import zipfile
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.types import Message, Scope, Send

import sds200.web_auth as web_auth
from sds200 import favorites_profile_preview_http
from sds200.favorites_profile_import import FavoritesFtpProfileSource
from sds200.favorites_profile_preview_http import (
    FAVORITES_PROFILE_PREVIEW_OWNER_STATE,
    FAVORITES_PROFILE_PREVIEW_PATH,
    FavoritesProfilePreviewHTTP,
)
from sds200.favorites_profile_store import (
    FavoritesProfileCompatibility,
    FavoritesProfileRevision,
    FavoritesProfileStore,
)
from sds200.favorites_storage import FavoritesStorageDocument, FavoritesStorageSnapshot
from sds200.favorites_storage_ftp import (
    FavoritesFtpReadConfiguration,
    FavoritesFtpReadCredential,
    FavoritesFtpSessionFactory,
    FavoritesFtpStorageSource,
)
from sds200.favorites_usb_transfer import (
    FavoritesUsbTransferError,
    FavoritesUsbTransferPreview,
    build_favorites_usb_transfer,
    preview_favorites_usb_transfer,
)
from sds200.web_auth import WEB_DASHBOARD_AUTH_COOKIE, WebDashboardAuthentication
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
_DRAFT_PATH = "/api/v1/favorites/profile-drafts"
_EXPORT_PATH = "/api/v1/favorites/profile-exports"
_TRANSFER_EXPORT_PATH = "/api/v1/favorites/profile-transfer-exports"
_TRANSFER_BODY = {"profile_id": PROFILE_ID, "baseline_revision": 1, "intended_revision": 2}
_IMPORT_PATH = "/api/v1/favorites/profile-imports"
_FTP_SOURCES_PATH = "/api/v1/favorites/ftp-import-sources"
_FTP_IMPORT_PATH = "/api/v1/favorites/ftp-profile-imports"
_FTP_COMPARE_PATH = "/api/v1/favorites/ftp-profile-comparisons"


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
            catalog_bytes=(_FIXTURE_ROOT / "synthetic-f_list.cfg").read_bytes(),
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


def _open_draft(client: TestClient):
    return client.post(
        _DRAFT_PATH, headers=_CREATION_HEADERS,
        json={"profile_id": PROFILE_ID, "profile_revision": 1},
    )


def _draft_post(client: TestClient, draft: dict, action: str, **fields):
    return client.post(
        f"{_DRAFT_PATH}/{draft['workspace_id']}/{action}",
        headers=_CREATION_HEADERS, json={"revision": draft["revision"], **fields},
    )


def _rename_channel(client: TestClient, payload: dict, name: str = "Reviewed Channel"):
    node = next(node for node in payload["nodes"] if node["name"] == "Synthetic Channel")
    assert node["operations"] == {"rename": True, "duplicate": True, "delete": True}
    return _draft_post(client, payload["draft"], "rename", node_id=node["node_id"], name=name)


class _ProfileFtpSession:
    def __init__(self) -> None:
        self.files = {
            "f_list.cfg": (_FIXTURE_ROOT / "synthetic-f_list.cfg").read_bytes(),
            "f_000001.hpd": (_FIXTURE_ROOT / "synthetic-favorites.hpd").read_bytes(),
        }
        self.observations = 0
        self.closed = threading.Event()

    def list_names(self) -> tuple[str, ...]:
        self.observations += 1
        return tuple(self.files)

    def retrieve_file(self, filename: str, *, max_bytes: int) -> bytes:
        assert len(self.files[filename]) <= max_bytes
        return self.files[filename]

    def close(self) -> None:
        self.closed.set()


def _ftp_app(store: FavoritesProfileStore, factory: FavoritesFtpSessionFactory) -> FastAPI:
    return create_web_dashboard_app(
        lambda: pytest.fail("Favorites FTP import must not open the scanner daemon"),
        lan_authentication=_authentication(),
        favorites_profile_store=store,
        favorites_profile_editing=True,
        favorites_profile_ftp_source=FavoritesFtpProfileSource(
            "house-sds200",
            FavoritesFtpStorageSource(
                FavoritesFtpReadConfiguration(
                    "scanner.test", "/private/favorites",
                    FavoritesFtpReadCredential("fixture-user", "FIXTURE_FTP_PASSWORD"),
                ),
                session_factory=factory,
                secret_resolver=lambda variable: "fixture-secret",
            ),
        ),
    )


def _import_ftp(client: TestClient, *, name: str = "Home copy", label: str = "house-sds200"):
    return client.post(
        _FTP_IMPORT_PATH, headers=_CREATION_HEADERS, json={"source_label": label, "name": name},
    )


def _compare_ftp(client: TestClient, profile_id: str, *, revision: int = 1):
    return client.post(_FTP_COMPARE_PATH, headers=_CREATION_HEADERS, json={
        "source_label": "house-sds200", "profile_id": profile_id, "profile_revision": revision,
    })


def test_ftp_compare_reports_exact_historical_and_changed_files(tmp_path: Path) -> None:
    scanner = _ProfileFtpSession().files
    scanner["f_000002.hpd"] = scanner["f_000001.hpd"]
    sessions: list[_ProfileFtpSession] = []

    def create_session(_configuration: FavoritesFtpReadConfiguration, _password: str):
        session = _ProfileFtpSession()
        session.files = dict(scanner)
        sessions.append(session)
        return session

    with (
        FavoritesProfileStore(tmp_path / "profiles") as store,
        TestClient(_ftp_app(store, create_session), base_url=ORIGIN) as client,
    ):
        original = store.create_profile(
            "Home copy", FavoritesProfileCompatibility.SDS200,
            FavoritesStorageSnapshot(scanner["f_list.cfg"], tuple(
                FavoritesStorageDocument(filename, content)
                for filename, content in scanner.items() if filename.endswith(".hpd")
            )),
        )
        profile_id = original.summary.profile_id
        updated = store.save_revision(
            profile_id, expected_revision=1,
            snapshot=FavoritesStorageSnapshot(
                scanner["f_list.cfg"] + b"FutureListSetting\tnew\r\n",
                (
                    FavoritesStorageDocument(
                        "f_000001.hpd", scanner["f_000001.hpd"] + b"FutureSetting\topaque\r\n",
                    ),
                    FavoritesStorageDocument("f_000003.hpd", scanner["f_000001.hpd"]),
                ),
            ),
            compatibility=FavoritesProfileCompatibility.SHARED,
        )
        _login(client)
        export = {"profile_id": profile_id, "profile_revision": 2}
        before = client.post(_EXPORT_PATH, headers=_CREATION_HEADERS, json=export)
        assert before.status_code == 200
        historical = _compare_ftp(client, profile_id)
        assert historical.status_code == 200
        assert historical.headers["cache-control"] == "no-store"
        assert historical.json() == {
            "source_label": "house-sds200", "profile_id": profile_id, "profile_revision": 1,
            "exact_match": True, "catalog_changed": False, "added_files": 0,
            "changed_files": 0, "scanner_only_files": 0,
        }
        changed = _compare_ftp(client, profile_id, revision=2)
        assert changed.status_code == 200
        assert changed.json() == {
            "source_label": "house-sds200", "profile_id": profile_id, "profile_revision": 2,
            "exact_match": False, "catalog_changed": True, "added_files": 1,
            "changed_files": 1, "scanner_only_files": 1,
        }
        assert len(sessions) == 2
        assert all(session.observations == 2 and session.closed.is_set() for session in sessions)
        assert store.get_profile(profile_id, revision=1) == original
        assert store.get_profile(profile_id, revision=2) == updated
        after = client.post(_EXPORT_PATH, headers=_CREATION_HEADERS, json=export)
        assert after.content == before.content


def test_ftp_compare_rejects_ineligible_requests_before_contacting_source(tmp_path: Path) -> None:
    def reject_read(_configuration: FavoritesFtpReadConfiguration, _password: str):
        pytest.fail("Ineligible comparison contacted FTP")

    with (
        FavoritesProfileStore(tmp_path / "profiles") as store,
        TestClient(_ftp_app(store, reject_read), base_url=ORIGIN) as client,
    ):
        source_files = _ProfileFtpSession().files
        snapshot = FavoritesStorageSnapshot(
            source_files["f_list.cfg"],
            (FavoritesStorageDocument("f_000001.hpd", source_files["f_000001.hpd"]),),
        )
        profile = store.create_profile("Portable", FavoritesProfileCompatibility.SDS100, snapshot)
        profile_id = profile.summary.profile_id
        assert _compare_ftp(client, profile_id).status_code == 401
        _login(client, display=True)
        assert _compare_ftp(client, profile_id).status_code == 403
        _login(client)
        assert _compare_ftp(client, profile_id).status_code == 422
        assert _compare_ftp(client, profile_id, revision=2).status_code == 404
        body = {"source_label": "house-sds200", "profile_id": profile_id, "profile_revision": 1}
        assert client.post(
            _FTP_COMPARE_PATH, headers=_CREATION_HEADERS, json={**body, "source_label": "unknown"},
        ).status_code == 404
        assert client.post(
            _FTP_COMPARE_PATH, headers=_CREATION_HEADERS, json={**body, "host": "scanner.test"},
        ).status_code == 422
        assert client.post(
            _FTP_COMPARE_PATH, headers={**_CREATION_HEADERS, "Origin": "https://other.test"},
            json=body,
        ).status_code == 403
        assert client.post(
            f"{_FTP_COMPARE_PATH}?revision=1", headers=_CREATION_HEADERS, json=body,
        ).status_code == 422
        incomplete = store.create_profile(
            "Incomplete", FavoritesProfileCompatibility.SDS200,
            FavoritesStorageSnapshot(source_files["f_list.cfg"], ()),
        )
        assert _compare_ftp(client, incomplete.summary.profile_id).status_code == 422


@pytest.mark.parametrize("revoke", [False, True], ids=["incomplete", "revoked"])
def test_ftp_compare_suppresses_unusable_source_results(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, revoke: bool,
) -> None:
    session = _ProfileFtpSession()
    snapshot = FavoritesStorageSnapshot(
        session.files["f_list.cfg"],
        (FavoritesStorageDocument("f_000001.hpd", session.files["f_000001.hpd"]),),
    )
    if revoke:
        check = WebDashboardAuthentication.operator_session_active

        def active(authentication: WebDashboardAuthentication, digest: bytes) -> bool:
            return check(authentication, digest) and not session.closed.is_set()

        monkeypatch.setattr(WebDashboardAuthentication, "operator_session_active", active)
    else:
        del session.files["f_000001.hpd"]

    with (
        FavoritesProfileStore(tmp_path / "profiles") as store,
        TestClient(_ftp_app(store, lambda _configuration, _password: session), base_url=ORIGIN)
        as client,
    ):
        original = store.create_profile("Home copy", FavoritesProfileCompatibility.SDS200, snapshot)
        _login(client)
        response = _compare_ftp(client, original.summary.profile_id)
        assert response.status_code == (403 if revoke else 422)
        assert session.closed.is_set()
        assert store.get_profile(original.summary.profile_id) == original


def test_ftp_compare_and_import_share_one_reader(tmp_path: Path) -> None:
    entered = threading.Event()
    release = threading.Event()
    session = _ProfileFtpSession()

    def create_session(_configuration: FavoritesFtpReadConfiguration, _password: str):
        entered.set()
        assert release.wait(5)
        return session

    snapshot = FavoritesStorageSnapshot(
        session.files["f_list.cfg"],
        (FavoritesStorageDocument("f_000001.hpd", session.files["f_000001.hpd"]),),
    )
    with (
        FavoritesProfileStore(tmp_path / "profiles") as store,
        TestClient(_ftp_app(store, create_session), base_url=ORIGIN) as client,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        original = store.create_profile("Home copy", FavoritesProfileCompatibility.SDS200, snapshot)
        _login(client)
        pending = pool.submit(_compare_ftp, client, original.summary.profile_id)
        try:
            assert entered.wait(2)
            assert _import_ftp(client, name="Competing copy").status_code == 503
        finally:
            release.set()
        response = pending.result(timeout=2)
        assert response.status_code == 200
        assert response.json()["exact_match"] is True
        assert session.closed.is_set()
        assert store.list_profiles() == (original.summary,)


def test_native_operator_imports_only_the_configured_ftp_source(tmp_path: Path) -> None:
    session = _ProfileFtpSession()
    calls: list[str] = []

    def create_session(configuration: FavoritesFtpReadConfiguration, password: str):
        assert configuration.host == "scanner.test"
        assert password == "fixture-secret"
        calls.append(configuration.favorites_directory)
        return session

    with (
        FavoritesProfileStore(tmp_path / "profiles") as store,
        TestClient(_ftp_app(store, create_session), base_url=ORIGIN) as client,
    ):
        assert client.get(_FTP_SOURCES_PATH).status_code == 401
        _login(client, display=True)
        assert client.get(_FTP_SOURCES_PATH).status_code == 403
        assert _import_ftp(client).status_code == 403
        _login(client)
        listed = client.get(_FTP_SOURCES_PATH)
        assert listed.headers["cache-control"] == "no-store"
        assert listed.json() == {
            "sources": [{"label": "house-sds200", "compatibility": "sds200"}],
        }
        assert client.get(f"{_FTP_SOURCES_PATH}?host=scanner.test").status_code == 422
        assert _import_ftp(client, label="other-source").status_code == 404
        assert _import_ftp(client, name=" invalid ").status_code == 422
        assert client.post(
            _FTP_IMPORT_PATH, headers=_CREATION_HEADERS,
            json={"source_label": "house-sds200", "name": "Valid", "host": "scanner.test"},
        ).status_code == 422
        assert client.post(
            _FTP_IMPORT_PATH, headers={**_CREATION_HEADERS, "Origin": "https://other.test"},
            json={"source_label": "house-sds200", "name": "Valid"},
        ).status_code == 403
        assert calls == []
        assert store.list_profiles() == ()
        response = _import_ftp(client)
        assert response.status_code == 201
        assert response.headers["cache-control"] == "no-store"
        assert session.observations == 2
        assert session.closed.is_set()
        assert calls == ["/private/favorites"]
        summary = response.json()
        assert summary["name"] == "Home copy"
        assert summary["compatibility"] == "sds200" and summary["revision"] == 1
        saved = store.get_profile(summary["profile_id"])
        assert saved.snapshot.catalog_bytes == session.files["f_list.cfg"]
        assert saved.snapshot.documents[0].content == session.files["f_000001.hpd"]


def test_ftp_profile_import_rechecks_operator_after_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _ProfileFtpSession()
    native_check = WebDashboardAuthentication.operator_session_active

    def operator_active(authentication: WebDashboardAuthentication, digest: bytes) -> bool:
        return native_check(authentication, digest) and not session.closed.is_set()

    monkeypatch.setattr(WebDashboardAuthentication, "operator_session_active", operator_active)
    with (
        FavoritesProfileStore(tmp_path / "profiles") as store,
        TestClient(_ftp_app(store, lambda _configuration, _password: session), base_url=ORIGIN)
        as client,
    ):
        _login(client)
        assert _import_ftp(client).status_code == 403
        assert session.observations == 2 and session.closed.is_set()
        assert store.list_profiles() == ()


def test_ftp_profile_import_redacts_transport_failure(tmp_path: Path) -> None:
    def failed_session(configuration: FavoritesFtpReadConfiguration, password: str):
        raise OSError(f"rejected {configuration.host} with credential {password}")

    with (
        FavoritesProfileStore(tmp_path / "profiles") as store,
        TestClient(_ftp_app(store, failed_session), base_url=ORIGIN) as client,
    ):
        _login(client)
        response = _import_ftp(client)
        assert response.status_code == 502
        assert response.json() == {"detail": "The Favorites FTP source could not be read."}
        assert store.list_profiles() == ()


@pytest.mark.parametrize("logout", [False, True], ids=["timeout", "logout"])
def test_ftp_read_cannot_save_after_timeout_or_logout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, logout: bool,
) -> None:
    started = threading.Event()
    release = threading.Event()
    session = _ProfileFtpSession()

    def create_session(configuration: FavoritesFtpReadConfiguration, password: str):
        started.set()
        assert release.wait(5)
        return session

    if not logout:
        monkeypatch.setattr(favorites_profile_preview_http, "_FTP_READ_TIMEOUT_SECONDS", 0.1)
    with (
        FavoritesProfileStore(tmp_path / "profiles") as store,
        TestClient(_ftp_app(store, create_session), base_url=ORIGIN) as client,
    ):
        _login(client)
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(_import_ftp, client)
            try:
                assert started.wait(2)
                if logout:
                    signed_out = client.post(
                        "/auth/logout", headers={"Origin": ORIGIN}, follow_redirects=False,
                    )
                    assert signed_out.status_code == 303
                assert pending.result(timeout=2).status_code == (401 if logout else 504)
                if not logout:
                    assert _import_ftp(client, name="Competing copy").status_code == 503
            finally:
                release.set()
            assert session.closed.wait(2)
        assert store.list_profiles() == ()


def test_opt_in_profile_draft_undo_review_save_and_reopen_in_another_session(
    profile_store: FavoritesProfileStore,
) -> None:
    app = create_web_dashboard_app(
        lambda: pytest.fail("Profile drafting must not open the daemon"),
        lan_authentication=_authentication(),
        favorites_profile_store=profile_store,
        favorites_profile_editing=True,
    )
    baseline = profile_store.get_profile(PROFILE_ID)
    with TestClient(app, base_url=ORIGIN) as first, TestClient(app, base_url=ORIGIN) as second:
        assert _open_draft(first).status_code == 401
        _login(first)
        _login(second)
        assert 'data-profile-editing="true"' in first.get("/favorites").text
        assert first.post(
            _DRAFT_PATH, json={"profile_id": PROFILE_ID, "profile_revision": 1},
            headers={"Origin": ORIGIN},
        ).status_code == 403
        opened = _open_draft(first)
        assert opened.status_code == 200
        initial = opened.json()
        assert initial["draft"]["source_revision"] == 1
        draft_url = f"{_DRAFT_PATH}/{initial['draft']['workspace_id']}"
        assert second.get(draft_url).status_code == 404
        assert _rename_channel(first, initial, name="bad\tname").status_code == 422
        changed = _rename_channel(first, initial)
        assert changed.status_code == 200
        changed_draft = changed.json()["draft"]
        assert changed_draft["dirty"] is True
        assert changed_draft["undo_count"] == 1
        resumed = _open_draft(first).json()["draft"]
        assert resumed["workspace_id"] == changed_draft["workspace_id"]
        assert resumed["revision"] == changed_draft["revision"]
        assert resumed["dirty"] is True
        stale = _rename_channel(first, initial)
        assert stale.status_code == 409
        assert stale.headers["X-SDSCTL-Favorites-Error"] == "draft-revision-conflict"
        assert _draft_post(
            first, changed_draft, "save", confirmation_token="x" * 43,
        ).status_code == 422
        reviewed = _draft_post(first, changed_draft, "review")
        assert reviewed.status_code == 200
        review = reviewed.json()["review"]
        rename, = review["renames"]
        assert (rename["before"], rename["after"], review["blocked"]) == (
            "Synthetic Channel", "Reviewed Channel", False,
        )
        assert review["changed_source_count"] == 1
        assert _draft_post(
            second, changed_draft, "save", confirmation_token=review["confirmation_token"],
        ).status_code == 404
        undone = _draft_post(first, changed_draft, "undo")
        assert undone.status_code == 200
        assert undone.json()["draft"]["dirty"] is False
        assert _draft_post(
            first, changed_draft, "save", confirmation_token=review["confirmation_token"],
        ).status_code == 409
        redone = _rename_channel(first, undone.json()).json()["draft"]
        assert _draft_post(
            first, redone, "save", confirmation_token=review["confirmation_token"],
        ).status_code == 422
        new_review = _draft_post(first, redone, "review").json()["review"]
        assert new_review["confirmation_token"] != review["confirmation_token"]
        assert profile_store.get_profile(PROFILE_ID) == baseline
        saved = _draft_post(
            first, redone, "save", confirmation_token=new_review["confirmation_token"],
        )
        assert saved.status_code == 200
        assert saved.json() == {"profile_id": PROFILE_ID, "revision": 2}
        assert first.get(draft_url).status_code == 404
        assert _draft_post(
            first, redone, "save", confirmation_token=new_review["confirmation_token"],
        ).status_code == 404
        opened_elsewhere = _open(second, revision=2).json()["preview"]
        reopened = second.get(
            f"{FAVORITES_PROFILE_PREVIEW_PATH}/{opened_elsewhere['workspace_id']}/revisions/0/nodes"
        )
        assert reopened.status_code == 200
        assert any(node["name"] == "Reviewed Channel" for node in reopened.json()["nodes"])
        for response in (opened, changed, reviewed, saved):
            assert response.headers["cache-control"] == "no-store"
            assert "f_000001.hpd" not in response.text
            assert str(profile_store.database) not in response.text

    current = profile_store.get_profile(PROFILE_ID)
    assert current.snapshot.catalog_bytes == baseline.snapshot.catalog_bytes
    assert current.snapshot.documents[0].content == baseline.snapshot.documents[0].content.replace(
        b"Synthetic Channel", b"Reviewed Channel", 1,
    )
    assert profile_store.get_profile(PROFILE_ID, revision=1) == baseline
    with FavoritesProfileStore(profile_store.database.parent) as reopened_store:
        assert reopened_store.get_profile(PROFILE_ID) == current
        assert reopened_store.get_profile(PROFILE_ID, revision=1) == baseline


def test_simultaneous_draft_saves_keep_the_winner_and_return_conflict(
    profile_store: FavoritesProfileStore,
) -> None:
    app = create_web_dashboard_app(
        lambda: None, lan_authentication=_authentication(),
        favorites_profile_store=profile_store, favorites_profile_editing=True,
    )
    with TestClient(app, base_url=ORIGIN) as first, TestClient(app, base_url=ORIGIN) as second:
        saves = []
        for index, client in enumerate((first, second)):
            _login(client)
            opened = _open_draft(client).json()
            changed = _rename_channel(client, opened, f"Candidate {index}").json()["draft"]
            token = _draft_post(client, changed, "review").json()["review"]["confirmation_token"]
            saves.append((client, changed, token))
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [
                pool.submit(_draft_post, client, draft, "save", confirmation_token=token)
                for client, draft, token in saves
            ]
            responses = [future.result(timeout=5) for future in futures]
        status_codes = [response.status_code for response in responses]
        assert sorted(status_codes) == [200, 409]
        assert "X-SDSCTL-Favorites-Error" not in responses[status_codes.index(409)].headers
        winner = status_codes.index(200)
        assert profile_store.get_profile(PROFILE_ID).summary.revision == 2
        assert f"Candidate {winner}".encode() in (
            profile_store.get_profile(PROFILE_ID).snapshot.documents[0].content
        )


def test_profile_drafts_require_opt_in_and_discard_on_logout(
    profile_store: FavoritesProfileStore,
) -> None:
    with pytest.raises(ValueError, match="native HTTPS"):
        create_web_dashboard_app(
            lambda: None, home_assistant_ingress=True,
            favorites_profile_store=profile_store, favorites_profile_editing=True,
        )
    for editing in (False, True):
        app = create_web_dashboard_app(
            lambda: None, lan_authentication=_authentication(),
            favorites_profile_store=profile_store, favorites_profile_editing=editing,
        )
        with TestClient(app, base_url=ORIGIN) as client:
            _login(client, display=True)
            assert _open_draft(client).status_code == 403
            _login(client)
            opened = _open_draft(client)
            if not editing:
                assert opened.status_code == 404
                continue
            assert opened.status_code == 200
            draft = opened.json()["draft"]
            logout = client.post("/auth/logout", headers={"Origin": ORIGIN}, follow_redirects=False)
            assert logout.status_code == 303
            _login(client)
            assert client.get(f"{_DRAFT_PATH}/{draft['workspace_id']}").status_code == 404
            assert profile_store.get_profile(PROFILE_ID).summary.revision == 1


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
        f"{FAVORITES_PROFILE_PREVIEW_PATH}/history": {"POST"},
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


def test_export_returns_only_the_exact_saved_favorites_files(
    profile_store: FavoritesProfileStore,
) -> None:
    original = profile_store.get_profile(PROFILE_ID)
    snapshot = original.snapshot
    document = snapshot.documents[0]
    changed = FavoritesStorageSnapshot(snapshot.catalog_bytes, (FavoritesStorageDocument(
        document.filename, document.content.replace(b"Synthetic Channel", b"Current Dispatch", 1),
    ),))
    current = profile_store.save_revision(
        PROFILE_ID, expected_revision=1, snapshot=changed,
        compatibility=FavoritesProfileCompatibility.SHARED,
    )
    app = create_web_dashboard_app(
        lambda: pytest.fail("Downloading a saved revision must not open the daemon"),
        lan_authentication=_authentication(),
        favorites_profile_store=profile_store,
        favorites_profile_editing=True,
    )
    body = {"profile_id": PROFILE_ID, "profile_revision": 1}
    with TestClient(app, base_url=ORIGIN) as client:
        assert client.post(_EXPORT_PATH, json=body, headers=_CREATION_HEADERS).status_code == 401
        _login(client, display=True)
        assert client.post(_EXPORT_PATH, json=body, headers=_CREATION_HEADERS).status_code == 403
        _login(client)
        headers = {**_CREATION_HEADERS, "Sec-Fetch-Site": "cross-site"}
        assert client.post(_EXPORT_PATH, json=body, headers=headers).status_code == 403
        assert client.post(
            f"{_EXPORT_PATH}?revision=2", json=body, headers=_CREATION_HEADERS,
        ).status_code == 422
        assert client.post(
            _EXPORT_PATH, json={**body, "profile_revision": 3}, headers=_CREATION_HEADERS,
        ).status_code == 404
        for revision, model, expected in ((1, "sds100", snapshot), (2, "shared", changed)):
            response = client.post(
                _EXPORT_PATH,
                json={**body, "profile_revision": revision},
                headers=_CREATION_HEADERS,
            )
            assert response.status_code == 200
            assert response.headers["cache-control"] == "no-store"
            assert response.headers["content-type"] == "application/zip"
            assert response.headers["cross-origin-resource-policy"] == "same-origin"
            assert response.headers["content-disposition"] == (
                f'attachment; filename="favorites-{model}-r{revision}.zip"'
            )
            with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                assert archive.namelist() == [
                    "favorites_lists/f_list.cfg",
                    *(f"favorites_lists/{item.filename}" for item in expected.documents),
                ]
                assert archive.read("favorites_lists/f_list.cfg") == expected.catalog_bytes
                for item in expected.documents:
                    assert archive.read(f"favorites_lists/{item.filename}") == item.content
    assert profile_store.get_profile(PROFILE_ID, revision=1) == original
    assert profile_store.get_profile(PROFILE_ID) == current


@pytest.mark.parametrize("filename", ["F_LIST.cfg", "CON.hpd", "File:Zone.hpd"])
def test_export_refuses_files_unsafe_to_extract(
    profile_store: FavoritesProfileStore, filename: str,
) -> None:
    original = profile_store.get_profile(PROFILE_ID)
    snapshot = FavoritesStorageSnapshot(
        original.snapshot.catalog_bytes,
        (*original.snapshot.documents, FavoritesStorageDocument(filename, b"")),
    )
    revision = profile_store.save_revision(PROFILE_ID, expected_revision=1, snapshot=snapshot)
    app = create_web_dashboard_app(
        lambda: None, lan_authentication=_authentication(),
        favorites_profile_store=profile_store, favorites_profile_editing=True,
    )
    body = {"profile_id": PROFILE_ID, "profile_revision": 2}
    with TestClient(app, base_url=ORIGIN) as client:
        _login(client)
        response = client.post(_EXPORT_PATH, json=body, headers=_CREATION_HEADERS)
    assert response.status_code == 422
    assert filename not in response.text
    assert profile_store.get_profile(PROFILE_ID) == revision


def _transfer_app(
    store: FavoritesProfileStore,
    *,
    editing: bool = True,
    authentication: WebDashboardAuthentication | None = None,
) -> FastAPI:
    return create_web_dashboard_app(
        lambda: pytest.fail("Favorites transfer must not open the daemon"),
        lan_authentication=authentication if authentication is not None else _authentication(),
        favorites_profile_store=store,
        favorites_profile_editing=editing,
    )


def _rename_transfer_channel(snapshot: FavoritesStorageSnapshot) -> FavoritesStorageSnapshot:
    document, = snapshot.documents
    return replace(snapshot, documents=(replace(
        document, content=document.content.replace(b"Synthetic Channel", b"Transfer Name", 1),
    ),))


def test_transfer_download_requires_native_operator_and_round_trips(
    profile_store: FavoritesProfileStore,
) -> None:
    baseline = profile_store.get_profile(PROFILE_ID)
    intended = profile_store.save_revision(
        PROFILE_ID, expected_revision=1, snapshot=_rename_transfer_channel(baseline.snapshot),
    )
    with TestClient(_transfer_app(profile_store), base_url=ORIGIN) as client:
        assert client.post(
            _TRANSFER_EXPORT_PATH, json=_TRANSFER_BODY, headers=_CREATION_HEADERS,
        ).status_code == 401
        _login(client, display=True)
        assert client.post(
            _TRANSFER_EXPORT_PATH, json=_TRANSFER_BODY, headers=_CREATION_HEADERS,
        ).status_code == 403
        _login(client)
        response = client.post(
            _TRANSFER_EXPORT_PATH, json=_TRANSFER_BODY, headers=_CREATION_HEADERS,
        )

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["cross-origin-resource-policy"] == "same-origin"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-disposition"] == (
        'attachment; filename="favorites-sds100-r1-to-r2.zip"'
    )
    digest = hashlib.sha256(response.content).hexdigest()
    assert response.headers["x-sdsctl-favorites-transfer-sha256"] == digest
    assert response.content == build_favorites_usb_transfer(baseline, intended)
    assert preview_favorites_usb_transfer(
        response.content, baseline.snapshot, compatibility=FavoritesProfileCompatibility.SDS100,
    ) == FavoritesUsbTransferPreview(
        PROFILE_ID, 1, 2, digest, "f_000001.hpd", 5, "Synthetic Channel", "Transfer Name",
    )
    assert profile_store.get_profile(PROFILE_ID, revision=1) == baseline
    assert profile_store.get_profile(PROFILE_ID) == intended


def test_transfer_download_is_absent_from_preview_only_and_ingress(
    profile_store: FavoritesProfileStore,
) -> None:
    with TestClient(_transfer_app(profile_store, editing=False), base_url=ORIGIN) as client:
        _login(client)
        assert client.post(
            _TRANSFER_EXPORT_PATH, json=_TRANSFER_BODY, headers=_CREATION_HEADERS,
        ).status_code == 404

    app = create_web_dashboard_app(
        lambda: pytest.fail("Ingress cannot export a Favorites transfer"),
        favorites_profile_store=profile_store,
        home_assistant_ingress=True,
    )
    with TestClient(
        app, base_url=ORIGIN, client=(WEB_DASHBOARD_HOME_ASSISTANT_INGRESS_CLIENT, 50000),
    ) as client:
        assert client.post(
            _TRANSFER_EXPORT_PATH, json=_TRANSFER_BODY, headers=_CREATION_HEADERS,
        ).status_code == 404


def test_transfer_download_uses_existing_browser_request_admission(
    profile_store: FavoritesProfileStore,
) -> None:
    with TestClient(_transfer_app(profile_store), base_url=ORIGIN) as client:
        _login(client)
        for overrides in (
            {"Origin": "https://other.test"},
            {"Sec-Fetch-Site": "same-site"},
            {"X-SDSCTL-Favorites-Preview": "0"},
            {"Content-Type": "text/plain"},
        ):
            assert client.post(
                _TRANSFER_EXPORT_PATH,
                json=_TRANSFER_BODY,
                headers={**_CREATION_HEADERS, **overrides},
            ).status_code == 403
        assert client.post(
            _TRANSFER_EXPORT_PATH + "?revision=2", json=_TRANSFER_BODY, headers=_CREATION_HEADERS,
        ).status_code == 422
        assert client.post(
            _TRANSFER_EXPORT_PATH,
            content=(
                b'{"profile_id":"profile_identifier_000001","baseline_revision":1,'
                b'"intended_revision":2,"intended_revision":3}'
            ),
            headers=_CREATION_HEADERS,
        ).status_code == 422
        assert client.post(
            _TRANSFER_EXPORT_PATH, content=b" " * 1025, headers=_CREATION_HEADERS,
        ).status_code == 422


@pytest.mark.parametrize(("overrides", "status"), [
    ({"baseline_revision": True}, 422),
    ({"baseline_revision": 0}, 422),
    ({"intended_revision": "2"}, 422),
    ({"intended_revision": 3}, 422),
    ({"intended_profile_id": "profile_identifier_000002"}, 422),
    ({"profile_id": "profile_identifier_000002"}, 404),
    ({}, 409),
])
def test_transfer_download_refuses_invalid_unknown_and_stale_requests(
    profile_store: FavoritesProfileStore, overrides: dict[str, object], status: int,
) -> None:
    with TestClient(_transfer_app(profile_store), base_url=ORIGIN) as client:
        _login(client)
        response = client.post(
            _TRANSFER_EXPORT_PATH, json={**_TRANSFER_BODY, **overrides}, headers=_CREATION_HEADERS,
        )
    assert response.status_code == status
    assert "content-disposition" not in response.headers
    assert "x-sdsctl-favorites-transfer-sha256" not in response.headers
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("model", (
    FavoritesProfileCompatibility.SDS200,
    FavoritesProfileCompatibility.SHARED,
    FavoritesProfileCompatibility.SDS100,
))
def test_transfer_download_bounds_allowed_saved_edits(
    profile_store: FavoritesProfileStore, model: FavoritesProfileCompatibility,
) -> None:
    intended = _rename_transfer_channel(profile_store.get_profile(PROFILE_ID).snapshot)
    if model is FavoritesProfileCompatibility.SDS100:
        document, = intended.documents
        intended = replace(intended, documents=(replace(
            document, content=document.content.replace(b"155000000", b"155001000", 1),
        ),))
    profile_store.save_revision(
        PROFILE_ID, expected_revision=1, snapshot=intended, compatibility=model,
    )
    with TestClient(_transfer_app(profile_store), base_url=ORIGIN) as client:
        _login(client)
        response = client.post(
            _TRANSFER_EXPORT_PATH, json=_TRANSFER_BODY, headers=_CREATION_HEADERS,
        )
    assert response.status_code == 422
    assert "content-disposition" not in response.headers
    assert "x-sdsctl-favorites-transfer-sha256" not in response.headers


def test_transfer_download_rechecks_current_revision_after_build(
    profile_store: FavoritesProfileStore, monkeypatch: pytest.MonkeyPatch,
) -> None:
    baseline = profile_store.get_profile(PROFILE_ID)
    intended = profile_store.save_revision(
        PROFILE_ID, expected_revision=1, snapshot=_rename_transfer_channel(baseline.snapshot),
    )
    monkeypatch.setattr(profile_store, "_clock", lambda: 300)

    def build_and_save(older: FavoritesProfileRevision, newer: FavoritesProfileRevision) -> bytes:
        archive = build_favorites_usb_transfer(older, newer)
        profile_store.save_revision(
            PROFILE_ID, expected_revision=2, snapshot=newer.snapshot, name="Newer profile",
        )
        return archive

    monkeypatch.setattr(
        favorites_profile_preview_http, "build_favorites_usb_transfer", build_and_save,
    )
    with TestClient(_transfer_app(profile_store), base_url=ORIGIN) as client:
        _login(client)
        response = client.post(
            _TRANSFER_EXPORT_PATH, json=_TRANSFER_BODY, headers=_CREATION_HEADERS,
        )

    assert response.status_code == 409
    assert "content-disposition" not in response.headers
    assert "x-sdsctl-favorites-transfer-sha256" not in response.headers
    assert profile_store.get_profile(PROFILE_ID, revision=2) == intended
    assert profile_store.get_profile_summary(PROFILE_ID).revision == 3


def test_transfer_download_rechecks_operator_after_build(
    profile_store: FavoritesProfileStore, monkeypatch: pytest.MonkeyPatch,
) -> None:
    profile_store.save_revision(
        PROFILE_ID, expected_revision=1,
        snapshot=_rename_transfer_channel(profile_store.get_profile(PROFILE_ID).snapshot),
    )
    finished = threading.Event()
    native_check = WebDashboardAuthentication.operator_session_active

    def build(older: FavoritesProfileRevision, newer: FavoritesProfileRevision) -> bytes:
        archive = build_favorites_usb_transfer(older, newer)
        finished.set()
        return archive

    def operator_active(authentication: WebDashboardAuthentication, digest: bytes) -> bool:
        return native_check(authentication, digest) and not finished.is_set()

    monkeypatch.setattr(favorites_profile_preview_http, "build_favorites_usb_transfer", build)
    monkeypatch.setattr(WebDashboardAuthentication, "operator_session_active", operator_active)
    with TestClient(_transfer_app(profile_store), base_url=ORIGIN) as client:
        _login(client)
        response = client.post(
            _TRANSFER_EXPORT_PATH, json=_TRANSFER_BODY, headers=_CREATION_HEADERS,
        )
    assert finished.is_set()
    assert response.status_code == 403
    assert "content-disposition" not in response.headers
    assert "x-sdsctl-favorites-transfer-sha256" not in response.headers


async def _native_transfer_request(
    app: FastAPI,
    token: str,
    *,
    path: str = _TRANSFER_EXPORT_PATH,
    method: str = "POST",
    payload: dict[str, object] | None = None,
    send_gate: Send | None = None,
    disconnect: asyncio.Event | None = None,
) -> list[Message]:
    headers = {
        **_CREATION_HEADERS,
        "Host": "scanner.example:8443",
        "Cookie": f"{WEB_DASHBOARD_AUTH_COOKIE}={token}",
    }
    scope: Scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "scheme": "https",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": b"",
        "method": method,
        "headers": [(name.lower().encode(), value.encode()) for name, value in headers.items()],
        "client": ("127.0.0.1", 50000),
        "server": ("scanner.example", 8443),
    }
    body_pending = True
    disconnect = disconnect if disconnect is not None else asyncio.Event()
    messages: list[Message] = []
    if payload is None and path == _TRANSFER_EXPORT_PATH:
        payload = _TRANSFER_BODY
    body = b"" if payload is None else json.dumps(payload).encode()

    async def receive() -> Message:
        nonlocal body_pending
        if body_pending:
            body_pending = False
            return {"type": "http.request", "body": body, "more_body": False}
        await disconnect.wait()
        return {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        if send_gate is not None:
            await send_gate(message)
        messages.append(message)

    await app(scope, receive, send)
    return messages


def test_transfer_download_owns_worker_slots_until_revoked_builds_finish(
    profile_store: FavoritesProfileStore, monkeypatch: pytest.MonkeyPatch,
) -> None:
    profile_store.save_revision(
        PROFILE_ID, expected_revision=1,
        snapshot=_rename_transfer_channel(profile_store.get_profile(PROFILE_ID).snapshot),
    )
    release = threading.Event()

    async def exercise() -> None:
        loop = asyncio.get_running_loop()
        started: asyncio.Queue[None] = asyncio.Queue()

        def gated_build(older: FavoritesProfileRevision, newer: FavoritesProfileRevision) -> bytes:
            if not release.is_set():
                loop.call_soon_threadsafe(started.put_nowait, None)
                assert release.wait(8), "test did not release a synthetic worker"
                raise FavoritesUsbTransferError("Synthetic unfinished transfer.")
            return build_favorites_usb_transfer(older, newer)

        monkeypatch.setattr(
            favorites_profile_preview_http, "build_favorites_usb_transfer", gated_build,
        )
        authentication = _authentication()
        app = _transfer_app(profile_store, authentication=authentication)
        revoked, healthy = authentication.issue_session(), authentication.issue_session()
        requests = [
            asyncio.create_task(_native_transfer_request(app, revoked))
            for _ in range(2)
        ]
        try:
            async with asyncio.timeout(5):
                await started.get()
                await started.get()
                logout = await _native_transfer_request(app, revoked, path="/auth/logout")
                assert logout[0]["status"] == 303
                for messages in await asyncio.gather(*requests):
                    assert messages[0]["status"] == 401
                    assert b"content-disposition" not in dict(messages[0]["headers"])
                busy = await _native_transfer_request(app, healthy)
                assert busy[0]["status"] == 503
                shared_busy = await _native_transfer_request(
                    app, healthy, path=_EXPORT_PATH,
                    payload={"profile_id": PROFILE_ID, "profile_revision": 2},
                )
                assert shared_busy[0]["status"] == 503
                assert started.empty()
                release.set()
                resumed = await _native_transfer_request(app, healthy)
                assert resumed[0]["status"] == 200
        finally:
            release.set()
            for request in requests:
                if not request.done():
                    request.cancel()
            await asyncio.gather(*requests, return_exceptions=True)
            authentication.close()

    asyncio.run(exercise())


@pytest.mark.parametrize("end", ["logout", "expiry", "disconnect"])
def test_transfer_download_bounds_pending_delivery(
    profile_store: FavoritesProfileStore, monkeypatch: pytest.MonkeyPatch, end: str,
) -> None:
    baseline = profile_store.get_profile(PROFILE_ID)
    intended = profile_store.save_revision(
        PROFILE_ID, expected_revision=1, snapshot=_rename_transfer_channel(baseline.snapshot),
    )
    archive = build_favorites_usb_transfer(baseline, intended)
    monkeypatch.setattr(favorites_profile_preview_http, "_TRANSFER_EXPORT_SLOTS", 1)
    monkeypatch.setattr(favorites_profile_preview_http, "_TRANSFER_CHUNK_BYTES", 64)

    async def exercise() -> None:
        clock = 100
        authentication = WebDashboardAuthentication(
            OPERATOR_PASSWORD, ORIGIN, idle_seconds=20, absolute_seconds=30, clock=lambda: clock,
        )
        app = _transfer_app(profile_store, authentication=authentication)
        token = authentication.issue_session()
        disconnect, stalled = asyncio.Event(), asyncio.Event()
        sent_first_chunk = False

        async def send_gate(message: Message) -> None:
            nonlocal sent_first_chunk
            if message["type"] == "http.response.body" and message.get("body"):
                assert len(message["body"]) <= 64
                if sent_first_chunk:
                    stalled.set()
                    await asyncio.Future()
                sent_first_chunk = True

        request = asyncio.create_task(
            _native_transfer_request(app, token, send_gate=send_gate, disconnect=disconnect),
        )
        try:
            async with asyncio.timeout(5):
                await stalled.wait()
                busy = await _native_transfer_request(app, authentication.issue_session())
                assert busy[0]["status"] == 503
                if end == "logout":
                    logout = await _native_transfer_request(app, token, path="/auth/logout")
                    assert logout[0]["status"] == 303
                elif end == "expiry":
                    clock += 31
                    expired = await _native_transfer_request(
                        app, token, path="/auth/session", method="GET",
                    )
                    assert expired[0]["status"] == 401
                else:
                    disconnect.set()
                messages = await request
                assert messages[0]["status"] == 200
                headers = dict(messages[0]["headers"])
                assert b"content-length" not in headers
                digest = headers[b"x-sdsctl-favorites-transfer-sha256"].decode()
                received = b"".join(message.get("body", b"") for message in messages[1:])
                assert received == archive[:64]
                assert hashlib.sha256(received).hexdigest() != digest
                if end != "disconnect":
                    assert messages[-1]["more_body"] is False
                resumed = await _native_transfer_request(app, authentication.issue_session())
                assert resumed[0]["status"] == 200
        finally:
            if not request.done():
                request.cancel()
            await asyncio.gather(request, return_exceptions=True)
            authentication.close()

    asyncio.run(exercise())


def test_browser_import_creates_one_exact_profile_from_offline_files(tmp_path: Path) -> None:
    catalog = (_FIXTURE_ROOT / "synthetic-f_list.cfg").read_bytes()
    document = (_FIXTURE_ROOT / "synthetic-favorites.hpd").read_bytes()
    files = [
        {"filename": name, "content": base64.b64encode(content).decode("ascii")}
        for name, content in (("f_000001.hpd", document), ("f_list.cfg", catalog))
    ]
    body = {"name": "Portable sample", "compatibility": "sds100", "files": files}
    with FavoritesProfileStore(tmp_path / "profiles") as store:
        app = create_web_dashboard_app(
            lambda: pytest.fail("Importing a Favorites copy must not open the daemon"),
            lan_authentication=_authentication(),
            favorites_profile_store=store,
            favorites_profile_editing=True,
        )
        with TestClient(app, base_url=ORIGIN) as client:
            assert client.post(
                _IMPORT_PATH, json=body, headers=_CREATION_HEADERS,
            ).status_code == 401
            _login(client, display=True)
            assert client.post(
                _IMPORT_PATH, json=body, headers=_CREATION_HEADERS,
            ).status_code == 403
            _login(client)
            assert client.post(
                _IMPORT_PATH, json=body, headers={"Origin": ORIGIN},
            ).status_code == 403
            for invalid in (
                {**body, "compatibility": "any"},
                {**body, "files": [files[1]]},
                {**body, "files": [*files, files[0]]},
                {**body, "files": [{**files[0], "content": "bad/base64!"}, files[1]]},
                {**body, "files": [{**files[0], "filename": "../f_000001.hpd"}, files[1]]},
            ):
                assert client.post(
                    _IMPORT_PATH, json=invalid, headers=_CREATION_HEADERS,
                ).status_code == 422
            assert not store.list_profiles()
            response = client.post(_IMPORT_PATH, json=body, headers=_CREATION_HEADERS)
            assert response.status_code == 201
            assert response.headers["cache-control"] == "no-store"
            assert "f_000001.hpd" not in response.text
            assert str(store.database) not in response.text
            saved = response.json()
            assert (saved["name"], saved["compatibility"], saved["revision"]) == (
                "Portable sample", "sds100", 1,
            )
            assert client.post(
                _IMPORT_PATH,
                json={**body, "name": "PORTABLE SAMPLE"},
                headers=_CREATION_HEADERS,
            ).status_code == 422
        assert len(store.list_profiles()) == 1
        assert store.get_profile(saved["profile_id"]).snapshot == FavoritesStorageSnapshot(
            catalog, (FavoritesStorageDocument("f_000001.hpd", document),),
        )


def test_copied_folder_import_disconnect_reports_cancel_and_preserves_profiles(
    profile_store: FavoritesProfileStore,
) -> None:
    original = profile_store.get_profile(PROFILE_ID)
    original_profiles = profile_store.list_profiles()
    files = [
        {"filename": name, "content": base64.b64encode(data).decode("ascii")}
        for name, data in (
            ("f_list.cfg", original.snapshot.catalog_bytes),
            ("f_000001.hpd", original.snapshot.documents[0].content),
        )
    ]
    request = {"name": "Abandoned copy", "compatibility": "sds200", "files": files}
    body = json.dumps(request).encode()
    app = create_web_dashboard_app(
        lambda: pytest.fail("Importing a Favorites copy must not open the daemon"),
        lan_authentication=_authentication(),
        favorites_profile_store=profile_store,
        favorites_profile_editing=True,
    )
    with TestClient(app, base_url=ORIGIN) as client:
        _login(client)
        cookie = client.cookies[WEB_DASHBOARD_AUTH_COOKIE]
        headers = [
            (name.lower().encode(), value.encode()) for name, value in _CREATION_HEADERS.items()
        ]
        headers.extend([
            (b"host", b"scanner.example:8443"),
            (b"cookie", f"{WEB_DASHBOARD_AUTH_COOKIE}={cookie}".encode()),
        ])
        scope: Scope = {
            "type": "http", "http_version": "1.1", "method": "POST", "scheme": "https",
            "path": _IMPORT_PATH, "raw_path": _IMPORT_PATH.encode(), "root_path": "",
            "query_string": b"", "headers": headers, "client": ("testclient", 50000),
            "server": ("scanner.example", 8443),
        }
        received: list[Message] = [
            {"type": "http.request", "body": body[:-10], "more_body": True},
            {"type": "http.disconnect"},
        ]
        sent: list[Message] = []

        async def next_message() -> Message:
            return received.pop(0)

        async def capture(message: Message) -> None:
            sent.append(message)

        asyncio.run(app(scope, next_message, capture))

    assert not received
    assert sent[0]["type"] == "http.response.start"
    assert sent[0]["status"] == 499
    assert (b"cache-control", b"no-store") in sent[0]["headers"]
    response = json.loads(sent[-1]["body"])
    assert response == {"detail": "Favorites copied-folder import was canceled."}
    assert profile_store.list_profiles() == original_profiles
    assert profile_store.get_profile(PROFILE_ID) == original


def test_draft_batches_renames_undoes_the_last_and_saves_one_revision(
    profile_store: FavoritesProfileStore,
) -> None:
    original = profile_store.get_profile(PROFILE_ID)
    app = create_web_dashboard_app(
        lambda: pytest.fail("Draft edits must not open the daemon"),
        lan_authentication=_authentication(),
        favorites_profile_store=profile_store,
        favorites_profile_editing=True,
    )
    with TestClient(app, base_url=ORIGIN) as client:
        _login(client)
        first = _rename_channel(client, _open_draft(client).json()).json()
        one_review = _draft_post(client, first["draft"], "review").json()["review"]
        department = next(node for node in first["nodes"] if node["name"] == "Synthetic Department")
        second = _draft_post(
            client, first["draft"], "rename", node_id=department["node_id"], name="Dispatch",
        ).json()
        assert second["draft"]["undo_count"] == 2
        assert _draft_post(
            client, second["draft"], "save", confirmation_token=one_review["confirmation_token"],
        ).status_code == 422
        undone = _draft_post(client, second["draft"], "undo").json()
        assert undone["draft"]["undo_count"] == 1
        undo_review = _draft_post(client, undone["draft"], "review").json()["review"]
        assert undo_review["renames"] == one_review["renames"]
        department = next(
            node for node in undone["nodes"] if node["name"] == "Synthetic Department"
        )
        redone = _draft_post(
            client, undone["draft"], "rename", node_id=department["node_id"], name="Dispatch",
        ).json()["draft"]
        reviewed = _draft_post(client, redone, "review").json()["review"]
        assert reviewed["renames"] == [
            one_review["renames"][0],
            {
                "kind": "conventional_department",
                "parents": ["Synthetic Favorites", "Synthetic Conventional"],
                "before": "Synthetic Department",
                "after": "Dispatch",
            },
        ]
        assert reviewed["renames"][0]["parents"][-1] == "Synthetic Department"
        saved = _draft_post(
            client, redone, "save", confirmation_token=reviewed["confirmation_token"],
        )
        assert saved.status_code == 200
        assert saved.json()["revision"] == 2
    latest = profile_store.get_profile(PROFILE_ID).snapshot
    assert latest.catalog_bytes == original.snapshot.catalog_bytes
    assert latest.documents[0].content == original.snapshot.documents[0].content.replace(
        b"Synthetic Channel", b"Reviewed Channel", 1,
    ).replace(b"Synthetic Department", b"Dispatch", 1)
    assert profile_store.get_profile(PROFILE_ID, revision=1) == original


@pytest.mark.parametrize(
    ("channel", "group", "kind"),
    [
        ("Synthetic Channel", "Synthetic Department", "conventional_channel"),
        ("Synthetic Dispatch", "Synthetic Talkgroups", "trunk_channel"),
    ],
)
def test_draft_reviews_channel_copy_removal_and_preserves_original_revision(
    profile_store: FavoritesProfileStore, channel: str, group: str, kind: str,
) -> None:
    original = profile_store.get_profile(PROFILE_ID)
    app = create_web_dashboard_app(
        lambda: pytest.fail("Draft edits must not open the daemon"),
        lan_authentication=_authentication(),
        favorites_profile_store=profile_store,
        favorites_profile_editing=True,
    )

    def node_id(payload: dict, name: str) -> str:
        return next(node["node_id"] for node in payload["nodes"] if node["name"] == name)

    copy = "Copied Dispatch"
    with TestClient(app, base_url=ORIGIN) as client:
        _login(client)
        initial = _open_draft(client).json()
        source_id = node_id(initial, channel)
        assert _draft_post(
            client, initial["draft"], "delete", node_id=node_id(initial, group),
        ).status_code == 422
        assert _draft_post(
            client, initial["draft"], "duplicate", node_id=source_id, name=" ",
        ).status_code == 422
        duplicated = _draft_post(
            client, initial["draft"], "duplicate", node_id=source_id, name=copy,
        ).json()
        assert node_id(duplicated, copy)
        assert _draft_post(
            client, initial["draft"], "delete", node_id=source_id,
        ).status_code == 409
        first_review = _draft_post(client, duplicated["draft"], "review").json()["review"]
        copied = first_review["edits"][0]
        assert copied == {
            "operation": "duplicate", "kind": kind, "parents": copied["parents"],
            "before": channel, "after": copy,
        }
        assert copied["parents"][-1] == group

        def remove_channel(payload: dict) -> dict:
            response = _draft_post(
                client, payload["draft"], "delete", node_id=node_id(payload, channel),
            )
            assert response.status_code == 200
            updated = response.json()
            assert channel not in {node["name"] for node in updated["nodes"]}
            assert node_id(updated, copy)
            return updated

        removed = remove_channel(duplicated)
        assert _draft_post(
            client, removed["draft"], "save", confirmation_token=first_review["confirmation_token"],
        ).status_code == 422
        undone = _draft_post(client, removed["draft"], "undo").json()
        assert node_id(undone, channel)
        assert node_id(undone, copy)
        removed = remove_channel(undone)
        reviewed = _draft_post(client, removed["draft"], "review").json()["review"]
        assert reviewed["edits"] == [copied, {
            **copied, "operation": "delete", "after": None,
        }]
        assert reviewed["renames"] == []
        assert profile_store.get_profile(PROFILE_ID) == original
        saved = _draft_post(
            client, removed["draft"], "save", confirmation_token=reviewed["confirmation_token"],
        )
        assert saved.status_code == 200
        assert saved.json() == {"profile_id": PROFILE_ID, "revision": 2}

    latest = profile_store.get_profile(PROFILE_ID).snapshot
    assert latest.catalog_bytes == original.snapshot.catalog_bytes
    assert latest.documents[0].content == original.snapshot.documents[0].content.replace(
        channel.encode(), copy.encode(), 1,
    )
    assert profile_store.get_profile(PROFILE_ID, revision=1) == original


def test_draft_tuning_edits_preserve_other_fields_and_historical_bytes(
    profile_store: FavoritesProfileStore,
) -> None:
    original = profile_store.get_profile(PROFILE_ID)
    app = create_web_dashboard_app(
        lambda: pytest.fail("Draft tuning edits must not open the daemon"),
        lan_authentication=_authentication(),
        favorites_profile_store=profile_store,
        favorites_profile_editing=True,
    )
    frequency_name = "Synthetic Channel"
    talkgroup_name = "Synthetic Dispatch"
    extended_name = "Synthetic Talkgroup"

    def node(payload: dict, name: str) -> dict:
        return next(item for item in payload["nodes"] if item["name"] == name)

    def tune(owner: TestClient, payload: dict, name: str, value: object):
        return _draft_post(
            owner, payload["draft"], "channel-value", node_id=node(payload, name)["node_id"],
            value=value,
        )

    with (
        TestClient(app, base_url=ORIGIN) as client,
        TestClient(app, base_url=ORIGIN) as other,
    ):
        _login(client)
        _login(other, display=True)
        initial = _open_draft(client).json()
        assert node(initial, frequency_name)["channel_value"] == "155"
        assert node(initial, talkgroup_name)["channel_value"] == "1000"
        assert "channel_value" not in node(initial, extended_name)
        assert tune(other, initial, frequency_name, "155.125").status_code == 403
        assert tune(client, initial, extended_name, "1001").status_code == 422
        assert tune(client, initial, "Synthetic Department", "1001").status_code == 422
        for invalid in ("155.000000", "0", "155.0000001", "1e2", "155,125", "155\t125", 155):
            assert tune(client, initial, frequency_name, invalid).status_code == 422
        for invalid in ("1000", "0x3e9", "1001.5", "2147483648", "001001"):
            assert tune(client, initial, talkgroup_name, invalid).status_code == 422

        frequency = tune(client, initial, frequency_name, "155.000001").json()
        assert frequency["draft"]["revision"] == 1
        assert node(frequency, frequency_name)["channel_value"] == "155.000001"
        reviewed_frequency = _draft_post(client, frequency["draft"], "review").json()["review"]
        assert tune(client, initial, talkgroup_name, "1001").status_code == 409

        both = tune(client, frequency, talkgroup_name, "1001").json()
        assert node(both, talkgroup_name)["channel_value"] == "1001"
        assert _draft_post(
            client, both["draft"], "save",
            confirmation_token=reviewed_frequency["confirmation_token"],
        ).status_code == 422
        undone = _draft_post(client, both["draft"], "undo").json()
        assert node(undone, frequency_name)["channel_value"] == "155.000001"
        assert node(undone, talkgroup_name)["channel_value"] == "1000"

        both = tune(client, undone, talkgroup_name, "1002").json()
        reviewed = _draft_post(client, both["draft"], "review").json()["review"]
        assert reviewed["renames"] == []
        assert reviewed["edits"] == [
            {
                "operation": "channel-value",
                "kind": "conventional_channel",
                "parents": [
                    "Synthetic Favorites", "Synthetic Conventional", "Synthetic Department",
                ],
                "entry": frequency_name,
                "before": "155",
                "after": "155.000001",
            },
            {
                "operation": "channel-value",
                "kind": "trunk_channel",
                "parents": ["Synthetic Favorites", "Synthetic P25", "Synthetic Talkgroups"],
                "entry": talkgroup_name,
                "before": "1000",
                "after": "1002",
            },
        ]
        assert profile_store.get_profile(PROFILE_ID) == original
        saved = _draft_post(
            client, both["draft"], "save", confirmation_token=reviewed["confirmation_token"],
        )
        assert saved.status_code == 200
        assert saved.json() == {"profile_id": PROFILE_ID, "revision": 2}

    revised = profile_store.get_profile(PROFILE_ID).snapshot
    assert revised.catalog_bytes == original.snapshot.catalog_bytes
    assert revised.documents[0].content == original.snapshot.documents[0].content.replace(
        b"\t155000000\t", b"\t155000001\t", 1,
    ).replace(b"\t1000\tDIGITAL", b"\t1002\tDIGITAL", 1)
    assert profile_store.get_profile(PROFILE_ID, revision=1) == original


@pytest.mark.parametrize(
    ("group_kind", "channel_kind", "department"),
    [
        (b"C-Group", b"C-Freq", "Synthetic Department"),
        (b"T-Group", b"TGID", "Synthetic Talkgroups"),
    ],
)
def test_draft_reviews_channel_settings_in_same_named_departments(
    tmp_path: Path, group_kind: bytes, channel_kind: bytes, department: str,
) -> None:
    catalog = (_FIXTURE_ROOT / "synthetic-f_list.cfg").read_bytes()
    hpd = (_FIXTURE_ROOT / "synthetic-favorites.hpd").read_bytes()
    lines = hpd.splitlines(keepends=True)
    group = next(line for line in lines if line.startswith(group_kind + b"\t"))
    channel, *extra = (line for line in lines if line.startswith(channel_kind + b"\t"))
    baseline = hpd.replace(group + channel + b"".join(extra), (group + channel) * 2, 1)
    fields = channel.split(b"\t")
    assert fields[4] == b"Off"
    fields[4] = b"On"
    intended = baseline.replace(group + channel, group + b"\t".join(fields))
    snapshot = FavoritesStorageSnapshot(
        catalog, (FavoritesStorageDocument("f_000001.hpd", baseline),),
    )
    with FavoritesProfileStore(tmp_path / "profiles", token_factory=lambda: PROFILE_ID) as store:
        store.create_profile("Portable", FavoritesProfileCompatibility.SDS100, snapshot)
        app = create_web_dashboard_app(
            lambda: pytest.fail("Draft settings must not open the daemon"),
            lan_authentication=_authentication(), favorites_profile_store=store,
            favorites_profile_editing=True,
        )
        with TestClient(app, base_url=ORIGIN) as client:
            _login(client)
            state = _open_draft(client).json()
            for position in range(2):
                siblings = [node for node in state["nodes"] if node["name"] == department]
                assert len(siblings) == 2 and siblings[0]["node_id"] != siblings[1]["node_id"]
                assert siblings[0]["parent_node_id"] == siblings[1]["parent_node_id"]
                (child,) = (
                    node for node in state["nodes"]
                    if node["parent_node_id"] == siblings[position]["node_id"]
                )
                assert child["channel_avoid"] == "Off"
                changed = _draft_post(
                    client, state["draft"], "channel-avoid", node_id=child["node_id"], value="On",
                )
                assert changed.status_code == 200
                state = changed.json()
                if position == 0:
                    first_review = _draft_post(client, state["draft"], "review").json()["review"]
            reviewed = _draft_post(client, state["draft"], "review").json()["review"]
            left, right = reviewed["edits"]
            assert not reviewed["blocked"]
            assert left["parents"][-1] == right["parents"][-1] == department
            assert left["department_occurrence"] == [1, 2]
            assert right == {**left, "department_occurrence": [2, 2]}
            assert _draft_post(
                client, state["draft"], "save",
                confirmation_token=first_review["confirmation_token"],
            ).status_code == 422
            assert store.get_profile(PROFILE_ID).snapshot == snapshot
            assert _draft_post(
                client, state["draft"], "save", confirmation_token=reviewed["confirmation_token"],
            ).json() == {"profile_id": PROFILE_ID, "revision": 2}
    with FavoritesProfileStore(tmp_path / "profiles") as store:
        assert store.get_profile(PROFILE_ID, revision=1).snapshot == snapshot
        latest = store.get_profile(PROFILE_ID).snapshot
        assert latest.catalog_bytes == catalog
        assert latest.documents[0].content == intended


@pytest.mark.parametrize(
    ("system", "department", "channel", "record", "value", "raw_value"),
    [
        (
            "Synthetic Conventional", "Synthetic Department", "Synthetic Channel",
            b"C-Freq", "154.625", b"154625000",
        ),
        (
            "Synthetic P25", "Synthetic Talkgroups", "Synthetic Dispatch",
            b"TGID", "65534", b"65534",
        ),
    ],
)
@pytest.mark.parametrize("operation", ["channel-avoid", "create-channel"])
def test_draft_review_identifies_same_named_sibling_systems(
    tmp_path: Path, system: str, department: str, channel: str,
    record: bytes, value: str, raw_value: bytes, operation: str,
) -> None:
    catalog = (_FIXTURE_ROOT / "synthetic-f_list.cfg").read_bytes()
    hpd = (_FIXTURE_ROOT / "synthetic-favorites.hpd").read_bytes()
    if record == b"TGID":
        # Template-free P25 creation needs a department with documented record shapes.
        hpd = b"".join(
            line for line in hpd.splitlines(keepends=True)
            if not line.startswith(b"TGID\t\t\tSynthetic Talkgroup\tExtension\t")
        )
    lines = hpd.splitlines(keepends=True)
    starts = [
        index for index, line in enumerate(lines)
        if line.split(b"\t", 1)[0] in {b"Conventional", b"Trunk"}
    ]
    start = next(i for i in starts if lines[i].split(b"\t")[3].decode() == system)
    end = next((i for i in starts if i > start), len(lines))
    prefix = b"".join(lines[:start])
    block = b"".join(lines[start:end])
    suffix = b"".join(lines[end:])
    baseline = prefix + block * 2 + suffix
    snapshot = FavoritesStorageSnapshot(
        catalog, (FavoritesStorageDocument("f_000001.hpd", baseline),),
    )
    with FavoritesProfileStore(tmp_path / "profiles", token_factory=lambda: PROFILE_ID) as store:
        store.create_profile("Portable", FavoritesProfileCompatibility.SDS100, snapshot)
        app = create_web_dashboard_app(
            lambda: pytest.fail("Copied profile must not access the daemon"),
            lan_authentication=_authentication(), favorites_profile_store=store,
            favorites_profile_editing=True,
        )
        with TestClient(app, base_url=ORIGIN) as client:
            _login(client)

            def exported(revision: int) -> bytes:
                response = client.post(_EXPORT_PATH, headers=_CREATION_HEADERS, json={
                    "profile_id": PROFILE_ID, "profile_revision": revision,
                })
                assert response.status_code == 200
                with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                    assert archive.read("favorites_lists/f_list.cfg") == catalog
                    if revision == 1:
                        assert archive.read("favorites_lists/f_000001.hpd") == baseline
                return response.content

            old_zip = exported(1)
            state = _open_draft(client).json()
            identities = []
            first_confirmation = None
            for index in range(2):
                systems = [node for node in state["nodes"] if node["name"] == system]
                assert len(systems) == 2
                assert systems[0]["parent_node_id"] == systems[1]["parent_node_id"]
                (group,) = (
                    node for node in state["nodes"]
                    if node["name"] == department
                    and node["parent_node_id"] == systems[index]["node_id"]
                )
                (entry,) = (
                    node for node in state["nodes"]
                    if node["name"] == channel and node["parent_node_id"] == group["node_id"]
                )
                identities.append((systems[index]["node_id"], group["node_id"], entry["node_id"]))
                if operation == "channel-avoid":
                    assert entry["channel_avoid"] == "Off"
                    fields = {"node_id": entry["node_id"], "value": "On"}
                else:
                    fields = {
                        "node_id": group["node_id"], "name": "Twin Added",
                        "value": value, "service_type": "208",
                    }
                changed = _draft_post(client, state["draft"], operation, **fields)
                assert changed.status_code == 200, changed.text
                state = changed.json()
                if index == 0:
                    first_confirmation = _draft_post(
                        client, state["draft"], "review",
                    ).json()["review"]["confirmation_token"]
            assert all(first != second for first, second in zip(*identities, strict=True))
            review_response = _draft_post(client, state["draft"], "review")
            assert review_response.status_code == 200
            review = review_response.json()["review"]
            first, second = review["edits"]
            assert first["parents"][-2:] == second["parents"][-2:] == [system, department]
            assert not review["blocked"]
            assert first["system_occurrence"] == [1, 2]
            assert second == {**first, "system_occurrence": [2, 2]}
            assert "department_occurrence" not in first and "destination_list_file" not in first
            assert _draft_post(
                client, state["draft"], "save", confirmation_token=first_confirmation,
            ).status_code == 422
            assert store.get_profile(PROFILE_ID).snapshot == snapshot and exported(1) == old_zip
            saved = _draft_post(
                client, state["draft"], "save", confirmation_token=review["confirmation_token"],
            )
            assert saved.json() == {"profile_id": PROFILE_ID, "revision": 2}
            after = store.get_profile(PROFILE_ID).snapshot
            assert after.catalog_bytes == catalog
            (doc,) = after.documents
            if operation == "channel-avoid":
                old_row = next(
                    line for line in block.splitlines(keepends=True)
                    if line.startswith(record + b"\t") and line.split(b"\t")[3].decode() == channel
                )
                fields = old_row.split(b"\t")
                assert fields[4] == b"Off"
                fields[4] = b"On"
                expected_block = block.replace(old_row, b"\t".join(fields), 1)
                assert doc.content == prefix + expected_block * 2 + suffix
            else:
                created_rows = [line for line in doc.content.splitlines(keepends=True)
                                if line.startswith(record + b"\t\t\tTwin Added\t")]
                assert len(created_rows) == 2 and created_rows[0] == created_rows[1]
                created = created_rows[0]
                assert created.split(b"\t")[4:6] == [b"Off", raw_value]
                system_header = lines[start]
                second_system = doc.content.index(system_header, len(prefix) + len(system_header))
                assert len(prefix) < doc.content.index(created) < second_system
                assert second_system < doc.content.rindex(created)
                assert doc.content.replace(created, b"", 2) == baseline
            latest_zip = exported(2)
            with zipfile.ZipFile(io.BytesIO(latest_zip)) as archive:
                assert archive.read("favorites_lists/f_000001.hpd") == doc.content
            assert exported(1) == old_zip


@pytest.mark.parametrize(
    ("record", "tag_index", "raw_tunings", "tuning_display"),
    [
        (b"C-Freq", 16, (b"155000000", b"156000000"), ("155", "156")),
        (b"TGID", 14, (b"1000", b"1002"), ("1000", "1002")),
    ],
)
def test_draft_review_identifies_same_named_sibling_channels(
    tmp_path: Path, record: bytes, tag_index: int, raw_tunings: tuple[bytes, bytes],
    tuning_display: tuple[str, str],
) -> None:
    catalog = (_FIXTURE_ROOT / "synthetic-f_list.cfg").read_bytes()
    hpd = (_FIXTURE_ROOT / "synthetic-favorites.hpd").read_bytes()
    marker = next(
        line for line in hpd.splitlines(keepends=True) if line.startswith(record + b"\t")
    )
    expected_qualifiers = {
        "Different tuning": [["tuning", tuning_display[0]], ["tuning", tuning_display[1]]],
        "Different tags": [["number-tag", "21"], ["number-tag", "22"]],
        "Matching values": [["occurrence", [1, 2]], ["occurrence", [2, 2]]],
        "Unique": [None],
    }
    cases = (
        ("Different tuning", ((raw_tunings[0], b"Off"), (raw_tunings[1], b"Off"))),
        ("Different tags", ((raw_tunings[0], b"21"), (raw_tunings[0], b"22"))),
        ("Matching values", ((raw_tunings[0], b"1"), (raw_tunings[0], b"001"))),
        ("Unique", ((raw_tunings[0], b"Off"),)),
    )
    if record == b"TGID":
        cases += ((
            "Same TGID with padding", ((raw_tunings[0], b"21"), (b"00" + raw_tunings[0], b"22")),
        ),)
        expected_qualifiers["Same TGID with padding"] = [
            ["occurrence", [1, 2]], ["occurrence", [2, 2]],
        ]
    original = []
    changed_bytes = []
    for name, channels in cases:
        for tuning, tag in channels:
            fields = marker.split(b"\t")
            fields[3], fields[5], fields[tag_index] = name.encode(), tuning, tag
            original.append(b"\t".join(fields))
            assert fields[4] == b"Off"
            fields[4] = b"On"
            changed_bytes.append(b"\t".join(fields))
    baseline = hpd.replace(marker, b"".join(original), 1)
    expected = hpd.replace(marker, b"".join(changed_bytes), 1)
    snapshot = FavoritesStorageSnapshot(
        catalog, (FavoritesStorageDocument("f_000001.hpd", baseline),),
    )
    with FavoritesProfileStore(tmp_path / "profiles", token_factory=lambda: PROFILE_ID) as store:
        store.create_profile("Portable", FavoritesProfileCompatibility.SDS100, snapshot)
        app = create_web_dashboard_app(
            lambda: pytest.fail("Copied profile must not access the daemon"),
            lan_authentication=_authentication(), favorites_profile_store=store,
            favorites_profile_editing=True,
        )
        with TestClient(app, base_url=ORIGIN) as client:
            _login(client)
            export_options = {"profile_id": PROFILE_ID, "profile_revision": 1}
            initial_export = client.post(
                _EXPORT_PATH, headers=_CREATION_HEADERS, json=export_options,
            )
            assert initial_export.status_code == 200
            state = _open_draft(client).json()
            stale_confirmation = None
            for name, qualifiers in expected_qualifiers.items():
                for position in range(len(qualifiers)):
                    siblings = [node for node in state["nodes"] if node["name"] == name]
                    assert len({node["node_id"] for node in siblings}) == len(qualifiers)
                    assert len({node["parent_node_id"] for node in siblings}) == 1
                    assert [node.get("channel_qualifier") for node in siblings] == qualifiers
                    if name == "Same TGID with padding":
                        assert [node.get("channel_value") for node in siblings] == [
                            tuning_display[0], None,
                        ]
                        assert [node.get("channel_number_tag") for node in siblings] == ["21", None]
                        if position == 1:
                            assert _draft_post(
                                client, state["draft"], "channel-value",
                                node_id=siblings[position]["node_id"], value="1003",
                            ).status_code == 422
                    assert [node["channel_avoid"] for node in siblings] == (
                        ["On"] * position + ["Off"] * (len(qualifiers) - position)
                    )
                    response = _draft_post(
                        client, state["draft"], "channel-avoid",
                        node_id=siblings[position]["node_id"], value="On",
                    )
                    assert response.status_code == 200
                    state = response.json()
                    if stale_confirmation is None:
                        stale_confirmation = _draft_post(
                            client, state["draft"], "review",
                        ).json()["review"]["confirmation_token"]

            review = _draft_post(client, state["draft"], "review").json()["review"]
            assert not review["blocked"]
            assert [edit.get("channel_qualifier") for edit in review["edits"]] == [
                qualifier for qualifiers in expected_qualifiers.values() for qualifier in qualifiers
            ]
            assert [edit["entry"] for edit in review["edits"]] == [
                name for name, qualifiers in expected_qualifiers.items() for _ in qualifiers
            ]
            assert [(edit["before"], edit["after"]) for edit in review["edits"]] == [
                ("Off", "On"),
            ] * len(original)
            assert _draft_post(
                client, state["draft"], "save", confirmation_token=stale_confirmation,
            ).status_code == 422
            assert store.get_profile(PROFILE_ID).snapshot == snapshot
            assert _draft_post(
                client, state["draft"], "save", confirmation_token=review["confirmation_token"],
            ).json() == {"profile_id": PROFILE_ID, "revision": 2}
            earlier = client.post(_EXPORT_PATH, headers=_CREATION_HEADERS, json=export_options)
            assert earlier.content == initial_export.content
            current = client.post(
                _EXPORT_PATH, headers=_CREATION_HEADERS,
                json={**export_options, "profile_revision": 2},
            )
            assert current.status_code == 200
            with zipfile.ZipFile(io.BytesIO(current.content)) as archive:
                assert archive.read("favorites_lists/f_list.cfg") == catalog
                assert archive.read("favorites_lists/f_000001.hpd") == expected


def test_draft_saves_documented_channel_avoid_settings_with_exact_review(
    profile_store: FavoritesProfileStore,
) -> None:
    original = profile_store.get_profile(PROFILE_ID)
    app = create_web_dashboard_app(
        lambda: pytest.fail("Draft Avoid edits must not open the daemon"),
        lan_authentication=_authentication(),
        favorites_profile_store=profile_store,
        favorites_profile_editing=True,
    )
    conventional = "Synthetic Channel"
    trunked = "Synthetic Dispatch"
    extended = "Synthetic Talkgroup"

    def node(payload: dict, name: str) -> dict:
        return next(item for item in payload["nodes"] if item["name"] == name)

    def avoid(owner: TestClient, payload: dict, name: str, value: object):
        return _draft_post(
            owner, payload["draft"], "channel-avoid", node_id=node(payload, name)["node_id"],
            value=value,
        )

    with (
        TestClient(app, base_url=ORIGIN) as client,
        TestClient(app, base_url=ORIGIN) as display,
    ):
        _login(client)
        _login(display, display=True)
        initial = _open_draft(client).json()
        assert node(initial, conventional)["channel_avoid"] == "Off"
        assert node(initial, trunked)["channel_avoid"] == "Off"
        assert "channel_avoid" not in node(initial, extended)
        assert avoid(display, initial, conventional, "On").status_code == 403
        assert avoid(client, initial, extended, "On").status_code == 422
        assert avoid(client, initial, "Synthetic Department", "On").status_code == 422
        for invalid in ("Off", "Temporary", "on", "On\t", True):
            assert avoid(client, initial, conventional, invalid).status_code == 422

        first = avoid(client, initial, conventional, "On").json()
        assert first["draft"]["revision"] == 1
        assert node(first, conventional)["channel_avoid"] == "On"
        first_review = _draft_post(client, first["draft"], "review").json()["review"]
        assert avoid(client, initial, trunked, "On").status_code == 409

        both = avoid(client, first, trunked, "On").json()
        assert node(both, trunked)["channel_avoid"] == "On"
        assert _draft_post(
            client, both["draft"], "save", confirmation_token=first_review["confirmation_token"],
        ).status_code == 422
        cleared = avoid(client, both, trunked, "Off").json()
        assert node(cleared, trunked)["channel_avoid"] == "Off"
        cleared_review = _draft_post(client, cleared["draft"], "review").json()["review"]
        assert cleared_review["edits"][-1]["before"] == "On"
        assert cleared_review["edits"][-1]["after"] == "Off"

        restored = _draft_post(client, cleared["draft"], "undo").json()
        assert node(restored, conventional)["channel_avoid"] == "On"
        assert node(restored, trunked)["channel_avoid"] == "On"
        reviewed = _draft_post(client, restored["draft"], "review").json()["review"]
        assert reviewed["edits"] == [
            first_review["edits"][0],
            {
                "operation": "channel-avoid",
                "kind": "trunk_channel",
                "parents": ["Synthetic Favorites", "Synthetic P25", "Synthetic Talkgroups"],
                "entry": trunked,
                "before": "Off",
                "after": "On",
            },
        ]
        assert reviewed["edits"][0]["operation"] == "channel-avoid"
        assert reviewed["edits"][0]["entry"] == conventional
        assert reviewed["edits"][0]["before"] == "Off"
        assert reviewed["edits"][0]["after"] == "On"
        assert profile_store.get_profile(PROFILE_ID) == original
        saved = _draft_post(
            client, restored["draft"], "save", confirmation_token=reviewed["confirmation_token"],
        )
        assert saved.status_code == 200
        assert saved.json() == {"profile_id": PROFILE_ID, "revision": 2}

    revised = profile_store.get_profile(PROFILE_ID).snapshot
    assert revised.catalog_bytes == original.snapshot.catalog_bytes
    assert revised.documents[0].content == original.snapshot.documents[0].content.replace(
        b"Synthetic Channel\tOff\t155000000", b"Synthetic Channel\tOn\t155000000", 1,
    ).replace(b"Synthetic Dispatch\tOff\t1000", b"Synthetic Dispatch\tOn\t1000", 1)
    assert profile_store.get_profile(PROFILE_ID, revision=1) == original


def test_draft_reviews_and_exports_exact_channel_attenuation(
    profile_store: FavoritesProfileStore,
) -> None:
    original = profile_store.get_profile(PROFILE_ID)
    app = create_web_dashboard_app(
        lambda: pytest.fail("Draft attenuation edits must not open the daemon"),
        lan_authentication=_authentication(),
        favorites_profile_store=profile_store,
        favorites_profile_editing=True,
    )
    conventional = "Synthetic Channel"
    trunked = "Synthetic Dispatch"

    def node(payload: dict, name: str) -> dict:
        return next(item for item in payload["nodes"] if item["name"] == name)

    def change(
        owner: TestClient, payload: dict, name: str, value: object,
        operation: str = "channel-attenuation",
    ):
        return _draft_post(
            owner, payload["draft"], operation, node_id=node(payload, name)["node_id"],
            value=value,
        )

    expected_hpd = original.snapshot.documents[0].content.replace(
        b"\tNFM\t\t2\tOff\t2\t", b"\tNFM\t\t2\tOn\t2\t", 1,
    )
    with (
        TestClient(app, base_url=ORIGIN) as client,
        TestClient(app, base_url=ORIGIN) as display,
    ):
        _login(client)
        _login(display, display=True)
        initial = _open_draft(client).json()
        assert node(initial, conventional)["channel_attenuation"] == "Off"
        assert all(
            "channel_attenuation" not in item
            for item in initial["nodes"] if item["name"] != conventional
        )
        assert change(display, initial, conventional, "On").status_code == 403
        assert change(client, initial, trunked, "On").status_code == 422
        assert change(client, initial, "Synthetic Department", "On").status_code == 422
        for invalid in ("Off", "on", "On\t", "Auto", True):
            assert change(client, initial, conventional, invalid).status_code == 422

        first = change(client, initial, conventional, "On").json()
        assert node(first, conventional)["channel_attenuation"] == "On"
        assert node(first, conventional)["channel_avoid"] == "Off"
        assert change(client, initial, conventional, "On").status_code == 409
        mixed = change(client, first, conventional, "On", "channel-avoid").json()
        assert node(mixed, conventional)["channel_attenuation"] == "On"
        assert node(mixed, conventional)["channel_avoid"] == "On"
        initial_review = _draft_post(client, mixed["draft"], "review").json()["review"]
        assert [edit["operation"] for edit in initial_review["edits"]] == [
            "channel-attenuation", "channel-avoid",
        ]

        restored = _draft_post(client, mixed["draft"], "undo").json()
        assert node(restored, conventional)["channel_avoid"] == "Off"
        assert node(restored, conventional)["channel_attenuation"] == "On"
        assert _draft_post(
            client, restored["draft"], "save",
            confirmation_token=initial_review["confirmation_token"],
        ).status_code == 422
        reviewed = _draft_post(client, restored["draft"], "review").json()["review"]
        assert reviewed["edits"] == [{
            "operation": "channel-attenuation",
            "kind": "conventional_channel",
            "parents": ["Synthetic Favorites", "Synthetic Conventional", "Synthetic Department"],
            "entry": conventional,
            "before": "Off",
            "after": "On",
        }]
        assert profile_store.get_profile(PROFILE_ID) == original
        assert _draft_post(
            client, restored["draft"], "save", confirmation_token=reviewed["confirmation_token"],
        ).json() == {"profile_id": PROFILE_ID, "revision": 2}
        for revision, hpd in ((1, original.snapshot.documents[0].content), (2, expected_hpd)):
            response = client.post(
                _EXPORT_PATH, headers=_CREATION_HEADERS,
                json={"profile_id": PROFILE_ID, "profile_revision": revision},
            )
            assert response.status_code == 200
            assert response.headers["content-type"] == "application/zip"
            with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                assert archive.read("favorites_lists/f_list.cfg") == original.snapshot.catalog_bytes
                assert archive.read("favorites_lists/f_000001.hpd") == hpd

    assert profile_store.get_profile(PROFILE_ID, revision=1) == original
    assert profile_store.get_profile(PROFILE_ID).snapshot.documents[0].content == expected_hpd


def test_draft_reviews_and_exports_canonical_channel_delay(
    profile_store: FavoritesProfileStore,
) -> None:
    original = profile_store.get_profile(PROFILE_ID)
    app = create_web_dashboard_app(
        lambda: pytest.fail("Draft delay edits must not open the daemon"),
        lan_authentication=_authentication(),
        favorites_profile_store=profile_store,
        favorites_profile_editing=True,
    )
    conventional = "Synthetic Channel"

    def change(
        client: TestClient, state: dict, value: object, *, name: str = conventional,
    ):
        node_id = next(node["node_id"] for node in state["nodes"] if node["name"] == name)
        return _draft_post(client, state["draft"], "channel-delay", node_id=node_id, value=value)

    def delay(state: dict) -> str:
        return next(
            node["channel_delay"] for node in state["nodes"] if node["name"] == conventional
        )

    with (
        TestClient(app, base_url=ORIGIN) as client,
        TestClient(app, base_url=ORIGIN) as display,
    ):
        _login(client)
        _login(display, display=True)
        initial = _open_draft(client).json()
        assert delay(initial) == "2"
        editable_names = [node["name"] for node in initial["nodes"] if "channel_delay" in node]
        assert editable_names == [conventional, "Synthetic Dispatch"]
        assert change(display, initial, "-5").status_code == 403
        assert change(client, initial, "-5", name="Synthetic Dispatch").status_code == 422
        for invalid in ("2", "-0", "+2", "-2", "02", "2 ", 0, False):
            assert change(client, initial, invalid).status_code == 422

        negative = change(client, initial, "-5").json()
        assert delay(negative) == "-5"
        assert change(client, initial, "0").status_code == 409
        zero = change(client, negative, "0").json()
        assert delay(zero) == "0"
        both = _draft_post(client, zero["draft"], "review").json()["review"]
        assert [(edit["before"], edit["after"]) for edit in both["edits"]] == [
            ("2", "-5"), ("-5", "0"),
        ]
        undone = _draft_post(client, zero["draft"], "undo").json()
        assert delay(undone) == "-5"
        review = _draft_post(client, undone["draft"], "review").json()["review"]
        assert review["edits"] == [{
            "operation": "channel-delay",
            "kind": "conventional_channel",
            "parents": ["Synthetic Favorites", "Synthetic Conventional", "Synthetic Department"],
            "entry": conventional,
            "before": "2",
            "after": "-5",
        }]
        assert profile_store.get_profile(PROFILE_ID) == original
        assert _draft_post(
            client, undone["draft"], "save", confirmation_token=review["confirmation_token"],
        ).json() == {"profile_id": PROFILE_ID, "revision": 2}

        response = client.post(
            _EXPORT_PATH, headers=_CREATION_HEADERS,
            json={"profile_id": PROFILE_ID, "profile_revision": 2},
        )
        assert response.status_code == 200
        expected_hpd = original.snapshot.documents[0].content.replace(
            b"\tNFM\t\t2\tOff\t2\t", b"\tNFM\t\t2\tOff\t-5\t", 1,
        )
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            assert archive.read("favorites_lists/f_list.cfg") == original.snapshot.catalog_bytes
            assert archive.read("favorites_lists/f_000001.hpd") == expected_hpd

    assert profile_store.get_profile(PROFILE_ID, revision=1) == original



def test_draft_reviews_and_exports_exact_channel_priority(
    profile_store: FavoritesProfileStore,
) -> None:
    original = profile_store.get_profile(PROFILE_ID)
    app = create_web_dashboard_app(
        lambda: pytest.fail("Draft Priority edits must not open the daemon"),
        lan_authentication=_authentication(),
        favorites_profile_store=profile_store,
        favorites_profile_editing=True,
    )
    conventional, trunked = "Synthetic Channel", "Synthetic Dispatch"

    def edit(client: TestClient, state: dict, name: str, value: object):
        node_id = next(node["node_id"] for node in state["nodes"] if node["name"] == name)
        return _draft_post(client, state["draft"], "channel-priority", node_id=node_id, value=value)

    def priority(state: dict) -> dict[str, str]:
        return {
            node["name"]: node["channel_priority"]
            for node in state["nodes"] if "channel_priority" in node
        }

    with (
        TestClient(app, base_url=ORIGIN) as client,
        TestClient(app, base_url=ORIGIN) as display,
    ):
        _login(client)
        _login(display, display=True)
        initial = _open_draft(client).json()
        assert priority(initial) == {conventional: "Off", trunked: "Off"}
        assert edit(display, initial, conventional, "On").status_code == 403
        assert edit(client, initial, "Synthetic Talkgroup", "On").status_code == 422
        for invalid in ("Off", "on", "On ", "1", "Auto", True):
            assert edit(client, initial, conventional, invalid).status_code == 422

        first = edit(client, initial, conventional, "On").json()
        assert priority(first) == {conventional: "On", trunked: "Off"}
        assert edit(client, initial, trunked, "On").status_code == 409
        both = edit(client, first, trunked, "On").json()
        temporary = edit(client, both, conventional, "Off").json()
        undone = _draft_post(client, temporary["draft"], "undo").json()
        assert priority(undone) == {conventional: "On", trunked: "On"}

        review = _draft_post(client, undone["draft"], "review").json()["review"]
        assert review["edits"] == [
            {
                "operation": "channel-priority",
                "kind": kind,
                "parents": ["Synthetic Favorites", system, department],
                "entry": name,
                "before": "Off",
                "after": "On",
            }
            for kind, system, department, name in (
                ("conventional_channel", "Synthetic Conventional", "Synthetic Department",
                 conventional),
                ("trunk_channel", "Synthetic P25", "Synthetic Talkgroups", trunked),
            )
        ]
        assert profile_store.get_profile(PROFILE_ID) == original
        assert _draft_post(
            client, undone["draft"], "save", confirmation_token=review["confirmation_token"],
        ).json() == {"profile_id": PROFILE_ID, "revision": 2}

        source_hpd = original.snapshot.documents[0].content
        for name, old_tail, new_tail in (
            (b"Synthetic Channel", b"\tOff\tOn\tOff\tOff\r\n", b"\tOff\tOn\tOff\tOn\r\n"),
            (b"Synthetic Dispatch", b"\tOn\tOff\tOff\tAny\r\n", b"\tOn\tOff\tOn\tAny\r\n"),
        ):
            row = next(row for row in source_hpd.splitlines(keepends=True) if name in row)
            assert row.endswith(old_tail)
            source_hpd = source_hpd.replace(row, row.removesuffix(old_tail) + new_tail, 1)
        response = client.post(
            _EXPORT_PATH, headers=_CREATION_HEADERS,
            json={"profile_id": PROFILE_ID, "profile_revision": 2},
        )
        assert response.status_code == 200
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            assert archive.read("favorites_lists/f_list.cfg") == original.snapshot.catalog_bytes
            assert archive.read("favorites_lists/f_000001.hpd") == source_hpd

    assert profile_store.get_profile(PROFILE_ID, revision=1) == original


def test_draft_reviews_and_exports_exact_channel_modulation(
    profile_store: FavoritesProfileStore,
) -> None:
    original = profile_store.get_profile(PROFILE_ID)
    app = create_web_dashboard_app(
        lambda: pytest.fail("Draft modulation edits must not open the daemon"),
        lan_authentication=_authentication(),
        favorites_profile_store=profile_store,
        favorites_profile_editing=True,
    )
    name = "Synthetic Channel"

    def edit(client: TestClient, state: dict, value: object, *, entry: str = name):
        node = next(node for node in state["nodes"] if node["name"] == entry)
        return _draft_post(
            client, state["draft"], "channel-modulation", node_id=node["node_id"], value=value,
        )

    with (
        TestClient(app, base_url=ORIGIN) as client,
        TestClient(app, base_url=ORIGIN) as display,
    ):
        _login(client)
        _login(display, display=True)
        initial = _open_draft(client).json()
        eligible = [
            (node["name"], node["channel_modulation"])
            for node in initial["nodes"] if "channel_modulation" in node
        ]
        assert eligible == [(name, "NFM")]
        assert edit(display, initial, "FM").status_code == 403
        assert edit(client, initial, "FM", entry="Synthetic Dispatch").status_code == 422
        for invalid in ("NFM", "Auto", "FM ", "WFM", "FMB", "fm", False):
            assert edit(client, initial, invalid).status_code == 422

        changed = edit(client, initial, "FM").json()
        assert edit(client, initial, "AM").status_code == 409
        temporary = edit(client, changed, "AUTO").json()
        undone = _draft_post(client, temporary["draft"], "undo").json()
        channel = next(node for node in undone["nodes"] if node["name"] == name)
        assert channel["channel_modulation"] == "FM"
        assert channel["channel_value"] == "155"

        review = _draft_post(client, undone["draft"], "review").json()["review"]
        assert review["edits"] == [{
            "operation": "channel-modulation",
            "kind": "conventional_channel",
            "parents": ["Synthetic Favorites", "Synthetic Conventional", "Synthetic Department"],
            "entry": name,
            "before": "NFM",
            "after": "FM",
        }]
        assert profile_store.get_profile(PROFILE_ID) == original
        assert _draft_post(
            client, undone["draft"], "save", confirmation_token=review["confirmation_token"],
        ).json() == {"profile_id": PROFILE_ID, "revision": 2}

        response = client.post(
            _EXPORT_PATH, headers=_CREATION_HEADERS,
            json={"profile_id": PROFILE_ID, "profile_revision": 2},
        )
        assert response.status_code == 200
        expected_hpd = original.snapshot.documents[0].content.replace(
            b"\t155000000\tNFM\t\t2\t", b"\t155000000\tFM\t\t2\t", 1,
        )
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            assert archive.read("favorites_lists/f_list.cfg") == original.snapshot.catalog_bytes
            assert archive.read("favorites_lists/f_000001.hpd") == expected_hpd

    assert profile_store.get_profile(PROFILE_ID, revision=1) == original


def test_draft_reviews_undoes_and_exports_exact_conventional_audio_option(tmp_path: Path) -> None:
    catalog = (_FIXTURE_ROOT / "synthetic-f_list.cfg").read_bytes()
    source = (_FIXTURE_ROOT / "synthetic-favorites.hpd").read_bytes()
    original = next(row for row in source.splitlines(keepends=True) if row.startswith(b"C-Freq\t"))
    opaque = (
        (b"Opaque NAC", b"NAC=00C"), (b"Digital Search", b"NAC=Srch"),
        (b"CTCSS lockout", b"TONE=C103.5,L/O"), (b"DCS lockout", b"TONE=D006,L/O"),
        (b"DCS suffix", b"TONE=D006I"), (b"DCS without padding", b"TONE=D6"),
        (b"Unlisted DCS", b"TONE=D001"), (b"DCS unknown digit", b"TONE=D888"),
        (b"Unknown audio", b"Tone=1035"), (b"Signed audio", b"NAC=-1"),
        (b"Unlisted tone", b"TONE=C100.1"), (b"Noncanonical tone", b"TONE=C0100.0"),
    )
    extra = []
    for label, token in (*opaque, (b"Fixed tone", b"TONE=C103.5"), (b"Fixed DCS", b"TONE=D006")):
        fields = original.split(b"\t")
        fields[3], fields[7] = label, token
        extra.append(b"\t".join(fields))
    hpd = source.replace(original, original + b"".join(extra), 1)
    expected = hpd.replace(original, original.replace(b"\tNFM\t\t", b"\tNFM\tTONE=Srch\t", 1), 1)
    name = "Synthetic Channel"
    search = "tone-search"
    operation = "channel-audio-option"

    def edit(client: TestClient, state: dict, value: object, entry: str = name):
        node = next(node for node in state["nodes"] if node["name"] == entry)
        return _draft_post(client, state["draft"], operation, node_id=node["node_id"], value=value)

    with FavoritesProfileStore(tmp_path / "profiles", token_factory=lambda: PROFILE_ID) as store:
        snapshot = FavoritesStorageSnapshot(
            catalog, (FavoritesStorageDocument("f_000001.hpd", hpd),),
        )
        store.create_profile(
            "Portable audio settings", FavoritesProfileCompatibility.SDS100, snapshot,
        )
        app = create_web_dashboard_app(
            lambda: pytest.fail("Draft Audio Option edits must not open the daemon"),
            lan_authentication=_authentication(),
            favorites_profile_store=store,
            favorites_profile_editing=True,
        )
        with (
            TestClient(app, base_url=ORIGIN) as client,
            TestClient(app, base_url=ORIGIN) as display,
        ):
            _login(client)
            _login(display, display=True)
            initial = _open_draft(client).json()
            assert [
                (node["name"], node["channel_audio_option"])
                for node in initial["nodes"] if "channel_audio_option" in node
            ] == [(name, "all"), ("Fixed tone", "ctcss-103.5"), ("Fixed DCS", "dcs-006")]
            assert edit(display, initial, search).status_code == 403
            for hidden in [*(label.decode() for label, _ in opaque), "Synthetic Dispatch"]:
                assert edit(client, initial, search, hidden).status_code == 422
                assert edit(client, initial, "ctcss-103.5", hidden).status_code == 422
                assert edit(client, initial, "dcs-006", hidden).status_code == 422
            for invalid in (
                "all", "TONE=Srch", "NAC=Srch", "TONE=C103.5", "Analog Only", "", True,
                "ctcss-100", "ctcss-100.1", "ctcss-0100.0", "ctcss-103.50",
                "ctcss-103.5,L/O", "ctcss-103.5 ", "nac-293",
                "dcs-6", "dcs-0006", "dcs-001", "dcs-888", "dcs-006I", "dcs-006,L/O", "TONE=D006",
            ):
                assert edit(client, initial, invalid).status_code == 422

            staged = edit(client, initial, search)
            assert staged.status_code == 200
            assert edit(client, initial, search).status_code == 409
            changed = staged.json()
            returned = edit(client, changed, "all").json()
            assert next(
                node["channel_audio_option"] for node in returned["nodes"] if node["name"] == name
            ) == "all"
            undone = _draft_post(client, returned["draft"], "undo").json()
            assert next(
                node["channel_audio_option"] for node in undone["nodes"] if node["name"] == name
            ) == search
            review = _draft_post(client, undone["draft"], "review").json()["review"]
            assert review["edits"] == [{
                "operation": operation, "kind": "conventional_channel",
                "parents": [
                    "Synthetic Favorites", "Synthetic Conventional", "Synthetic Department",
                ],
                "entry": name, "before": "all", "after": search,
            }]
            assert store.get_profile(PROFILE_ID).snapshot == snapshot
            assert _draft_post(
                client, undone["draft"], "save", confirmation_token=review["confirmation_token"],
            ).json() == {"profile_id": PROFILE_ID, "revision": 2}
            for revision, expected_hpd in ((1, hpd), (2, expected)):
                response = client.post(
                    _EXPORT_PATH, headers=_CREATION_HEADERS,
                    json={"profile_id": PROFILE_ID, "profile_revision": revision},
                )
                assert response.status_code == 200
                with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                    assert archive.read("favorites_lists/f_list.cfg") == catalog
                    assert archive.read("favorites_lists/f_000001.hpd") == expected_hpd


@pytest.mark.parametrize(
    "source, replacement",
    [
        (b"C-Freq\t\t\tSynthetic Channel", b"C-Freq\tID\t\tSynthetic Channel"),
        (b"C-Group\t\t\tSynthetic Department", b"C-Group\tID\t\tSynthetic Department"),
        (
            b"Conventional\t\t\tSynthetic Conventional",
            b"Conventional\tID\t\tSynthetic Conventional",
        ),
        (b"\t155000000\tNFM\t", b"\t155000000\tFM\t"),
        (b"\t155000000\tNFM\t\t2\t", b"\t155000000\tNFM\t\t2\tExtension\t"),
    ],
    ids=("bound-channel", "bound-department", "bound-system", "other-modulation", "extended-row"),
)
def test_audio_option_requires_standard_unbound_nfm_owner(
    tmp_path: Path, source: bytes, replacement: bytes,
) -> None:
    hpd = (_FIXTURE_ROOT / "synthetic-favorites.hpd").read_bytes()
    assert hpd.count(source) == 1
    snapshot = FavoritesStorageSnapshot(
        (_FIXTURE_ROOT / "synthetic-f_list.cfg").read_bytes(),
        (FavoritesStorageDocument("f_000001.hpd", hpd.replace(source, replacement, 1)),),
    )
    with FavoritesProfileStore(tmp_path / "profiles", token_factory=lambda: PROFILE_ID) as store:
        store.create_profile("Opaque ownership", FavoritesProfileCompatibility.SDS100, snapshot)
        app = create_web_dashboard_app(
            lambda: pytest.fail("Audio draft validation must not open the daemon"),
            lan_authentication=_authentication(),
            favorites_profile_store=store,
            favorites_profile_editing=True,
        )
        with TestClient(app, base_url=ORIGIN) as client:
            _login(client)
            initial = _open_draft(client).json()
            node = next(node for node in initial["nodes"] if node["name"] == "Synthetic Channel")
            assert "channel_audio_option" not in node
            for value in ("tone-search", "ctcss-103.5", "dcs-006"):
                response = _draft_post(
                    client, initial["draft"], "channel-audio-option", node_id=node["node_id"],
                    value=value,
                )
                assert response.status_code == 422
            assert store.get_profile(PROFILE_ID).snapshot == snapshot


def test_fixed_ctcss_audio_option_undo_and_exact_archive(
    profile_store: FavoritesProfileStore,
) -> None:
    original = profile_store.get_profile(PROFILE_ID)
    app = create_web_dashboard_app(
        lambda: pytest.fail("Fixed CTCSS draft edits must not open the daemon"),
        lan_authentication=_authentication(),
        favorites_profile_store=profile_store,
        favorites_profile_editing=True,
    )
    name = "Synthetic Channel"
    action = "channel-audio-option"

    def setting(state: dict) -> dict:
        return next(node for node in state["nodes"] if node["name"] == name)

    def edit(client: TestClient, state: dict, value: str):
        return _draft_post(
            client, state["draft"], action, node_id=setting(state)["node_id"], value=value,
        )

    with (
        TestClient(app, base_url=ORIGIN) as client,
        TestClient(app, base_url=ORIGIN) as display,
    ):
        _login(client)
        _login(display, display=True)
        initial = _open_draft(client).json()
        assert setting(initial)["channel_audio_option"] == "all"
        assert edit(display, initial, "ctcss-67.0").status_code == 403
        applied = edit(client, initial, "ctcss-67.0")
        assert applied.status_code == 200
        assert edit(client, initial, "ctcss-103.5").status_code == 409
        exact = applied.json()
        assert setting(exact)["channel_audio_option"] == "ctcss-67.0"
        assert edit(client, exact, "ctcss-67.0").status_code == 422

        changed_tone = edit(client, exact, "ctcss-254.1").json()
        assert setting(changed_tone)["channel_audio_option"] == "ctcss-254.1"
        search = edit(client, changed_tone, "tone-search").json()
        assert setting(search)["channel_audio_option"] == "tone-search"
        undo_search = _draft_post(client, search["draft"], "undo").json()
        assert setting(undo_search)["channel_audio_option"] == "ctcss-254.1"
        undo_tone = _draft_post(client, undo_search["draft"], "undo").json()
        assert setting(undo_tone)["channel_audio_option"] == "ctcss-67.0"
        review = _draft_post(client, undo_tone["draft"], "review").json()["review"]
        assert review["edits"] == [{
            "operation": action, "kind": "conventional_channel",
            "parents": ["Synthetic Favorites", "Synthetic Conventional", "Synthetic Department"],
            "entry": name, "before": "all", "after": "ctcss-67.0",
        }]
        assert profile_store.get_profile(PROFILE_ID) == original
        save = _draft_post(
            client, undo_tone["draft"], "save", confirmation_token=review["confirmation_token"],
        )
        assert save.json() == {"profile_id": PROFILE_ID, "revision": 2}
        baseline = original.snapshot.documents[0].content
        expected = baseline.replace(b"\tNFM\t\t", b"\tNFM\tTONE=C67.0\t", 1)
        assert baseline != expected
        for revision, hpd in ((1, baseline), (2, expected)):
            response = client.post(
                _EXPORT_PATH, headers=_CREATION_HEADERS,
                json={"profile_id": PROFILE_ID, "profile_revision": revision},
            )
            assert response.status_code == 200
            with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                assert archive.read("favorites_lists/f_list.cfg") == original.snapshot.catalog_bytes
                assert archive.read("favorites_lists/f_000001.hpd") == hpd

    assert profile_store.get_profile(PROFILE_ID, revision=1) == original


def test_fixed_dcs_audio_option_undo_and_exact_archive(
    profile_store: FavoritesProfileStore,
) -> None:
    original = profile_store.get_profile(PROFILE_ID)
    app = create_web_dashboard_app(
        lambda: pytest.fail("Fixed DCS draft edits must not open the daemon"),
        lan_authentication=_authentication(),
        favorites_profile_store=profile_store,
        favorites_profile_editing=True,
    )
    name = "Synthetic Channel"
    action = "channel-audio-option"

    def setting(state: dict) -> dict:
        return next(node for node in state["nodes"] if node["name"] == name)

    def edit(client: TestClient, state: dict, value: str):
        return _draft_post(
            client, state["draft"], action, node_id=setting(state)["node_id"], value=value,
        )

    with (
        TestClient(app, base_url=ORIGIN) as client,
        TestClient(app, base_url=ORIGIN) as display,
    ):
        _login(client)
        _login(display, display=True)
        initial = _open_draft(client).json()
        assert setting(initial)["channel_audio_option"] == "all"
        assert edit(display, initial, "dcs-006").status_code == 403
        applied = edit(client, initial, "dcs-006")
        assert applied.status_code == 200
        assert edit(client, initial, "dcs-023").status_code == 409
        exact = applied.json()
        assert setting(exact)["channel_audio_option"] == "dcs-006"
        assert edit(client, exact, "dcs-006").status_code == 422

        changed_tone = edit(client, exact, "dcs-754").json()
        assert setting(changed_tone)["channel_audio_option"] == "dcs-754"
        search = edit(client, changed_tone, "tone-search").json()
        assert setting(search)["channel_audio_option"] == "tone-search"
        undo_search = _draft_post(client, search["draft"], "undo").json()
        assert setting(undo_search)["channel_audio_option"] == "dcs-754"
        undo_tone = _draft_post(client, undo_search["draft"], "undo").json()
        assert setting(undo_tone)["channel_audio_option"] == "dcs-006"
        review = _draft_post(client, undo_tone["draft"], "review").json()["review"]
        assert review["edits"] == [{
            "operation": action, "kind": "conventional_channel",
            "parents": ["Synthetic Favorites", "Synthetic Conventional", "Synthetic Department"],
            "entry": name, "before": "all", "after": "dcs-006",
        }]
        assert profile_store.get_profile(PROFILE_ID) == original
        save = _draft_post(
            client, undo_tone["draft"], "save", confirmation_token=review["confirmation_token"],
        )
        assert save.json() == {"profile_id": PROFILE_ID, "revision": 2}
        baseline = original.snapshot.documents[0].content
        expected = baseline.replace(b"\tNFM\t\t", b"\tNFM\tTONE=D006\t", 1)
        assert baseline != expected
        for revision, hpd in ((1, baseline), (2, expected)):
            response = client.post(
                _EXPORT_PATH, headers=_CREATION_HEADERS,
                json={"profile_id": PROFILE_ID, "profile_revision": revision},
            )
            assert response.status_code == 200
            with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                assert archive.read("favorites_lists/f_list.cfg") == original.snapshot.catalog_bytes
                assert archive.read("favorites_lists/f_000001.hpd") == hpd

    assert profile_store.get_profile(PROFILE_ID, revision=1) == original


@pytest.mark.parametrize(
    ("name", "kind", "system", "department", "before_field", "after_field"),
    [
        (
            "Synthetic Channel", "conventional_channel",
            "Synthetic Conventional", "Synthetic Department",
            b"\tNFM\t\t2\tOff\t2\t0\tOff\t", b"\tNFM\t\t2\tOff\t2\t2\tOff\t",
        ),
        (
            "Synthetic Dispatch", "trunk_channel",
            "Synthetic P25", "Synthetic Talkgroups",
            b"\t1000\tDIGITAL\t2\t2\t0\tOff\t", b"\t1000\tDIGITAL\t2\t2\t2\tOff\t",
        ),
    ],
    ids=["conventional", "p25"],
)
def test_draft_reviews_and_exports_exact_channel_volume_offset(
    profile_store: FavoritesProfileStore,
    name: str,
    kind: str,
    system: str,
    department: str,
    before_field: bytes,
    after_field: bytes,
) -> None:
    original = profile_store.get_profile(PROFILE_ID)
    app = create_web_dashboard_app(
        lambda: pytest.fail("Draft volume offset edits must not open the daemon"),
        lan_authentication=_authentication(),
        favorites_profile_store=profile_store,
        favorites_profile_editing=True,
    )
    def edit(client: TestClient, state: dict, value: object, *, entry: str = name):
        node = next(node for node in state["nodes"] if node["name"] == entry)
        return _draft_post(
            client, state["draft"], "channel-volume-offset", node_id=node["node_id"], value=value,
        )

    with (
        TestClient(app, base_url=ORIGIN) as client,
        TestClient(app, base_url=ORIGIN) as display,
    ):
        _login(client)
        _login(display, display=True)
        initial = _open_draft(client).json()
        eligible = [
            (node["name"], node["channel_volume_offset"])
            for node in initial["nodes"] if "channel_volume_offset" in node
        ]
        assert eligible == [("Synthetic Channel", "0"), ("Synthetic Dispatch", "0")]
        assert edit(display, initial, "2").status_code == 403
        assert edit(client, initial, "-2", entry="Synthetic Talkgroup").status_code == 422
        for invalid in ("0", "+2", "-0", "02", "-4", "2 ", 2, True):
            assert edit(client, initial, invalid).status_code == 422

        changed = edit(client, initial, "2").json()
        assert edit(client, initial, "-3").status_code == 409
        temporary = edit(client, changed, "-3").json()
        undone = _draft_post(client, temporary["draft"], "undo").json()
        channel = next(node for node in undone["nodes"] if node["name"] == name)
        assert channel["channel_volume_offset"] == "2"
        assert channel["channel_delay"] == "2"

        review = _draft_post(client, undone["draft"], "review").json()["review"]
        assert review["edits"] == [{
            "operation": "channel-volume-offset",
            "kind": kind,
            "parents": ["Synthetic Favorites", system, department],
            "entry": name,
            "before": "0",
            "after": "2",
        }]
        assert profile_store.get_profile(PROFILE_ID) == original
        assert _draft_post(
            client, undone["draft"], "save", confirmation_token=review["confirmation_token"],
        ).json() == {"profile_id": PROFILE_ID, "revision": 2}

        response = client.post(
            _EXPORT_PATH, headers=_CREATION_HEADERS,
            json={"profile_id": PROFILE_ID, "profile_revision": 2},
        )
        assert response.status_code == 200
        expected_hpd = original.snapshot.documents[0].content.replace(before_field, after_field, 1)
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            assert archive.read("favorites_lists/f_list.cfg") == original.snapshot.catalog_bytes
            assert archive.read("favorites_lists/f_000001.hpd") == expected_hpd

    assert profile_store.get_profile(PROFILE_ID, revision=1) == original


@pytest.mark.parametrize(
    ("name", "kind", "system", "department", "before_field", "after_field"),
    [
        (
            "Synthetic Channel", "conventional_channel",
            "Synthetic Conventional", "Synthetic Department",
            b"\tNFM\t\t2\tOff\t2\t0\tOff\tAuto\t", b"\tNFM\t\t2\tOff\t2\t0\t8\tAuto\t",
        ),
        (
            "Synthetic Dispatch", "trunk_channel",
            "Synthetic P25", "Synthetic Talkgroups",
            b"\t1000\tDIGITAL\t2\t2\t0\tOff\tAuto\t", b"\t1000\tDIGITAL\t2\t2\t0\t8\tAuto\t",
        ),
    ],
    ids=["conventional", "p25"],
)
def test_draft_reviews_and_exports_exact_channel_alert_tone(
    profile_store: FavoritesProfileStore,
    name: str,
    kind: str,
    system: str,
    department: str,
    before_field: bytes,
    after_field: bytes,
) -> None:
    original = profile_store.get_profile(PROFILE_ID)
    app = create_web_dashboard_app(
        lambda: pytest.fail("Draft alert tone edits must not open the daemon"),
        lan_authentication=_authentication(),
        favorites_profile_store=profile_store,
        favorites_profile_editing=True,
    )
    def edit(client: TestClient, state: dict, value: object, *, entry: str = name):
        node = next(node for node in state["nodes"] if node["name"] == entry)
        return _draft_post(
            client, state["draft"], "channel-alert-tone", node_id=node["node_id"], value=value,
        )

    with (
        TestClient(app, base_url=ORIGIN) as client,
        TestClient(app, base_url=ORIGIN) as display,
    ):
        _login(client)
        _login(display, display=True)
        initial = _open_draft(client).json()
        eligible = [
            (node["name"], node["channel_alert_tone"])
            for node in initial["nodes"] if "channel_alert_tone" in node
        ]
        assert eligible == [("Synthetic Channel", "Off"), ("Synthetic Dispatch", "Off")]
        assert edit(display, initial, "8").status_code == 403
        assert edit(client, initial, "8", entry="Synthetic Talkgroup").status_code == 422
        for invalid in ("Off", "off", "0", "01", "10", "Alert 8", "8 ", 8, True):
            assert edit(client, initial, invalid).status_code == 422

        changed = edit(client, initial, "8").json()
        assert edit(client, initial, "9").status_code == 409
        temporary = edit(client, changed, "Off").json()
        undone = _draft_post(client, temporary["draft"], "undo").json()
        channel = next(node for node in undone["nodes"] if node["name"] == name)
        assert channel["channel_alert_tone"] == "8"
        if kind == "conventional_channel":
            assert channel["channel_volume_offset"] == "0"
            assert channel["channel_alert_volume"] == "Auto"
        else:
            assert channel["channel_tdma_slot"] == "Any"
            assert channel["channel_alert_volume"] == "Auto"

        review = _draft_post(client, undone["draft"], "review").json()["review"]
        assert review["edits"] == [{
            "operation": "channel-alert-tone",
            "kind": kind,
            "parents": ["Synthetic Favorites", system, department],
            "entry": name,
            "before": "Off",
            "after": "8",
        }]
        assert profile_store.get_profile(PROFILE_ID) == original
        assert _draft_post(
            client, undone["draft"], "save", confirmation_token=review["confirmation_token"],
        ).json() == {"profile_id": PROFILE_ID, "revision": 2}

        response = client.post(
            _EXPORT_PATH, headers=_CREATION_HEADERS,
            json={"profile_id": PROFILE_ID, "profile_revision": 2},
        )
        assert response.status_code == 200
        expected_hpd = original.snapshot.documents[0].content.replace(before_field, after_field, 1)
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            assert archive.read("favorites_lists/f_list.cfg") == original.snapshot.catalog_bytes
            assert archive.read("favorites_lists/f_000001.hpd") == expected_hpd

    assert profile_store.get_profile(PROFILE_ID, revision=1) == original


@pytest.mark.parametrize(
    ("name", "kind", "system", "department", "before_field", "after_field"),
    [
        (
            "Synthetic Channel", "conventional_channel",
            "Synthetic Conventional", "Synthetic Department",
            b"\tNFM\t\t2\tOff\t2\t0\tOff\tAuto\t", b"\tNFM\t\t2\tOff\t2\t0\tOff\t15\t",
        ),
        (
            "Synthetic Dispatch", "trunk_channel",
            "Synthetic P25", "Synthetic Talkgroups",
            b"\t1000\tDIGITAL\t2\t2\t0\tOff\tAuto\t", b"\t1000\tDIGITAL\t2\t2\t0\tOff\t15\t",
        ),
    ],
    ids=["conventional", "p25"],
)
def test_draft_reviews_and_exports_exact_channel_alert_volume(
    profile_store: FavoritesProfileStore,
    name: str,
    kind: str,
    system: str,
    department: str,
    before_field: bytes,
    after_field: bytes,
) -> None:
    original = profile_store.get_profile(PROFILE_ID)
    app = create_web_dashboard_app(
        lambda: pytest.fail("Draft alert volume edits must not open the daemon"),
        lan_authentication=_authentication(),
        favorites_profile_store=profile_store,
        favorites_profile_editing=True,
    )
    def edit(client: TestClient, state: dict, value: object, *, entry: str = name):
        node = next(node for node in state["nodes"] if node["name"] == entry)
        return _draft_post(
            client, state["draft"], "channel-alert-volume", node_id=node["node_id"], value=value,
        )

    with (
        TestClient(app, base_url=ORIGIN) as client,
        TestClient(app, base_url=ORIGIN) as display,
    ):
        _login(client)
        _login(display, display=True)
        initial = _open_draft(client).json()
        eligible = [
            (node["name"], node["channel_alert_volume"])
            for node in initial["nodes"] if "channel_alert_volume" in node
        ]
        assert eligible == [("Synthetic Channel", "Auto"), ("Synthetic Dispatch", "Auto")]
        assert edit(display, initial, "15").status_code == 403
        assert edit(client, initial, "15", entry="Synthetic Talkgroup").status_code == 422
        for invalid in ("Auto", "AUTO", "Off", "0", "01", "16", "15 ", 15, True, None):
            assert edit(client, initial, invalid).status_code == 422

        changed = edit(client, initial, "15").json()
        assert edit(client, initial, "1").status_code == 409
        temporary = edit(client, changed, "Auto").json()
        undone = _draft_post(client, temporary["draft"], "undo").json()
        channel = next(node for node in undone["nodes"] if node["name"] == name)
        assert channel["channel_alert_volume"] == "15"
        if kind == "conventional_channel":
            assert channel["channel_alert_tone"] == "Off"
            assert channel["channel_volume_offset"] == "0"
        else:
            assert channel["channel_tdma_slot"] == "Any"

        review = _draft_post(client, undone["draft"], "review").json()["review"]
        assert review["edits"] == [{
            "operation": "channel-alert-volume",
            "kind": kind,
            "parents": ["Synthetic Favorites", system, department],
            "entry": name,
            "before": "Auto",
            "after": "15",
        }]
        assert profile_store.get_profile(PROFILE_ID) == original
        assert _draft_post(
            client, undone["draft"], "save", confirmation_token=review["confirmation_token"],
        ).json() == {"profile_id": PROFILE_ID, "revision": 2}

        baseline_hpd = original.snapshot.documents[0].content
        expected_hpd = baseline_hpd.replace(before_field, after_field, 1)
        for revision, hpd in ((1, baseline_hpd), (2, expected_hpd)):
            response = client.post(
                _EXPORT_PATH, headers=_CREATION_HEADERS,
                json={"profile_id": PROFILE_ID, "profile_revision": revision},
            )
            assert response.status_code == 200
            with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                assert archive.read("favorites_lists/f_list.cfg") == original.snapshot.catalog_bytes
                assert archive.read("favorites_lists/f_000001.hpd") == hpd

    assert profile_store.get_profile(PROFILE_ID, revision=1) == original


def test_draft_reviews_and_exports_exact_channel_alert_color(tmp_path: Path) -> None:
    catalog = (_FIXTURE_ROOT / "synthetic-f_list.cfg").read_bytes()
    hpd = (_FIXTURE_ROOT / "synthetic-favorites.hpd").read_bytes()
    conventional = next(
        line for line in hpd.splitlines(keepends=True) if line.startswith(b"C-Freq\t")
    )
    off = conventional.replace(b"Synthetic Channel", b"Off channel")
    named = conventional.replace(b"\tOff\tAuto\tOff\tOn\t", b"\t8\t7\tCyan\tFast Blink\t")
    opaque = off.replace(b"Off channel", b"Unknown pattern").replace(
        b"\tOff\tOn\t", b"\tOff\tFuture\t", 1,
    )
    baseline = hpd.replace(conventional, named + off + opaque, 1)
    expected = baseline.replace(named, named.replace(b"\tCyan\t", b"\tOff\t"), 1).replace(
        off, off.replace(b"\tAuto\tOff\t", b"\tAuto\tRed\t", 1), 1,
    )
    snapshot = FavoritesStorageSnapshot(
        catalog, (FavoritesStorageDocument("f_000001.hpd", baseline),),
    )
    root = tmp_path / "profiles"
    with FavoritesProfileStore(root, token_factory=lambda: PROFILE_ID) as store:
        original = store.create_profile(
            "Portable",
            FavoritesProfileCompatibility.SDS100,
            snapshot,
        )
        app = create_web_dashboard_app(
            lambda: pytest.fail("Draft alert color edits must not open the daemon"),
            lan_authentication=_authentication(),
            favorites_profile_store=store,
            favorites_profile_editing=True,
        )

        def edit(
            client: TestClient, state: dict, value: object, *, entry: str = "Synthetic Channel",
        ):
            node = next(node for node in state["nodes"] if node["name"] == entry)
            return _draft_post(
                client, state["draft"], "channel-alert-color", node_id=node["node_id"], value=value,
            )

        with (
            TestClient(app, base_url=ORIGIN) as client,
            TestClient(app, base_url=ORIGIN) as display,
        ):
            _login(client)
            _login(display, display=True)
            initial = _open_draft(client).json()
            assert [
                (node["name"], node["channel_alert_color"])
                for node in initial["nodes"] if "channel_alert_color" in node
            ] == [
                ("Synthetic Channel", "Cyan"), ("Off channel", "Off"),
                ("Synthetic Dispatch", "Off"),
            ]
            assert edit(display, initial, "Red").status_code == 403
            for entry in ("Unknown pattern", "Synthetic Talkgroup"):
                assert edit(client, initial, "Red", entry=entry).status_code == 422
            for value in ("Cyan", "blue", "blue ", "#00f", 1, False, None):
                assert edit(client, initial, value).status_code == 422

            first = edit(client, initial, "Off")
            assert first.status_code == 200
            assert edit(client, initial, "Blue").status_code == 409
            temporary = edit(client, first.json(), "Blue").json()
            undone = _draft_post(client, temporary["draft"], "undo").json()
            channel = next(node for node in undone["nodes"] if node["name"] == "Synthetic Channel")
            assert channel["channel_alert_color"] == "Off"
            assert "channel_alert_pattern" not in channel
            assert channel["channel_saved_settings"]["Alert pattern"] == "Fast Blink"
            assert channel["channel_saved_settings"]["Alert color"] == "Off"
            assert channel["channel_alert_tone"] == "8"
            assert channel["channel_alert_volume"] == "7"

            enabled = edit(client, undone, "Red", entry="Off channel").json()
            lit = next(node for node in enabled["nodes"] if node["name"] == "Off channel")
            assert lit["channel_alert_color"] == "Red"
            assert lit["channel_alert_pattern"] == "On"
            review = _draft_post(client, enabled["draft"], "review").json()["review"]
            assert review["edits"] == [{
                "operation": "channel-alert-color",
                "kind": "conventional_channel",
                "parents": [
                    "Synthetic Favorites", "Synthetic Conventional", "Synthetic Department",
                ],
                "entry": "Synthetic Channel",
                "before": "Cyan",
                "after": "Off",
            }, {
                "operation": "channel-alert-color",
                "kind": "conventional_channel",
                "parents": [
                    "Synthetic Favorites", "Synthetic Conventional", "Synthetic Department",
                ],
                "entry": "Off channel",
                "before": "Off",
                "after": "Red",
            }]
            assert store.get_profile(PROFILE_ID) == original
            assert _draft_post(
                client, enabled["draft"], "save", confirmation_token=review["confirmation_token"],
            ).json() == {"profile_id": PROFILE_ID, "revision": 2}
            for revision, content in ((1, baseline), (2, expected)):
                response = client.post(
                    _EXPORT_PATH, headers=_CREATION_HEADERS,
                    json={"profile_id": PROFILE_ID, "profile_revision": revision},
                )
                assert response.status_code == 200
                with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                    assert archive.read("favorites_lists/f_list.cfg") == catalog
                    assert archive.read("favorites_lists/f_000001.hpd") == content

    with FavoritesProfileStore(root) as reopened:
        assert reopened.get_profile(PROFILE_ID, revision=1) == original
        assert reopened.get_profile(PROFILE_ID).snapshot.documents[0].content == expected


def test_draft_reviews_and_exports_exact_channel_alert_pattern(tmp_path: Path) -> None:
    catalog = (_FIXTURE_ROOT / "synthetic-f_list.cfg").read_bytes()
    hpd = (_FIXTURE_ROOT / "synthetic-favorites.hpd").read_bytes()
    conventional = next(
        line for line in hpd.splitlines(keepends=True) if line.startswith(b"C-Freq\t")
    )
    named = conventional.replace(b"\tOff\tAuto\tOff\tOn\t", b"\t8\t7\tCyan\tFast Blink\t")
    off = conventional.replace(b"Synthetic Channel", b"Off channel")
    opaque = named.replace(b"Synthetic Channel", b"Opaque pattern").replace(
        b"Fast Blink", b"Future",
    )
    baseline = hpd.replace(conventional, named + off + opaque, 1)
    expected = baseline.replace(named, named.replace(b"\tFast Blink\t", b"\tSlow Blink\t"), 1)
    snapshot = FavoritesStorageSnapshot(
        catalog, (FavoritesStorageDocument("f_000001.hpd", baseline),),
    )
    root = tmp_path / "profiles"
    with FavoritesProfileStore(root, token_factory=lambda: PROFILE_ID) as store:
        original = store.create_profile("Portable", FavoritesProfileCompatibility.SDS100, snapshot)
        app = create_web_dashboard_app(
            lambda: pytest.fail("Draft alert pattern edits must not open the daemon"),
            lan_authentication=_authentication(),
            favorites_profile_store=store,
            favorites_profile_editing=True,
        )

        def edit(
            client: TestClient, state: dict, value: object, *, entry: str = "Synthetic Channel",
        ):
            node = next(node for node in state["nodes"] if node["name"] == entry)
            return _draft_post(
                client, state["draft"], "channel-alert-pattern",
                node_id=node["node_id"], value=value,
            )

        with (
            TestClient(app, base_url=ORIGIN) as client,
            TestClient(app, base_url=ORIGIN) as display,
        ):
            _login(client)
            _login(display, display=True)
            initial = _open_draft(client).json()
            eligible, = (node for node in initial["nodes"] if "channel_alert_pattern" in node)
            assert eligible["name"] == "Synthetic Channel"
            assert eligible["channel_alert_pattern"] == "Fast Blink"
            draft = initial["draft"]
            denied = client.post(
                f"{_DRAFT_PATH}/{draft['workspace_id']}/channel-alert-pattern",
                headers={**_CREATION_HEADERS, "Origin": "https://other.invalid"},
                json={
                    "revision": draft["revision"],
                    "node_id": eligible["node_id"],
                    "value": "Slow Blink",
                },
            )
            assert denied.status_code == 403
            assert edit(display, initial, "Slow Blink").status_code == 403
            for entry in ("Off channel", "Opaque pattern", "Synthetic Talkgroup"):
                assert edit(client, initial, "Slow Blink", entry=entry).status_code == 422
            for value in ("Fast Blink", "Off", "slow blink", "On ", "Future", 1, False, None):
                assert edit(client, initial, value).status_code == 422

            first = edit(client, initial, "Slow Blink")
            assert first.status_code == 200
            assert edit(client, initial, "On").status_code == 409
            temporary = edit(client, first.json(), "On").json()
            undone = _draft_post(client, temporary["draft"], "undo").json()
            channel = next(node for node in undone["nodes"] if node["name"] == "Synthetic Channel")
            assert channel["channel_alert_pattern"] == "Slow Blink"
            assert channel["channel_saved_settings"]["Alert pattern"] == "Slow Blink"
            assert channel["channel_saved_settings"]["Alert color"] == "Cyan"
            assert (channel["channel_alert_tone"], channel["channel_alert_volume"]) == ("8", "7")

            review = _draft_post(client, undone["draft"], "review").json()["review"]
            assert review["edits"] == [{
                "operation": "channel-alert-pattern",
                "kind": "conventional_channel",
                "parents": [
                    "Synthetic Favorites", "Synthetic Conventional", "Synthetic Department",
                ],
                "entry": "Synthetic Channel",
                "before": "Fast Blink",
                "after": "Slow Blink",
            }]
            assert store.get_profile(PROFILE_ID) == original
            assert _draft_post(
                client, undone["draft"], "save", confirmation_token=review["confirmation_token"],
            ).json() == {"profile_id": PROFILE_ID, "revision": 2}
            for revision, content in ((1, baseline), (2, expected)):
                response = client.post(
                    _EXPORT_PATH, headers=_CREATION_HEADERS,
                    json={"profile_id": PROFILE_ID, "profile_revision": revision},
                )
                assert response.status_code == 200
                with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                    assert archive.read("favorites_lists/f_list.cfg") == catalog
                    assert archive.read("favorites_lists/f_000001.hpd") == content

    with FavoritesProfileStore(root) as reopened:
        assert reopened.get_profile(PROFILE_ID, revision=1) == original
        assert reopened.get_profile(PROFILE_ID).snapshot.documents[0].content == expected


def test_draft_reviews_and_exports_named_service_types(tmp_path: Path) -> None:
    catalog = (_FIXTURE_ROOT / "synthetic-f_list.cfg").read_bytes()
    hpd = (_FIXTURE_ROOT / "synthetic-favorites.hpd").read_bytes()
    rows = hpd.splitlines(keepends=True)
    conventional = next(line for line in rows if line.startswith(b"C-Freq\t"))
    trunked = next(line for line in rows if line.startswith(b"TGID\t"))
    reserved = conventional.replace(b"Synthetic Channel", b"Reserved channel").replace(
        b"\tNFM\t\t2\t", b"\tNFM\t\t5\t",
    )
    unknown = trunked.replace(b"Synthetic Dispatch", b"Unknown talkgroup").replace(
        b"\tDIGITAL\t2\t", b"\tDIGITAL\t999\t",
    )
    baseline = hpd.replace(conventional, conventional + reserved, 1).replace(
        trunked, trunked + unknown, 1,
    )
    expected = baseline.replace(
        conventional, conventional.replace(b"\tNFM\t\t2\t", b"\tNFM\t\t3\t"), 1,
    ).replace(trunked, trunked.replace(b"\tDIGITAL\t2\t", b"\tDIGITAL\t217\t"), 1)
    snapshot = FavoritesStorageSnapshot(
        catalog, (FavoritesStorageDocument("f_000001.hpd", baseline),),
    )
    root = tmp_path / "profiles"
    with FavoritesProfileStore(root, token_factory=lambda: PROFILE_ID) as store:
        original = store.create_profile("Portable", FavoritesProfileCompatibility.SDS100, snapshot)
        app = create_web_dashboard_app(
            lambda: pytest.fail("Draft service type edits must not open the daemon"),
            lan_authentication=_authentication(),
            favorites_profile_store=store,
            favorites_profile_editing=True,
        )

        def edit(client: TestClient, state: dict, name: str, value: object):
            node = next(node for node in state["nodes"] if node["name"] == name)
            return _draft_post(
                client, state["draft"], "channel-service-type",
                node_id=node["node_id"], value=value,
            )

        with (
            TestClient(app, base_url=ORIGIN) as client,
            TestClient(app, base_url=ORIGIN) as other,
        ):
            _login(client)
            _login(other, display=True)
            preview = _open(client).json()
            assert "channel_service_types" not in preview
            workspace_id = preview["preview"]["workspace_id"]
            preview_nodes = client.get(
                f"{FAVORITES_PROFILE_PREVIEW_PATH}/{workspace_id}/revisions/0/nodes",
            ).json()
            assert "channel_service_types" not in preview_nodes
            assert all("channel_service_type" not in node for node in preview_nodes["nodes"])

            initial = _open_draft(client).json()
            choices = initial["channel_service_types"]
            reserved_ids = {5, 10, 18, 19, 27, 28, 35, 36}
            named_ids = (set(range(1, 38)) - reserved_ids) | set(range(208, 218))
            assert set(map(int, choices)) == named_ids
            assert (choices["2"], choices["3"], choices["217"]) == (
                "Law Dispatch", "Fire Dispatch", "Racing Teams",
            )
            nodes = {node["name"]: node for node in initial["nodes"]}
            assert nodes["Synthetic Channel"]["channel_service_type"] == "2"
            assert nodes["Synthetic Dispatch"]["channel_service_type"] == "2"
            for name, value in (("Reserved channel", "5"), ("Unknown talkgroup", "999")):
                assert "channel_service_type" not in nodes[name]
                assert nodes[name]["channel_saved_settings"]["Service type ID"] == value
                assert edit(client, initial, name, "3").status_code == 422

            forbidden = client.post(
                f"{_DRAFT_PATH}/{initial['draft']['workspace_id']}/channel-service-type",
                headers={**_CREATION_HEADERS, "Origin": "https://other.invalid"},
                json={
                    "revision": 0, "node_id": nodes["Synthetic Channel"]["node_id"], "value": "3",
                },
            )
            assert forbidden.status_code == 403
            assert edit(other, initial, "Synthetic Channel", "3").status_code == 403
            for value in ("2", "03", "3 ", "218", "999", "Fire Dispatch", 3, False, None):
                assert edit(client, initial, "Synthetic Channel", value).status_code == 422
            for value in map(str, sorted(reserved_ids)):
                assert edit(client, initial, "Synthetic Dispatch", value).status_code == 422

            first = edit(client, initial, "Synthetic Channel", "3")
            assert first.status_code == 200
            assert edit(client, initial, "Synthetic Dispatch", "217").status_code == 409
            temporary = edit(client, first.json(), "Synthetic Dispatch", "4").json()
            undone = _draft_post(client, temporary["draft"], "undo").json()
            restored = next(
                node for node in undone["nodes"] if node["name"] == "Synthetic Dispatch"
            )
            assert restored["channel_service_type"] == "2"
            final = edit(client, undone, "Synthetic Dispatch", "217").json()
            review = _draft_post(client, final["draft"], "review").json()["review"]
            assert [
                (item["operation"], item["kind"], item["before"], item["after"])
                for item in review["edits"]
            ] == [
                ("channel-service-type", "conventional_channel", "2", "3"),
                ("channel-service-type", "trunk_channel", "2", "217"),
            ]
            assert store.get_profile(PROFILE_ID) == original
            assert _draft_post(
                client, final["draft"], "save", confirmation_token=review["confirmation_token"],
            ).json() == {"profile_id": PROFILE_ID, "revision": 2}
            for revision, content in ((1, baseline), (2, expected)):
                response = client.post(
                    _EXPORT_PATH, headers=_CREATION_HEADERS,
                    json={"profile_id": PROFILE_ID, "profile_revision": revision},
                )
                assert response.status_code == 200
                with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                    assert archive.read("favorites_lists/f_list.cfg") == catalog
                    assert archive.read("favorites_lists/f_000001.hpd") == content

    with FavoritesProfileStore(root) as reopened:
        assert reopened.get_profile(PROFILE_ID, revision=1) == original
        assert reopened.get_profile(PROFILE_ID).snapshot.documents[0].content == expected


def test_draft_reviews_and_exports_channel_number_tags(tmp_path: Path) -> None:
    catalog = (_FIXTURE_ROOT / "synthetic-f_list.cfg").read_bytes()
    hpd = (_FIXTURE_ROOT / "synthetic-favorites.hpd").read_bytes()
    lines = hpd.splitlines(keepends=True)
    tag_changes = (
        (5, 16, "Synthetic Channel", "conventional_channel", "0"),
        (14, 14, "Synthetic Dispatch", "trunk_channel", "999"),
    )
    for index, field, _, _, value in tag_changes:
        fields = lines[index].split(b"\t")
        assert fields[field] == b"Off"
        fields[field] = value.encode("ascii")
        lines[index] = b"\t".join(fields)
    expected = b"".join(lines)
    snapshot = FavoritesStorageSnapshot(catalog, (FavoritesStorageDocument("f_000001.hpd", hpd),))

    with FavoritesProfileStore(tmp_path / "profiles", token_factory=lambda: PROFILE_ID) as store:
        original = store.create_profile("Numbered", FavoritesProfileCompatibility.SDS200, snapshot)
        app = create_web_dashboard_app(
            lambda: pytest.fail("Draft number tags must not open the daemon"),
            lan_authentication=_authentication(),
            favorites_profile_store=store,
            favorites_profile_editing=True,
        )

        def edit(client: TestClient, state: dict, name: str, value: object):
            node = next(node for node in state["nodes"] if node["name"] == name)
            return _draft_post(
                client, state["draft"], "channel-number-tag", node_id=node["node_id"], value=value,
            )

        with (
            TestClient(app, base_url=ORIGIN) as client,
            TestClient(app, base_url=ORIGIN) as display,
        ):
            _login(client)
            _login(display, display=True)
            preview = _open(client).json()["preview"]
            nodes = client.get(
                f"{FAVORITES_PROFILE_PREVIEW_PATH}/{preview['workspace_id']}/revisions/0/nodes",
            ).json()["nodes"]
            assert all("channel_number_tag" not in node for node in nodes)
            initial = _open_draft(client).json()
            projected = {row["name"]: row["channel_number_tag"] for row in initial["nodes"]
                         if "channel_number_tag" in row}
            assert projected == {"Synthetic Channel": "Off", "Synthetic Dispatch": "Off"}
            assert edit(display, initial, "Synthetic Dispatch", "999").status_code == 403
            for malformed in (0, None, False, "off", "1000", "1\t2"):
                assert edit(client, initial, "Synthetic Channel", malformed).status_code == 422

            first = edit(client, initial, "Synthetic Channel", "0")
            assert first.status_code == 200
            assert edit(client, initial, "Synthetic Dispatch", "999").status_code == 409
            pending = edit(client, first.json(), "Synthetic Dispatch", "8").json()
            undone = _draft_post(client, pending["draft"], "undo").json()
            final = edit(client, undone, "Synthetic Dispatch", "999").json()
            review = _draft_post(client, final["draft"], "review").json()["review"]
            expected_edits = [
                ("channel-number-tag", kind, "Off", value)
                for _, _, _, kind, value in tag_changes
            ]
            assert [
                (item["operation"], item["kind"], item["before"], item["after"])
                for item in review["edits"]
            ] == expected_edits
            assert store.get_profile(PROFILE_ID) == original
            assert _draft_post(
                client, final["draft"], "save", confirmation_token=review["confirmation_token"],
            ).json() == {"profile_id": PROFILE_ID, "revision": 2}
            for revision, hpd_bytes in ((1, hpd), (2, expected)):
                response = client.post(
                    _EXPORT_PATH, headers=_CREATION_HEADERS,
                    json={"profile_id": PROFILE_ID, "profile_revision": revision},
                )
                assert response.status_code == 200
                with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                    assert archive.read("favorites_lists/f_list.cfg") == catalog
                    assert archive.read("favorites_lists/f_000001.hpd") == hpd_bytes


def _p25_talkgroup_draft_snapshot(
    *, include_delay_controls: bool = False,
) -> tuple[FavoritesStorageSnapshot, bytes]:
    catalog = (_FIXTURE_ROOT / "synthetic-f_list.cfg").read_bytes()
    hpd = (_FIXTURE_ROOT / "synthetic-favorites.hpd").read_bytes()
    lines = hpd.splitlines(keepends=True)
    trunk = next(line for line in lines if line.startswith(b"Trunk\t"))
    department = next(line for line in lines if line.startswith(b"T-Group\t"))
    normal = next(line for line in lines if line.startswith(b"TGID\t"))
    assert normal.endswith(b"\tAny\r\n")

    def named(row: bytes, name: bytes) -> bytes:
        fields = row.split(b"\t")
        fields[3] = name
        return b"\t".join(fields)

    unknown = named(normal, b"Unknown slot").replace(b"\tAny\r\n", b"\tFuture\r\n")
    bound = named(normal, b"Bound channel").replace(b"TGID\t\t\t", b"TGID\tTid=1\t\t")
    individual = named(normal, b"Individual ID").replace(b"\t1000\t", b"\ti1000\t")
    bound_group = named(department, b"Bound group").replace(
        b"T-Group\t\t\t", b"T-Group\t\tTrunkId=7\t",
    )
    intervening = named(department, b"Intervening group") + b"FutureField\tOpaque\n"
    digital_other = named(trunk, b"DMR").replace(b"P25Standard", b"MotoTrbo")
    bound_trunk = named(trunk, b"Bound P25").replace(b"Trunk\t\t\t", b"Trunk\tTrunkId=7\t\t")
    delay_controls: tuple[bytes, ...] = ()
    if include_delay_controls:
        delay_controls = (
            named(normal, b"Unknown delay").replace(
                b"\tDIGITAL\t2\t2\t", b"\tDIGITAL\t2\tFuture\t",
            ),
            named(normal, b"Signed delay").replace(b"\tDIGITAL\t2\t2\t", b"\tDIGITAL\t2\t-5\t"),
        )
    baseline = hpd + b"".join((
        named(department, b"Extra talkgroups"), unknown, bound, individual, *delay_controls,
        bound_group, named(normal, b"Bound group child"),
        intervening, named(normal, b"Intervening row child"),
        digital_other, department, named(normal, b"DMR child"),
        bound_trunk, department, named(normal, b"Bound system child"),
    ))
    return FavoritesStorageSnapshot(
        catalog, (FavoritesStorageDocument("f_000001.hpd", baseline),),
    ), normal


def test_draft_edits_only_owned_p25_tdma_slots_and_exports_exact_bytes(tmp_path: Path) -> None:
    snapshot, normal = _p25_talkgroup_draft_snapshot()
    catalog = snapshot.catalog_bytes
    baseline = snapshot.documents[0].content
    expected = baseline.replace(normal, normal.replace(b"\tAny\r\n", b"\t2\r\n"), 1)

    def node(state: dict, name: str) -> dict:
        return next(item for item in state["nodes"] if item["name"] == name)

    def edit(client: TestClient, state: dict, value: object, name: str = "Synthetic Dispatch"):
        return _draft_post(
            client, state["draft"], "channel-tdma-slot", node_id=node(state, name)["node_id"],
            value=value,
        )

    with FavoritesProfileStore(tmp_path / "profiles", token_factory=lambda: PROFILE_ID) as store:
        original = store.create_profile("Slots", FavoritesProfileCompatibility.SDS100, snapshot)
        app = create_web_dashboard_app(
            lambda: pytest.fail("Draft TDMA slots must not open the daemon"),
            lan_authentication=_authentication(),
            favorites_profile_store=store,
            favorites_profile_editing=True,
        )
        with (
            TestClient(app, base_url=ORIGIN) as client,
            TestClient(app, base_url=ORIGIN) as display,
            TestClient(app, base_url=ORIGIN) as other_operator,
        ):
            _login(client)
            _login(display, display=True)
            _login(other_operator)
            preview = _open(client).json()["preview"]
            preview_nodes = client.get(
                f"{FAVORITES_PROFILE_PREVIEW_PATH}/{preview['workspace_id']}/revisions/0/nodes",
            ).json()["nodes"]
            assert all("channel_tdma_slot" not in item for item in preview_nodes)

            initial = _open_draft(client).json()
            assert {
                item["name"]: item["channel_tdma_slot"]
                for item in initial["nodes"] if "channel_tdma_slot" in item
            } == {"Synthetic Dispatch": "Any"}
            assert edit(display, initial, "1").status_code == 403
            assert edit(other_operator, initial, "1").status_code == 404
            for name in (
                "Synthetic Channel", "Synthetic Talkgroup", "Unknown slot", "Bound channel",
                "Individual ID", "Bound group child", "Intervening row child", "DMR child",
                "Bound system child",
            ):
                assert edit(client, initial, "1", name).status_code == 422, name
            for malformed in (1, None, False, "", "Any", "any", "01", "3", "1\t2"):
                assert edit(client, initial, malformed).status_code == 422, malformed

            first = edit(client, initial, "1")
            assert first.status_code == 200
            assert node(first.json(), "Synthetic Dispatch")["channel_tdma_slot"] == "1"
            assert edit(client, initial, "2").status_code == 409
            inverse = edit(client, first.json(), "Any")
            assert inverse.status_code == 200
            assert inverse.json()["draft"]["dirty"] is False
            assert node(inverse.json(), "Synthetic Dispatch")["channel_tdma_slot"] == "Any"
            previous = _draft_post(client, inverse.json()["draft"], "undo").json()
            assert node(previous, "Synthetic Dispatch")["channel_tdma_slot"] == "1"
            undone = _draft_post(client, previous["draft"], "undo").json()
            assert undone["draft"]["dirty"] is False
            assert node(undone, "Synthetic Dispatch")["channel_tdma_slot"] == "Any"

            final = edit(client, undone, "2")
            assert final.status_code == 200
            assert node(final.json(), "Synthetic Dispatch")["channel_tdma_slot"] == "2"
            draft = final.json()["draft"]
            review = _draft_post(client, draft, "review").json()["review"]
            assert review["edits"] == [{
                "operation": "channel-tdma-slot", "kind": "trunk_channel",
                "parents": ["Synthetic Favorites", "Synthetic P25", "Synthetic Talkgroups"],
                "entry": "Synthetic Dispatch", "before": "Any", "after": "2",
            }]
            assert store.get_profile(PROFILE_ID) == original
            assert _draft_post(
                client, draft, "save", confirmation_token=review["confirmation_token"],
            ).json() == {"profile_id": PROFILE_ID, "revision": 2}
            for revision, hpd_bytes in ((1, baseline), (2, expected)):
                response = client.post(
                    _EXPORT_PATH, headers=_CREATION_HEADERS,
                    json={"profile_id": PROFILE_ID, "profile_revision": revision},
                )
                assert response.status_code == 200
                with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                    assert archive.read("favorites_lists/f_list.cfg") == catalog
                    assert archive.read("favorites_lists/f_000001.hpd") == hpd_bytes


def test_draft_reviews_and_exports_owned_p25_alert_light(tmp_path: Path) -> None:
    snapshot, normal = _p25_talkgroup_draft_snapshot()
    existing = b"\t0\tOff\tAuto\tOff\tOn\t"
    paired = b"\t-2\t8\t7\tBlue\tOn\t"
    selected = normal.replace(existing, paired, 1)
    assert selected != normal
    opaque_color = selected.replace(b"Synthetic Dispatch", b"Opaque color").replace(
        b"\tBlue\t", b"\tAmber\t", 1,
    )
    opaque_pattern = selected.replace(b"Synthetic Dispatch", b"Opaque pattern").replace(
        b"\tOn\t", b"\tPulse\t", 1,
    )
    baseline = snapshot.documents[0].content.replace(
        normal, selected + opaque_color + opaque_pattern, 1,
    )
    expected = baseline.replace(
        selected, selected.replace(paired, b"\t-2\t8\t7\tRed\tFast Blink\t", 1), 1,
    )
    snapshot = FavoritesStorageSnapshot(
        snapshot.catalog_bytes, (FavoritesStorageDocument("f_000001.hpd", baseline),),
    )

    def node(state: dict, name: str = "Synthetic Dispatch") -> dict:
        return next(item for item in state["nodes"] if item["name"] == name)

    def edit(client: TestClient, state: dict, field: str, value: object, **target):
        return _draft_post(
            client, state["draft"], f"channel-alert-{field}",
            node_id=node(state, **target)["node_id"], value=value,
        )

    with FavoritesProfileStore(tmp_path / "profiles", token_factory=lambda: PROFILE_ID) as store:
        original = store.create_profile("Lights", FavoritesProfileCompatibility.SDS100, snapshot)
        app = create_web_dashboard_app(
            lambda: pytest.fail("Saved P25 alert lights must not open the daemon"),
            lan_authentication=_authentication(),
            favorites_profile_store=store,
            favorites_profile_editing=True,
        )
        with (
            TestClient(app, base_url=ORIGIN) as client,
            TestClient(app, base_url=ORIGIN) as display,
            TestClient(app, base_url=ORIGIN) as other_operator,
        ):
            _login(client)
            _login(display, display=True)
            _login(other_operator)
            initial = _open_draft(client).json()
            assert node(initial)["channel_alert_color"] == "Blue"
            assert node(initial)["channel_alert_pattern"] == "On"
            for field, value in (("color", "Red"), ("pattern", "Fast Blink")):
                assert edit(display, initial, field, value).status_code == 403
                assert edit(other_operator, initial, field, value).status_code == 404
                for name in (
                    "Synthetic Talkgroup", "Unknown slot", "Bound channel", "Individual ID",
                    "Bound group child", "Intervening row child", "DMR child", "Bound system child",
                    "Opaque color", "Opaque pattern",
                ):
                    assert f"channel_alert_{field}" not in node(initial, name)
                    assert edit(client, initial, field, value, name=name).status_code == 422, name
            assert node(initial, "Opaque color")["channel_saved_settings"]["Alert color"] == "Amber"
            opaque_settings = node(initial, "Opaque pattern")["channel_saved_settings"]
            assert opaque_settings["Alert pattern"] == "Pulse"
            for color in ("Blue", "red", "Red ", "Amber", 1, False, None):
                assert edit(client, initial, "color", color).status_code == 422
            for pattern in ("On", "Off", "fast blink", "Fast Blink ", "Pulse", False, None):
                assert edit(client, initial, "pattern", pattern).status_code == 422

            disabled = edit(client, initial, "color", "Off")
            assert disabled.status_code == 200
            assert edit(client, initial, "pattern", "Slow Blink").status_code == 409
            off = disabled.json()
            assert node(off)["channel_alert_color"] == "Off"
            assert "channel_alert_pattern" not in node(off)
            assert node(off)["channel_saved_settings"]["Alert pattern"] == "On"
            assert edit(client, off, "pattern", "Fast Blink").status_code == 422
            restored = _draft_post(client, off["draft"], "undo").json()
            assert node(restored)["channel_alert_color"] == "Blue"
            assert node(restored)["channel_alert_pattern"] == "On"

            color = edit(client, restored, "color", "Red").json()
            pattern = edit(client, color, "pattern", "Fast Blink").json()
            temporary = edit(client, pattern, "pattern", "Slow Blink").json()
            final = _draft_post(client, temporary["draft"], "undo").json()
            assert node(final)["channel_alert_color"] == "Red"
            assert node(final)["channel_alert_pattern"] == "Fast Blink"
            assert node(final)["channel_tdma_slot"] == "Any"
            review = _draft_post(client, final["draft"], "review").json()["review"]
            assert review["edits"] == [{
                "operation": operation, "kind": "trunk_channel",
                "parents": ["Synthetic Favorites", "Synthetic P25", "Synthetic Talkgroups"],
                "entry": "Synthetic Dispatch", "before": before, "after": after,
            } for operation, before, after in (
                ("channel-alert-color", "Blue", "Red"),
                ("channel-alert-pattern", "On", "Fast Blink"),
            )]
            assert store.get_profile(PROFILE_ID) == original
            saved = _draft_post(
                client, final["draft"], "save", confirmation_token=review["confirmation_token"],
            )
            assert saved.json() == {"profile_id": PROFILE_ID, "revision": 2}
            for revision, hpd in ((1, baseline), (2, expected)):
                export = client.post(
                    _EXPORT_PATH, headers=_CREATION_HEADERS,
                    json={"profile_id": PROFILE_ID, "profile_revision": revision},
                )
                assert export.status_code == 200
                with zipfile.ZipFile(io.BytesIO(export.content)) as archive:
                    assert archive.read("favorites_lists/f_list.cfg") == snapshot.catalog_bytes
                    assert archive.read("favorites_lists/f_000001.hpd") == hpd


def test_draft_reviews_and_exports_owned_p25_talkgroup_delay(tmp_path: Path) -> None:
    snapshot, normal = _p25_talkgroup_draft_snapshot(include_delay_controls=True)
    baseline = snapshot.documents[0].content
    existing = b"\tDIGITAL\t2\t2\t0\t"
    changed = b"\tDIGITAL\t2\t5\t0\t"
    assert existing in normal
    expected = baseline.replace(normal, normal.replace(existing, changed, 1), 1)
    talkgroup = "Synthetic Dispatch"

    def node(state: dict, name: str = talkgroup) -> dict:
        return next(item for item in state["nodes"] if item["name"] == name)

    def edit(client: TestClient, state: dict, value: object, name: str = talkgroup):
        return _draft_post(
            client, state["draft"], "channel-delay", node_id=node(state, name)["node_id"],
            value=value,
        )

    with FavoritesProfileStore(tmp_path / "profiles", token_factory=lambda: PROFILE_ID) as store:
        original = store.create_profile("Delays", FavoritesProfileCompatibility.SDS100, snapshot)
        app = create_web_dashboard_app(
            lambda: pytest.fail("Saved Favorites delay edits must not open the daemon"),
            lan_authentication=_authentication(),
            favorites_profile_store=store,
            favorites_profile_editing=True,
        )
        with (
            TestClient(app, base_url=ORIGIN) as client,
            TestClient(app, base_url=ORIGIN) as display,
            TestClient(app, base_url=ORIGIN) as other_operator,
        ):
            _login(client)
            _login(display, display=True)
            _login(other_operator)
            preview = _open(client).json()["preview"]
            nodes = client.get(
                f"{FAVORITES_PROFILE_PREVIEW_PATH}/{preview['workspace_id']}/revisions/0/nodes",
            ).json()["nodes"]
            assert all("channel_delay" not in item for item in nodes)
            initial = _open_draft(client).json()
            assert {
                item["name"]: item["channel_delay"]
                for item in initial["nodes"] if "channel_delay" in item
            } == {"Synthetic Channel": "2", talkgroup: "2"}
            assert edit(display, initial, "5").status_code == 403
            assert edit(other_operator, initial, "5").status_code == 404
            for name in (
                "Synthetic Talkgroup", "Unknown slot", "Bound channel", "Individual ID",
                "Bound group child", "Intervening row child", "DMR child", "Bound system child",
                "Unknown delay", "Signed delay",
            ):
                assert edit(client, initial, "5", name).status_code == 422, name
            for invalid in (5, None, False, "", "-10", "-5", "+5", "05", "5.0", "6", "2"):
                assert edit(client, initial, invalid).status_code == 422, invalid

            first = edit(client, initial, "5")
            assert first.status_code == 200
            assert node(first.json())["channel_delay"] == "5"
            assert node(first.json())["channel_tdma_slot"] == "Any"
            assert edit(client, initial, "0").status_code == 409
            zero = edit(client, first.json(), "0")
            assert zero.status_code == 200
            assert node(zero.json())["channel_delay"] == "0"
            inverse = edit(client, zero.json(), "2")
            assert inverse.status_code == 200
            assert inverse.json()["draft"]["dirty"] is False
            first_undo = _draft_post(client, inverse.json()["draft"], "undo").json()
            assert node(first_undo)["channel_delay"] == "0"
            final = _draft_post(client, first_undo["draft"], "undo").json()
            assert node(final)["channel_delay"] == "5"
            draft = final["draft"]
            review = _draft_post(client, draft, "review").json()["review"]
            assert review["edits"] == [{
                "operation": "channel-delay", "kind": "trunk_channel",
                "parents": ["Synthetic Favorites", "Synthetic P25", "Synthetic Talkgroups"],
                "entry": talkgroup, "before": "2", "after": "5",
            }]
            assert store.get_profile(PROFILE_ID) == original
            assert _draft_post(
                client, draft, "save", confirmation_token=review["confirmation_token"],
            ).json() == {"profile_id": PROFILE_ID, "revision": 2}
            for revision, hpd_bytes in ((1, baseline), (2, expected)):
                response = client.post(
                    _EXPORT_PATH, headers=_CREATION_HEADERS,
                    json={"profile_id": PROFILE_ID, "profile_revision": revision},
                )
                assert response.status_code == 200
                with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                    assert archive.read("favorites_lists/f_list.cfg") == snapshot.catalog_bytes
                    assert archive.read("favorites_lists/f_000001.hpd") == hpd_bytes


def test_draft_creates_donor_free_conventional_channels_with_exact_exports(tmp_path: Path) -> None:
    catalog = (_FIXTURE_ROOT / "synthetic-f_list.cfg").read_bytes()
    hpd = (_FIXTURE_ROOT / "synthetic-favorites.hpd").read_bytes()
    lines = hpd.splitlines(keepends=True)
    group = next(line for line in lines if line.startswith(b"C-Group\t"))
    donor = next(line for line in lines if line.startswith(b"C-Freq\t"))
    empty = group.replace(b"Synthetic Department", b"Empty Department", 1)
    bound = group.replace(b"Synthetic Department", b"Bound Department", 1).replace(
        b"C-Group\t\t\t", b"C-Group\tGroupId=1\t\t", 1,
    )
    baseline = hpd.replace(donor, donor + empty + bound + b"FutureField\tOpaque\n", 1)
    populated_row = (
        b"C-Freq\t\t\tAdded Populated\tOff\t155125000\tAUTO\t\t3\tOff\t2\t0"
        b"\tOff\tAuto\tOff\tOn\tOff\tOff\r\n"
    )
    empty_row = (
        b"C-Freq\t\t\tAdded Empty\tOff\t154625000\tAUTO\t\t208\tOff\t2\t0"
        b"\tOff\tAuto\tOff\tOn\tOff\tOff\r\n"
    )
    intended = baseline.replace(donor, donor + populated_row, 1).replace(
        empty, empty + empty_row, 1,
    )

    def node(state: dict, name: str) -> dict:
        return next(node for node in state["nodes"] if node["name"] == name)

    def create(
        client: TestClient, state: dict, *, department: str = "Synthetic Department", **updates,
    ):
        body = {
            "node_id": node(state, department)["node_id"],
            "name": "Added Populated", "value": "155.125000", "service_type": "3",
        }
        return _draft_post(client, state["draft"], "create-channel", **(body | updates))

    with FavoritesProfileStore(tmp_path / "profiles", token_factory=lambda: PROFILE_ID) as store:
        snapshot = FavoritesStorageSnapshot(
            catalog, (FavoritesStorageDocument("f_000001.hpd", baseline),),
        )
        store.create_profile("Portable", FavoritesProfileCompatibility.SDS100, snapshot)
        app = create_web_dashboard_app(
            lambda: pytest.fail("A draft creation must not open the daemon"),
            lan_authentication=_authentication(),
            favorites_profile_store=store,
            favorites_profile_editing=True,
        )
        with (
            TestClient(app, base_url=ORIGIN) as client,
            TestClient(app, base_url=ORIGIN) as display,
        ):
            _login(client)
            _login(display, display=True)
            initial = _open_draft(client).json()
            empty_node = node(initial, "Empty Department")
            populated_node = node(initial, "Synthetic Department")
            assert empty_node["can_create_channel"] is True
            assert empty_node["can_receive_channel_copy"] is True
            assert populated_node["can_create_channel"] is True
            assert "can_receive_channel_copy" not in populated_node
            assert "can_create_channel" not in node(initial, "Bound Department")
            assert create(display, initial).status_code == 403
            assert create(client, initial, department="Bound Department").status_code == 422
            assert create(client, initial, department="Synthetic Channel").status_code == 422
            for value in ("", "0.000000", "-155", "155.1MHz", "155.1234567", 155):
                assert create(client, initial, value=value).status_code == 422
            for service_type in ("", "03", "5", "218", "Fire Dispatch", 3):
                assert create(client, initial, service_type=service_type).status_code == 422
            for name in (" ", "Bad\tName", "Ü", "a" * 65):
                assert create(client, initial, name=name).status_code == 422
            endpoint = f"{_DRAFT_PATH}/{initial['draft']['workspace_id']}/create-channel"
            assert client.post(
                endpoint,
                headers={**_CREATION_HEADERS, "Origin": "https://other.invalid"},
                json={
                    "revision": 0, "node_id": populated_node["node_id"],
                    "name": "Cross origin", "value": "155.125", "service_type": "3",
                },
            ).status_code == 403

            added = create(client, initial)
            assert added.status_code == 200
            first = added.json()
            assert node(first, "Added Populated")["parent_node_id"] == (
                node(first, "Synthetic Department")["node_id"]
            )
            assert create(client, initial).status_code == 409
            assert create(client, first, node_id=populated_node["node_id"]).status_code == 404
            removal = _draft_post(client, first["draft"], "undo")
            assert removal.status_code == 200
            undone = removal.json()
            assert undone["draft"]["dirty"] is False
            assert "Added Populated" not in {item["name"] for item in undone["nodes"]}

            populated = create(client, undone).json()
            second = create(
                client, populated, department="Empty Department", name="Added Empty",
                value="154.625", service_type="208",
            )
            assert second.status_code == 200
            final = second.json()
            assert node(final, "Added Empty")["parent_node_id"] == (
                node(final, "Empty Department")["node_id"]
            )
            assert "can_receive_channel_copy" not in node(final, "Empty Department")
            review = _draft_post(client, final["draft"], "review").json()["review"]
            assert review["blocked"] is False
            for edit, label, parent, frequency, service_type in zip(
                review["edits"], ("Added Populated", "Added Empty"),
                ("Synthetic Department", "Empty Department"), ("155.125", "154.625"),
                ("3", "208"), strict=True,
            ):
                assert edit["operation"] == "create-channel" and edit["before"] is None
                assert edit["after"] == label and edit["parents"][-1] == parent
                assert edit["channel_creation"]["channel_value"] == frequency
                assert {
                    item["name"]: item["value"] for item in edit["channel_creation"]["settings"]
                } == {
                    "Avoid": "Off", "Modulation": "AUTO", "Audio option": "",
                    "Service type ID": service_type, "Attenuator": "Off", "Delay": "2",
                    "Volume offset": "0", "Alert tone": "Off", "Alert volume": "Auto",
                    "Alert color": "Off", "Alert pattern": "On", "Number tag": "Off",
                    "Priority channel": "Off",
                }
            assert store.get_profile(PROFILE_ID).snapshot == snapshot
            assert _draft_post(
                client, final["draft"], "save", confirmation_token=review["confirmation_token"],
            ).json() == {"profile_id": PROFILE_ID, "revision": 2}
            for revision, data in ((1, baseline), (2, intended)):
                exported = client.post(
                    _EXPORT_PATH, headers=_CREATION_HEADERS,
                    json={"profile_id": PROFILE_ID, "profile_revision": revision},
                )
                assert exported.status_code == 200
                with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
                    assert archive.read("favorites_lists/f_list.cfg") == catalog
                    assert archive.read("favorites_lists/f_000001.hpd") == data


def test_draft_creates_only_standard_unbound_p25_talkgroups_with_exact_exports(
    tmp_path: Path,
) -> None:
    catalog = (_FIXTURE_ROOT / "synthetic-f_list.cfg").read_bytes()
    hpd = (_FIXTURE_ROOT / "synthetic-favorites.hpd").read_bytes()
    lines = hpd.splitlines(keepends=True)
    trunk = next(line for line in lines if line.startswith(b"Trunk\t"))
    department = next(line for line in lines if line.startswith(b"T-Group\t"))
    donor, extended = (line for line in lines if line.startswith(b"TGID\t"))

    def group(name: bytes) -> bytes:
        return department.replace(b"Synthetic Talkgroups", name, 1)

    empty = group(b"Empty P25")
    populated = donor.replace(b"\r\n", b"\n")
    bound = group(b"Bound department").replace(b"T-Group\t\t\t", b"T-Group\tTGroupId=9\t\t")
    group_with_parent_id = group(b"Explicit parent").replace(
        b"T-Group\t\t\t", b"T-Group\t\tTrunkId=1\t",
    )
    bound_channel = donor.replace(b"TGID\t\t\t", b"TGID\tTid=1\t\t")
    unknown_between = b"FutureField\tRetain this exactly\r\n"
    new_groups = (
        empty + bound + group_with_parent_id + group(b"Mixed ownership") + bound_channel
        + group(b"Extended group") + extended
        + group(b"Intervening row") + unknown_between + donor
        + group(b"Rectangle group").replace(b"\tCircle\t", b"\tRectangles\t")
    )
    dmr = trunk.replace(b"Synthetic P25", b"Synthetic DMR").replace(b"P25Standard", b"MotoTrbo")
    bound_system = trunk.replace(b"Trunk\t\t\t", b"Trunk\tTrunkId=7\t\t")
    baseline = hpd.replace(donor + extended, populated + new_groups, 1) + (
        dmr + group(b"DMR department") + bound_system + group(b"Bound system department")
    )
    added_to_populated = (
        b"TGID\t\t\tAdded Populated P25\tOff\t2201\tDIGITAL\t3\t2\t0"
        b"\tOff\tAuto\tOff\tOn\tOff\tOff\tAny\n"
    )
    added_to_empty = (
        b"TGID\t\t\tAdded Empty P25\tOff\t65534\tDIGITAL\t208\t2\t0"
        b"\tOff\tAuto\tOff\tOn\tOff\tOff\tAny\r\n"
    )
    intended = baseline.replace(populated, populated + added_to_populated, 1).replace(
        empty, empty + added_to_empty, 1,
    )

    def node(state: dict, name: str) -> dict:
        return next(node for node in state["nodes"] if node["name"] == name)

    def create(client: TestClient, state: dict, *, group: str = "Synthetic Talkgroups", **updates):
        body = {
            "node_id": node(state, group)["node_id"],
            "name": "Added Populated P25", "value": "2201", "service_type": "3",
        }
        return _draft_post(client, state["draft"], "create-channel", **(body | updates))

    with FavoritesProfileStore(tmp_path / "profiles", token_factory=lambda: PROFILE_ID) as store:
        snapshot = FavoritesStorageSnapshot(
            catalog, (FavoritesStorageDocument("f_000001.hpd", baseline),),
        )
        store.create_profile("Portable", FavoritesProfileCompatibility.SDS100, snapshot)
        app = create_web_dashboard_app(
            lambda: pytest.fail("Draft talkgroup creation must not open the daemon"),
            lan_authentication=_authentication(),
            favorites_profile_store=store,
            favorites_profile_editing=True,
        )
        with (
            TestClient(app, base_url=ORIGIN) as client,
            TestClient(app, base_url=ORIGIN) as display,
        ):
            _login(client)
            _login(display, display=True)
            initial = _open_draft(client).json()
            assert node(initial, "Synthetic Talkgroups")["can_create_channel"] is True
            assert node(initial, "Empty P25")["can_create_channel"] is True
            assert node(initial, "Empty P25")["can_receive_channel_copy"] is True
            for group_name in (
                "Bound department", "Explicit parent", "Mixed ownership", "Extended group",
                "Intervening row", "Rectangle group", "DMR department", "Bound system department",
            ):
                assert "can_create_channel" not in node(initial, group_name)
                assert create(client, initial, group=group_name).status_code == 422
            for value in (
                "0", "65535", "65536", "-1", "0001", "1.0", "i2201", "00-01-1", "0-01-001",
            ):
                assert create(client, initial, value=value).status_code == 422
            assert create(client, initial, service_type="218").status_code == 422
            assert create(display, initial).status_code == 403
            first = create(client, initial, value="1")
            assert first.status_code == 200
            assert node(first.json(), "Added Populated P25")["parent_node_id"] == (
                node(first.json(), "Synthetic Talkgroups")["node_id"]
            )
            assert create(client, initial).status_code == 409
            undone = _draft_post(client, first.json()["draft"], "undo").json()
            assert undone["draft"]["dirty"] is False
            stale_node_id = node(initial, "Empty P25")["node_id"]
            assert create(client, undone, node_id=stale_node_id).status_code == 404
            populated_state = create(client, undone).json()
            second = create(
                client, populated_state, group="Empty P25", name="Added Empty P25",
                value="65534", service_type="208",
            )
            assert second.status_code == 200
            final = second.json()
            assert node(final, "Added Empty P25")["parent_node_id"] == (
                node(final, "Empty P25")["node_id"]
            )
            assert "can_receive_channel_copy" not in node(final, "Empty P25")
            review = _draft_post(client, final["draft"], "review").json()["review"]
            assert review["blocked"] is False
            for edit, group_name, value, service_type in zip(
                review["edits"], ("Synthetic Talkgroups", "Empty P25"),
                ("2201", "65534"), ("3", "208"), strict=True,
            ):
                assert edit["operation"] == "create-channel"
                assert edit["kind"] == "trunk_channel" and edit["before"] is None
                assert edit["parents"][-1] == group_name
                assert edit["channel_creation"]["channel_value"] == value
                assert {
                    item["name"]: item["value"] for item in edit["channel_creation"]["settings"]
                } == {
                    "Avoid": "Off", "Audio type": "DIGITAL", "Service type ID": service_type,
                    "Delay": "2", "Volume offset": "0", "Alert tone": "Off",
                    "Alert volume": "Auto", "Alert color": "Off", "Alert pattern": "On",
                    "Number tag": "Off", "Priority channel": "Off", "TDMA slot": "Any",
                }
            assert store.get_profile(PROFILE_ID).snapshot == snapshot
            assert _draft_post(
                client, final["draft"], "save", confirmation_token=review["confirmation_token"],
            ).json() == {"profile_id": PROFILE_ID, "revision": 2}
            for revision, data in ((1, baseline), (2, intended)):
                exported = client.post(
                    _EXPORT_PATH, headers=_CREATION_HEADERS,
                    json={"profile_id": PROFILE_ID, "profile_revision": revision},
                )
                assert exported.status_code == 200
                with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
                    assert archive.read("favorites_lists/f_list.cfg") == catalog
                    assert archive.read("favorites_lists/f_000001.hpd") == data


@pytest.mark.parametrize(
    ("same_name", "neighbor_file", "neighbor_label"),
    [
        (True, "f_000010.hpd", "f_000010.hpd"),
        (False, "f_000010.hpd", None),
        (True, "marker<literal>.hpd", None),
        (True, "CON.hpd", None),
    ],
)
def test_draft_creation_identifies_only_same_named_favorites_lists(
    tmp_path: Path, same_name: bool, neighbor_file: str, neighbor_label: str | None,
) -> None:
    catalog = (_FIXTURE_ROOT / "synthetic-f_list.cfg").read_bytes()
    hpd = (_FIXTURE_ROOT / "synthetic-favorites.hpd").read_bytes()
    entry = next(line for line in catalog.splitlines(keepends=True) if line.startswith(b"F-List\t"))
    neighbor = entry.replace(b"f_000001.hpd", neighbor_file.encode())
    if not same_name:
        neighbor = neighbor.replace(b"Synthetic Favorites", b"Other Favorites")
    snapshot = FavoritesStorageSnapshot(catalog.replace(entry, neighbor + entry, 1), (
        FavoritesStorageDocument("f_000001.hpd", hpd),
        FavoritesStorageDocument(neighbor_file, hpd),
    ))
    with FavoritesProfileStore(tmp_path / "profiles", token_factory=lambda: PROFILE_ID) as store:
        store.create_profile("Portable", FavoritesProfileCompatibility.SDS100, snapshot)
        app = create_web_dashboard_app(
            lambda: pytest.fail("Draft creation must not open the daemon"),
            lan_authentication=_authentication(), favorites_profile_store=store,
            favorites_profile_editing=True,
        )
        with TestClient(app, base_url=ORIGIN) as client:
            _login(client)
            initial = _open_draft(client)
            assert initial.status_code == 200
            state = initial.json()
            roots = [node for node in state["nodes"] if node["kind"] == "favorites_list"]
            assert [node.get("list_file") for node in roots] == [
                neighbor_label, "f_000001.hpd" if same_name else None,
            ]
            assert all("list_file" not in node for node in state["nodes"] if node not in roots)
            by_id = {node["node_id"]: node for node in state["nodes"]}
            (target,) = (
                node for node in state["nodes"]
                if node["name"] == "Synthetic Department"
                and by_id[node["parent_node_id"]]["parent_node_id"] == roots[0]["node_id"]
            )
            created = _draft_post(
                client, state["draft"], "create-channel", node_id=target["node_id"],
                name="Added Channel", value="154.625", service_type="208",
            )
            assert created.status_code == 200
            response = _draft_post(client, created.json()["draft"], "review")
            assert response.status_code == 200
            (edit,) = response.json()["review"]["edits"]
            assert edit["parents"][0] == roots[0]["name"]
            assert edit.get("destination_list_file") == neighbor_label
            assert "department_occurrence" not in edit


@pytest.mark.parametrize("duplicate_list_name", [True, False])
def test_draft_tuning_and_copy_identify_same_named_favorites_lists(
    tmp_path: Path, duplicate_list_name: bool,
) -> None:
    catalog = (_FIXTURE_ROOT / "synthetic-f_list.cfg").read_bytes()
    hpd = (_FIXTURE_ROOT / "synthetic-favorites.hpd").read_bytes()
    first_file, second_file = "f_000001.hpd", "f_000002.hpd"
    entry = next(line for line in catalog.splitlines(keepends=True) if line.startswith(b"F-List\t"))
    neighbor = entry.replace(first_file.encode(), second_file.encode())
    if not duplicate_list_name:
        neighbor = neighbor.replace(b"Synthetic Favorites", b"Other Favorites")
    old_row = next(line for line in hpd.splitlines(keepends=True) if line.startswith(b"TGID\t"))
    extended = next(
        line for line in hpd.splitlines(keepends=True) if b"Synthetic Talkgroup\t" in line
    )
    empty = b"T-Group\t\t\tCopy Destination\tOff\t0.000000\t0.000000\t0.0\tCircle\tOff\r\n"
    first = hpd.replace(extended, extended + empty, 1)
    second = hpd.replace(old_row, old_row.replace(b"\t1000\t", b"\t2147483648\t"), 1)
    snapshot = FavoritesStorageSnapshot(catalog.replace(entry, entry + neighbor, 1), (
        FavoritesStorageDocument(first_file, first),
        FavoritesStorageDocument(second_file, second),
    ))

    def select(payload: dict, root_name: str, name: str) -> dict:
        by_id = {node["node_id"]: node for node in payload["nodes"]}
        matches = []
        for node in payload["nodes"]:
            owner = node
            while owner["parent_node_id"] is not None:
                owner = by_id[owner["parent_node_id"]]
            if node["name"] == name and (owner.get("list_file") or owner["name"]) == root_name:
                matches.append(node)
        match, = matches
        return match

    with FavoritesProfileStore(tmp_path / "profiles", token_factory=lambda: PROFILE_ID) as store:
        store.create_profile("Portable", FavoritesProfileCompatibility.SDS100, snapshot)
        app = create_web_dashboard_app(
            lambda: pytest.fail("Draft tuning and copy must not open the daemon"),
            lan_authentication=_authentication(),
            favorites_profile_store=store,
            favorites_profile_editing=True,
        )
        first_root = first_file if duplicate_list_name else "Synthetic Favorites"
        second_root = second_file if duplicate_list_name else "Other Favorites"
        with TestClient(app, base_url=ORIGIN) as client:
            _login(client)
            original = _open_draft(client).json()
            chosen = select(original, first_root, "Synthetic Dispatch")
            opaque = select(original, second_root, "Synthetic Dispatch")
            assert "channel_value" not in opaque and chosen["node_id"] != opaque["node_id"]
            changed = _draft_post(
                client, original["draft"], "channel-value", node_id=chosen["node_id"], value="1002",
            )
            assert changed.status_code == 200
            updated = changed.json()
            destination = select(updated, first_root, "Copy Destination")
            donor = select(updated, first_root, "Synthetic Dispatch")
            copied = _draft_post(
                client, updated["draft"], "copy-channel", node_id=destination["node_id"],
                source_node_id=donor["node_id"], name="Copied Dispatch", value=None,
            )
            assert copied.status_code == 200
            review = _draft_post(client, copied.json()["draft"], "review").json()["review"]
            assert not review["blocked"]
            edits = review["edits"]
            assert [edit["operation"] for edit in edits] == ["channel-value", "copy-channel"]
            expected_file = first_file if duplicate_list_name else None
            assert [edit.get("destination_list_file") for edit in edits] == [expected_file] * 2

@pytest.mark.parametrize(
    ("group_prefix", "channel_prefix", "department", "value"),
    [
        (b"C-Group", b"C-Freq", "Synthetic Department", "154.625"),
        (b"T-Group", b"TGID", "Synthetic Talkgroups", "65534"),
    ],
)
def test_draft_creation_identifies_same_named_sibling_departments(
    tmp_path: Path, group_prefix: bytes, channel_prefix: bytes, department: str, value: str,
) -> None:
    catalog = (_FIXTURE_ROOT / "synthetic-f_list.cfg").read_bytes()
    hpd = (_FIXTURE_ROOT / "synthetic-favorites.hpd").read_bytes()
    lines = hpd.splitlines(keepends=True)
    group = next(line for line in lines if line.startswith(group_prefix + b"\t"))
    marker, *other_channels = (line for line in lines if line.startswith(channel_prefix + b"\t"))
    baseline = hpd.replace(
        group + marker + b"".join(other_channels), group + group + marker, 1,
    )
    snapshot = FavoritesStorageSnapshot(
        catalog, (FavoritesStorageDocument("f_000001.hpd", baseline),),
    )
    name = "Added to either department"
    with FavoritesProfileStore(tmp_path / "profiles", token_factory=lambda: PROFILE_ID) as store:
        store.create_profile("Portable", FavoritesProfileCompatibility.SDS100, snapshot)
        app = create_web_dashboard_app(
            lambda: pytest.fail("Draft creation must not open the daemon"),
            lan_authentication=_authentication(), favorites_profile_store=store,
            favorites_profile_editing=True,
        )
        with TestClient(app, base_url=ORIGIN) as client:
            _login(client)
            response = _open_draft(client)
            assert response.status_code == 200
            state = response.json()
            for position in range(2):
                siblings = [node for node in state["nodes"] if node["name"] == department]
                assert len(siblings) == 2 and siblings[0]["node_id"] != siblings[1]["node_id"]
                assert siblings[0]["parent_node_id"] == siblings[1]["parent_node_id"]
                response = _draft_post(
                    client, state["draft"], "create-channel", node_id=siblings[position]["node_id"],
                    name=name, value=value, service_type="208",
                )
                assert response.status_code == 200
                state = response.json()
            response = _draft_post(client, state["draft"], "review")
            assert response.status_code == 200
            review = response.json()["review"]
            assert not review["blocked"]
            first, second = review["edits"]
            assert first["parents"] == second["parents"]
            assert first["department_occurrence"] == [1, 2]
            assert second["department_occurrence"] == [2, 2]
            assert all("destination_list_file" not in edit for edit in review["edits"])

            token = review["confirmation_token"]
            wrong_token = ("b" if token.startswith("a") else "a") + token[1:]
            assert _draft_post(
                client, state["draft"], "save", confirmation_token=wrong_token,
            ).status_code == 422
            assert store.get_profile(PROFILE_ID).snapshot == snapshot
            assert _draft_post(
                client, state["draft"], "save", confirmation_token=token,
            ).json() == {"profile_id": PROFILE_ID, "revision": 2}
            saved = store.get_profile(PROFILE_ID).snapshot
            assert saved.catalog_bytes == catalog
            (document,) = saved.documents
            lines = document.content.splitlines(keepends=True)
            added = [
                line for line in lines
                if line.startswith(channel_prefix + b"\t") and name.encode() in line
            ]
            assert len(added) == 2 and added[0] == added[1]
            before_first, in_first, in_second = document.content.split(group, 2)
            assert added[0] not in before_first
            assert in_first == added[0]
            assert added[1] in in_second
            assert document.content.replace(added[0], b"") == baseline


def test_draft_projects_only_supported_saved_channel_settings(tmp_path: Path) -> None:
    catalog = (_FIXTURE_ROOT / "synthetic-f_list.cfg").read_bytes()
    hpd = (_FIXTURE_ROOT / "synthetic-favorites.hpd").read_bytes()
    rows = hpd.splitlines(keepends=True)
    conventional = next(line for line in rows if line.startswith(b"C-Freq\t"))
    trunked = next(line for line in rows if line.startswith(b"TGID\t"))
    turn_on = conventional.replace(
        b"\tNFM\t\t2\tOff\t2\t0\tOff\tAuto\tOff\tOn\t",
        b"\tNFM\t\t999\tOff\t2\t0\tOff\tAuto\tCyan\tFast Blink\t",
    )
    opaque = trunked.replace(
        b"\tDIGITAL\t2\t2\t0\tOff\tAuto\tOff\tOn\t",
        b"\tDIGITAL\tFuture 81\t2\t0\tOff\tAuto\t<x-unknown>\tSteady Future\t",
    )
    bound = turn_on.replace(b"C-Freq\t\t\t", b"C-Freq\tChannelId=7\t\t", 1).replace(
        b"Synthetic Channel", b"Bound channel",
    )
    too_long = turn_on.replace(b"Synthetic Channel", b"Long value channel").replace(
        b"\tCyan\t", b"\t" + b"X" * 65 + b"\t",
    )
    control = opaque.replace(b"Synthetic Dispatch", b"Control byte channel").replace(
        b"\t<x-unknown>\t", b"\tOff\x01\t",
    )
    extended = turn_on.replace(b"Synthetic Channel", b"Extended channel").replace(
        b"\tOff\tOff\r\n", b"\tOff\tOff\tFuture\r\n",
    )
    bound_trunked = opaque.replace(b"TGID\t\t\t", b"TGID\tChannelId=9\t\t", 1).replace(
        b"Synthetic Dispatch", b"Bound talkgroup",
    )
    hpd = hpd.replace(conventional, turn_on + bound + too_long + extended).replace(
        trunked, opaque + control + bound_trunked,
    )
    snapshot = FavoritesStorageSnapshot(catalog, (FavoritesStorageDocument("f_000001.hpd", hpd),))
    field = "channel_saved_settings"

    with FavoritesProfileStore(tmp_path / "profiles", token_factory=lambda: PROFILE_ID) as store:
        original = store.create_profile("Portable", FavoritesProfileCompatibility.SDS100, snapshot)
        app = create_web_dashboard_app(
            lambda: pytest.fail("Projected channel settings must not open the daemon"),
            lan_authentication=_authentication(),
            favorites_profile_store=store,
            favorites_profile_editing=True,
        )
        with (
            TestClient(app, base_url=ORIGIN) as operator,
            TestClient(app, base_url=ORIGIN) as other,
        ):
            assert _open_draft(operator).status_code == 401
            _login(operator, display=True)
            assert _open_draft(operator).status_code == 403
            _login(operator)
            _login(other)
            preview = _open(operator).json()["preview"]
            preview_nodes = operator.get(
                f"{FAVORITES_PROFILE_PREVIEW_PATH}/{preview['workspace_id']}/revisions/0/nodes"
            ).json()["nodes"]
            assert all(field not in node for node in preview_nodes)
            export_options = {"profile_id": PROFILE_ID, "profile_revision": 1}
            before = operator.post(_EXPORT_PATH, headers=_CREATION_HEADERS, json=export_options)
            assert before.status_code == 200

            opened = _open_draft(operator)
            assert opened.status_code == 200
            state = opened.json()
            path = f"{_DRAFT_PATH}/{state['draft']['workspace_id']}"
            assert other.get(path).status_code == 404
            reloaded = operator.get(path).json()
            assert reloaded["nodes"] == state["nodes"]
            for snapshot_state in (state, reloaded):
                assert snapshot_state["draft"]["revision"] == 0
                assert snapshot_state["draft"]["dirty"] is False
            assert {
                node["name"]: node[field] for node in state["nodes"] if field in node
            } == {
                "Synthetic Channel": {
                    "Service type ID": "999", "Alert color": "Cyan", "Alert pattern": "Fast Blink",
                },
                "Synthetic Dispatch": {
                    "Service type ID": "Future 81",
                    "Alert color": "<x-unknown>",
                    "Alert pattern": "Steady Future",
                },
            }
            assert {
                "Bound channel", "Bound talkgroup", "Extended channel", "Long value channel",
                "Control byte channel", "Synthetic Talkgroup",
            }.issubset(node["name"] for node in state["nodes"])
            assert _draft_post(operator, state["draft"], "discard").status_code == 200
            after = operator.post(_EXPORT_PATH, headers=_CREATION_HEADERS, json=export_options)
            assert before.content == after.content
            with zipfile.ZipFile(io.BytesIO(after.content)) as archive:
                assert archive.read("favorites_lists/f_list.cfg") == catalog
                assert archive.read("favorites_lists/f_000001.hpd") == hpd

        assert store.get_profile(PROFILE_ID).snapshot == original.snapshot


def test_draft_copies_channels_into_empty_same_system_departments(tmp_path: Path) -> None:
    catalog = (_FIXTURE_ROOT / "synthetic-f_list.cfg").read_bytes()
    lines = (_FIXTURE_ROOT / "synthetic-favorites.hpd").read_bytes().splitlines(keepends=True)
    conventional = next(line for line in lines if line.startswith(b"Conventional\t"))
    c_group = next(line for line in lines if line.startswith(b"C-Group\t"))
    t_group = next(line for line in lines if line.startswith(b"T-Group\t"))
    empty_conventional = c_group.replace(b"Synthetic Department", b"Empty Conventional")
    empty_talkgroups = t_group.replace(b"Synthetic Talkgroups", b"Empty Talkgroups")
    bound_group = empty_conventional.replace(
        b"C-Group\t\t\t", b"C-Group\tDepartmentId=7\t\t",
    ).replace(b"Empty Conventional", b"Bound Conventional")
    hpd = b"".join(lines).replace(c_group, empty_conventional + bound_group + c_group, 1).replace(
        t_group, empty_talkgroups + t_group, 1,
    )
    hpd += conventional.replace(b"Synthetic Conventional", b"Other System") + c_group.replace(
        b"Synthetic Department", b"Other Department",
    )
    original = FavoritesStorageSnapshot(
        catalog, (FavoritesStorageDocument("f_000001.hpd", hpd),),
    )

    def node(payload: dict, name: str) -> dict:
        return next(item for item in payload["nodes"] if item["name"] == name)

    def copy(
        client: TestClient,
        payload: dict,
        dest: str,
        donor: str,
        name: str,
        value: object = None,
    ):
        return _draft_post(
            client, payload["draft"], "copy-channel",
            node_id=node(payload, dest)["node_id"],
            source_node_id=node(payload, donor)["node_id"],
            name=name, value=value,
        )

    with FavoritesProfileStore(
        tmp_path / "profiles", token_factory=lambda: PROFILE_ID,
    ) as store:
        store.create_profile("Portable", FavoritesProfileCompatibility.SDS100, original)
        app = create_web_dashboard_app(
            lambda: pytest.fail("Copying Favorites channels must not open the daemon"),
            lan_authentication=_authentication(),
            favorites_profile_store=store,
            favorites_profile_editing=True,
        )
        with (
            TestClient(app, base_url=ORIGIN) as client,
            TestClient(app, base_url=ORIGIN) as display,
            TestClient(app, base_url=ORIGIN) as other,
        ):
            _login(client)
            _login(display, display=True)
            _login(other)
            opened = _open_draft(client).json()
            foreign = _open_draft(other).json()
            assert node(opened, "Empty Conventional")["can_receive_channel_copy"] is True
            assert node(opened, "Empty Talkgroups")["can_receive_channel_copy"] is True
            assert node(opened, "Synthetic Channel")["can_supply_channel_copy"] is True
            assert node(opened, "Synthetic Dispatch")["can_supply_channel_copy"] is True
            assert "can_supply_channel_copy" not in node(opened, "Synthetic Talkgroup")
            assert "can_receive_channel_copy" not in node(opened, "Bound Conventional")
            assert "can_receive_channel_copy" not in node(opened, "Synthetic Department")
            assert copy(
                display, opened, "Empty Conventional", "Synthetic Channel", "Blocked",
            ).status_code == 403
            assert _draft_post(
                client, opened["draft"], "copy-channel",
                node_id=node(opened, "Empty Conventional")["node_id"],
                source_node_id=node(foreign, "Synthetic Channel")["node_id"],
                name="Foreign donor", value=None,
            ).status_code == 404
            for destination, donor in (
                ("Synthetic Department", "Synthetic Channel"),
                ("Empty Talkgroups", "Synthetic Channel"),
                ("Empty Talkgroups", "Synthetic Talkgroup"),
                ("Other Department", "Synthetic Channel"),
                ("Bound Conventional", "Synthetic Channel"),
            ):
                assert copy(client, opened, destination, donor, "Blocked").status_code == 422
            assert copy(
                client, opened, "Empty Conventional", "Synthetic Channel", "   ",
            ).status_code == 422
            assert copy(
                client, opened, "Empty Conventional", "Synthetic Channel", "Bad tuning", "1e2",
            ).status_code == 422

            added = copy(
                client, opened, "Empty Conventional", "Synthetic Channel", "New Channel",
                "155.000001",
            )
            assert added.status_code == 200
            first = added.json()
            assert first["draft"]["revision"] == 1
            assert first["draft"]["undo_count"] == 1
            assert node(first, "New Channel")["parent_node_id"] == node(
                first, "Empty Conventional",
            )["node_id"]
            assert node(first, "New Channel")["channel_value"] == "155.000001"
            assert node(first, "Synthetic Channel")["channel_value"] == "155"
            first_review = _draft_post(client, first["draft"], "review").json()["review"]
            assert first_review["blocked"] is False
            assert first_review["edits"][0]["parents"] == [
                "Synthetic Favorites", "Synthetic Conventional", "Empty Conventional",
            ]
            copy_review = first_review["edits"][0]["channel_copy"]
            assert copy_review["source_parents"] == [
                "Synthetic Favorites", "Synthetic Conventional", "Synthetic Department",
            ]
            assert copy_review["channel_value"] == "155.000001"
            assert {"name": "Modulation", "value": "NFM"} in copy_review["inherited"]
            assert {"name": "Avoid", "value": "Off"} in copy_review["inherited"]
            assert copy(
                client, opened, "Empty Talkgroups", "Synthetic Dispatch", "Stale",
            ).status_code == 409
            assert _draft_post(
                client, first["draft"], "copy-channel",
                node_id=node(first, "Empty Talkgroups")["node_id"],
                source_node_id=node(opened, "Synthetic Dispatch")["node_id"],
                name="Stale donor", value=None,
            ).status_code == 404

            both = copy(
                client, first, "Empty Talkgroups", "Synthetic Dispatch", "New Talkgroup",
            ).json()
            assert node(both, "New Talkgroup")["channel_value"] == "1000"
            assert node(both, "Synthetic Dispatch")["channel_value"] == "1000"
            assert _draft_post(
                client, both["draft"], "save",
                confirmation_token=first_review["confirmation_token"],
            ).status_code == 422
            undone = _draft_post(client, both["draft"], "undo").json()
            assert not any(item["name"] == "New Talkgroup" for item in undone["nodes"])
            assert node(undone, "Empty Talkgroups")["can_receive_channel_copy"] is True
            assert node(undone, "New Channel")["channel_value"] == "155.000001"

            both = copy(
                client, undone, "Empty Talkgroups", "Synthetic Dispatch", "New Talkgroup", "1002",
            ).json()
            mixed = _rename_channel(client, both, "Renamed Original Channel").json()
            reviewed = _draft_post(client, mixed["draft"], "review").json()["review"]
            assert [edit["operation"] for edit in reviewed["edits"]] == [
                "copy-channel", "copy-channel", "rename",
            ]
            assert reviewed["edits"][1]["channel_copy"]["channel_value"] == "1002"
            assert reviewed["edits"][2]["before"] == "Synthetic Channel"
            assert store.get_profile(PROFILE_ID).snapshot == original
            saved = _draft_post(
                client, mixed["draft"], "save", confirmation_token=reviewed["confirmation_token"],
            )
            assert saved.status_code == 200 and saved.json()["revision"] == 2

        current = store.get_profile(PROFILE_ID).snapshot
        c_leaf = next(line for line in lines if line.startswith(b"C-Freq\t"))
        t_leaf = next(line for line in lines if line.startswith(b"TGID\t"))
        c_copy = c_leaf.replace(
            b"Synthetic Channel\tOff\t155000000", b"New Channel\tOff\t155000001",
        )
        t_copy = t_leaf.replace(b"Synthetic Dispatch\tOff\t1000", b"New Talkgroup\tOff\t1002")
        expected = hpd.replace(
            empty_conventional, empty_conventional + c_copy, 1,
        ).replace(
            empty_talkgroups, empty_talkgroups + t_copy, 1,
        ).replace(b"Synthetic Channel\t", b"Renamed Original Channel\t", 1)
        assert current.catalog_bytes == catalog
        assert current.documents[0].content == expected
        assert store.get_profile(PROFILE_ID, revision=1).snapshot == original


@pytest.mark.parametrize(
    "group_kind,group_name,channel_kind,channel_name,audio_column,setting,audio",
    [
        (
            b"C-Group", b"Synthetic Department", b"C-Freq", b"Synthetic Channel", 7,
            "Audio option", b"TONE=D006,L/O",
        ),
        (
            b"C-Group", b"Synthetic Department", b"C-Freq", b"Synthetic Channel", 7,
            "Audio option", b"NAC=00C",
        ),
        (
            b"T-Group", b"Synthetic Talkgroups", b"TGID", b"Synthetic Dispatch", 6,
            "Audio type", b"DIGITAL",
        ),
        (
            b"T-Group", b"Synthetic Talkgroups", b"TGID", b"Synthetic Dispatch", 6,
            "Audio type", b"Future Audio",
        ),
    ],
    ids=["dcs-lockout", "opaque-padded-nac", "digital-talkgroup", "opaque-talkgroup-audio"],
)
def test_imported_channel_copy_preserves_rf_audio_in_review_and_export(
    tmp_path: Path,
    group_kind: bytes,
    group_name: bytes,
    channel_kind: bytes,
    channel_name: bytes,
    audio_column: int,
    setting: str,
    audio: bytes,
) -> None:
    catalog = (_FIXTURE_ROOT / "synthetic-f_list.cfg").read_bytes()
    hpd = (_FIXTURE_ROOT / "synthetic-favorites.hpd").read_bytes()
    lines = hpd.splitlines(keepends=True)
    group = next(line for line in lines if line.startswith(group_kind + b"\t"))
    channel = next(line for line in lines if line.startswith(channel_kind + b"\t"))
    destination = group.replace(group_name, b"Empty Department", 1)
    fields = channel.split(b"\t")
    fields[audio_column] = audio
    donor = b"\t".join(fields)
    hpd = hpd.replace(group, destination + group, 1).replace(channel, donor, 1)
    files = [
        {"filename": name, "content": base64.b64encode(content).decode("ascii")}
        for name, content in (("f_000001.hpd", hpd), ("f_list.cfg", catalog))
    ]
    with FavoritesProfileStore(
        tmp_path / "profiles", token_factory=lambda: PROFILE_ID,
    ) as store:
        app = create_web_dashboard_app(
            lambda: pytest.fail("Copying imported Favorites channels must not open the daemon"),
            lan_authentication=_authentication(),
            favorites_profile_store=store,
            favorites_profile_editing=True,
        )
        with TestClient(app, base_url=ORIGIN) as client:
            _login(client)
            imported = client.post(
                _IMPORT_PATH, headers=_CREATION_HEADERS,
                json={"name": "Portable audio settings", "compatibility": "sds100", "files": files},
            )
            assert imported.status_code == 201
            assert (imported.json()["profile_id"], imported.json()["revision"]) == (PROFILE_ID, 1)

            def export(revision: int) -> bytes:
                response = client.post(
                    _EXPORT_PATH, headers=_CREATION_HEADERS,
                    json={"profile_id": PROFILE_ID, "profile_revision": revision},
                )
                assert response.status_code == 200
                return response.content

            original_zip = export(1)
            opened = _open_draft(client)
            assert opened.status_code == 200

            def copy_channel(state: dict) -> dict:
                nodes = {node["name"]: node["node_id"] for node in state["nodes"]}
                copied = _draft_post(
                    client, state["draft"], "copy-channel",
                    node_id=nodes["Empty Department"],
                    source_node_id=nodes[channel_name.decode("ascii")],
                    name="Copied Channel", value=None,
                )
                assert copied.status_code == 200
                return copied.json()["draft"]

            initial = opened.json()
            undone = _draft_post(client, copy_channel(initial), "undo")
            assert undone.status_code == 200
            restored = undone.json()
            assert restored["draft"]["dirty"] is False
            assert [node["name"] for node in restored["nodes"]] == [
                node["name"] for node in initial["nodes"]
            ]

            draft = copy_channel(restored)
            reviewed = _draft_post(client, draft, "review")
            assert reviewed.status_code == 200
            review = reviewed.json()["review"]
            assert review["blocked"] is False
            edit, = review["edits"]
            assert edit["operation"] == "copy-channel"
            assert {"name": setting, "value": audio.decode("ascii")} in (
                edit["channel_copy"]["inherited"]
            )
            saved = _draft_post(
                client, draft, "save", confirmation_token=review["confirmation_token"],
            )
            assert saved.status_code == 200
            assert saved.json() == {"profile_id": PROFILE_ID, "revision": 2}
            assert export(1) == original_zip
            copied_row = donor.replace(b"\t" + channel_name + b"\t", b"\tCopied Channel\t", 1)
            updated = hpd.replace(destination, destination + copied_row, 1)
            for archive_bytes, expected in ((original_zip, hpd), (export(2), updated)):
                with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
                    assert archive.namelist() == [
                        "favorites_lists/f_list.cfg", "favorites_lists/f_000001.hpd",
                    ]
                    assert archive.read("favorites_lists/f_list.cfg") == catalog
                    assert archive.read("favorites_lists/f_000001.hpd") == expected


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


def test_history_previews_preserve_the_requested_revision_and_stay_read_only(
    profile_store: FavoritesProfileStore,
) -> None:
    original = profile_store.get_profile(PROFILE_ID)
    document = original.snapshot.documents[0]
    newer_snapshot = FavoritesStorageSnapshot(
        catalog_bytes=original.snapshot.catalog_bytes,
        documents=(FavoritesStorageDocument(
            filename=document.filename,
            content=document.content.replace(b"Synthetic Channel", b"Current Dispatch", 1),
        ),),
    )
    current = profile_store.save_revision(
        PROFILE_ID, expected_revision=1, snapshot=newer_snapshot, name="Shared radio",
        compatibility=FavoritesProfileCompatibility.SHARED,
    )
    app = create_web_dashboard_app(
        lambda: pytest.fail("Historical preview must not open the daemon"),
        lan_authentication=_authentication(),
        favorites_profile_store=profile_store,
        favorites_profile_editing=True,
    )
    path = f"{FAVORITES_PROFILE_PREVIEW_PATH}/history"
    body = {"profile_id": PROFILE_ID, "profile_revision": 1}
    with TestClient(app, base_url=ORIGIN) as client:
        assert client.post(path, json=body, headers=_CREATION_HEADERS).status_code == 401
        _login(client, display=True)
        assert client.post(path, json=body, headers=_CREATION_HEADERS).status_code == 403
        _login(client)
        assert client.post(path, json=body, headers={"Origin": ORIGIN}).status_code == 403
        assert _open(client, revision=1).status_code == 409
        for unknown in (3, 10**40):
            invalid = client.post(path, json={**body, "profile_revision": unknown},
                                  headers=_CREATION_HEADERS)
            assert invalid.status_code == 404

        response = client.post(path, json=body, headers=_CREATION_HEADERS)
        assert response.status_code == 201
        preview = response.json()["preview"]
        profile = response.json()["profile"]
        assert preview["source_revision"] == profile["revision"] == 1
        assert profile["name"] == "Portable"
        assert profile["compatibility"] == "sds100"
        assert profile["updated_at_ns"] == original.summary.updated_at_ns
        assert preview["read_only"] is True
        nodes = client.get(
            f"{FAVORITES_PROFILE_PREVIEW_PATH}/{preview['workspace_id']}/revisions/0/nodes"
        ).json()["nodes"]
        assert "Synthetic Channel" in {node["name"] for node in nodes}
        assert "Current Dispatch" not in {node["name"] for node in nodes}
        assert not any(any(node["operations"].values()) for node in nodes)
        editable_fields = {
            "channel_value", "channel_avoid", "channel_attenuation", "channel_delay",
            "channel_modulation", "channel_priority", "channel_volume_offset",
            "channel_audio_option",
            "channel_alert_tone", "channel_alert_volume",
        }
        assert all(editable_fields.isdisjoint(node) for node in nodes)
        assert _open_draft(client).status_code == 409
        assert _open(client, revision=2).status_code == 201
        assert response.headers["cache-control"] == "no-store"
        assert document.filename not in response.text
        assert str(profile_store.database) not in response.text

    assert profile_store.get_profile(PROFILE_ID, revision=1) == original
    assert profile_store.get_profile(PROFILE_ID) == current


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
