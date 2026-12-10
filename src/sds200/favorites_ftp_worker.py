"""Supervise the configured read-only Favorites FTP transport in a child process."""

import base64
import json
import subprocess
import sys
import time
from dataclasses import asdict

from .favorites_profile_import import read_favorites_ftp_profile_snapshot
from .favorites_profile_store import FavoritesProfileSnapshotError, FavoritesProfileStoreLimits
from .favorites_storage import FavoritesStorageDocument, FavoritesStorageSnapshot
from .favorites_storage_ftp import (
    FavoritesFtpReadConfiguration,
    FavoritesFtpReadCredential,
    FavoritesFtpStorageError,
    FavoritesFtpStorageErrorReason,
    FavoritesFtpStorageSource,
    _ftplib_session_factory,
)


def read_favorites_ftp_snapshot_before(
    source: FavoritesFtpStorageSource,
    *,
    limits: FavoritesProfileStoreLimits,
    deadline: float,
) -> FavoritesStorageSnapshot:
    """Read the configured source with one monotonic deadline, including transport cleanup."""
    if source.session_factory is not _ftplib_session_factory:
        raise TypeError("Isolated Favorites FTP reads require the standard FTP session factory.")
    if deadline <= time.monotonic():
        raise TimeoutError("Favorites FTP read timed out.")
    request = json.dumps({
        "configuration": asdict(source.configuration),
        "limits": asdict(limits),
        "password": source.resolve_read_password(),
    }).encode()
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("Favorites FTP read timed out.")

    try:
        result = subprocess.run(
            [sys.executable, "-m", __name__],
            input=request,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=remaining,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise TimeoutError("Favorites FTP read timed out.") from None
    except OSError:
        raise FavoritesFtpStorageError(
            FavoritesFtpStorageErrorReason.CONNECTION_FAILED,
            "Could not start the Favorites FTP reader.",
        ) from None

    if result.returncode == 2:
        raise FavoritesProfileSnapshotError("The Favorites FTP catalog is incomplete or invalid.")
    if result.returncode:
        raise FavoritesFtpStorageError(
            FavoritesFtpStorageErrorReason.RETRIEVAL_FAILED,
            "Could not read one stable Favorites FTP snapshot.",
        )
    try:
        payload = json.loads(result.stdout)
        snapshot = FavoritesStorageSnapshot(
            catalog_bytes=base64.b64decode(payload["catalog"], validate=True),
            documents=tuple(
                FavoritesStorageDocument(name, base64.b64decode(content, validate=True))
                for name, content in payload["documents"]
            ),
        )
    except (KeyError, TypeError, ValueError):
        raise FavoritesFtpStorageError(
            FavoritesFtpStorageErrorReason.RETRIEVAL_FAILED,
            "The Favorites FTP reader returned an invalid snapshot.",
        ) from None
    if deadline <= time.monotonic():
        raise TimeoutError("Favorites FTP read timed out.")
    return snapshot


def _run_worker() -> int:
    """Return verified source bytes after the read-only transport closes."""
    request = json.load(sys.stdin)
    values = request["configuration"]
    values["credential"] = FavoritesFtpReadCredential(**values["credential"])
    source = FavoritesFtpStorageSource(
        FavoritesFtpReadConfiguration(**values),
        secret_resolver=lambda _variable: request["password"],
    )
    try:
        snapshot = read_favorites_ftp_profile_snapshot(
            source, limits=FavoritesProfileStoreLimits(**request["limits"]),
        )
    except FavoritesFtpStorageError:
        return 1
    except ValueError:
        return 2

    json.dump({
        "catalog": base64.b64encode(snapshot.catalog_bytes).decode("ascii"),
        "documents": [
            [document.filename, base64.b64encode(document.content).decode("ascii")]
            for document in snapshot.documents
        ],
    }, sys.stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(_run_worker())
