"""Bounded HTTP previews and operator-owned drafts for saved Favorites profiles."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import re
import threading
import time
import unicodedata
import zipfile
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Literal, TypeVar

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect
from starlette.types import Receive, Scope, Send

from .favorites_editing import FAVORITES_CHANNEL_SERVICE_TYPES, FavoritesRecordEditError
from .favorites_editor import FavoritesEditorError
from .favorites_ftp_worker import read_favorites_ftp_snapshot_before
from .favorites_profile_http import present_favorites_profile_summary
from .favorites_profile_import import (
    FavoritesFtpProfileSource,
    read_favorites_ftp_profile_snapshot,
    validate_favorites_import_snapshot,
)
from .favorites_profile_store import (
    FAVORITES_PROFILE_DEFAULT_MAX_DOCUMENTS,
    FAVORITES_PROFILE_DEFAULT_MAX_SNAPSHOT_BYTES,
    FavoritesProfileCompatibility,
    FavoritesProfileConflictError,
    FavoritesProfileLimitError,
    FavoritesProfileNameError,
    FavoritesProfileNotFoundError,
    FavoritesProfileRevision,
    FavoritesProfileStore,
    FavoritesProfileStoreError,
    FavoritesProfileSummary,
)
from .favorites_profile_workspace import FavoritesProfileWorkspacePreviews
from .favorites_storage import (
    FavoritesStorageDocument,
    FavoritesStorageSnapshot,
    is_portable_favorites_filename,
)
from .favorites_storage_ftp import FavoritesFtpStorageError
from .favorites_usb_transfer import (
    FavoritesUsbTransferError,
    _adjacent_revisions,
    build_favorites_usb_transfer,
)
from .favorites_web_presentation import (
    present_favorites_profile_edit,
    present_favorites_web_nodes,
    present_favorites_web_review,
    present_favorites_web_summary,
)
from .favorites_web_workspace import (
    FavoritesChannelSettingOperation,
    FavoritesWebWorkspaceConflictError,
    FavoritesWebWorkspaceError,
    FavoritesWebWorkspaceLimitError,
    FavoritesWebWorkspaceNotFoundError,
    FavoritesWebWorkspaces,
    FavoritesWebWorkspaceSummary,
)

FAVORITES_PROFILE_PREVIEW_PATH = "/api/v1/favorites/profile-previews"
FAVORITES_PROFILE_PREVIEW_PROTOCOL = "sdsctl.favorites-profile-preview"
FAVORITES_PROFILE_PREVIEW_PROTOCOL_VERSION = 1
FAVORITES_PROFILE_PREVIEW_OWNER_STATE = "sdsctl_favorites_preview_owner"
_DRAFT_PATH = "/api/v1/favorites/profile-drafts"
_EXPORT_PATH = "/api/v1/favorites/profile-exports"
_TRANSFER_EXPORT_PATH = "/api/v1/favorites/profile-transfer-exports"
_IMPORT_PATH = "/api/v1/favorites/profile-imports"
_FTP_SOURCES_PATH = "/api/v1/favorites/ftp-import-sources"
_FTP_IMPORT_PATH = "/api/v1/favorites/ftp-profile-imports"
_FTP_COMPARE_PATH = "/api/v1/favorites/ftp-profile-comparisons"

_CSRF_HEADER = "x-sdsctl-favorites-preview"
_MAX_BODY_BYTES = 1024
# Allow base64 expansion and JSON filename escaping within a bounded request.
_MAX_IMPORT_BODY_BYTES = (
    4 * ((FAVORITES_PROFILE_DEFAULT_MAX_SNAPSHOT_BYTES + 2) // 3)
    + (FAVORITES_PROFILE_DEFAULT_MAX_DOCUMENTS + 1) * 2048
)
_WORKER_WAIT_SECONDS = 1.0
_WORKER_SLOTS = 2
_TRANSFER_EXPORT_SLOTS = 2
_TRANSFER_CHUNK_BYTES = 64 * 1024
_FTP_READ_TIMEOUT_SECONDS = 30.0
_HEADERS = {
    "Cache-Control": "no-store",
    "Cross-Origin-Resource-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
}
_T = TypeVar("_T")


def _error(status_code: int, detail: str) -> HTTPException:
    return HTTPException(status_code=status_code, detail=detail, headers=dict(_HEADERS))


def _response(content: dict[str, object], *, status_code: int = 200) -> JSONResponse:
    return JSONResponse(content=content, status_code=status_code, headers=dict(_HEADERS))


class _TransferDownload(Response):
    """Own an archive permit through generation and delivery."""

    media_type = "application/zip"

    def __init__(
        self,
        slots: asyncio.Semaphore,
        prepare: Callable[[], Awaitable[tuple[bytes, str]]],
        operator_active: Callable[[], bool],
        filename: str,
    ) -> None:
        super().__init__()
        self._slots = slots
        self._prepare = prepare
        self._operator_active = operator_active
        self._filename = filename

    def _release(self, worker: asyncio.Future[tuple[bytes, str]]) -> None:
        self._slots.release()
        if not worker.cancelled():
            worker.exception()

    async def _chunks(self, archive: bytes) -> AsyncIterator[bytes]:
        for start in range(0, len(archive), _TRANSFER_CHUNK_BYTES):
            await asyncio.sleep(0)
            if not self._operator_active():
                return
            yield archive[start:start + _TRANSFER_CHUNK_BYTES]

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await asyncio.wait_for(self._slots.acquire(), _WORKER_WAIT_SECONDS)
        except TimeoutError:
            raise _error(503, "Favorites transfer downloads are busy.") from None

        # The shared Favorites worker keeps its own permit inside this task.
        # Revoking the request cannot release either permit while it still runs.
        worker = asyncio.ensure_future(self._prepare())
        try:
            archive, digest = await asyncio.shield(worker)
            if not self._operator_active():
                raise _error(403, "Favorites transfer download authorization expired.")
            response = StreamingResponse(
                self._chunks(archive),
                media_type=self.media_type,
                headers={
                    **_HEADERS,
                    "Content-Disposition": f'attachment; filename="{self._filename}"',
                    "X-SDSCTL-Favorites-Transfer-SHA256": digest,
                },
            )
            await response(scope, receive, send)
        finally:
            if worker.done():
                self._release(worker)
            else:
                worker.add_done_callback(self._release)


def _owner_secret(request: Request) -> bytes:
    owner = request.scope.get("state", {}).get(FAVORITES_PROFILE_PREVIEW_OWNER_STATE)
    if not isinstance(owner, bytes) or len(owner) < 32:
        raise _error(401, "Favorites preview admission is unavailable.")
    return owner


def _require_no_query(request: Request) -> None:
    if request.query_params:
        raise _error(422, "Favorites previews do not accept query parameters.")


def _require_same_origin_creation(request: Request) -> None:
    fetch_site = request.headers.getlist("sec-fetch-site")
    csrf = request.headers.getlist(_CSRF_HEADER)
    content_type = request.headers.getlist("content-type")
    if (
        fetch_site != ["same-origin"]
        or csrf != ["1"]
        or len(content_type) != 1
        or content_type[0].partition(";")[0].strip().casefold() != "application/json"
    ):
        raise _error(403, "A same-origin Favorites request is required.")


def favorites_profile_editing_available(request: Request) -> bool:
    """Native LAN operator sessions have individual revocable draft ownership."""

    state = request.scope.get("state", {})
    owner = state.get(FAVORITES_PROFILE_PREVIEW_OWNER_STATE)
    return (
        state.get("sdsctl_display_only") is False
        and isinstance(owner, bytes)
        and len(owner) >= 32
    )


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


async def _read_creation(request: Request) -> tuple[str, int]:
    payload = await _read_object(request, {"profile_id", "profile_revision"})
    profile_id, revision = payload["profile_id"], payload["profile_revision"]
    if not isinstance(profile_id, str) or type(revision) is not int or revision <= 0:
        raise _error(422, "Favorites profile request is invalid.")
    return profile_id, revision


async def _read_object(request: Request, keys: set[str]) -> dict[str, object]:
    body = await _read_body(request, _MAX_BODY_BYTES, "Favorites preview request is invalid.")
    return _decode_object(body, keys)


async def _read_body(request: Request, limit: int, error_detail: str) -> bytearray:
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > limit:
            raise _error(422, error_detail)
        body.extend(chunk)
    return body


def _decode_object(body: bytearray, keys: set[str]) -> dict[str, object]:
    try:
        payload = json.loads(body, object_pairs_hook=_unique_object)
    except (ValueError, RecursionError):
        raise _error(422, "Favorites request is invalid.") from None
    if not isinstance(payload, dict) or set(payload) != keys:
        raise _error(422, "Favorites profile request is invalid.")
    return payload


def _decode_import(
    body: bytearray,
) -> tuple[str, FavoritesProfileCompatibility, FavoritesStorageSnapshot]:
    payload = _decode_object(body, {"name", "compatibility", "files"})
    name, raw_model, files = payload["name"], payload["compatibility"], payload["files"]
    if (
        not isinstance(name, str)
        or not isinstance(raw_model, str)
        or not isinstance(files, list)
        or not 1 <= len(files) <= FAVORITES_PROFILE_DEFAULT_MAX_DOCUMENTS + 1
    ):
        raise ValueError("Invalid import fields")
    model = FavoritesProfileCompatibility(raw_model)
    entries: dict[str, bytes] = {}
    remaining = FAVORITES_PROFILE_DEFAULT_MAX_SNAPSHOT_BYTES
    for file in files:
        if not isinstance(file, dict) or set(file) != {"filename", "content"}:
            raise ValueError("Invalid import file")
        filename, encoded = file["filename"], file["content"]
        if (
            not isinstance(filename, str)
            or not isinstance(encoded, str)
            or len(filename.encode("utf-8")) > 255
            or filename in entries
            or (filename != "f_list.cfg" and not filename.endswith(".hpd"))
            or len(encoded) > 4 * ((remaining + 2) // 3)
        ):
            raise ValueError("Invalid import file")
        data = base64.b64decode(encoded, validate=True)
        remaining -= len(data)
        if remaining < 0:
            raise ValueError("Import exceeded the byte limit")
        entries[filename] = data
    if "f_list.cfg" not in entries or len(entries) - 1 > FAVORITES_PROFILE_DEFAULT_MAX_DOCUMENTS:
        raise ValueError("Missing catalog or too many documents")
    catalog = entries.pop("f_list.cfg")
    documents = tuple(
        FavoritesStorageDocument(filename, entries[filename]) for filename in sorted(entries)
    )
    return name, model, FavoritesStorageSnapshot(catalog, documents)


def _archive_saved_revision(saved: FavoritesProfileRevision) -> tuple[str, bytes]:
    entries = {"f_list.cfg": saved.snapshot.catalog_bytes}
    names = {"f_list.cfg"}
    for document in saved.snapshot.documents:
        name = document.filename
        normalized = unicodedata.normalize("NFC", name).casefold()
        if normalized in names or not is_portable_favorites_filename(name):
            raise _error(
                422, "The saved revision contains filenames that cannot be exported safely.",
            )
        names.add(normalized)
        entries[name] = document.content

    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name, data in entries.items():
            archive.writestr(zipfile.ZipInfo(f"favorites_lists/{name}"), data)
    filename = f"favorites-{saved.summary.compatibility.value}-r{saved.summary.revision}.zip"
    return filename, output.getvalue()


def _compare_snapshot_files(
    scanner: FavoritesStorageSnapshot,
    saved: FavoritesStorageSnapshot,
) -> dict[str, object]:
    scanner_files = {document.filename: document.content for document in scanner.documents}
    saved_files = {document.filename: document.content for document in saved.documents}
    catalog_changed = scanner.catalog_bytes != saved.catalog_bytes
    added = len(saved_files.keys() - scanner_files.keys())
    changed = sum(
        scanner_files[name] != saved_files[name]
        for name in scanner_files.keys() & saved_files.keys()
    )
    scanner_only = len(scanner_files.keys() - saved_files.keys())
    return {
        "exact_match": not (catalog_changed or added or changed or scanner_only),
        "catalog_changed": catalog_changed,
        "added_files": added,
        "changed_files": changed,
        "scanner_only_files": scanner_only,
    }


class FavoritesProfilePreviewHTTP:
    """Own bounded read-only preview routes and their process-local lifetime."""

    def __init__(
        self,
        store: FavoritesProfileStore,
        *,
        editing: bool = False,
        ftp_source: FavoritesFtpProfileSource | None = None,
        operator_session_active: Callable[[bytes], bool] | None = None,
    ) -> None:
        if ftp_source is not None and (not editing or operator_session_active is None):
            raise ValueError("Favorites FTP import requires native operator admission.")
        self._store = store
        self._previews = FavoritesProfileWorkspacePreviews(store)
        self._drafts = FavoritesWebWorkspaces((), allow_profile_drafts=True)
        self._editing = editing
        self._worker_slots = asyncio.Semaphore(_WORKER_SLOTS)
        self._transfer_slots = asyncio.Semaphore(_TRANSFER_EXPORT_SLOTS)
        self._lifecycle_lock = threading.RLock()
        self._ftp_source = ftp_source
        self._operator_session_active = operator_session_active
        self._ftp_read_slot = threading.Lock()
        self._shutdown = threading.Event()

    async def _run(self, operation: Callable[[], _T]) -> _T:
        try:
            await asyncio.wait_for(self._worker_slots.acquire(), _WORKER_WAIT_SECONDS)
        except TimeoutError:
            raise _error(503, "Favorites preview workers are busy.") from None
        try:
            return await run_in_threadpool(operation)
        finally:
            self._worker_slots.release()

    def discard_owner(self, owner_secret: bytes) -> None:
        """Discard previews after native logout or session revocation."""

        with self._lifecycle_lock:
            self._previews.discard_owner(owner_secret)
            self._drafts.discard_owner(owner_secret)

    def close(self) -> None:
        """Discard every process-local preview at application shutdown."""

        self._shutdown.set()
        with self._lifecycle_lock:
            self._previews.close()
            self._drafts.close()

    def attach(self, app: FastAPI) -> None:
        """Attach the read-only preview and saved-profile draft surfaces."""

        if self._editing:
            self._attach_drafts(app)
            self._attach_transfers(app)
            if self._operator_session_active is not None:
                self._attach_transfer_export(app, self._operator_session_active)
        if self._ftp_source is not None and self._operator_session_active is not None:
            self._attach_ftp_import(app, self._ftp_source, self._operator_session_active)
            self._attach_ftp_comparison(app, self._ftp_source, self._operator_session_active)

        @app.post(FAVORITES_PROFILE_PREVIEW_PATH, include_in_schema=False)
        async def open_preview(request: Request) -> JSONResponse:
            _require_no_query(request)
            _require_same_origin_creation(request)
            owner = _owner_secret(request)
            profile_id, profile_revision = await _read_creation(request)

            def replace_preview() -> FavoritesWebWorkspaceSummary:
                with self._lifecycle_lock:
                    self._previews.purge_expired()
                    self._previews.discard_owner(owner)
                    return self._previews.open(
                        owner,
                        profile_id,
                        expected_profile_revision=profile_revision,
                    )

            try:
                summary = await self._run(replace_preview)
            except (FavoritesProfileConflictError, FavoritesProfileNotFoundError):
                raise _error(409, "Favorites profile revision is unavailable.") from None
            except FavoritesWebWorkspaceLimitError:
                raise _error(503, "Favorites preview capacity is unavailable.") from None
            except FavoritesWebWorkspaceError:
                raise _error(503, "Favorites preview service is unavailable.") from None
            except FavoritesProfileStoreError:
                raise _error(503, "Favorites profile store is unavailable.") from None
            return _response(
                {
                    "protocol": FAVORITES_PROFILE_PREVIEW_PROTOCOL,
                    "version": FAVORITES_PROFILE_PREVIEW_PROTOCOL_VERSION,
                    "preview": present_favorites_web_summary(summary),
                },
                status_code=201,
            )

        @app.post(f"{FAVORITES_PROFILE_PREVIEW_PATH}/history", include_in_schema=False)
        async def open_saved_revision(request: Request) -> JSONResponse:
            _require_no_query(request)
            _require_same_origin_creation(request)
            owner = _owner_secret(request)
            profile_id, profile_revision = await _read_creation(request)

            def replace_preview() -> tuple[FavoritesWebWorkspaceSummary, FavoritesProfileSummary]:
                with self._lifecycle_lock:
                    self._previews.purge_expired()
                    self._previews.discard_owner(owner)
                    return self._previews.open_saved_revision(
                        owner, profile_id, profile_revision=profile_revision,
                    )

            try:
                preview, profile = await self._run(replace_preview)
            except FavoritesProfileNotFoundError:
                raise _error(404, "Saved Favorites revision is unavailable.") from None
            except FavoritesWebWorkspaceLimitError:
                raise _error(503, "Favorites preview capacity is unavailable.") from None
            except (FavoritesWebWorkspaceError, FavoritesProfileStoreError):
                raise _error(503, "Favorites preview service is unavailable.") from None
            return _response(
                {
                    "protocol": FAVORITES_PROFILE_PREVIEW_PROTOCOL,
                    "version": FAVORITES_PROFILE_PREVIEW_PROTOCOL_VERSION,
                    "preview": present_favorites_web_summary(preview),
                    "profile": present_favorites_profile_summary(profile),
                },
                status_code=201,
            )

        @app.get(
            f"{FAVORITES_PROFILE_PREVIEW_PATH}/{{workspace_id}}",
            include_in_schema=False,
        )
        async def get_preview(workspace_id: str, request: Request) -> JSONResponse:
            _require_no_query(request)
            owner = _owner_secret(request)
            try:
                summary = await self._run(lambda: self._previews.summary(owner, workspace_id))
            except FavoritesWebWorkspaceNotFoundError:
                raise _error(404, "Favorites preview is unavailable.") from None
            return _response(
                {
                    "protocol": FAVORITES_PROFILE_PREVIEW_PROTOCOL,
                    "version": FAVORITES_PROFILE_PREVIEW_PROTOCOL_VERSION,
                    "preview": present_favorites_web_summary(summary),
                }
            )

        @app.get(
            f"{FAVORITES_PROFILE_PREVIEW_PATH}/{{workspace_id}}/revisions/{{revision}}/nodes",
            include_in_schema=False,
        )
        async def get_preview_nodes(
            workspace_id: str,
            revision: int,
            request: Request,
        ) -> JSONResponse:
            _require_no_query(request)
            owner = _owner_secret(request)
            if revision < 0:
                raise _error(404, "Favorites preview is unavailable.")
            try:
                nodes = await self._run(
                    lambda: self._previews.nodes(
                        owner,
                        workspace_id,
                        expected_revision=revision,
                    )
                )
            except FavoritesWebWorkspaceNotFoundError:
                raise _error(404, "Favorites preview is unavailable.") from None
            return _response(
                {
                    "protocol": FAVORITES_PROFILE_PREVIEW_PROTOCOL,
                    "version": FAVORITES_PROFILE_PREVIEW_PROTOCOL_VERSION,
                    "workspace_id": workspace_id,
                    "revision": revision,
                    **present_favorites_web_nodes(nodes),
                }
            )

    def _attach_transfers(self, app: FastAPI) -> None:
        @app.post(_EXPORT_PATH, include_in_schema=False)
        async def download_saved_revision(request: Request) -> Response:
            _require_no_query(request)
            if not favorites_profile_editing_available(request):
                raise _error(403, "Favorites downloads require an individual LAN operator session.")
            _require_same_origin_creation(request)
            profile_id, revision = await _read_creation(request)
            try:
                filename, archive = await self._run(lambda: _archive_saved_revision(
                    self._store.get_profile(profile_id, revision=revision)
                ))
            except FavoritesProfileNotFoundError:
                raise _error(404, "Saved Favorites revision is unavailable.") from None
            except FavoritesProfileStoreError:
                raise _error(503, "Favorites profile store is unavailable.") from None
            return Response(
                archive,
                media_type="application/zip",
                headers={**_HEADERS, "Content-Disposition": f'attachment; filename="{filename}"'},
            )

        @app.post(_IMPORT_PATH, include_in_schema=False)
        async def import_copied_folder(request: Request) -> JSONResponse:
            _require_no_query(request)
            if not favorites_profile_editing_available(request):
                raise _error(403, "Favorites imports require an individual LAN operator session.")
            _require_same_origin_creation(request)
            try:
                body = await _read_body(
                    request, _MAX_IMPORT_BODY_BYTES, "Favorites upload is too large.",
                )
            except ClientDisconnect:
                raise _error(499, "Favorites copied-folder import was canceled.") from None

            def save_new_profile() -> FavoritesProfileSummary:
                name, model, snapshot = _decode_import(body)
                validate_favorites_import_snapshot(snapshot)
                return self._store.create_profile(name, model, snapshot).summary

            try:
                summary = await self._run(save_new_profile)
            except FavoritesProfileNameError:
                raise _error(422, "Use a valid, unique name for the Favorites profile.") from None
            except ValueError:
                raise _error(
                    422, "Select a complete Favorites copy with its catalog and HPD files.",
                ) from None
            except FavoritesProfileLimitError:
                raise _error(409, "The Favorites profile store limit has been reached.") from None
            except FavoritesProfileStoreError:
                raise _error(503, "Favorites profile store is unavailable.") from None
            return _response(present_favorites_profile_summary(summary), status_code=201)

    def _attach_transfer_export(
        self,
        app: FastAPI,
        operator_session_active: Callable[[bytes], bool],
    ) -> None:
        @app.post(_TRANSFER_EXPORT_PATH, include_in_schema=False)
        async def download_profile_transfer(request: Request) -> Response:
            _require_no_query(request)
            if not favorites_profile_editing_available(request):
                raise _error(403, "Favorites downloads require an individual LAN operator session.")
            _require_same_origin_creation(request)
            owner = _owner_secret(request)
            payload = await _read_object(
                request, {"profile_id", "baseline_revision", "intended_revision"},
            )
            profile_id = payload["profile_id"]
            baseline_revision, intended_revision = (
                payload["baseline_revision"], payload["intended_revision"],
            )
            if (
                not isinstance(profile_id, str)
                or type(baseline_revision) is not int
                or type(intended_revision) is not int
                or not _adjacent_revisions(baseline_revision, intended_revision)
            ):
                raise _error(422, "Choose adjacent saved Favorites revisions.")

            def operator_active() -> bool:
                return not self._shutdown.is_set() and operator_session_active(owner)

            def require_current(revision: int) -> None:
                if revision != intended_revision:
                    raise FavoritesProfileConflictError(
                        expected=intended_revision, actual=revision,
                    )

            def create_archive() -> tuple[bytes, str]:
                if not operator_active():
                    raise _error(403, "Favorites transfer download authorization expired.")
                intended = self._store.get_profile(profile_id)
                require_current(intended.summary.revision)
                baseline = self._store.get_profile(profile_id, revision=baseline_revision)
                archive = build_favorites_usb_transfer(baseline, intended)
                digest = hashlib.sha256(archive).hexdigest()
                # The profile can advance while the immutable pair is being reviewed.
                require_current(self._store.get_profile_summary(profile_id).revision)
                return archive, digest

            async def prepare() -> tuple[bytes, str]:
                try:
                    return await self._run(create_archive)
                except FavoritesProfileConflictError:
                    raise _error(
                        409, "Refresh Favorites and select its current revision.",
                    ) from None
                except FavoritesProfileNotFoundError:
                    raise _error(404, "Saved Favorites revision is unavailable.") from None
                except FavoritesProfileStoreError:
                    raise _error(503, "Favorites profile store is unavailable.") from None
                except FavoritesUsbTransferError:
                    raise _error(
                        422, "Select saved SDS100 revisions with one supported channel rename.",
                    ) from None

            return _TransferDownload(
                self._transfer_slots,
                prepare,
                operator_active,
                f"favorites-sds100-r{baseline_revision}-to-r{intended_revision}.zip",
            )

    async def _read_ftp(self, source: FavoritesFtpProfileSource) -> FavoritesStorageSnapshot:
        if not self._ftp_read_slot.acquire(blocking=False):
            raise _error(503, "The Favorites FTP source is busy.")
        deadline = time.monotonic() + _FTP_READ_TIMEOUT_SECONDS

        def read() -> FavoritesStorageSnapshot:
            try:
                if source.isolated_read:
                    return read_favorites_ftp_snapshot_before(
                        source.storage, limits=self._store.limits, deadline=deadline,
                    )
                return read_favorites_ftp_profile_snapshot(
                    source.storage, limits=self._store.limits,
                )
            finally:
                self._ftp_read_slot.release()

        try:
            worker = asyncio.get_running_loop().run_in_executor(None, read)
        except RuntimeError:
            self._ftp_read_slot.release()
            raise _error(503, "The Favorites FTP reader is unavailable.") from None

        def observe_result(done: asyncio.Future[FavoritesStorageSnapshot]) -> None:
            if not done.cancelled():
                done.exception()

        worker.add_done_callback(observe_result)
        complete, _ = await asyncio.wait({worker}, timeout=max(0.0, deadline - time.monotonic()))
        if not complete:
            raise _error(504, "The Favorites FTP read timed out.")
        try:
            return worker.result()
        except TimeoutError:
            raise _error(504, "The Favorites FTP read timed out.") from None

    def _attach_ftp_import(
        self,
        app: FastAPI,
        source: FavoritesFtpProfileSource,
        operator_session_active: Callable[[bytes], bool],
    ) -> None:
        @app.get(_FTP_SOURCES_PATH, include_in_schema=False)
        async def ftp_import_sources(request: Request) -> JSONResponse:
            _require_no_query(request)
            if not favorites_profile_editing_available(request):
                raise _error(403, "Favorites imports require an individual LAN operator session.")
            return _response({
                "sources": [{"label": source.label, "compatibility": "sds200"}],
            })

        @app.post(_FTP_IMPORT_PATH, include_in_schema=False)
        async def import_ftp_profile(request: Request) -> JSONResponse:
            _require_no_query(request)
            if not favorites_profile_editing_available(request):
                raise _error(403, "Favorites imports require an individual LAN operator session.")
            _require_same_origin_creation(request)
            payload = await _read_object(request, {"source_label", "name"})
            if payload["source_label"] != source.label:
                raise _error(404, "The Favorites FTP source is unavailable.")
            name = payload["name"]
            if not isinstance(name, str):
                raise _error(422, "Use a valid, unique name for the Favorites profile.")
            owner = _owner_secret(request)
            abandoned = threading.Event()

            def authorize_save() -> None:
                if (
                    self._shutdown.is_set()
                    or abandoned.is_set()
                    or not operator_session_active(owner)
                ):
                    raise _error(403, "Favorites FTP import authorization expired.")

            def save(snapshot: FavoritesStorageSnapshot) -> FavoritesProfileSummary:
                with self._lifecycle_lock:
                    return self._store.create_profile(
                        name, FavoritesProfileCompatibility.SDS200, snapshot,
                        authorize=authorize_save,
                    ).summary

            try:
                self._store.validate_name(name)
                authorize_save()
                snapshot = await self._read_ftp(source)
                if await request.is_disconnected():
                    raise _error(499, "Favorites FTP import was canceled.")
                summary = await self._run(lambda: save(snapshot))
            except FavoritesProfileNameError:
                raise _error(422, "Use a valid, unique name for the Favorites profile.") from None
            except FavoritesFtpStorageError:
                raise _error(502, "The Favorites FTP source could not be read.") from None
            except ValueError:
                raise _error(
                    422, "The Favorites FTP source does not contain a complete copy.",
                ) from None
            except FavoritesProfileLimitError:
                raise _error(409, "The Favorites profile store limit has been reached.") from None
            except FavoritesProfileStoreError:
                raise _error(503, "Favorites profile store is unavailable.") from None
            finally:
                abandoned.set()
            return _response(present_favorites_profile_summary(summary), status_code=201)

    def _attach_ftp_comparison(
        self,
        app: FastAPI,
        source: FavoritesFtpProfileSource,
        operator_session_active: Callable[[bytes], bool],
    ) -> None:
        @app.post(_FTP_COMPARE_PATH, include_in_schema=False)
        async def compare_ftp_profile(request: Request) -> JSONResponse:
            _require_no_query(request)
            if not favorites_profile_editing_available(request):
                raise _error(
                    403, "Favorites comparisons require an individual LAN operator session.",
                )
            _require_same_origin_creation(request)
            payload = await _read_object(
                request, {"source_label", "profile_id", "profile_revision"},
            )
            if payload["source_label"] != source.label:
                raise _error(404, "The Favorites FTP source is unavailable.")
            profile_id, revision = payload["profile_id"], payload["profile_revision"]
            if not isinstance(profile_id, str) or type(revision) is not int or revision <= 0:
                raise _error(422, "Favorites profile request is invalid.")
            owner = _owner_secret(request)

            def require_active_operator() -> None:
                if self._shutdown.is_set() or not operator_session_active(owner):
                    raise _error(403, "Favorites FTP comparison authorization expired.")

            def load_saved_snapshot() -> FavoritesStorageSnapshot:
                saved = self._store.get_profile(profile_id, revision=revision)
                if saved.summary.compatibility is FavoritesProfileCompatibility.SDS100:
                    raise _error(422, "Choose an SDS200 or Shared Favorites revision.")
                validate_favorites_import_snapshot(saved.snapshot)
                return saved.snapshot

            require_active_operator()
            try:
                saved_snapshot = await self._run(load_saved_snapshot)
            except FavoritesProfileNotFoundError:
                raise _error(404, "Saved Favorites revision is unavailable.") from None
            except FavoritesProfileStoreError:
                raise _error(503, "Favorites profile store is unavailable.") from None
            except ValueError:
                raise _error(422, "The saved revision does not contain a complete copy.") from None

            require_active_operator()
            try:
                scanner_snapshot = await self._read_ftp(source)
            except FavoritesFtpStorageError:
                raise _error(502, "The Favorites FTP source could not be read.") from None
            except ValueError:
                raise _error(
                    422, "The Favorites FTP source does not contain a complete copy.",
                ) from None
            if await request.is_disconnected():
                raise _error(499, "Favorites FTP comparison was canceled.")
            require_active_operator()
            return _response({
                "source_label": source.label,
                "profile_id": profile_id,
                "profile_revision": revision,
                **_compare_snapshot_files(scanner_snapshot, saved_snapshot),
            })

    async def _run_draft(self, operation: Callable[[], dict[str, object]]) -> JSONResponse:
        def execute() -> dict[str, object]:
            with self._lifecycle_lock:
                return operation()

        try:
            return _response(await self._run(execute))
        except FavoritesWebWorkspaceNotFoundError:
            raise _error(404, "Draft unavailable. Reopen the saved profile.") from None
        except FavoritesProfileConflictError:
            raise _error(409, "A newer profile revision exists. Discard and refresh.") from None
        except FavoritesProfileNotFoundError:
            raise _error(404, "The saved profile is unavailable.") from None
        except FavoritesWebWorkspaceConflictError:
            raise HTTPException(
                status_code=409,
                detail="The draft revision changed. Reload the draft.",
                headers={**_HEADERS, "X-SDSCTL-Favorites-Error": "draft-revision-conflict"},
            ) from None
        except FavoritesProfileLimitError:
            raise _error(409, "The saved-profile storage limit has been reached.") from None
        except (FavoritesWebWorkspaceError, FavoritesProfileStoreError):
            raise _error(503, "Favorites draft service or capacity is unavailable.") from None
        except FavoritesRecordEditError:
            raise _error(422, "Use an editable entry and a supported value.") from None
        except FavoritesEditorError:
            # The underlying editor may include navigation provenance in errors.
            raise _error(422, "The draft request was rejected. Review the change.") from None

    def _draft_state(
        self, owner: bytes, summary: FavoritesWebWorkspaceSummary,
    ) -> dict[str, object]:
        return {
            "draft": present_favorites_web_summary(summary),
            "channel_service_types": dict(FAVORITES_CHANNEL_SERVICE_TYPES),
            **present_favorites_web_nodes(self._drafts.nodes(
                owner, summary.workspace_id, expected_revision=summary.revision,
            )),
        }

    def _attach_drafts(self, app: FastAPI) -> None:
        def draft_owner(request: Request) -> bytes:
            _require_no_query(request)
            if not favorites_profile_editing_available(request):
                raise _error(403, "Favorites editing requires an individual LAN operator session.")
            return _owner_secret(request)

        @app.post(_DRAFT_PATH, include_in_schema=False)
        async def open_draft(request: Request) -> JSONResponse:
            owner = draft_owner(request)
            _require_same_origin_creation(request)
            profile_id, revision = await _read_creation(request)

            def open_current_revision() -> dict[str, object]:
                summary = self._drafts.create_profile_draft(
                    owner, self._store, profile_id, expected_profile_revision=revision
                )
                return self._draft_state(owner, summary)

            return await self._run_draft(open_current_revision)

        @app.get(f"{_DRAFT_PATH}/{{workspace_id}}", include_in_schema=False)
        async def read_draft(workspace_id: str, request: Request) -> JSONResponse:
            owner = draft_owner(request)
            return await self._run_draft(lambda: self._draft_state(
                owner, self._drafts.summary(owner, workspace_id),
            ))

        def draft_entry(payload: dict[str, object]) -> tuple[int, str]:
            revision, node = payload["revision"], payload["node_id"]
            if type(revision) is not int or revision < 0:
                raise _error(422, "Favorites draft revision is invalid.")
            if not isinstance(node, str) or len(node) > 128:
                raise _error(422, "Favorites draft entry is invalid.")
            return revision, node

        def draft_name(value: object) -> str:
            if (
                not isinstance(value, str) or not value.strip()
                or re.fullmatch(r"[ -~]{1,64}", value) is None
            ):
                raise _error(422, "Enter a nonempty name of up to 64 printable ASCII characters.")
            return value

        async def entry_request(
            request: Request, *, field: Literal["name", "value"] | None = None,
        ) -> tuple[bytes, int, str, str | None]:
            owner = draft_owner(request)
            _require_same_origin_creation(request)
            keys = {"revision", "node_id"}
            if field is not None:
                keys.add(field)
            payload = await _read_object(request, keys)
            revision, node = draft_entry(payload)
            if field is None:
                return owner, revision, node, None
            value = payload[field]
            if field == "value":
                if not isinstance(value, str) or not 1 <= len(value) <= 11:
                    raise _error(422, "Enter a supported channel setting.")
                return owner, revision, node, value
            return owner, revision, node, draft_name(value)

        @app.post(f"{_DRAFT_PATH}/{{workspace_id}}/rename", include_in_schema=False)
        async def rename_draft(workspace_id: str, request: Request) -> JSONResponse:
            owner, revision, node, name = await entry_request(request, field="name")
            assert name is not None
            return await self._run_draft(lambda: self._draft_state(
                owner,
                self._drafts.rename(owner, workspace_id, expected_revision=revision,
                                    node_id=node, name=name),
            ))

        async def set_draft_channel_setting(
            workspace_id: str,
            request: Request,
            operation: FavoritesChannelSettingOperation,
        ) -> JSONResponse:
            owner, revision, node, value = await entry_request(request, field="value")
            assert value is not None
            return await self._run_draft(lambda: self._draft_state(
                owner,
                self._drafts.edit_channel_setting(
                    owner,
                    workspace_id,
                    expected_revision=revision,
                    node_id=node,
                    operation=operation,
                    value=value,
                ),
            ))

        @app.post(f"{_DRAFT_PATH}/{{workspace_id}}/channel-value", include_in_schema=False)
        async def set_draft_channel_value(workspace_id: str, request: Request) -> JSONResponse:
            return await set_draft_channel_setting(workspace_id, request, "channel-value")

        @app.post(f"{_DRAFT_PATH}/{{workspace_id}}/channel-avoid", include_in_schema=False)
        async def set_draft_channel_avoid(workspace_id: str, request: Request) -> JSONResponse:
            return await set_draft_channel_setting(workspace_id, request, "channel-avoid")

        @app.post(f"{_DRAFT_PATH}/{{workspace_id}}/channel-attenuation", include_in_schema=False)
        async def set_draft_channel_attenuation(
            workspace_id: str, request: Request,
        ) -> JSONResponse:
            return await set_draft_channel_setting(workspace_id, request, "channel-attenuation")

        @app.post(f"{_DRAFT_PATH}/{{workspace_id}}/channel-delay", include_in_schema=False)
        async def set_draft_channel_delay(workspace_id: str, request: Request) -> JSONResponse:
            return await set_draft_channel_setting(workspace_id, request, "channel-delay")

        @app.post(f"{_DRAFT_PATH}/{{workspace_id}}/channel-priority", include_in_schema=False)
        async def set_draft_channel_priority(workspace_id: str, request: Request) -> JSONResponse:
            return await set_draft_channel_setting(workspace_id, request, "channel-priority")

        @app.post(f"{_DRAFT_PATH}/{{workspace_id}}/channel-modulation", include_in_schema=False)
        async def set_draft_channel_modulation(workspace_id: str, request: Request) -> JSONResponse:
            return await set_draft_channel_setting(workspace_id, request, "channel-modulation")

        @app.post(f"{_DRAFT_PATH}/{{workspace_id}}/channel-audio-option", include_in_schema=False)
        async def set_draft_channel_audio_option(
            workspace_id: str, request: Request,
        ) -> JSONResponse:
            return await set_draft_channel_setting(workspace_id, request, "channel-audio-option")

        @app.post(f"{_DRAFT_PATH}/{{workspace_id}}/channel-volume-offset", include_in_schema=False)
        async def set_draft_channel_volume_offset(
            workspace_id: str, request: Request,
        ) -> JSONResponse:
            return await set_draft_channel_setting(workspace_id, request, "channel-volume-offset")

        @app.post(f"{_DRAFT_PATH}/{{workspace_id}}/channel-alert-tone", include_in_schema=False)
        async def set_draft_channel_alert_tone(workspace_id: str, request: Request) -> JSONResponse:
            return await set_draft_channel_setting(workspace_id, request, "channel-alert-tone")

        @app.post(f"{_DRAFT_PATH}/{{workspace_id}}/channel-alert-volume", include_in_schema=False)
        async def set_draft_channel_alert_volume(
            workspace_id: str, request: Request,
        ) -> JSONResponse:
            return await set_draft_channel_setting(workspace_id, request, "channel-alert-volume")

        @app.post(f"{_DRAFT_PATH}/{{workspace_id}}/channel-alert-color", include_in_schema=False)
        async def set_draft_channel_alert_color(
            workspace_id: str, request: Request,
        ) -> JSONResponse:
            return await set_draft_channel_setting(workspace_id, request, "channel-alert-color")

        @app.post(f"{_DRAFT_PATH}/{{workspace_id}}/channel-alert-pattern", include_in_schema=False)
        async def set_draft_channel_alert_pattern(
            workspace_id: str, request: Request,
        ) -> JSONResponse:
            return await set_draft_channel_setting(workspace_id, request, "channel-alert-pattern")

        @app.post(f"{_DRAFT_PATH}/{{workspace_id}}/channel-number-tag", include_in_schema=False)
        async def set_draft_channel_number_tag(
            workspace_id: str, request: Request,
        ) -> JSONResponse:
            return await set_draft_channel_setting(workspace_id, request, "channel-number-tag")

        @app.post(f"{_DRAFT_PATH}/{{workspace_id}}/channel-tdma-slot", include_in_schema=False)
        async def set_draft_channel_tdma_slot(workspace_id: str, request: Request) -> JSONResponse:
            return await set_draft_channel_setting(workspace_id, request, "channel-tdma-slot")

        @app.post(f"{_DRAFT_PATH}/{{workspace_id}}/channel-service-type", include_in_schema=False)
        async def set_draft_channel_service_type(
            workspace_id: str, request: Request,
        ) -> JSONResponse:
            return await set_draft_channel_setting(workspace_id, request, "channel-service-type")

        @app.post(f"{_DRAFT_PATH}/{{workspace_id}}/create-channel", include_in_schema=False)
        async def create_draft_channel(workspace_id: str, request: Request) -> JSONResponse:
            owner = draft_owner(request)
            _require_same_origin_creation(request)
            payload = await _read_object(
                request, {"revision", "node_id", "name", "value", "service_type"},
            )
            revision, node = draft_entry(payload)
            name = draft_name(payload["name"])
            value = payload["value"]
            service_type = payload["service_type"]
            if not isinstance(value, str) or not 1 <= len(value) <= 11:
                raise _error(422, "Enter a supported channel frequency or talkgroup ID.")
            if (
                not isinstance(service_type, str)
                or service_type not in FAVORITES_CHANNEL_SERVICE_TYPES
            ):
                raise _error(422, "Choose a named service type.")
            return await self._run_draft(lambda: self._draft_state(
                owner,
                self._drafts.create_channel(
                    owner, workspace_id, expected_revision=revision, node_id=node,
                    name=name, value=value, service_type=service_type,
                ),
            ))

        @app.post(f"{_DRAFT_PATH}/{{workspace_id}}/copy-channel", include_in_schema=False)
        async def copy_draft_channel(workspace_id: str, request: Request) -> JSONResponse:
            owner = draft_owner(request)
            _require_same_origin_creation(request)
            payload = await _read_object(
                request, {"revision", "node_id", "source_node_id", "name", "value"},
            )
            revision, node = draft_entry(payload)
            source_node = payload["source_node_id"]
            name = draft_name(payload["name"])
            value = payload["value"]
            if not isinstance(source_node, str) or len(source_node) > 128:
                raise _error(422, "Choose a source channel from this draft.")
            if value is not None and (not isinstance(value, str) or not 1 <= len(value) <= 11):
                raise _error(422, "Enter a supported channel setting.")
            return await self._run_draft(lambda: self._draft_state(
                owner,
                self._drafts.copy_channel(
                    owner, workspace_id, expected_revision=revision, node_id=node,
                    source_node_id=source_node, name=name, value=value,
                ),
            ))

        @app.post(f"{_DRAFT_PATH}/{{workspace_id}}/duplicate", include_in_schema=False)
        async def duplicate_draft(workspace_id: str, request: Request) -> JSONResponse:
            owner, revision, node, name = await entry_request(request, field="name")
            return await self._run_draft(lambda: self._draft_state(
                owner,
                self._drafts.duplicate(owner, workspace_id, expected_revision=revision,
                                       node_id=node, name=name),
            ))

        @app.post(f"{_DRAFT_PATH}/{{workspace_id}}/delete", include_in_schema=False)
        async def delete_draft(workspace_id: str, request: Request) -> JSONResponse:
            owner, revision, node, _ = await entry_request(request)
            return await self._run_draft(lambda: self._draft_state(
                owner,
                self._drafts.delete(owner, workspace_id, expected_revision=revision, node_id=node),
            ))

        async def revision_request(request: Request) -> tuple[bytes, int]:
            owner = draft_owner(request)
            _require_same_origin_creation(request)
            payload = await _read_object(request, {"revision"})
            revision = payload["revision"]
            if type(revision) is not int or revision < 0:
                raise _error(422, "Favorites draft revision is invalid.")
            return owner, revision

        @app.post(f"{_DRAFT_PATH}/{{workspace_id}}/undo", include_in_schema=False)
        async def undo_draft(workspace_id: str, request: Request) -> JSONResponse:
            owner, revision = await revision_request(request)
            return await self._run_draft(lambda: self._draft_state(
                owner, self._drafts.undo(owner, workspace_id, expected_revision=revision),
            ))

        @app.post(f"{_DRAFT_PATH}/{{workspace_id}}/review", include_in_schema=False)
        async def review_draft(workspace_id: str, request: Request) -> JSONResponse:
            owner, revision = await revision_request(request)

            def review_current_revision() -> dict[str, object]:
                review, edits, token = self._drafts.review_profile_draft(
                    owner, workspace_id, expected_revision=revision
                )
                reviewed_edits = [present_favorites_profile_edit(edit) for edit in edits]
                return {"review": {
                    **present_favorites_web_review(review),
                    "confirmation_token": token,
                    "edits": reviewed_edits,
                    "renames": [
                        {key: value for key, value in edit.items() if key != "operation"}
                        for edit in reviewed_edits
                        if edit["operation"] == "rename"
                    ],
                }}

            return await self._run_draft(review_current_revision)

        @app.post(f"{_DRAFT_PATH}/{{workspace_id}}/save", include_in_schema=False)
        async def save_draft(workspace_id: str, request: Request) -> JSONResponse:
            owner = draft_owner(request)
            _require_same_origin_creation(request)
            payload = await _read_object(request, {"revision", "confirmation_token"})
            revision, token = payload["revision"], payload["confirmation_token"]
            if (
                type(revision) is not int or revision < 0
                or not isinstance(token, str) or re.fullmatch(r"[A-Za-z0-9_-]{43}", token) is None
            ):
                raise _error(422, "Favorites draft confirmation is invalid.")

            def save_current_revision() -> dict[str, object]:
                saved = self._drafts.save_profile_draft(
                    owner, workspace_id, expected_revision=revision, confirmation_token=token,
                    store=self._store,
                )
                return {"profile_id": saved.profile_id, "revision": saved.revision}

            return await self._run_draft(save_current_revision)

        @app.post(f"{_DRAFT_PATH}/{{workspace_id}}/discard", include_in_schema=False)
        async def discard_draft(workspace_id: str, request: Request) -> JSONResponse:
            owner, revision = await revision_request(request)

            def discard_current_revision() -> dict[str, object]:
                self._drafts.summary(owner, workspace_id, expected_revision=revision)
                self._drafts.discard(owner, workspace_id)
                return {"discarded": True}

            return await self._run_draft(discard_current_revision)

def attach_favorites_profile_preview_routes(
    app: FastAPI,
    store: FavoritesProfileStore,
) -> FavoritesProfilePreviewHTTP:
    """Attach and return one lifecycle owner for read-only profile previews."""

    adapter = FavoritesProfilePreviewHTTP(store)
    adapter.attach(app)
    app.router.add_event_handler("shutdown", adapter.close)
    return adapter


__all__ = [
    "FAVORITES_PROFILE_PREVIEW_OWNER_STATE",
    "FAVORITES_PROFILE_PREVIEW_PATH",
    "FAVORITES_PROFILE_PREVIEW_PROTOCOL",
    "FAVORITES_PROFILE_PREVIEW_PROTOCOL_VERSION",
    "FavoritesProfilePreviewHTTP",
    "attach_favorites_profile_preview_routes",
]
