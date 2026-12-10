"""Seed private Favorites profiles from explicit snapshot sources."""

from dataclasses import replace
from pathlib import Path

from .favorites_profile_store import (
    FavoritesProfileCompatibility,
    FavoritesProfileSnapshotError,
    FavoritesProfileStore,
    FavoritesProfileStoreError,
    FavoritesProfileStoreLimits,
    FavoritesProfileSummary,
)
from .favorites_storage import FavoritesStorageSnapshot, project_favorites_storage_snapshot
from .favorites_storage_ftp import FavoritesFtpStorageSource
from .favorites_storage_local import (
    FavoritesCopiedTreeStorageError,
    FavoritesCopiedTreeStorageSource,
)


def validate_favorites_import_snapshot(snapshot: FavoritesStorageSnapshot) -> None:
    """Require a complete, unambiguous catalog for either offline import entry point."""
    workspace = project_favorites_storage_snapshot(snapshot)
    if workspace.missing_entries:
        raise FavoritesProfileSnapshotError(
            "The copied Favorites catalog references missing HPD files.",
        )
    if workspace.ambiguous_entries or workspace.duplicate_catalog_filenames:
        raise FavoritesProfileSnapshotError(
            "The copied Favorites catalog has ambiguous HPD references.",
        )


def import_favorites_copied_tree_profile(
    source: Path,
    profile_directory: Path,
    *,
    name: str,
    compatibility: FavoritesProfileCompatibility,
) -> FavoritesProfileSummary:
    """Create revision one from the exact catalog and HPD bytes of a complete copy."""

    if not profile_directory.is_absolute():
        raise ValueError("Favorites profile directory must be an absolute path.")
    try:
        canonical_source = source.resolve(strict=True)
        canonical_destination = profile_directory.resolve()
    except (OSError, RuntimeError) as error:
        raise ValueError(f"Cannot resolve the Favorites import paths: {error}") from error
    if canonical_destination.is_relative_to(canonical_source):
        raise ValueError("Choose a profile directory outside the copied Favorites directory.")

    limits = FavoritesProfileStoreLimits()
    try:
        snapshot = FavoritesCopiedTreeStorageSource(source).read_snapshot(
            max_snapshot_bytes=limits.max_snapshot_bytes,
            max_documents=limits.max_documents,
        )
        validate_favorites_import_snapshot(snapshot)
        with FavoritesProfileStore(profile_directory, limits=limits) as store:
            return store.create_profile(name, compatibility, snapshot).summary
    except (FavoritesCopiedTreeStorageError, FavoritesProfileStoreError) as error:
        raise ValueError(str(error)) from error


def read_favorites_ftp_profile_snapshot(
    source: FavoritesFtpStorageSource,
    *,
    limits: FavoritesProfileStoreLimits,
) -> FavoritesStorageSnapshot:
    """Read and validate an SDS200 snapshot before an authorized store operation."""

    configuration = source.configuration
    read_limit = min(configuration.max_snapshot_bytes, limits.max_snapshot_bytes)
    bounded_source = replace(source, configuration=replace(
        configuration,
        max_snapshot_bytes=read_limit,
        max_catalog_bytes=min(configuration.max_catalog_bytes, read_limit),
        max_document_bytes=min(configuration.max_document_bytes, read_limit),
    ))
    snapshot = bounded_source.read_snapshot(max_documents=limits.max_documents)
    validate_favorites_import_snapshot(snapshot)
    return snapshot


def import_favorites_ftp_profile(
    source: FavoritesFtpStorageSource,
    profile_directory: Path,
    *,
    name: str,
) -> FavoritesProfileSummary:
    """Create an SDS200 profile from an explicit trusted-network read-only FTP source."""

    if not profile_directory.is_absolute():
        raise ValueError("Favorites profile directory must be an absolute path.")
    limits = FavoritesProfileStoreLimits()
    snapshot = read_favorites_ftp_profile_snapshot(source, limits=limits)
    try:
        with FavoritesProfileStore(profile_directory, limits=limits) as store:
            profile = store.create_profile(name, FavoritesProfileCompatibility.SDS200, snapshot)
            return profile.summary
    except FavoritesProfileStoreError as error:
        raise ValueError(str(error)) from error
