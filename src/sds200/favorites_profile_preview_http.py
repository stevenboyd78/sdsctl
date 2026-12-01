"""Authenticated read-only HTTP previews for durable Favorites profiles.

The adapter accepts only a server-derived owner secret from trusted dashboard
admission.  It opens one exact immutable profile revision, returns path-free
workspace and navigation DTOs, and deliberately exposes no profile mutation,
draft, import/export, target, scanner, USB, FTP, review, or write route.
"""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Callable
from typing import TypeVar

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from .favorites_profile_store import (
    FavoritesProfileConflictError,
    FavoritesProfileNotFoundError,
    FavoritesProfileStore,
    FavoritesProfileStoreError,
)
from .favorites_profile_workspace import FavoritesProfileWorkspacePreviews
from .favorites_web_presentation import (
    present_favorites_web_nodes,
    present_favorites_web_summary,
)
from .favorites_web_workspace import (
    FavoritesWebWorkspaceError,
    FavoritesWebWorkspaceLimitError,
    FavoritesWebWorkspaceNotFoundError,
    FavoritesWebWorkspaceSummary,
)

FAVORITES_PROFILE_PREVIEW_PATH = "/api/v1/favorites/profile-previews"
FAVORITES_PROFILE_PREVIEW_PROTOCOL = "sdsctl.favorites-profile-preview"
FAVORITES_PROFILE_PREVIEW_PROTOCOL_VERSION = 1
FAVORITES_PROFILE_PREVIEW_OWNER_STATE = "sdsctl_favorites_preview_owner"

_CSRF_HEADER = "x-sdsctl-favorites-preview"
_MAX_BODY_BYTES = 1024
_WORKER_WAIT_SECONDS = 1.0
_WORKER_SLOTS = 2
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
        raise _error(403, "Same-origin Favorites preview creation is required.")


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


async def _read_creation(request: Request) -> tuple[str, int]:
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > _MAX_BODY_BYTES:
            raise _error(422, "Favorites preview request is invalid.")
    try:
        payload = json.loads(body, object_pairs_hook=_unique_object)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        raise _error(422, "Favorites preview request is invalid.") from None
    if (
        not isinstance(payload, dict)
        or set(payload) != {"profile_id", "profile_revision"}
        or not isinstance(payload["profile_id"], str)
        or type(payload["profile_revision"]) is not int
        or payload["profile_revision"] <= 0
    ):
        raise _error(422, "Favorites preview request is invalid.")
    return payload["profile_id"], payload["profile_revision"]


class FavoritesProfilePreviewHTTP:
    """Own bounded read-only preview routes and their process-local lifetime."""

    def __init__(self, store: FavoritesProfileStore) -> None:
        self._previews = FavoritesProfileWorkspacePreviews(store)
        self._worker_slots = asyncio.Semaphore(_WORKER_SLOTS)
        self._lifecycle_lock = threading.RLock()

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

    def close(self) -> None:
        """Discard every process-local preview at application shutdown."""

        with self._lifecycle_lock:
            self._previews.close()

    def attach(self, app: FastAPI) -> None:
        """Attach the exact read-only preview surface."""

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
