"""Seed private Favorites profiles from explicit offline copies."""

from pathlib import Path

from .favorites_profile_store import (
    FavoritesProfileCompatibility,
    FavoritesProfileStore,
    FavoritesProfileStoreError,
    FavoritesProfileStoreLimits,
    FavoritesProfileSummary,
)
from .favorites_storage import FavoritesStorageSnapshot, project_favorites_storage_snapshot
from .favorites_storage_local import (
    FavoritesCopiedTreeStorageError,
    FavoritesCopiedTreeStorageSource,
)


def validate_favorites_import_snapshot(snapshot: FavoritesStorageSnapshot) -> None:
    """Require a complete, unambiguous catalog for either offline import entry point."""
    workspace = project_favorites_storage_snapshot(snapshot)
    if workspace.missing_entries:
        raise ValueError("The copied Favorites catalog references missing HPD files.")
    if workspace.ambiguous_entries or workspace.duplicate_catalog_filenames:
        raise ValueError("The copied Favorites catalog has ambiguous HPD references.")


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
