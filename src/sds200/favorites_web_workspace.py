"""Bounded process-local ownership for a future Favorites web workspace.

This module owns no HTTP routes or device execution. It binds an authorized
owner to a copied tree or server-side snapshot and mediates revisioned edits.
"""

from __future__ import annotations

import hashlib
import math
import re
import secrets
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from hmac import compare_digest
from pathlib import Path
from typing import Literal

from .favorites_catalog import FavoritesCatalogEntry, FavoritesCatalogError
from .favorites_comparison import (
    FavoritesComparisonAmbiguity,
    FavoritesComparisonChangeKind,
    FavoritesComparisonSource,
)
from .favorites_editing import (
    can_copy_into_favorites_department,
    favorites_channel_alert_color,
    favorites_channel_alert_pattern,
    favorites_channel_alert_tone,
    favorites_channel_alert_volume,
    favorites_channel_attenuation,
    favorites_channel_avoid,
    favorites_channel_copy_settings,
    favorites_channel_delay,
    favorites_channel_modulation,
    favorites_channel_number_tag,
    favorites_channel_priority,
    favorites_channel_service_type,
    favorites_channel_value,
    favorites_channel_volume_offset,
    favorites_p25_tdma_slot,
)
from .favorites_editor import (
    FavoritesEditorError,
    FavoritesEditorSession,
    FavoritesEditorSourceKind,
    FavoritesEditorWriteResult,
    can_create_favorites_conventional_channel,
    can_create_favorites_p25_talkgroup,
    open_favorites_copied_tree_editor,
    owned_favorites_channel_audio_option,
    owned_favorites_p25_channel_record,
)
from .favorites_file import FavoritesFileParseError
from .favorites_hierarchy import (
    FavoritesConventionalChannel,
    FavoritesConventionalDepartment,
    FavoritesHierarchyError,
    FavoritesTrunkChannel,
    FavoritesTrunkDepartment,
)
from .favorites_navigation import (
    FavoritesNavigationKind,
    FavoritesNavigationNode,
    FavoritesNavigationPath,
)
from .favorites_profile_store import (
    FavoritesProfileConflictError,
    FavoritesProfileStore,
    FavoritesProfileSummary,
)
from .favorites_schema import (
    FavoritesSchemaRule,
    FavoritesSchemaSeverity,
)
from .favorites_storage import (
    FavoritesStorageFilenameError,
    FavoritesStorageSnapshot,
    is_portable_favorites_filename,
)
from .favorites_storage_local import FavoritesCopiedTreeStorageError
from .favorites_write_plan import FavoritesWriteBlocker, FavoritesWritePlan

FAVORITES_WEB_DEFAULT_MAX_WORKSPACES = 8
FAVORITES_WEB_DEFAULT_MAX_WORKSPACES_PER_OWNER = 2
FAVORITES_WEB_DEFAULT_MAX_DOCUMENTS = 256
FAVORITES_WEB_DEFAULT_MAX_RECORDS = 100_000
FAVORITES_WEB_DEFAULT_MAX_SNAPSHOT_BYTES = 16 * 1024 * 1024
FAVORITES_WEB_DEFAULT_MAX_MUTATIONS = 256
FAVORITES_WEB_DEFAULT_IDLE_SECONDS = 30 * 60
FAVORITES_WEB_DEFAULT_ABSOLUTE_SECONDS = 2 * 60 * 60

_SOURCE_LABEL = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
_WORKSPACE_ID = re.compile(r"[A-Za-z0-9_-]{24,128}")
_NODE_ID = re.compile(r"[A-Za-z0-9_-]{16,128}")
_TokenFactory = Callable[[], str]
_Clock = Callable[[], float]
FavoritesChannelSettingOperation = Literal[
    "channel-value", "channel-avoid", "channel-attenuation", "channel-delay", "channel-priority",
    "channel-modulation", "channel-audio-option", "channel-volume-offset",
    "channel-alert-tone", "channel-alert-volume",
    "channel-alert-color", "channel-alert-pattern", "channel-service-type", "channel-number-tag",
    "channel-tdma-slot",
]
_ProfileOperation = Literal[
    "rename", "duplicate", "delete", "copy-channel", "create-channel",
    FavoritesChannelSettingOperation,
]
_ChannelQualifier = (
    tuple[Literal["tuning", "number-tag"], str]
    | tuple[Literal["occurrence"], tuple[int, int]]
)
_CHANNEL_KINDS = (
    FavoritesNavigationKind.CONVENTIONAL_CHANNEL,
    FavoritesNavigationKind.TRUNK_CHANNEL,
)


def _duplicate_list_files(
    nodes: Iterable[FavoritesNavigationNode],
) -> dict[FavoritesNavigationPath, str]:
    """Identify same-named catalog entries by their portable HPD member names."""

    entries = {
        node.path: node.source for node in nodes if isinstance(node.source, FavoritesCatalogEntry)
    }
    counts = Counter(entry.name for entry in entries.values())
    return {
        path: entry.filename
        for path, entry in entries.items()
        if counts[entry.name] > 1
        and len(entry.filename) > 4
        and entry.filename.casefold().endswith(".hpd")
        and entry.filename.isprintable()
        and is_portable_favorites_filename(entry.filename)
    }


def _duplicate_list_file_for_path(
    editor: FavoritesEditorSession, path: FavoritesNavigationPath,
) -> str | None:
    root = FavoritesNavigationPath(path.indexes[:1])
    return _duplicate_list_files(editor.navigation.roots).get(root)


_SYSTEM_KINDS = (
    FavoritesNavigationKind.CONVENTIONAL_SYSTEM, FavoritesNavigationKind.TRUNK_SYSTEM,
)
_DEPARTMENT_KINDS = (
    FavoritesNavigationKind.CONVENTIONAL_DEPARTMENT, FavoritesNavigationKind.TRUNK_DEPARTMENT,
)


def _sibling_name_occurrence(
    editor: FavoritesEditorSession, path: FavoritesNavigationPath | None,
    kinds: tuple[FavoritesNavigationKind, ...],
) -> tuple[int, int] | None:
    """Return a named branch's occurrence among its same-named siblings."""

    if path is None:
        return None
    parent = path.parent
    node = editor.node(path)
    if parent is None or not node.name or node.kind not in kinds:
        return None
    matches = [
        sibling.path for sibling in editor.node(parent).children
        if sibling.kind in kinds and sibling.name == node.name
    ]
    return (matches.index(path) + 1, len(matches)) if len(matches) > 1 else None


def _duplicate_channel_qualifiers(
    siblings: Iterable[FavoritesNavigationNode],
) -> dict[FavoritesNavigationPath, _ChannelQualifier]:
    """Use a documented tuning or tag to distinguish same-named channel siblings."""

    groups: dict[str, list[FavoritesNavigationNode]] = {}
    for node in siblings:
        if node.name and node.kind in _CHANNEL_KINDS:
            groups.setdefault(node.name, []).append(node)

    qualifiers: dict[FavoritesNavigationPath, _ChannelQualifier] = {}
    for group in groups.values():
        if len(group) < 2:
            continue
        tuning: dict[FavoritesNavigationPath, tuple[FavoritesNavigationKind, str]] = {}
        tags: dict[FavoritesNavigationPath, str] = {}
        for node in group:
            if not isinstance(node.source, FavoritesConventionalChannel | FavoritesTrunkChannel):
                continue
            record = node.source.source.record
            value = favorites_channel_value(record)
            if value is not None:
                if node.kind is FavoritesNavigationKind.TRUNK_CHANNEL:
                    value = str(int(value))
                tuning[node.path] = (node.kind, value)
            tag = favorites_channel_number_tag(record)
            if tag is not None:
                tags[node.path] = tag if tag == "Off" else str(int(tag))
        # An unsupported sibling could represent the same tuning or tag as a valid one.
        tuning_counts = Counter(tuning.values()) if len(tuning) == len(group) else Counter()
        tag_counts = Counter(tags.values()) if len(tags) == len(group) else Counter()
        for index, node in enumerate(group, start=1):
            tune = tuning.get(node.path)
            tag = tags.get(node.path)
            if tune is not None and tuning_counts[tune] == 1:
                qualifiers[node.path] = ("tuning", tune[1])
            elif tag is not None and tag_counts[tag] == 1:
                qualifiers[node.path] = ("number-tag", tag)
            else:
                qualifiers[node.path] = ("occurrence", (index, len(group)))
    return qualifiers


class FavoritesWebWorkspaceError(RuntimeError):
    """Base failure for the bounded web-workspace owner."""


class FavoritesWebWorkspaceNotFoundError(FavoritesWebWorkspaceError):
    """Hide whether an identifier, owner, or expired workspace was wrong."""

    def __init__(self) -> None:
        super().__init__("Favorites web workspace is unavailable.")


class FavoritesWebWorkspaceConflictError(FavoritesWebWorkspaceError):
    """Reject a mutation or review against a stale workspace revision."""

    def __init__(self, *, expected: int, actual: int) -> None:
        self.expected = expected
        self.actual = actual
        super().__init__(
            f"Favorites web workspace revision is stale: expected {expected}, actual {actual}."
        )


class FavoritesWebWorkspaceLimitError(FavoritesWebWorkspaceError):
    """Reject work rather than evicting another active editor."""


@dataclass(frozen=True, slots=True)
class FavoritesWebWorkspaceSource:
    """One administrator-configured copied-tree source label and path."""

    label: str
    directory: Path = field(repr=False)

    def __post_init__(self) -> None:
        if not isinstance(self.label, str) or _SOURCE_LABEL.fullmatch(self.label) is None:
            raise ValueError("Favorites web source label is invalid.")
        if not isinstance(self.directory, Path) or not self.directory.is_absolute():
            raise ValueError("Favorites web source directory must be one absolute path.")


@dataclass(frozen=True, slots=True)
class FavoritesWebWorkspaceLimits:
    """Hard process-local resource and lifetime limits."""

    max_workspaces: int = FAVORITES_WEB_DEFAULT_MAX_WORKSPACES
    max_workspaces_per_owner: int = FAVORITES_WEB_DEFAULT_MAX_WORKSPACES_PER_OWNER
    max_documents: int = FAVORITES_WEB_DEFAULT_MAX_DOCUMENTS
    max_records: int = FAVORITES_WEB_DEFAULT_MAX_RECORDS
    max_snapshot_bytes: int = FAVORITES_WEB_DEFAULT_MAX_SNAPSHOT_BYTES
    max_mutations: int = FAVORITES_WEB_DEFAULT_MAX_MUTATIONS
    idle_seconds: float = FAVORITES_WEB_DEFAULT_IDLE_SECONDS
    absolute_seconds: float = FAVORITES_WEB_DEFAULT_ABSOLUTE_SECONDS

    def __post_init__(self) -> None:
        integers = (
            self.max_workspaces,
            self.max_workspaces_per_owner,
            self.max_documents,
            self.max_records,
            self.max_snapshot_bytes,
            self.max_mutations,
        )
        durations = (self.idle_seconds, self.absolute_seconds)
        if (
            any(type(value) is not int or value <= 0 for value in integers)
            or self.max_workspaces_per_owner > self.max_workspaces
            or any(
                type(value) not in (int, float) or not math.isfinite(value) or value <= 0
                for value in durations
            )
            or self.idle_seconds > self.absolute_seconds
        ):
            raise ValueError("Favorites web workspace limits are invalid.")


@dataclass(frozen=True, slots=True)
class FavoritesWebWorkspaceSummary:
    """Path-free state safe for an authorized renderer to present."""

    workspace_id: str
    source_label: str
    source_revision: int | None
    read_only: bool
    revision: int
    dirty: bool
    undo_count: int
    mutation_count: int
    document_count: int
    record_count: int
    snapshot_bytes: int
    diagnostic_count: int
    error_count: int
    created_at: float
    idle_expires_at: float
    absolute_expires_at: float


@dataclass(frozen=True, slots=True)
class FavoritesWebNode:
    """One path-free navigation node safe for an authorized renderer."""

    node_id: str
    parent_node_id: str | None
    kind: FavoritesNavigationKind
    name: str | None
    child_count: int
    can_rename: bool
    can_duplicate: bool
    can_delete: bool
    channel_value: str | None = None
    channel_avoid: str | None = None
    can_supply_channel_copy: bool = False
    can_receive_channel_copy: bool = False
    channel_attenuation: str | None = None
    channel_delay: str | None = None
    channel_priority: str | None = None
    channel_modulation: str | None = None
    channel_audio_option: str | None = None
    channel_volume_offset: str | None = None
    channel_alert_tone: str | None = None
    channel_alert_volume: str | None = None
    channel_alert_color: str | None = None
    channel_saved_settings: tuple[tuple[str, str], ...] = ()
    channel_alert_pattern: str | None = None
    channel_service_type: str | None = None
    channel_number_tag: str | None = None
    channel_tdma_slot: str | None = None
    can_create_channel: bool = False
    list_file: str | None = None
    channel_qualifier: _ChannelQualifier | None = None


@dataclass(frozen=True, slots=True)
class FavoritesWebReviewChangeSummary:
    """A bounded aggregate of exact record changes without source records."""

    kind: FavoritesComparisonChangeKind
    count: int


@dataclass(frozen=True, slots=True)
class FavoritesWebReviewDiagnosticSummary:
    """A bounded aggregate of validation diagnostics without provenance."""

    rule: FavoritesSchemaRule
    severity: FavoritesSchemaSeverity
    count: int


@dataclass(frozen=True, slots=True)
class FavoritesWebWorkspaceReview:
    """Path-free reviewed state retaining only a separate confirmation token."""

    workspace_id: str
    revision: int
    confirmation_token: str = field(repr=False)
    blocked: bool
    blockers: tuple[FavoritesWriteBlocker, ...]
    changed_source_count: int
    ambiguity_count: int
    changes: tuple[FavoritesWebReviewChangeSummary, ...]
    diagnostics: tuple[FavoritesWebReviewDiagnosticSummary, ...]


@dataclass(slots=True)
class _Workspace:
    workspace_id: str
    owner_digest: bytes = field(repr=False)
    source_label: str
    source_revision: int | None
    read_only: bool
    editor: FavoritesEditorSession = field(repr=False)
    revision: int
    mutation_count: int
    document_count: int
    record_count: int
    snapshot_bytes: int
    created_at: float
    idle_expires_at: float
    absolute_expires_at: float
    node_revision: int = -1
    node_ids_by_path: dict[FavoritesNavigationPath, str] = field(
        default_factory=dict,
        repr=False,
    )
    node_paths_by_id: dict[str, FavoritesNavigationPath] = field(
        default_factory=dict,
        repr=False,
    )
    profile_edits: list[FavoritesProfileEdit] = field(default_factory=list, repr=False)
    profile_review_token: str | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class FavoritesProfileChannelCopy:
    """Path-free provenance and settings shown before a copied channel is saved."""

    source_parents: tuple[str, ...]
    channel_value: str
    inherited: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class FavoritesProfileChannelCreation:
    """Frequency or talkgroup ID and exact settings for a newly created channel."""

    channel_value: str
    settings: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class FavoritesProfileEdit:
    """One applied draft edit and the labels used to locate its entry."""

    operation: _ProfileOperation
    kind: FavoritesNavigationKind
    parents: tuple[str, ...]
    before: str | None
    after: str | None
    entry: str | None = None
    channel_copy: FavoritesProfileChannelCopy | None = None
    channel_creation: FavoritesProfileChannelCreation | None = None
    destination_list_file: str | None = None
    department_occurrence: tuple[int, int] | None = None
    system_occurrence: tuple[int, int] | None = None
    channel_qualifier: _ChannelQualifier | None = None


@dataclass(frozen=True, slots=True)
class _ReadOnlySnapshotStorage:
    """Hold one trusted server-side snapshot without a writable target."""

    snapshot: FavoritesStorageSnapshot = field(repr=False)

    @property
    def kind(self) -> FavoritesEditorSourceKind:
        return FavoritesEditorSourceKind.COPIED_TREE

    @property
    def requested_path(self) -> Path:
        return Path("<read-only-favorites-snapshot>")

    @property
    def favorites_directory(self) -> Path:
        return self.requested_path

    def read_snapshot(self) -> FavoritesStorageSnapshot:
        return self.snapshot

    def execute(self, _plan: FavoritesWritePlan) -> FavoritesEditorWriteResult:
        raise FavoritesEditorError("Favorites snapshot has no device or filesystem write target.")


def _owner_digest(owner_secret: bytes) -> bytes:
    if type(owner_secret) is not bytes:
        raise TypeError("Favorites web workspace owner secret must be bytes.")
    if not 16 <= len(owner_secret) <= 1024:
        raise ValueError("Favorites web workspace owner secret has an invalid length.")
    return hashlib.sha256(owner_secret).digest()


def _expected_revision(value: int) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("Favorites web workspace revision must be non-negative.")
    return value


class FavoritesWebWorkspaces:
    """Own bounded revisioned editor sessions for authorized future routes.

    Callers must derive ``owner_secret`` from an already-authorized server-side
    session context.  A workspace identifier is never sufficient authority.
    All methods are synchronous and serialized; an ASGI adapter must use its
    existing bounded worker admission rather than unbounded ``to_thread`` work.
    """

    def __init__(
        self,
        sources: tuple[FavoritesWebWorkspaceSource, ...],
        *,
        allow_read_only_snapshots: bool = False,
        allow_profile_drafts: bool = False,
        limits: FavoritesWebWorkspaceLimits | None = None,
        clock: _Clock = time.monotonic,
        token_factory: _TokenFactory | None = None,
        node_token_factory: _TokenFactory | None = None,
    ) -> None:
        if type(sources) is not tuple or any(
            not isinstance(source, FavoritesWebWorkspaceSource) for source in sources
        ):
            raise TypeError("Favorites web workspace sources must be one exact tuple.")
        if type(allow_read_only_snapshots) is not bool or type(allow_profile_drafts) is not bool:
            raise TypeError("Favorites web snapshot policy must be boolean.")
        if not sources and not (allow_read_only_snapshots or allow_profile_drafts):
            raise ValueError("Favorites web workspace requires a configured source.")
        by_label = {source.label: source for source in sources}
        if len(by_label) != len(sources):
            raise ValueError("Favorites web workspace source labels must be unique.")
        if limits is None:
            limits = FavoritesWebWorkspaceLimits()
        elif not isinstance(limits, FavoritesWebWorkspaceLimits):
            raise TypeError("Favorites web workspace limits are invalid.")
        if (
            not callable(clock)
            or (token_factory is not None and not callable(token_factory))
            or (node_token_factory is not None and not callable(node_token_factory))
        ):
            raise TypeError("Favorites web workspace factories must be callable.")
        self._sources = by_label
        self._allow_read_only_snapshots = allow_read_only_snapshots
        self._allow_profile_drafts = allow_profile_drafts
        self._limits = limits
        self._clock = clock
        self._token_factory = token_factory or (lambda: secrets.token_urlsafe(32))
        self._node_token_factory = node_token_factory or (lambda: secrets.token_urlsafe(24))
        self._lock = threading.RLock()
        self._workspaces: dict[str, _Workspace] = {}
        self._closed = False

    @property
    def source_labels(self) -> tuple[str, ...]:
        """Return configured public labels without exposing filesystem paths."""

        return tuple(self._sources)

    def _require_open_locked(self) -> None:
        if self._closed:
            raise FavoritesWebWorkspaceError("Favorites web workspaces are closed.")

    def _remove_locked(self, workspace_id: str) -> bool:
        return self._workspaces.pop(workspace_id, None) is not None

    def _purge_locked(self, now: float) -> int:
        expired = tuple(
            workspace_id
            for workspace_id, workspace in self._workspaces.items()
            if now >= workspace.absolute_expires_at or now >= workspace.idle_expires_at
        )
        for workspace_id in expired:
            self._remove_locked(workspace_id)
        return len(expired)

    def purge_expired(self) -> int:
        """Discard expired in-memory workspaces without exposing their owners."""

        with self._lock:
            self._require_open_locked()
            return self._purge_locked(self._clock())

    def close(self) -> None:
        """Terminally discard every workspace and reject later use."""

        with self._lock:
            self._closed = True
            self._workspaces.clear()

    def _new_id_locked(self) -> str:
        for _attempt in range(4):
            candidate = self._token_factory()
            if (
                isinstance(candidate, str)
                and _WORKSPACE_ID.fullmatch(candidate) is not None
                and candidate not in self._workspaces
            ):
                return candidate
        raise FavoritesWebWorkspaceLimitError(
            "Favorites web workspace identifier generation is unavailable."
        )

    def _snapshot_shape(self, editor: FavoritesEditorSession) -> tuple[int, int, int]:
        snapshot = editor.baseline_snapshot
        documents = len(snapshot.documents)
        snapshot_bytes = len(snapshot.catalog_bytes) + sum(
            len(document.content) for document in snapshot.documents
        )
        if documents > self._limits.max_documents:
            raise FavoritesWebWorkspaceLimitError(
                "Favorites web workspace document limit was exceeded."
            )
        if snapshot_bytes > self._limits.max_snapshot_bytes:
            raise FavoritesWebWorkspaceLimitError(
                "Favorites web workspace byte limit was exceeded."
            )
        records = len(editor.records())
        if records > self._limits.max_records:
            raise FavoritesWebWorkspaceLimitError(
                "Favorites web workspace record limit was exceeded."
            )
        return documents, records, snapshot_bytes

    def _require_capacity_locked(self, owner: bytes) -> None:
        if len(self._workspaces) >= self._limits.max_workspaces:
            raise FavoritesWebWorkspaceLimitError("Favorites web workspace capacity is full.")
        if (
            sum(
                compare_digest(workspace.owner_digest, owner)
                for workspace in self._workspaces.values()
            )
            >= self._limits.max_workspaces_per_owner
        ):
            raise FavoritesWebWorkspaceLimitError("Favorites web workspace owner capacity is full.")

    def _publish_workspace_locked(
        self,
        *,
        owner: bytes,
        source_label: str,
        source_revision: int | None,
        read_only: bool,
        editor: FavoritesEditorSession,
        now: float,
    ) -> FavoritesWebWorkspaceSummary:
        documents, records, snapshot_bytes = self._snapshot_shape(editor)
        workspace_id = self._new_id_locked()
        absolute_expires_at = now + self._limits.absolute_seconds
        workspace = _Workspace(
            workspace_id=workspace_id,
            owner_digest=owner,
            source_label=source_label,
            source_revision=source_revision,
            read_only=read_only,
            editor=editor,
            revision=0,
            mutation_count=0,
            document_count=documents,
            record_count=records,
            snapshot_bytes=snapshot_bytes,
            created_at=now,
            idle_expires_at=min(absolute_expires_at, now + self._limits.idle_seconds),
            absolute_expires_at=absolute_expires_at,
        )
        summary = self._summary_locked(workspace)
        self._workspaces[workspace_id] = workspace
        return summary

    def create(self, owner_secret: bytes, source_label: str) -> FavoritesWebWorkspaceSummary:
        """Open one configured source without accepting a browser path."""

        owner = _owner_digest(owner_secret)
        if not isinstance(source_label, str):
            raise TypeError("Favorites web source label must be text.")
        with self._lock:
            self._require_open_locked()
            now = self._clock()
            self._purge_locked(now)
            source = self._sources.get(source_label)
            if source is None:
                raise FavoritesWebWorkspaceNotFoundError()
            self._require_capacity_locked(owner)
            try:
                editor = open_favorites_copied_tree_editor(source.directory)
                return self._publish_workspace_locked(
                    owner=owner,
                    source_label=source.label,
                    source_revision=None,
                    read_only=False,
                    editor=editor,
                    now=now,
                )
            except FavoritesWebWorkspaceLimitError:
                raise
            except (
                FavoritesCatalogError,
                FavoritesCopiedTreeStorageError,
                FavoritesFileParseError,
                FavoritesHierarchyError,
                FavoritesStorageFilenameError,
            ):
                raise FavoritesWebWorkspaceNotFoundError() from None

    def create_read_only_snapshot(
        self,
        owner_secret: bytes,
        source_label: str,
        *,
        source_revision: int,
        snapshot: FavoritesStorageSnapshot,
    ) -> FavoritesWebWorkspaceSummary:
        """Open one trusted server-side snapshot without a writable target."""

        return self._create_snapshot(
            owner_secret, source_label, source_revision, snapshot, read_only=True
        )

    def create_profile_draft(
        self,
        owner_secret: bytes,
        store: FavoritesProfileStore,
        profile_id: str,
        *,
        expected_profile_revision: int,
    ) -> FavoritesWebWorkspaceSummary:
        """Open or resume an owner's draft of the exact current profile revision."""

        if type(expected_profile_revision) is not int or expected_profile_revision <= 0:
            raise ValueError("Favorites profile draft revision must be positive.")
        profile = store.get_profile(profile_id)
        actual = profile.summary.revision
        if expected_profile_revision != actual:
            raise FavoritesProfileConflictError(expected=expected_profile_revision, actual=actual)
        owner = _owner_digest(owner_secret)
        with self._lock:
            self._require_open_locked()
            if not self._allow_profile_drafts:
                raise FavoritesWebWorkspaceNotFoundError()
            self._purge_locked(self._clock())
            for workspace in tuple(self._workspaces.values()):
                if (
                    workspace.read_only
                    or workspace.source_revision is None
                    or not compare_digest(workspace.owner_digest, owner)
                ):
                    continue
                if workspace.source_label == profile_id and workspace.source_revision == actual:
                    return self.summary(owner_secret, workspace.workspace_id)
                self._remove_locked(workspace.workspace_id)
            return self._create_snapshot(
                owner_secret, profile_id, actual, profile.snapshot, read_only=False
            )

    def _create_snapshot(
        self,
        owner_secret: bytes,
        source_label: str,
        source_revision: int,
        snapshot: FavoritesStorageSnapshot,
        *,
        read_only: bool,
    ) -> FavoritesWebWorkspaceSummary:
        owner = _owner_digest(owner_secret)
        if (
            not isinstance(source_label, str)
            or (
                _SOURCE_LABEL.fullmatch(source_label) is None
                and _WORKSPACE_ID.fullmatch(source_label) is None
            )
            or type(source_revision) is not int
            or source_revision <= 0
            or not isinstance(snapshot, FavoritesStorageSnapshot)
        ):
            raise ValueError("Favorites snapshot source is invalid.")
        with self._lock:
            self._require_open_locked()
            if not (self._allow_read_only_snapshots if read_only else self._allow_profile_drafts):
                raise FavoritesWebWorkspaceNotFoundError()
            now = self._clock()
            self._purge_locked(now)
            self._require_capacity_locked(owner)
            try:
                editor = FavoritesEditorSession.open(_ReadOnlySnapshotStorage(snapshot))
                return self._publish_workspace_locked(
                    owner=owner,
                    source_label=source_label,
                    source_revision=source_revision,
                    read_only=read_only,
                    editor=editor,
                    now=now,
                )
            except FavoritesWebWorkspaceLimitError:
                raise
            except (
                FavoritesCatalogError,
                FavoritesFileParseError,
                FavoritesHierarchyError,
                FavoritesStorageFilenameError,
            ):
                raise FavoritesWebWorkspaceNotFoundError() from None

    def _find_locked(
        self,
        owner: bytes,
        workspace_id: str,
        *,
        expected_revision: int | None = None,
    ) -> _Workspace:
        self._require_open_locked()
        now = self._clock()
        self._purge_locked(now)
        if not isinstance(workspace_id, str) or _WORKSPACE_ID.fullmatch(workspace_id) is None:
            raise FavoritesWebWorkspaceNotFoundError()
        workspace = self._workspaces.get(workspace_id)
        if workspace is None or not compare_digest(workspace.owner_digest, owner):
            raise FavoritesWebWorkspaceNotFoundError()
        if expected_revision is not None:
            expected = _expected_revision(expected_revision)
            if workspace.revision != expected:
                raise FavoritesWebWorkspaceConflictError(
                    expected=expected, actual=workspace.revision
                )
        workspace.idle_expires_at = min(
            workspace.absolute_expires_at, now + self._limits.idle_seconds
        )
        return workspace

    def _summary_locked(self, workspace: _Workspace) -> FavoritesWebWorkspaceSummary:
        validation = workspace.editor.validation
        return FavoritesWebWorkspaceSummary(
            workspace_id=workspace.workspace_id,
            source_label=workspace.source_label,
            source_revision=workspace.source_revision,
            read_only=workspace.read_only,
            revision=workspace.revision,
            dirty=workspace.editor.has_changes,
            undo_count=workspace.editor.undo_count,
            mutation_count=workspace.mutation_count,
            document_count=workspace.document_count,
            record_count=workspace.record_count,
            snapshot_bytes=workspace.snapshot_bytes,
            diagnostic_count=len(validation.diagnostics),
            error_count=sum(
                diagnostic.severity is FavoritesSchemaSeverity.ERROR
                for diagnostic in validation.diagnostics
            ),
            created_at=workspace.created_at,
            idle_expires_at=workspace.idle_expires_at,
            absolute_expires_at=workspace.absolute_expires_at,
        )

    def summary(
        self,
        owner_secret: bytes,
        workspace_id: str,
        *,
        expected_revision: int | None = None,
    ) -> FavoritesWebWorkspaceSummary:
        """Return one authorized path-free summary and refresh idle expiry."""

        owner = _owner_digest(owner_secret)
        with self._lock:
            return self._summary_locked(
                self._find_locked(owner, workspace_id, expected_revision=expected_revision)
            )

    def _invalidate_node_ids_locked(self, workspace: _Workspace) -> None:
        workspace.node_revision = workspace.revision
        workspace.node_ids_by_path.clear()
        workspace.node_paths_by_id.clear()

    def _node_id_locked(
        self,
        workspace: _Workspace,
        path: FavoritesNavigationPath,
    ) -> str:
        if workspace.node_revision != workspace.revision:
            self._invalidate_node_ids_locked(workspace)
        existing = workspace.node_ids_by_path.get(path)
        if existing is not None:
            return existing
        for _attempt in range(4):
            candidate = self._node_token_factory()
            if (
                isinstance(candidate, str)
                and _NODE_ID.fullmatch(candidate) is not None
                and candidate not in workspace.node_paths_by_id
            ):
                workspace.node_ids_by_path[path] = candidate
                workspace.node_paths_by_id[candidate] = path
                return candidate
        raise FavoritesWebWorkspaceLimitError(
            "Favorites web node identifier generation is unavailable."
        )

    def _node_path_locked(
        self,
        workspace: _Workspace,
        node_id: str,
    ) -> FavoritesNavigationPath:
        if workspace.node_revision != workspace.revision:
            self._invalidate_node_ids_locked(workspace)
        if not isinstance(node_id, str) or _NODE_ID.fullmatch(node_id) is None:
            raise FavoritesWebWorkspaceNotFoundError()
        path = workspace.node_paths_by_id.get(node_id)
        if path is None:
            raise FavoritesWebWorkspaceNotFoundError()
        return path

    def nodes(
        self,
        owner_secret: bytes,
        workspace_id: str,
        *,
        expected_revision: int,
        text: str | None = None,
    ) -> tuple[FavoritesWebNode, ...]:
        """Return a path-free current authorized navigation projection."""

        owner = _owner_digest(owner_secret)
        with self._lock:
            workspace = self._find_locked(owner, workspace_id, expected_revision=expected_revision)
            saved_profile = workspace.source_revision is not None
            profile_draft = saved_profile and not workspace.read_only
            editor = workspace.editor
            visible_nodes = editor.nodes(text)
            all_nodes = editor.nodes() if text is not None and saved_profile else visible_nodes
            list_files = _duplicate_list_files(all_nodes) if saved_profile else {}
            owners = {
                node.path: node for node in all_nodes
                if node.kind in (
                    FavoritesNavigationKind.CONVENTIONAL_SYSTEM,
                    FavoritesNavigationKind.CONVENTIONAL_DEPARTMENT,
                    FavoritesNavigationKind.TRUNK_SYSTEM,
                    FavoritesNavigationKind.TRUNK_DEPARTMENT,
                )
            } if profile_draft else {}
            channel_qualifiers = {
                path: qualifier
                for parent in owners.values()
                if parent.kind in _DEPARTMENT_KINDS
                for path, qualifier in _duplicate_channel_qualifiers(parent.children).items()
            }
            nodes = []
            for node in visible_nodes:
                parent_path = node.path.parent
                parent = owners.get(parent_path) if parent_path is not None else None
                system_path = parent.path.parent if parent is not None else None
                p25_channel = (
                    owned_favorites_p25_channel_record(node, parent, owners.get(system_path))
                    if system_path is not None else None
                )
                channel = (
                    node.source.source.record
                    if profile_draft
                    and isinstance(
                        node.source, FavoritesConventionalChannel | FavoritesTrunkChannel,
                    )
                    else None
                )
                department_path = node.path.parent
                system_path = department_path.parent if department_path is not None else None
                audio_option = (
                    owned_favorites_channel_audio_option(
                        node, owners.get(department_path), owners.get(system_path),
                    )
                    if profile_draft and department_path is not None and system_path is not None
                    else None
                )
                copy_settings = (
                    favorites_channel_copy_settings(channel) if channel is not None else None
                )
                nodes.append(FavoritesWebNode(
                    node_id=self._node_id_locked(workspace, node.path),
                    parent_node_id=(
                        None
                        if parent_path is None
                        else self._node_id_locked(workspace, parent_path)
                    ),
                    kind=node.kind,
                    name=node.name,
                    child_count=len(node.children),
                    can_rename=not workspace.read_only,
                    can_duplicate=not workspace.read_only and node.kind in _CHANNEL_KINDS,
                    can_delete=not workspace.read_only and node.kind in _CHANNEL_KINDS,
                    channel_value=favorites_channel_value(channel) if channel is not None else None,
                    channel_avoid=favorites_channel_avoid(channel) if channel is not None else None,
                    channel_attenuation=(
                        favorites_channel_attenuation(channel) if channel is not None else None
                    ),
                    channel_delay=(
                        favorites_channel_delay(channel, owned_p25=p25_channel is not None)
                        if channel is not None else None
                    ),
                    channel_priority=(
                        favorites_channel_priority(channel) if channel is not None else None
                    ),
                    channel_modulation=(
                        favorites_channel_modulation(channel) if channel is not None else None
                    ),
                    channel_audio_option=audio_option,
                    channel_volume_offset=(
                        favorites_channel_volume_offset(channel, owned_p25=p25_channel is not None)
                        if channel is not None else None
                    ),
                    channel_alert_tone=(
                        favorites_channel_alert_tone(channel, owned_p25=p25_channel is not None)
                        if channel is not None else None
                    ),
                    channel_alert_volume=(
                        favorites_channel_alert_volume(channel, owned_p25=p25_channel is not None)
                        if channel is not None else None
                    ),
                    channel_alert_color=(
                        favorites_channel_alert_color(channel, owned_p25=p25_channel is not None)
                        if channel is not None else None
                    ),
                    channel_alert_pattern=(
                        favorites_channel_alert_pattern(channel, owned_p25=p25_channel is not None)
                        if channel is not None else None
                    ),
                    channel_number_tag=(
                        favorites_channel_number_tag(channel) if channel is not None else None
                    ),
                    channel_tdma_slot=(
                        favorites_p25_tdma_slot(p25_channel) if p25_channel is not None else None
                    ),
                    channel_service_type=(
                        favorites_channel_service_type(channel) if channel is not None else None
                    ),
                    can_supply_channel_copy=copy_settings is not None,
                    channel_saved_settings=tuple(
                        (label, value) for label, value in copy_settings or ()
                        if label in {"Service type ID", "Alert color", "Alert pattern"}
                    ),
                    can_receive_channel_copy=(
                        profile_draft
                        and not node.children
                        and isinstance(
                            node.source,
                            FavoritesConventionalDepartment | FavoritesTrunkDepartment,
                        )
                        and can_copy_into_favorites_department(node.source.source.record)
                    ),
                    can_create_channel=(
                        profile_draft and (
                            can_create_favorites_conventional_channel(node)
                            or can_create_favorites_p25_talkgroup(node, parent)
                        )
                    ),
                    list_file=list_files.get(node.path),
                    channel_qualifier=channel_qualifiers.get(node.path),
                ))
            return tuple(nodes)

    def _require_mutable_locked(self, workspace: _Workspace) -> None:
        if workspace.read_only:
            raise FavoritesWebWorkspaceNotFoundError()

    def _before_mutation_locked(self, workspace: _Workspace) -> None:
        self._require_mutable_locked(workspace)
        if workspace.mutation_count >= self._limits.max_mutations:
            raise FavoritesWebWorkspaceLimitError(
                "Favorites web workspace mutation limit was reached."
            )

    def _profile_edit_locked(
        self,
        workspace: _Workspace,
        path: FavoritesNavigationPath,
        operation: _ProfileOperation,
        name: str | None = None,
    ) -> FavoritesProfileEdit | None:
        if workspace.source_revision is None:
            return None
        node = workspace.editor.node(path)
        if operation != "rename" and node.kind not in _CHANNEL_KINDS:
            raise FavoritesEditorError("Choose a conventional or trunked channel.")
        if operation != "delete" and (name is None or not name.strip()):
            raise FavoritesEditorError("Enter a nonempty name.")
        if operation == "rename" and name == node.name:
            raise FavoritesEditorError("Enter a different, nonempty name.")
        return FavoritesProfileEdit(
            operation, node.kind, self._profile_edit_parents(workspace, path), node.name, name,
        )

    def _profile_edit_parents(
        self, workspace: _Workspace, path: FavoritesNavigationPath,
    ) -> tuple[str, ...]:
        return tuple(
            workspace.editor.node(FavoritesNavigationPath(path.indexes[:depth])).name or "Unnamed"
            for depth in range(1, len(path.indexes))
        )

    def _after_mutation_locked(
        self, workspace: _Workspace, profile_edit: FavoritesProfileEdit | None = None
    ) -> FavoritesWebWorkspaceSummary:
        record_count = len(workspace.editor.records())
        snapshot_bytes = workspace.snapshot_bytes
        if workspace.source_revision is not None:
            snapshot = workspace.editor.intended_snapshot
            snapshot_bytes = len(snapshot.catalog_bytes) + sum(
                len(document.content) for document in snapshot.documents
            )
        limit = None
        if record_count > self._limits.max_records:
            limit = "record"
        elif snapshot_bytes > self._limits.max_snapshot_bytes:
            limit = "byte"
        if limit is not None:
            if not workspace.editor.undo():
                raise RuntimeError("Favorites web workspace mutation rollback failed.")
            raise FavoritesWebWorkspaceLimitError(
                f"Favorites web workspace {limit} limit was exceeded."
            )
        workspace.snapshot_bytes = snapshot_bytes
        if profile_edit is not None:
            workspace.profile_edits.append(profile_edit)
        workspace.revision += 1
        workspace.mutation_count += 1
        workspace.record_count = record_count
        workspace.profile_review_token = None
        self._invalidate_node_ids_locked(workspace)
        return self._summary_locked(workspace)

    def rename(
        self,
        owner_secret: bytes,
        workspace_id: str,
        *,
        expected_revision: int,
        node_id: str,
        name: str,
    ) -> FavoritesWebWorkspaceSummary:
        """Apply one renderer-neutral rename at an exact revision."""

        owner = _owner_digest(owner_secret)
        with self._lock:
            workspace = self._find_locked(owner, workspace_id, expected_revision=expected_revision)
            self._before_mutation_locked(workspace)
            path = self._node_path_locked(workspace, node_id)
            profile_edit = self._profile_edit_locked(workspace, path, "rename", name)
            workspace.editor.rename(path, name)
            return self._after_mutation_locked(workspace, profile_edit)

    def edit_channel_setting(
        self,
        owner_secret: bytes,
        workspace_id: str,
        *,
        expected_revision: int,
        node_id: str,
        operation: FavoritesChannelSettingOperation,
        value: str,
    ) -> FavoritesWebWorkspaceSummary:
        """Apply one supported channel setting to an exact saved-profile draft."""

        owner = _owner_digest(owner_secret)
        with self._lock:
            workspace = self._find_locked(owner, workspace_id, expected_revision=expected_revision)
            self._before_mutation_locked(workspace)
            if workspace.source_revision is None:
                raise FavoritesWebWorkspaceNotFoundError()
            path = self._node_path_locked(workspace, node_id)
            node = workspace.editor.node(path)
            parents = self._profile_edit_parents(workspace, path)
            department = path.parent
            department_occurrence = system_occurrence = channel_qualifier = None
            if operation != "channel-value" and department is not None:
                department_occurrence = _sibling_name_occurrence(
                    workspace.editor, department, _DEPARTMENT_KINDS,
                )
                system_occurrence = _sibling_name_occurrence(
                    workspace.editor, department.parent, _SYSTEM_KINDS,
                )
                channel_qualifier = _duplicate_channel_qualifiers(
                    workspace.editor.node(department).children,
                ).get(path)
            setters = {
                "channel-value": workspace.editor.set_channel_value,
                "channel-avoid": workspace.editor.set_channel_avoid,
                "channel-attenuation": workspace.editor.set_channel_attenuation,
                "channel-delay": workspace.editor.set_channel_delay,
                "channel-priority": workspace.editor.set_channel_priority,
                "channel-modulation": workspace.editor.set_channel_modulation,
                "channel-audio-option": workspace.editor.set_channel_audio_option,
                "channel-volume-offset": workspace.editor.set_channel_volume_offset,
                "channel-alert-tone": workspace.editor.set_channel_alert_tone,
                "channel-alert-volume": workspace.editor.set_channel_alert_volume,
                "channel-alert-color": workspace.editor.set_channel_alert_color,
                "channel-alert-pattern": workspace.editor.set_channel_alert_pattern,
                "channel-service-type": workspace.editor.set_channel_service_type,
                "channel-number-tag": workspace.editor.set_channel_number_tag,
                "channel-tdma-slot": workspace.editor.set_channel_tdma_slot,
            }
            list_file = (
                _duplicate_list_file_for_path(workspace.editor, path)
                if operation == "channel-value" else None
            )
            before, after = setters[operation](path, value)
            return self._after_mutation_locked(
                workspace,
                FavoritesProfileEdit(
                    operation, node.kind, parents, before, after,
                    entry=node.name or "Unnamed", destination_list_file=list_file,
                    department_occurrence=department_occurrence,
                    system_occurrence=system_occurrence,
                    channel_qualifier=channel_qualifier,
                ),
            )

    def create_channel(
        self,
        owner_secret: bytes,
        workspace_id: str,
        *,
        expected_revision: int,
        node_id: str,
        name: str,
        value: str,
        service_type: str,
    ) -> FavoritesWebWorkspaceSummary:
        """Add one new conventional channel or P25 talkgroup to a saved-profile draft."""

        owner = _owner_digest(owner_secret)
        with self._lock:
            workspace = self._find_locked(owner, workspace_id, expected_revision=expected_revision)
            self._before_mutation_locked(workspace)
            if workspace.source_revision is None:
                raise FavoritesWebWorkspaceNotFoundError()
            if workspace.record_count >= self._limits.max_records:
                raise FavoritesWebWorkspaceLimitError(
                    "Favorites web workspace record limit was reached."
                )
            target = self._node_path_locked(workspace, node_id)
            target_node = workspace.editor.node(target)
            list_file = _duplicate_list_file_for_path(workspace.editor, target)
            department_occurrence = _sibling_name_occurrence(
                workspace.editor, target, _DEPARTMENT_KINDS,
            )
            system_occurrence = _sibling_name_occurrence(
                workspace.editor, target.parent, _SYSTEM_KINDS,
            )
            parents = (
                *self._profile_edit_parents(workspace, target),
                target_node.name or "Unnamed",
            )
            if target_node.kind is FavoritesNavigationKind.TRUNK_DEPARTMENT:
                channel_value, settings = workspace.editor.create_p25_talkgroup(
                    target, name=name, value=value, service_type=service_type,
                )
                kind = FavoritesNavigationKind.TRUNK_CHANNEL
            else:
                channel_value, settings = workspace.editor.create_conventional_channel(
                    target, name=name, value=value, service_type=service_type,
                )
                kind = FavoritesNavigationKind.CONVENTIONAL_CHANNEL
            return self._after_mutation_locked(
                workspace,
                FavoritesProfileEdit(
                    "create-channel", kind, parents, None, name,
                    channel_creation=FavoritesProfileChannelCreation(channel_value, settings),
                    destination_list_file=list_file,
                    department_occurrence=department_occurrence,
                    system_occurrence=system_occurrence,
                ),
            )

    def copy_channel(
        self,
        owner_secret: bytes,
        workspace_id: str,
        *,
        expected_revision: int,
        node_id: str,
        source_node_id: str,
        name: str,
        value: str | None,
    ) -> FavoritesWebWorkspaceSummary:
        """Copy one exact donor to an empty department in a saved-profile draft."""

        owner = _owner_digest(owner_secret)
        with self._lock:
            workspace = self._find_locked(owner, workspace_id, expected_revision=expected_revision)
            self._before_mutation_locked(workspace)
            if workspace.source_revision is None:
                raise FavoritesWebWorkspaceNotFoundError()
            if workspace.record_count >= self._limits.max_records:
                raise FavoritesWebWorkspaceLimitError(
                    "Favorites web workspace record limit was reached."
                )
            target = self._node_path_locked(workspace, node_id)
            source = self._node_path_locked(workspace, source_node_id)
            source_node = workspace.editor.node(source)
            target_parents = (
                *self._profile_edit_parents(workspace, target),
                workspace.editor.node(target).name or "Unnamed",
            )
            source_parents = self._profile_edit_parents(workspace, source)
            list_file = _duplicate_list_file_for_path(workspace.editor, target)
            effective_value, settings = workspace.editor.copy_channel_to_empty_department(
                target, source, name=name, value=value,
            )
            return self._after_mutation_locked(
                workspace,
                FavoritesProfileEdit(
                    "copy-channel",
                    source_node.kind,
                    target_parents,
                    source_node.name,
                    name,
                    channel_copy=FavoritesProfileChannelCopy(
                        source_parents, effective_value, settings,
                    ),
                    destination_list_file=list_file,
                ),
            )

    def duplicate(
        self,
        owner_secret: bytes,
        workspace_id: str,
        *,
        expected_revision: int,
        node_id: str,
        name: str | None = None,
    ) -> FavoritesWebWorkspaceSummary:
        """Apply one renderer-neutral leaf duplicate at an exact revision."""

        owner = _owner_digest(owner_secret)
        with self._lock:
            workspace = self._find_locked(owner, workspace_id, expected_revision=expected_revision)
            self._before_mutation_locked(workspace)
            if workspace.record_count >= self._limits.max_records:
                raise FavoritesWebWorkspaceLimitError(
                    "Favorites web workspace record limit was reached."
                )
            path = self._node_path_locked(workspace, node_id)
            profile_edit = self._profile_edit_locked(workspace, path, "duplicate", name)
            workspace.editor.duplicate(path, name=name)
            return self._after_mutation_locked(workspace, profile_edit)

    def delete(
        self,
        owner_secret: bytes,
        workspace_id: str,
        *,
        expected_revision: int,
        node_id: str,
    ) -> FavoritesWebWorkspaceSummary:
        """Apply one renderer-neutral leaf delete at an exact revision."""

        owner = _owner_digest(owner_secret)
        with self._lock:
            workspace = self._find_locked(owner, workspace_id, expected_revision=expected_revision)
            self._before_mutation_locked(workspace)
            path = self._node_path_locked(workspace, node_id)
            profile_edit = self._profile_edit_locked(workspace, path, "delete")
            workspace.editor.delete(path)
            return self._after_mutation_locked(workspace, profile_edit)

    def undo(
        self,
        owner_secret: bytes,
        workspace_id: str,
        *,
        expected_revision: int,
    ) -> FavoritesWebWorkspaceSummary:
        """Undo once; a no-op does not consume a revision or mutation slot."""

        owner = _owner_digest(owner_secret)
        with self._lock:
            workspace = self._find_locked(owner, workspace_id, expected_revision=expected_revision)
            self._require_mutable_locked(workspace)
            if workspace.editor.undo_count == 0:
                return self._summary_locked(workspace)
            self._before_mutation_locked(workspace)
            if not workspace.editor.undo():
                raise RuntimeError("Favorites web workspace undo state changed unexpectedly.")
            if workspace.profile_edits:
                workspace.profile_edits.pop()
            return self._after_mutation_locked(workspace)

    def reset(
        self,
        owner_secret: bytes,
        workspace_id: str,
        *,
        expected_revision: int,
    ) -> FavoritesWebWorkspaceSummary:
        """Reset to baseline; a no-op does not consume a revision."""

        owner = _owner_digest(owner_secret)
        with self._lock:
            workspace = self._find_locked(owner, workspace_id, expected_revision=expected_revision)
            self._require_mutable_locked(workspace)
            if not workspace.editor.has_changes:
                return self._summary_locked(workspace)
            self._before_mutation_locked(workspace)
            if not workspace.editor.reset():
                raise RuntimeError("Favorites web workspace reset state changed unexpectedly.")
            workspace.profile_edits.clear()
            return self._after_mutation_locked(workspace)

    def review(
        self,
        owner_secret: bytes,
        workspace_id: str,
        *,
        expected_revision: int,
    ) -> FavoritesWebWorkspaceReview:
        """Return the exact plan/token without executing or changing revision."""

        owner = _owner_digest(owner_secret)
        with self._lock:
            workspace = self._find_locked(owner, workspace_id, expected_revision=expected_revision)
            self._require_mutable_locked(workspace)
            reviewed = workspace.editor.review()
            plan = reviewed.plan
            change_counts = {kind: 0 for kind in FavoritesComparisonChangeKind}
            changed_source_count = 0
            ambiguity_count = 0
            for item in plan.comparison.items:
                if isinstance(item, FavoritesComparisonAmbiguity):
                    ambiguity_count += 1
                    continue
                if not isinstance(item, FavoritesComparisonSource):
                    raise RuntimeError("Favorites web review comparison item is invalid.")
                if item.changed:
                    changed_source_count += 1
                for change in item.record_changes:
                    change_counts[change.kind] += 1

            diagnostic_counts: dict[
                tuple[FavoritesSchemaRule, FavoritesSchemaSeverity],
                int,
            ] = {}
            for diagnostic in plan.intended_validation.diagnostics:
                key = (diagnostic.rule, diagnostic.severity)
                diagnostic_counts[key] = diagnostic_counts.get(key, 0) + 1

            return FavoritesWebWorkspaceReview(
                workspace_id=workspace.workspace_id,
                revision=workspace.revision,
                confirmation_token=reviewed.confirmation_token,
                blocked=plan.is_blocked,
                blockers=plan.blockers,
                changed_source_count=changed_source_count,
                ambiguity_count=ambiguity_count,
                changes=tuple(
                    FavoritesWebReviewChangeSummary(kind=kind, count=count)
                    for kind, count in change_counts.items()
                    if count
                ),
                diagnostics=tuple(
                    FavoritesWebReviewDiagnosticSummary(
                        rule=rule,
                        severity=severity,
                        count=count,
                    )
                    for (rule, severity), count in diagnostic_counts.items()
                ),
            )

    def review_profile_draft(
        self, owner_secret: bytes, workspace_id: str, *, expected_revision: int
    ) -> tuple[FavoritesWebWorkspaceReview, tuple[FavoritesProfileEdit, ...], str | None]:
        """Bind a fresh single-use approval to this owner's exact draft revision."""

        owner = _owner_digest(owner_secret)
        with self._lock:
            workspace = self._find_locked(owner, workspace_id, expected_revision=expected_revision)
            if workspace.source_revision is None or not workspace.profile_edits:
                raise FavoritesEditorError("Edit an entry before reviewing the profile.")
            review = self.review(owner_secret, workspace_id, expected_revision=expected_revision)
            token = None if review.blocked else secrets.token_urlsafe(32)
            workspace.profile_review_token = token
            return review, tuple(workspace.profile_edits), token

    def save_profile_draft(
        self,
        owner_secret: bytes,
        workspace_id: str,
        *,
        expected_revision: int,
        confirmation_token: str,
        store: FavoritesProfileStore,
    ) -> FavoritesProfileSummary:
        """Append the reviewed snapshot to its original profile and close the draft."""

        owner = _owner_digest(owner_secret)
        with self._lock:
            workspace = self._find_locked(owner, workspace_id, expected_revision=expected_revision)
            if (
                workspace.source_revision is None
                or workspace.profile_review_token is None
                or not compare_digest(confirmation_token, workspace.profile_review_token)
            ):
                raise FavoritesEditorError("Review this exact draft before saving.")
            saved = store.save_revision(
                workspace.source_label,
                expected_revision=workspace.source_revision,
                snapshot=workspace.editor.intended_snapshot,
            )
            self._remove_locked(workspace_id)
            return saved.summary

    def discard(self, owner_secret: bytes, workspace_id: str) -> None:
        """Discard one authorized workspace without executing its plan."""

        owner = _owner_digest(owner_secret)
        with self._lock:
            workspace = self._find_locked(owner, workspace_id)
            self._remove_locked(workspace.workspace_id)

    def discard_owner(self, owner_secret: bytes) -> int:
        """Discard every workspace for one revoked/logout owner."""

        owner = _owner_digest(owner_secret)
        with self._lock:
            self._require_open_locked()
            owned = tuple(
                workspace_id
                for workspace_id, workspace in self._workspaces.items()
                if compare_digest(workspace.owner_digest, owner)
            )
            for workspace_id in owned:
                self._remove_locked(workspace_id)
            return len(owned)


__all__ = [
    "FAVORITES_WEB_DEFAULT_ABSOLUTE_SECONDS",
    "FAVORITES_WEB_DEFAULT_IDLE_SECONDS",
    "FAVORITES_WEB_DEFAULT_MAX_DOCUMENTS",
    "FAVORITES_WEB_DEFAULT_MAX_MUTATIONS",
    "FAVORITES_WEB_DEFAULT_MAX_RECORDS",
    "FAVORITES_WEB_DEFAULT_MAX_SNAPSHOT_BYTES",
    "FAVORITES_WEB_DEFAULT_MAX_WORKSPACES",
    "FAVORITES_WEB_DEFAULT_MAX_WORKSPACES_PER_OWNER",
    "FavoritesWebWorkspaceConflictError",
    "FavoritesWebWorkspaceError",
    "FavoritesWebWorkspaceLimitError",
    "FavoritesWebWorkspaceLimits",
    "FavoritesWebWorkspaceNotFoundError",
    "FavoritesWebNode",
    "FavoritesWebReviewChangeSummary",
    "FavoritesWebReviewDiagnosticSummary",
    "FavoritesWebWorkspaceReview",
    "FavoritesWebWorkspaceSource",
    "FavoritesWebWorkspaceSummary",
    "FavoritesWebWorkspaces",
]
