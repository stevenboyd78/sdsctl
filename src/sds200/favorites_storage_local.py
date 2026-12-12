"""Read-only storage source for an offline copied Favorites directory."""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from pathlib import Path

from .favorites_storage import (
    FavoritesStorageDocument,
    FavoritesStorageSnapshot,
)


class FavoritesCopiedTreeStorageError(RuntimeError):
    """Report a copied Favorites directory that cannot be safely read."""

    def __init__(
        self,
        path: Path,
        message: str,
    ) -> None:
        self.path = path
        self.message = message
        super().__init__(
            f"Favorites copied-tree storage error at {path}: {message}"
        )


def _directory_root(path: Path) -> Path:
    try:
        status = path.lstat()
    except FileNotFoundError as error:
        raise FavoritesCopiedTreeStorageError(
            path,
            "Favorites directory does not exist.",
        ) from error
    except OSError as error:
        raise FavoritesCopiedTreeStorageError(
            path,
            f"Could not inspect Favorites directory: {error}",
        ) from error

    if stat.S_ISLNK(status.st_mode):
        raise FavoritesCopiedTreeStorageError(
            path,
            "Favorites directory must not be a symbolic link.",
        )

    if not stat.S_ISDIR(status.st_mode):
        raise FavoritesCopiedTreeStorageError(
            path,
            "Favorites directory must be a directory.",
        )

    try:
        return path.resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise FavoritesCopiedTreeStorageError(
            path,
            f"Could not resolve Favorites directory: {error}",
        ) from error


def _file_state(status: os.stat_result) -> tuple[int, int, int, int, int, int, int]:
    return (
        status.st_dev,
        status.st_ino,
        status.st_mode,
        status.st_nlink,
        status.st_size,
        status.st_mtime_ns,
        status.st_ctime_ns,
    )


def read_favorites_regular_file(
    path: Path,
    *,
    description: str,
    max_bytes: int | None = None,
    require_single_link: bool = False,
) -> bytes:
    """Read one existing regular file with optional bounded, single-link verification."""

    try:
        initial = path.lstat()
    except FileNotFoundError as error:
        raise FavoritesCopiedTreeStorageError(
            path,
            f"{description} does not exist.",
        ) from error
    except OSError as error:
        raise FavoritesCopiedTreeStorageError(
            path,
            f"Could not inspect {description}: {error}",
        ) from error

    if stat.S_ISLNK(initial.st_mode):
        raise FavoritesCopiedTreeStorageError(
            path,
            f"{description} must not be a symbolic link.",
        )

    if not stat.S_ISREG(initial.st_mode):
        raise FavoritesCopiedTreeStorageError(
            path,
            f"{description} must be a regular file.",
        )

    no_follow = getattr(os, "O_NOFOLLOW", 0)
    nonblocking = getattr(os, "O_NONBLOCK", 0)
    if require_single_link:
        if initial.st_nlink != 1:
            raise FavoritesCopiedTreeStorageError(
                path,
                f"{description} must not be a hard link.",
            )
        if not no_follow or not nonblocking:
            raise FavoritesCopiedTreeStorageError(
                path,
                "This platform does not support no-follow, non-blocking Favorites reads.",
            )

    flags = (
        os.O_RDONLY
        | getattr(os, "O_BINARY", 0)
        | no_follow
        | (nonblocking if require_single_link else 0)
    )

    try:
        descriptor = os.open(path, flags)
    except OSError as error:
        raise FavoritesCopiedTreeStorageError(
            path,
            f"Could not open {description}: {error}",
        ) from error

    try:
        opened = os.fstat(descriptor)

        if not stat.S_ISREG(opened.st_mode):
            raise FavoritesCopiedTreeStorageError(
                path,
                f"{description} changed to a non-regular file.",
            )

        if (
            opened.st_dev,
            opened.st_ino,
        ) != (
            initial.st_dev,
            initial.st_ino,
        ):
            raise FavoritesCopiedTreeStorageError(
                path,
                f"{description} changed while being opened.",
            )

        if require_single_link and _file_state(initial) != _file_state(opened):
            raise FavoritesCopiedTreeStorageError(
                path,
                f"{description} changed while being opened.",
            )

        if max_bytes is not None and opened.st_size > max_bytes:
            raise FavoritesCopiedTreeStorageError(path, "Favorites snapshot byte limit exceeded.")

        try:
            with os.fdopen(
                descriptor,
                "rb",
                closefd=False,
            ) as handle:
                content = handle.read() if max_bytes is None else handle.read(max_bytes + 1)
        except OSError as error:
            raise FavoritesCopiedTreeStorageError(
                path,
                f"Could not read {description}: {error}",
            ) from error

        if max_bytes is not None and len(content) > max_bytes:
            raise FavoritesCopiedTreeStorageError(path, "Favorites snapshot byte limit exceeded.")
        final = os.fstat(descriptor)

        if (
            final.st_dev,
            final.st_ino,
            final.st_size,
            final.st_mtime_ns,
        ) != (
            opened.st_dev,
            opened.st_ino,
            opened.st_size,
            opened.st_mtime_ns,
        ):
            raise FavoritesCopiedTreeStorageError(
                path,
                f"{description} changed while being read.",
            )

        if require_single_link:
            try:
                named = path.lstat()
            except OSError as error:
                raise FavoritesCopiedTreeStorageError(
                    path,
                    f"{description} changed while being read.",
                ) from error
            if (
                _file_state(opened) != _file_state(final)
                or _file_state(final) != _file_state(named)
                or len(content) != final.st_size
            ):
                raise FavoritesCopiedTreeStorageError(
                    path,
                    f"{description} changed while being read.",
                )

        return content
    finally:
        os.close(descriptor)


@dataclass(frozen=True, slots=True)
class FavoritesCopiedTreeStorageSource:
    """Read one offline copied ``favorites_lists`` directory."""

    favorites_directory: Path

    def __post_init__(self) -> None:
        if not isinstance(
            self.favorites_directory,
            Path,
        ):
            raise TypeError(
                "Favorites copied-tree directory must be pathlib.Path."
            )

    def read_snapshot(
        self,
        *,
        max_snapshot_bytes: int | None = None,
        max_documents: int | None = None,
        require_single_link: bool = False,
    ) -> FavoritesStorageSnapshot:
        """Read catalog and immediate HPD bytes, with optional cumulative bounds."""

        for limit in (max_snapshot_bytes, max_documents):
            if limit is not None and (type(limit) is not int or limit < 1):
                raise ValueError("Favorites copied-tree read limits must be positive integers.")
        root = _directory_root(
            self.favorites_directory
        )

        catalog_bytes = read_favorites_regular_file(
            root / "f_list.cfg",
            description="Favorites catalog file",
            max_bytes=max_snapshot_bytes,
            require_single_link=require_single_link,
        )

        try:
            with os.scandir(root) as handle:
                entries = sorted(
                    handle,
                    key=lambda entry: entry.name,
                )
        except OSError as error:
            raise FavoritesCopiedTreeStorageError(
                root,
                f"Could not scan Favorites directory: {error}",
            ) from error

        documents: list[
            FavoritesStorageDocument
        ] = []
        remaining_bytes = (
            None if max_snapshot_bytes is None else max_snapshot_bytes - len(catalog_bytes)
        )

        for entry in entries:
            if entry.name == "f_list.cfg":
                continue

            if not entry.name.endswith(".hpd"):
                continue

            try:
                if entry.is_symlink():
                    raise FavoritesCopiedTreeStorageError(
                        Path(entry.path),
                        "Favorites HPD file must not be a symbolic link.",
                    )

                if not entry.is_file(
                    follow_symlinks=False
                ):
                    continue
            except OSError as error:
                raise FavoritesCopiedTreeStorageError(
                    Path(entry.path),
                    f"Could not inspect Favorites HPD file: {error}",
                ) from error

            # Validate the exact directory-entry name before reading it.
            FavoritesStorageDocument(
                filename=entry.name,
                content=b"",
            )

            if max_documents is not None and len(documents) >= max_documents:
                raise FavoritesCopiedTreeStorageError(
                    root, "Favorites snapshot document limit exceeded."
                )
            content = read_favorites_regular_file(
                Path(entry.path),
                description="Favorites HPD file",
                max_bytes=remaining_bytes,
                require_single_link=require_single_link,
            )
            if remaining_bytes is not None:
                remaining_bytes -= len(content)

            documents.append(
                FavoritesStorageDocument(
                    filename=entry.name,
                    content=content,
                )
            )

        return FavoritesStorageSnapshot(
            catalog_bytes=catalog_bytes,
            documents=tuple(documents),
        )


__all__ = [
    "FavoritesCopiedTreeStorageError",
    "FavoritesCopiedTreeStorageSource",
    "read_favorites_regular_file",
]
