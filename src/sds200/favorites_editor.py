"""Renderer-neutral interactive Favorites Workspace editor session."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, TypeAlias

from .favorites_editing import (
    FavoritesRecordEditError,
    FavoritesRecordSourceKind,
    FavoritesRecordTarget,
    can_copy_into_favorites_department,
    create_favorites_record_after,
    delete_favorites_record,
    favorites_channel_audio_option,
    favorites_channel_copy_settings,
    favorites_channel_value,
    new_favorites_conventional_channel,
    new_favorites_p25_talkgroup,
    rename_favorites_record,
    replace_favorites_channel_alert_color,
    replace_favorites_channel_alert_pattern,
    replace_favorites_channel_alert_tone,
    replace_favorites_channel_alert_volume,
    replace_favorites_channel_attenuation,
    replace_favorites_channel_audio_option,
    replace_favorites_channel_avoid,
    replace_favorites_channel_delay,
    replace_favorites_channel_modulation,
    replace_favorites_channel_number_tag,
    replace_favorites_channel_priority,
    replace_favorites_channel_service_type,
    replace_favorites_channel_value,
    replace_favorites_channel_volume_offset,
    replace_favorites_p25_tdma_slot,
    select_favorites_record_target,
)
from .favorites_file import FavoritesSourceRecord
from .favorites_hierarchy import (
    FavoritesConventionalChannel,
    FavoritesConventionalDepartment,
    FavoritesConventionalSystem,
    FavoritesTrunkChannel,
    FavoritesTrunkDepartment,
    FavoritesTrunkSystem,
)
from .favorites_navigation import (
    FavoritesNavigation,
    FavoritesNavigationNode,
    FavoritesNavigationPath,
    project_favorites_navigation,
)
from .favorites_query import FavoritesNavigationQuery, query_favorites_navigation
from .favorites_schema import FavoritesSchemaValidation, validate_favorites_workspace
from .favorites_storage import (
    FavoritesStorageSnapshot,
    project_favorites_storage_snapshot,
)
from .favorites_storage_local import FavoritesCopiedTreeStorageSource
from .favorites_storage_usb import (
    DEFAULT_LINUX_MOUNTINFO_PATH,
    DEFAULT_LINUX_SYS_DEV_BLOCK_DIRECTORY,
    FavoritesUsbStorageQualification,
    qualify_favorites_usb_storage_path,
)
from .favorites_workspace import FavoritesWorkspace
from .favorites_write_execution import (
    FavoritesCopiedTreeWriteExecutionResult,
    execute_favorites_copied_tree_write,
)
from .favorites_write_plan import FavoritesWritePlan, plan_favorites_write
from .favorites_write_usb import (
    FavoritesUsbWriteExecutionError,
    FavoritesUsbWriteExecutionResult,
    FavoritesUsbWriteExecutionStatus,
    FavoritesUsbWritePreflight,
    FavoritesUsbWritePreflightError,
    execute_favorites_usb_write,
    preflight_favorites_usb_write,
)

if TYPE_CHECKING:
    from .favorites_editor_external_execution import (
        FavoritesEditorExternalDurableExecutionResult,
    )


class FavoritesEditorSourceKind(StrEnum):
    """Identify the one explicit editor storage source."""

    COPIED_TREE = "copied_tree"
    USB = "usb"


FavoritesEditorWriteResult: TypeAlias = (
    FavoritesCopiedTreeWriteExecutionResult | FavoritesUsbWriteExecutionResult
)


def _is_verified_completed_usb_write(
    result: FavoritesEditorWriteResult,
) -> bool:
    return (
        isinstance(result, FavoritesUsbWriteExecutionResult)
        and result.status is FavoritesUsbWriteExecutionStatus.COMPLETED
    )


class FavoritesEditorStorage(Protocol):
    """Narrow storage boundary consumed by the editor session."""

    @property
    def kind(self) -> FavoritesEditorSourceKind: ...

    @property
    def requested_path(self) -> Path: ...

    @property
    def favorites_directory(self) -> Path: ...

    def read_snapshot(self) -> FavoritesStorageSnapshot: ...

    def execute(self, plan: FavoritesWritePlan) -> FavoritesEditorWriteResult: ...


@dataclass(frozen=True, slots=True)
class FavoritesCopiedTreeEditorStorage:
    """Bind an editor session to one explicit copied Favorites directory."""

    requested_path: Path

    def __post_init__(self) -> None:
        if not isinstance(self.requested_path, Path):
            raise TypeError("Favorites copied-tree editor path must be pathlib.Path.")

    @property
    def kind(self) -> FavoritesEditorSourceKind:
        return FavoritesEditorSourceKind.COPIED_TREE

    @property
    def favorites_directory(self) -> Path:
        return self.requested_path.resolve(strict=True)

    def read_snapshot(self) -> FavoritesStorageSnapshot:
        return FavoritesCopiedTreeStorageSource(self.requested_path).read_snapshot()

    def execute(self, plan: FavoritesWritePlan) -> FavoritesEditorWriteResult:
        return execute_favorites_copied_tree_write(plan, self.requested_path)


@dataclass(frozen=True, slots=True)
class FavoritesUsbEditorStorage:
    """Bind an editor session to one freshly qualified Linux USB target."""

    requested_path: Path
    host_state_directory: Path
    mountinfo_path: Path = DEFAULT_LINUX_MOUNTINFO_PATH
    sys_dev_block_directory: Path = DEFAULT_LINUX_SYS_DEV_BLOCK_DIRECTORY

    def __post_init__(self) -> None:
        for label, value in (
            ("path", self.requested_path),
            ("host-state directory", self.host_state_directory),
            ("mountinfo path", self.mountinfo_path),
            ("sysfs block directory", self.sys_dev_block_directory),
        ):
            if not isinstance(value, Path):
                raise TypeError(f"Favorites USB editor {label} must be pathlib.Path.")
            if not value.is_absolute():
                raise ValueError(f"Favorites USB editor {label} must be absolute.")

    @property
    def kind(self) -> FavoritesEditorSourceKind:
        return FavoritesEditorSourceKind.USB

    def _qualification(self) -> FavoritesUsbStorageQualification:
        return qualify_favorites_usb_storage_path(
            self.requested_path,
            self.mountinfo_path,
            sys_dev_block_directory=self.sys_dev_block_directory,
        )

    @property
    def favorites_directory(self) -> Path:
        return self._qualification().favorites_directory

    def read_snapshot(self) -> FavoritesStorageSnapshot:
        return self._qualification().snapshot

    def preflight(self, plan: FavoritesWritePlan) -> FavoritesUsbWritePreflight:
        """Capture the qualified target and complete tree without writing."""

        return preflight_favorites_usb_write(
            plan,
            self.requested_path,
            self.mountinfo_path,
            sys_dev_block_directory=self.sys_dev_block_directory,
        )

    def execute(
        self,
        plan: FavoritesWritePlan,
        *,
        expected_preflight: FavoritesUsbWritePreflight | None = None,
    ) -> FavoritesEditorWriteResult:
        return execute_favorites_usb_write(
            plan,
            self.requested_path,
            self.mountinfo_path,
            sys_dev_block_directory=self.sys_dev_block_directory,
            host_state_directory=self.host_state_directory,
            expected_preflight=expected_preflight,
        )


@dataclass(frozen=True, slots=True)
class FavoritesEditorReview:
    """Exact reviewed plan and the token required for separate execution."""

    plan: FavoritesWritePlan
    confirmation_token: str


@dataclass(frozen=True, slots=True)
class FavoritesEditorRecordReference:
    """Address one current exact catalog or HPD source record for raw browsing."""

    source_kind: FavoritesRecordSourceKind
    source_index: int
    document_index: int | None
    filename: str
    record: FavoritesSourceRecord

    def __post_init__(self) -> None:
        if not isinstance(self.source_kind, FavoritesRecordSourceKind):
            raise TypeError("Favorites editor record source kind is invalid.")
        if type(self.source_index) is not int or self.source_index < 0:
            raise ValueError("Favorites editor record source index must be non-negative.")
        if not isinstance(self.filename, str) or not self.filename:
            raise ValueError("Favorites editor record filename must be non-empty.")
        if not isinstance(self.record, FavoritesSourceRecord):
            raise TypeError("Favorites editor record must preserve FavoritesSourceRecord.")
        if self.source_kind is FavoritesRecordSourceKind.CATALOG:
            if self.document_index is not None or self.filename != "f_list.cfg":
                raise ValueError("Favorites editor catalog record provenance is invalid.")
        elif type(self.document_index) is not int or self.document_index < 0:
            raise ValueError("Favorites editor HPD record document index must be non-negative.")


@dataclass(frozen=True, slots=True)
class FavoritesEditorExecution:
    """Completed execution plus exact post-write reload evidence."""

    result: FavoritesEditorWriteResult
    reloaded_snapshot: FavoritesStorageSnapshot


class FavoritesEditorError(RuntimeError):
    """Report an invalid editor action or failed editor safety condition."""


class FavoritesEditorReloadError(FavoritesEditorError):
    """Report post-write reload mismatch while retaining operation evidence."""

    def __init__(
        self,
        result: FavoritesEditorWriteResult,
        *,
        detail: str = "did not exactly match the reviewed intended snapshot",
    ) -> None:
        self.result = result
        fresh_read_instruction = (
            " Reopen Favorites for a fresh read before reviewing another write."
            if self.requires_fresh_read
            else ""
        )
        super().__init__(
            f"Favorites write completed but fresh reload {detail}. "
            f"Inspect durable operation artifacts.{fresh_read_instruction}"
        )

    @property
    def requires_fresh_read(self) -> bool:
        """Identify a verified USB completion whose editor reload failed."""

        return _is_verified_completed_usb_write(self.result)


def _walk_nodes(
    roots: tuple[FavoritesNavigationNode, ...],
) -> tuple[FavoritesNavigationNode, ...]:
    nodes: list[FavoritesNavigationNode] = []

    def append(node: FavoritesNavigationNode) -> None:
        nodes.append(node)
        for child in node.children:
            append(child)

    for root in roots:
        append(root)
    return tuple(nodes)


def can_create_favorites_conventional_channel(node: FavoritesNavigationNode) -> bool:
    """Require an exact unbound conventional department and a terminated insertion anchor."""

    department = node.source
    if not isinstance(department, FavoritesConventionalDepartment):
        return False
    group = department.source.record
    anchor = department.channels[-1].source.record if department.channels else group
    return can_copy_into_favorites_department(group) and bool(anchor.line_ending)


def _standard_p25_department(
    node: FavoritesNavigationNode, parent: FavoritesNavigationNode | None,
) -> FavoritesTrunkDepartment | None:

    department = node.source
    if (
        not isinstance(department, FavoritesTrunkDepartment)
        or parent is None or parent.path != node.path.parent
        or not isinstance(parent.source, FavoritesTrunkSystem)
    ):
        return None
    system = parent.source.source.record
    group = department.source.record
    if (
        system.field_count != 22 or system.fields[:2] != ("", "")
        or system.fields[5] != "P25Standard"
        or not can_copy_into_favorites_department(group) or group.fields[7] != "Circle"
    ):
        return None
    return department


def can_create_favorites_p25_talkgroup(
    node: FavoritesNavigationNode, parent: FavoritesNavigationNode | None,
) -> bool:
    """Recognize a positionally owned standard P25 system and department."""

    department = _standard_p25_department(node, parent)
    if department is None:
        return False
    # A standard department's TGIDs immediately follow the group in source order.
    # Leave explicit bindings, extended records and intervening records untouched.
    return all(
        item.source.source_index == department.source.source_index + number
        and item.source.record.field_count == 17
        and item.source.record.fields[:2] == ("", "")
        and item.source.record.line_ending
        for number, item in enumerate(department.channels, start=1)
    )


def owned_favorites_p25_channel_record(
    node: FavoritesNavigationNode,
    parent: FavoritesNavigationNode | None,
    system: FavoritesNavigationNode | None,
) -> FavoritesSourceRecord | None:
    """Find a talkgroup record under its exact standard P25 owner."""

    if (
        not isinstance(node.source, FavoritesTrunkChannel)
        or parent is None or node.path.parent != parent.path
    ):
        return None
    department = _standard_p25_department(parent, system)
    if department is None:
        return None
    offset = node.source_index - department.source.source_index - 1
    if not 0 <= offset < len(department.channels) or department.channels[offset] != node.source:
        return None
    return node.source.source.record


def owned_favorites_channel_audio_option(
    node: FavoritesNavigationNode,
    department: FavoritesNavigationNode | None,
    system: FavoritesNavigationNode | None,
) -> str | None:
    """Read Audio Option only for the ordinary unbound conventional hierarchy."""
    if (
        not isinstance(node.source, FavoritesConventionalChannel)
        or department is None or not isinstance(department.source, FavoritesConventionalDepartment)
        or system is None or not isinstance(system.source, FavoritesConventionalSystem)
        or node.path.parent != department.path or department.path.parent != system.path
    ):
        return None
    owner = system.source.source.record
    if (
        owner.field_count != 15 or owner.fields[:2] != ("", "")
        or owner.fields[5] != "Conventional"
        or not can_copy_into_favorites_department(department.source.source.record)
    ):
        return None
    return favorites_channel_audio_option(node.source.source.record)


def _snapshot_digest(snapshot: FavoritesStorageSnapshot) -> bytes:
    digest = hashlib.sha256()
    digest.update(len(snapshot.catalog_bytes).to_bytes(8, "big"))
    digest.update(snapshot.catalog_bytes)
    for document in snapshot.documents:
        filename = document.filename.encode("utf-8")
        digest.update(len(filename).to_bytes(8, "big"))
        digest.update(filename)
        digest.update(len(document.content).to_bytes(8, "big"))
        digest.update(document.content)
    return digest.digest()


class FavoritesEditorSession:
    """Own immutable snapshots and mediate every supported editor action."""

    def __init__(
        self,
        storage: FavoritesEditorStorage,
        baseline_snapshot: FavoritesStorageSnapshot,
    ) -> None:
        if not isinstance(baseline_snapshot, FavoritesStorageSnapshot):
            raise TypeError("Favorites editor baseline must be FavoritesStorageSnapshot.")
        self._storage = storage
        self._baseline_snapshot = baseline_snapshot
        self._intended_snapshot = baseline_snapshot
        self._history: tuple[FavoritesStorageSnapshot, ...] = ()
        self._requires_fresh_read = False
        self._reviewed_usb_preflight: FavoritesUsbWritePreflight | None = None
        self._last_adopted_external_execution_result: (
            FavoritesEditorExternalDurableExecutionResult | None
        ) = None

    @classmethod
    def open(cls, storage: FavoritesEditorStorage) -> FavoritesEditorSession:
        """Read the explicit source once and establish the immutable baseline."""

        return cls(storage, storage.read_snapshot())

    @property
    def storage(self) -> FavoritesEditorStorage:
        return self._storage

    @property
    def baseline_snapshot(self) -> FavoritesStorageSnapshot:
        return self._baseline_snapshot

    @property
    def intended_snapshot(self) -> FavoritesStorageSnapshot:
        return self._intended_snapshot

    @property
    def workspace(self) -> FavoritesWorkspace:
        return project_favorites_storage_snapshot(self._intended_snapshot)

    @property
    def navigation(self) -> FavoritesNavigation:
        return project_favorites_navigation(self.workspace)

    @property
    def validation(self) -> FavoritesSchemaValidation:
        return validate_favorites_workspace(self.workspace)

    @property
    def plan(self) -> FavoritesWritePlan:
        return plan_favorites_write(self._baseline_snapshot, self._intended_snapshot)

    @property
    def has_changes(self) -> bool:
        return self._baseline_snapshot != self._intended_snapshot

    @property
    def requires_fresh_read(self) -> bool:
        """Return whether this session must be replaced before another write."""

        return self._requires_fresh_read

    @property
    def undo_count(self) -> int:
        return len(self._history)

    def nodes(self, text: str | None = None) -> tuple[FavoritesNavigationNode, ...]:
        """Return navigation preorder, optionally filtered by name text."""

        if text is None:
            return _walk_nodes(self.navigation.roots)
        return query_favorites_navigation(
            self.navigation,
            FavoritesNavigationQuery(text=text),
        )

    def node(self, path: FavoritesNavigationPath) -> FavoritesNavigationNode:
        """Resolve a path against the current intended snapshot."""

        for node in self.nodes():
            if node.path == path:
                return node
        raise FavoritesEditorError(f"Favorites navigation path is not present: {path.indexes!r}.")

    def target(self, path: FavoritesNavigationPath) -> FavoritesRecordTarget:
        """Resolve fresh exact record provenance for a current navigation node."""

        node = self.node(path)
        workspace = self.workspace
        if len(path.indexes) == 1:
            return select_favorites_record_target(
                self._intended_snapshot,
                node.source_index,
            )

        root_source_index = path.indexes[0]
        binding = next(
            (
                candidate
                for candidate in workspace.bindings
                if candidate.entry.source_index == root_source_index
            ),
            None,
        )
        if binding is None:
            raise FavoritesEditorError("Favorites navigation root is no longer bound.")
        document_index = next(
            (
                index
                for index, document in enumerate(workspace.documents)
                if document is binding.document
            ),
            None,
        )
        if document_index is None:
            raise FavoritesEditorError("Favorites bound document provenance was lost.")
        return select_favorites_record_target(
            self._intended_snapshot,
            node.source_index,
            document_index=document_index,
        )

    def raw_record(self, path: FavoritesNavigationPath) -> bytes:
        """Return the exact preserved record bytes for detail display."""

        target = self.target(path)
        return target.record.raw_bytes

    def records(self) -> tuple[FavoritesEditorRecordReference, ...]:
        """Return every exact source record in catalog/document order."""

        workspace = self.workspace
        records = [
            FavoritesEditorRecordReference(
                source_kind=FavoritesRecordSourceKind.CATALOG,
                source_index=source_index,
                document_index=None,
                filename="f_list.cfg",
                record=record,
            )
            for source_index, record in enumerate(workspace.catalog.source.records)
        ]
        for document_index, document in enumerate(workspace.documents):
            records.extend(
                FavoritesEditorRecordReference(
                    source_kind=FavoritesRecordSourceKind.HPD,
                    source_index=source_index,
                    document_index=document_index,
                    filename=document.filename,
                    record=record,
                )
                for source_index, record in enumerate(document.hierarchy.source.records)
            )
        return tuple(records)

    def record_target(
        self,
        reference: FavoritesEditorRecordReference,
    ) -> FavoritesRecordTarget:
        """Resolve a fresh raw-record reference against the intended snapshot."""

        if not isinstance(reference, FavoritesEditorRecordReference):
            raise TypeError(
                "Favorites editor raw selection requires FavoritesEditorRecordReference."
            )
        document_index = reference.document_index
        target = select_favorites_record_target(
            self._intended_snapshot,
            reference.source_index,
            document_index=document_index,
        )
        if target.filename != (None if document_index is None else reference.filename):
            raise FavoritesEditorError("Favorites editor raw record filename is stale.")
        if target.record != reference.record:
            raise FavoritesEditorError("Favorites editor raw record selection is stale.")
        return target

    def raw_source_record(self, reference: FavoritesEditorRecordReference) -> bytes:
        """Return exact bytes for one current raw source-record reference."""

        if not isinstance(reference, FavoritesEditorRecordReference):
            raise TypeError(
                "Favorites editor raw selection requires FavoritesEditorRecordReference."
            )
        workspace = self.workspace
        if reference.document_index is None:
            source = workspace.catalog.source
            if reference.filename != "f_list.cfg":
                raise FavoritesEditorError("Favorites editor raw record filename is stale.")
        else:
            if reference.document_index >= len(workspace.documents):
                raise FavoritesEditorError("Favorites editor raw record document is stale.")
            document = workspace.documents[reference.document_index]
            if document.filename != reference.filename:
                raise FavoritesEditorError("Favorites editor raw record filename is stale.")
            source = document.hierarchy.source
        if reference.source_index >= len(source.records):
            raise FavoritesEditorError("Favorites editor raw record position is stale.")
        record = source.records[reference.source_index]
        if record != reference.record:
            raise FavoritesEditorError("Favorites editor raw record selection is stale.")
        return record.raw_bytes

    def _replace_intended(self, snapshot: FavoritesStorageSnapshot) -> None:
        self._history = (*self._history, self._intended_snapshot)
        self._intended_snapshot = snapshot

    def rename(self, path: FavoritesNavigationPath, name: str) -> None:
        """Replace one supported evidence-backed Name Tag."""

        self._replace_intended(
            rename_favorites_record(self._intended_snapshot, self.target(path), name)
        )

    def set_channel_avoid(self, path: FavoritesNavigationPath, value: str) -> tuple[str, str]:
        """Apply a saved Avoid setting and return its reviewed before and after values."""

        intended, before, after = replace_favorites_channel_avoid(
            self._intended_snapshot, self.target(path), value,
        )
        self._replace_intended(intended)
        return before, after

    def set_channel_attenuation(self, path: FavoritesNavigationPath, value: str) -> tuple[str, str]:
        """Apply saved conventional-channel attenuation and return its reviewed values."""

        intended, before, after = replace_favorites_channel_attenuation(
            self._intended_snapshot, self.target(path), value,
        )
        self._replace_intended(intended)
        return before, after

    def set_channel_delay(self, path: FavoritesNavigationPath, value: str) -> tuple[str, str]:
        """Apply saved channel delay and return its reviewed values."""

        target = self.target(path)
        intended, before, after = replace_favorites_channel_delay(
            self._intended_snapshot, target, value,
            owned_p25=target.record.command == "TGID" and self._owned_p25_record(path) is not None,
        )
        self._replace_intended(intended)
        return before, after

    def set_channel_modulation(self, path: FavoritesNavigationPath, value: str) -> tuple[str, str]:
        """Apply saved conventional-channel modulation and return its reviewed values."""

        intended, before, after = replace_favorites_channel_modulation(
            self._intended_snapshot, self.target(path), value,
        )
        self._replace_intended(intended)
        return before, after

    def set_channel_audio_option(
        self, path: FavoritesNavigationPath, value: str,
    ) -> tuple[str, str]:
        """Apply one draft Audio Option to the selected supported conventional channel."""
        node = self.node(path)
        parent = path.parent
        department = self.node(parent) if parent is not None else None
        owner = parent.parent if parent is not None else None
        system = self.node(owner) if owner is not None else None
        if owned_favorites_channel_audio_option(node, department, system) is None:
            raise FavoritesEditorError("Choose a supported unbound NFM conventional channel.")
        intended, before, after = replace_favorites_channel_audio_option(
            self._intended_snapshot, self.target(path), value,
        )
        self._replace_intended(intended)
        return before, after

    def set_channel_volume_offset(
        self, path: FavoritesNavigationPath, value: str,
    ) -> tuple[str, str]:
        """Apply a saved conventional or owned P25 volume offset and return its reviewed values."""

        target = self.target(path)
        intended, before, after = replace_favorites_channel_volume_offset(
            self._intended_snapshot, target, value,
            owned_p25=target.record.command == "TGID" and self._owned_p25_record(path) is not None,
        )
        self._replace_intended(intended)
        return before, after

    def set_channel_alert_tone(self, path: FavoritesNavigationPath, value: str) -> tuple[str, str]:
        """Apply a saved conventional or owned P25 alert tone and return its reviewed values."""

        target = self.target(path)
        intended, before, after = replace_favorites_channel_alert_tone(
            self._intended_snapshot, target, value,
            owned_p25=target.record.command == "TGID" and self._owned_p25_record(path) is not None,
        )
        self._replace_intended(intended)
        return before, after

    def set_channel_alert_volume(
        self, path: FavoritesNavigationPath, value: str,
    ) -> tuple[str, str]:
        """Apply a saved conventional or owned P25 alert volume and return its reviewed values."""

        target = self.target(path)
        intended, before, after = replace_favorites_channel_alert_volume(
            self._intended_snapshot, target, value,
            owned_p25=target.record.command == "TGID" and self._owned_p25_record(path) is not None,
        )
        self._replace_intended(intended)
        return before, after

    def set_channel_alert_color(
        self, path: FavoritesNavigationPath, value: str,
    ) -> tuple[str, str]:
        """Apply a saved conventional or owned P25 alert color and return its reviewed values."""

        target = self.target(path)
        intended, before, after = replace_favorites_channel_alert_color(
            self._intended_snapshot, target, value,
            owned_p25=target.record.command == "TGID" and self._owned_p25_record(path) is not None,
        )
        self._replace_intended(intended)
        return before, after

    def set_channel_alert_pattern(
        self, path: FavoritesNavigationPath, value: str,
    ) -> tuple[str, str]:
        """Apply a saved conventional or owned P25 alert pattern and return its reviewed values."""

        target = self.target(path)
        intended, before, after = replace_favorites_channel_alert_pattern(
            self._intended_snapshot, target, value,
            owned_p25=target.record.command == "TGID" and self._owned_p25_record(path) is not None,
        )
        self._replace_intended(intended)
        return before, after

    def set_channel_number_tag(
        self, path: FavoritesNavigationPath, value: str,
    ) -> tuple[str, str]:
        """Apply a saved channel number tag and return its reviewed values."""

        intended, before, after = replace_favorites_channel_number_tag(
            self._intended_snapshot, self.target(path), value,
        )
        self._replace_intended(intended)
        return before, after

    def set_channel_service_type(
        self, path: FavoritesNavigationPath, value: str,
    ) -> tuple[str, str]:
        """Apply a saved Service Type ID and return its reviewed numeric IDs."""

        intended, before, after = replace_favorites_channel_service_type(
            self._intended_snapshot, self.target(path), value,
        )
        self._replace_intended(intended)
        return before, after

    def _owned_p25_record(self, path: FavoritesNavigationPath) -> FavoritesSourceRecord | None:
        parent_path = path.parent
        system_path = parent_path.parent if parent_path is not None else None
        if parent_path is None or system_path is None:
            return None
        return owned_favorites_p25_channel_record(
            self.node(path), self.node(parent_path), self.node(system_path),
        )

    def set_channel_tdma_slot(self, path: FavoritesNavigationPath, value: str) -> tuple[str, str]:
        """Apply a saved TDMA slot in the currently owned standard P25 department."""

        if self._owned_p25_record(path) is None:
            raise FavoritesRecordEditError("This talkgroup does not have a supported TDMA slot.")
        intended, before, after = replace_favorites_p25_tdma_slot(
            self._intended_snapshot, self.target(path), value,
        )
        self._replace_intended(intended)
        return before, after

    def set_channel_priority(self, path: FavoritesNavigationPath, value: str) -> tuple[str, str]:
        """Apply a saved Priority flag and return its reviewed values."""

        intended, before, after = replace_favorites_channel_priority(
            self._intended_snapshot, self.target(path), value,
        )
        self._replace_intended(intended)
        return before, after

    def set_channel_value(self, path: FavoritesNavigationPath, value: str) -> tuple[str, str]:
        """Apply a supported tuning value and return its reviewed display values."""

        intended, before, after = replace_favorites_channel_value(
            self._intended_snapshot, self.target(path), value,
        )
        self._replace_intended(intended)
        return before, after

    def rename_record(self, reference: FavoritesEditorRecordReference, name: str) -> None:
        """Replace a supported Name Tag selected from exact raw source records."""

        self._replace_intended(
            rename_favorites_record(
                self._intended_snapshot,
                self.record_target(reference),
                name,
            )
        )

    def delete(self, path: FavoritesNavigationPath) -> None:
        """Delete one supported HPD leaf."""

        self._replace_intended(delete_favorites_record(self._intended_snapshot, self.target(path)))

    def delete_record(self, reference: FavoritesEditorRecordReference) -> None:
        """Delete a supported HPD leaf selected by exact raw provenance."""

        self._replace_intended(
            delete_favorites_record(self._intended_snapshot, self.record_target(reference))
        )

    def duplicate(self, path: FavoritesNavigationPath, *, name: str | None = None) -> None:
        """Create one leaf after itself from its exact current record template."""

        target = self.target(path)
        self._replace_intended(
            create_favorites_record_after(
                self._intended_snapshot,
                target,
                target.record,
                name=name,
            )
        )

    def create_conventional_channel(
        self,
        path: FavoritesNavigationPath,
        *,
        name: str,
        value: str,
        service_type: str,
    ) -> tuple[str, tuple[tuple[str, str], ...]]:
        """Append a standard channel to the selected conventional department."""

        node = self.node(path)
        if not can_create_favorites_conventional_channel(node):
            raise FavoritesEditorError("Choose a supported conventional department.")
        anchor = self.target(node.children[-1].path if node.children else path)
        record = new_favorites_conventional_channel(
            name=name, value=value, service_type=service_type,
            line_ending=anchor.record.line_ending,
        )
        frequency = favorites_channel_value(record)
        settings = favorites_channel_copy_settings(record)
        assert frequency is not None and settings is not None
        self._replace_intended(
            create_favorites_record_after(self._intended_snapshot, anchor, record),
        )
        return frequency, settings

    def create_p25_talkgroup(
        self,
        path: FavoritesNavigationPath,
        *,
        name: str,
        value: str,
        service_type: str,
    ) -> tuple[str, tuple[tuple[str, str], ...]]:
        """Append an ordinary talkgroup to the exact selected P25 department."""

        node = self.node(path)
        parent = self.node(path.parent) if path.parent is not None else None
        if not can_create_favorites_p25_talkgroup(node, parent):
            raise FavoritesEditorError("Choose a supported unbound P25 talkgroup department.")
        anchor = self.target(node.children[-1].path if node.children else path)
        record = new_favorites_p25_talkgroup(
            name=name, value=value, service_type=service_type,
            line_ending=anchor.record.line_ending,
        )
        settings = favorites_channel_copy_settings(record)
        assert settings is not None
        self._replace_intended(
            create_favorites_record_after(self._intended_snapshot, anchor, record),
        )
        return value, settings

    def copy_channel_to_empty_department(
        self,
        target_path: FavoritesNavigationPath,
        source_path: FavoritesNavigationPath,
        *,
        name: str,
        value: str | None,
    ) -> tuple[str, tuple[tuple[str, str], ...]]:
        """Prepare a same-system copy without rewriting its anchor or donor."""

        target_node = self.node(target_path)
        source_department = source_path.parent
        if (
            target_node.children
            or source_department is None
            or source_department.parent != target_path.parent
            or source_department == target_path
        ):
            raise FavoritesEditorError("Choose an empty department in the source channel's system.")
        if not name.strip():
            raise FavoritesEditorError("Enter a nonempty channel name.")
        anchor = self.target(target_path)
        donor = self.target(source_path)
        settings = favorites_channel_copy_settings(donor.record)
        source_value = favorites_channel_value(donor.record)
        if (
            not can_copy_into_favorites_department(anchor.record)
            or anchor.document_index != donor.document_index
            or settings is None
            or source_value is None
        ):
            raise FavoritesEditorError("Choose a supported source channel and department.")

        intended = create_favorites_record_after(
            self._intended_snapshot, anchor, donor.record, name=name,
        )
        effective_value = source_value
        if value is not None:
            inserted = select_favorites_record_target(
                intended, anchor.source_index + 1, document_index=anchor.document_index,
            )
            intended, _, effective_value = replace_favorites_channel_value(
                intended, inserted, value, allow_unchanged=True,
            )
        self._replace_intended(intended)
        return effective_value, settings

    def duplicate_record(
        self,
        reference: FavoritesEditorRecordReference,
        *,
        name: str | None = None,
    ) -> None:
        """Create a leaf from one exact raw source record used as anchor/template."""

        target = self.record_target(reference)
        self._replace_intended(
            create_favorites_record_after(
                self._intended_snapshot,
                target,
                target.record,
                name=name,
            )
        )

    def undo(self) -> bool:
        """Restore the preceding in-memory intended snapshot."""

        if not self._history:
            return False
        self._intended_snapshot = self._history[-1]
        self._history = self._history[:-1]
        return True

    def reset(self) -> bool:
        """Discard all in-memory edits and restore the baseline."""

        changed = self.has_changes
        self._intended_snapshot = self._baseline_snapshot
        self._history = ()
        return changed

    discard = reset

    def _confirmation_token(self, preflight: FavoritesUsbWritePreflight | None) -> str:
        digest = hashlib.sha256()
        digest.update(self._storage.kind.value.encode("ascii"))
        digest.update(str(self._storage.requested_path).encode("utf-8"))
        digest.update(_snapshot_digest(self._baseline_snapshot))
        digest.update(_snapshot_digest(self._intended_snapshot))
        if preflight is not None:
            target = preflight.qualification
            for field in (
                target.mount.mount_id,
                target.block_device.sysfs_path,
                target.block_device.usb_ancestor_path,
                preflight.tree_evidence.sha256,
            ):
                digest.update(str(field).encode("utf-8") + b"\0")
        return digest.hexdigest()

    def _review_plan(self) -> FavoritesWritePlan:
        if self._requires_fresh_read:
            raise FavoritesEditorError(
                "Reopen Favorites for a fresh read before reviewing another write."
            )
        plan = self.plan
        if plan.is_noop:
            raise FavoritesEditorError("Favorites editor has no changes to review.")
        return plan

    def review(self, *, refresh_usb_target: bool = False) -> FavoritesEditorReview:
        """Return the exact plan, optionally qualifying the USB target again."""

        plan = self._review_plan()
        preflight = None
        if isinstance(self._storage, FavoritesUsbEditorStorage) and not plan.is_blocked:
            preflight = self._reviewed_usb_preflight
            if refresh_usb_target or preflight is None or preflight.plan != plan:
                self._reviewed_usb_preflight = None
                preflight = self._storage.preflight(plan)
                self._reviewed_usb_preflight = preflight
        return FavoritesEditorReview(
            plan=plan,
            confirmation_token=self._confirmation_token(preflight),
        )

    def execute(self, confirmation_token: str) -> FavoritesEditorExecution:
        """Execute only the unchanged reviewed plan, then verify a fresh reload."""

        if not isinstance(confirmation_token, str):
            raise TypeError("Favorites editor confirmation token must be a string.")
        plan = self._review_plan()
        storage = self._storage
        preflight = None
        if isinstance(storage, FavoritesUsbEditorStorage) and not plan.is_blocked:
            preflight = self._reviewed_usb_preflight
            if preflight is None or preflight.plan != plan:
                raise FavoritesEditorError(
                    "Favorites editor confirmation is stale. Review the current USB target."
                )
        if confirmation_token != self._confirmation_token(preflight):
            raise FavoritesEditorError(
                "Favorites editor confirmation is stale or does not match the exact plan."
            )
        if plan.is_blocked:
            blockers = ", ".join(blocker.value for blocker in plan.blockers)
            raise FavoritesEditorError(f"Favorites write plan is blocked: {blockers}.")

        try:
            if isinstance(storage, FavoritesUsbEditorStorage):
                result = storage.execute(plan, expected_preflight=preflight)
            else:
                result = storage.execute(plan)
        except FavoritesUsbWritePreflightError:
            self._reviewed_usb_preflight = None
            raise
        except FavoritesUsbWriteExecutionError as error:
            if error.verified_write_without_report:
                self._requires_fresh_read = True
            raise
        self._reviewed_usb_preflight = None
        if _is_verified_completed_usb_write(result):
            self._requires_fresh_read = True
        try:
            reloaded = self._storage.read_snapshot()
        except (OSError, RuntimeError, ValueError) as error:
            raise FavoritesEditorReloadError(
                result,
                detail=f"failed: {error}",
            ) from error
        if reloaded != plan.intended_snapshot:
            raise FavoritesEditorReloadError(result)
        self._baseline_snapshot = reloaded
        self._intended_snapshot = reloaded
        self._history = ()
        self._requires_fresh_read = False
        return FavoritesEditorExecution(result=result, reloaded_snapshot=reloaded)

    def adopt_external_execution(
        self,
        result: FavoritesEditorExternalDurableExecutionResult,
    ) -> None:
        """Adopt one exactly verified assisted execution as the new baseline."""

        from .favorites_editor_external_execution import (
            FavoritesEditorExternalDurableExecutionResult,
        )

        if type(result) is not FavoritesEditorExternalDurableExecutionResult:
            raise TypeError("Favorites editor external adoption requires an exact durable result.")
        if self._last_adopted_external_execution_result is result:
            if (
                self._baseline_snapshot == result.observed_snapshot
                and self._intended_snapshot == result.observed_snapshot
                and not self._history
            ):
                return
            raise FavoritesEditorError(
                "Favorites editor no longer matches the adopted assisted execution."
            )
        if self.has_changes:
            raise FavoritesEditorError(
                "Favorites editor cannot adopt assisted execution over manual edits."
            )
        if self._baseline_snapshot != result.plan.write_plan.baseline_snapshot:
            raise FavoritesEditorError("Favorites editor assisted execution baseline is stale.")
        if result.observed_snapshot != result.plan.write_plan.intended_snapshot:
            raise FavoritesEditorError("Favorites editor assisted execution readback is not exact.")
        self._baseline_snapshot = result.observed_snapshot
        self._intended_snapshot = result.observed_snapshot
        self._history = ()
        self._last_adopted_external_execution_result = result


def open_favorites_copied_tree_editor(path: Path) -> FavoritesEditorSession:
    """Open one explicit copied Favorites directory for local editing."""

    return FavoritesEditorSession.open(FavoritesCopiedTreeEditorStorage(path))


def open_favorites_usb_editor(
    path: Path,
    *,
    host_state_directory: Path,
    mountinfo_path: Path = DEFAULT_LINUX_MOUNTINFO_PATH,
    sys_dev_block_directory: Path = DEFAULT_LINUX_SYS_DEV_BLOCK_DIRECTORY,
) -> FavoritesEditorSession:
    """Open one explicit freshly qualified Linux USB target for local editing."""

    return FavoritesEditorSession.open(
        FavoritesUsbEditorStorage(
            requested_path=path,
            host_state_directory=host_state_directory,
            mountinfo_path=mountinfo_path,
            sys_dev_block_directory=sys_dev_block_directory,
        )
    )


__all__ = [
    "FavoritesCopiedTreeEditorStorage",
    "FavoritesEditorError",
    "FavoritesEditorExecution",
    "FavoritesEditorRecordReference",
    "FavoritesEditorReloadError",
    "FavoritesEditorReview",
    "FavoritesEditorSession",
    "FavoritesEditorSourceKind",
    "FavoritesEditorStorage",
    "FavoritesEditorWriteResult",
    "FavoritesUsbEditorStorage",
    "open_favorites_copied_tree_editor",
    "open_favorites_usb_editor",
]
