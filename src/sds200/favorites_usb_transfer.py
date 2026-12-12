"""Build and preview a stored Favorites transfer for one exact local rename."""

from __future__ import annotations

import hashlib
import io
import json
import re
import stat
import struct
import unicodedata
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from .favorites_comparison import FavoritesComparisonSource
from .favorites_editing import (
    favorites_channel_value,
    rename_favorites_record,
    select_favorites_record_target,
)
from .favorites_profile_store import (
    FAVORITES_PROFILE_DEFAULT_MAX_DOCUMENTS,
    FAVORITES_PROFILE_DEFAULT_MAX_SNAPSHOT_BYTES,
    FavoritesProfileCompatibility,
    FavoritesProfileRevision,
)
from .favorites_profile_store import (
    _snapshot_digest as _profile_snapshot_digest,
)
from .favorites_storage import FavoritesStorageDocument, FavoritesStorageSnapshot
from .favorites_storage_evidence import favorites_storage_snapshot_sha256
from .favorites_storage_usb import (
    DEFAULT_LINUX_MOUNTINFO_PATH,
    DEFAULT_LINUX_SYS_DEV_BLOCK_DIRECTORY,
)
from .favorites_write_plan import FavoritesWritePlan, plan_favorites_write

if TYPE_CHECKING:
    from .favorites_write_usb import FavoritesUsbWritePreflight

_FORMAT = "sdsctl.favorites-usb-transfer"
_MANIFEST = "manifest.json"
_CATALOG = "f_list.cfg"
_MAX_MANIFEST_BYTES = 1024
_MAX_MEMBERS = 1 + 2 * (1 + FAVORITES_PROFILE_DEFAULT_MAX_DOCUMENTS)
_MAX_DIRECTORY_BYTES = _MAX_MEMBERS * (46 + len("baseline/") + 255)
MAX_FAVORITES_USB_TRANSFER_BYTES = 2 * FAVORITES_PROFILE_DEFAULT_MAX_SNAPSHOT_BYTES + 512 * 1024
# Bound object allocation and the existing exact comparison of repeated records.
_MAX_RECORDS = 2048
_MAX_FIELDS = 256 * 1024
_ZIP_END = struct.Struct("<4s4H2IH")
_PROFILE_ID = re.compile(r"[A-Za-z0-9_-]{24,128}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_NON_PORTABLE_FILENAME = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
_WINDOWS_DEVICE = re.compile(r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]", re.I)
_MANIFEST_KEYS = {
    "format",
    "version",
    "profile_id",
    "compatibility",
    "baseline_revision",
    "intended_revision",
    "baseline_sha256",
    "intended_sha256",
}
_ZIP_TIMESTAMP = (1980, 1, 1, 0, 0, 0)


class FavoritesUsbTransferError(ValueError):
    """Report an invalid transfer or a rename that cannot be previewed."""


@dataclass(frozen=True, slots=True)
class FavoritesUsbTransferPreview:
    """Exact single-rename summary, with no device identity or authority."""

    profile_id: str
    baseline_revision: int
    intended_revision: int
    archive_sha256: str
    filename: str
    source_index: int
    previous_name: str
    intended_name: str


@dataclass(frozen=True, slots=True)
class _Manifest:
    profile_id: str
    baseline_revision: int
    intended_revision: int
    baseline_sha256: str
    intended_sha256: str


def _zip_member_count(data: bytes) -> int:
    # Reject oversized central directories before ZipFile constructs its member list.
    if not _ZIP_END.size <= len(data) <= MAX_FAVORITES_USB_TRANSFER_BYTES:
        raise FavoritesUsbTransferError("Favorites transfer archive exceeds its size limits.")
    signature, disk, start_disk, disk_entries, entries, size, offset, comment = (
        _ZIP_END.unpack_from(data, len(data) - _ZIP_END.size)
    )
    if (
        signature != b"PK\x05\x06"
        or disk != 0
        or start_disk != 0
        or comment != 0
        or entries != disk_entries
        or not 5 <= entries <= _MAX_MEMBERS
        or size > _MAX_DIRECTORY_BYTES
        or offset + size != len(data) - _ZIP_END.size
        or not data.startswith(b"PK\x03\x04")
    ):
        raise FavoritesUsbTransferError("Favorites transfer has an unsupported ZIP directory.")
    return int(entries)


def _manifest_json(value: object) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")


def _adjacent_revisions(baseline: object, intended: object) -> bool:
    return (
        type(baseline) is int
        and type(intended) is int
        and 1 <= baseline < (1 << 63) - 1
        and intended == baseline + 1
    )


def _read_manifest(data: bytes) -> _Manifest:
    try:
        value = json.loads(data)
    except (ValueError, RecursionError):
        raise FavoritesUsbTransferError("Favorites transfer manifest is invalid.") from None
    if (
        not isinstance(value, dict)
        or value.keys() != _MANIFEST_KEYS
        or value["format"] != _FORMAT
        or type(value["version"]) is not int
        or value["version"] != 1
        or value["compatibility"] != "sds100"
        or type(value["profile_id"]) is not str
        or not _PROFILE_ID.fullmatch(value["profile_id"])
        or not _adjacent_revisions(value["baseline_revision"], value["intended_revision"])
        or type(value["baseline_sha256"]) is not str
        or not _SHA256.fullmatch(value["baseline_sha256"])
        or type(value["intended_sha256"]) is not str
        or not _SHA256.fullmatch(value["intended_sha256"])
        or _manifest_json(value) != data
    ):
        raise FavoritesUsbTransferError("Favorites transfer manifest is invalid.")
    return _Manifest(
        value["profile_id"],
        value["baseline_revision"],
        value["intended_revision"],
        value["baseline_sha256"],
        value["intended_sha256"],
    )


def _check_zip_member(info: zipfile.ZipInfo) -> None:
    mode = stat.S_IFMT(info.external_attr >> 16)
    if (
        info.filename != info.orig_filename
        or info.compress_type != zipfile.ZIP_STORED
        or info.compress_size != info.file_size
        or info.flag_bits & ~0x800
        or info.extra
        or info.comment
        or info.external_attr & 0x10
        or mode not in {0, stat.S_IFREG}
    ):
        raise FavoritesUsbTransferError("Favorites transfer contains an unsupported ZIP member.")


def _read_zip_member(archive: zipfile.ZipFile, info: zipfile.ZipInfo) -> bytes:
    content = archive.read(info)
    if len(content) != info.file_size:
        raise FavoritesUsbTransferError("Favorites transfer contains an incomplete ZIP member.")
    return content


def _check_snapshot_size(members: int, size: int) -> None:
    if (
        not 2 <= members <= 1 + FAVORITES_PROFILE_DEFAULT_MAX_DOCUMENTS
        or size > FAVORITES_PROFILE_DEFAULT_MAX_SNAPSHOT_BYTES
    ):
        raise FavoritesUsbTransferError("Favorites transfer snapshot exceeds its limits.")


def _check_snapshot_names(filenames: Iterable[str]) -> None:
    names: set[str] = set()
    for name in filenames:
        key = unicodedata.normalize("NFC", name).casefold()
        if (
            (name != _CATALOG and (not name.endswith(".hpd") or len(name) <= 4))
            or _NON_PORTABLE_FILENAME.search(name)
            or _WINDOWS_DEVICE.fullmatch(name.partition(".")[0].rstrip())
            or any(unicodedata.category(character) in {"Cc", "Cf", "Cs"} for character in name)
            or len(name.encode("utf-8")) > 255
            or key in names
        ):
            raise FavoritesUsbTransferError(
                "Favorites transfer contains an invalid or duplicate filename."
            )
        names.add(key)


def _read_snapshot(
    archive: zipfile.ZipFile, members: list[zipfile.ZipInfo]
) -> FavoritesStorageSnapshot:
    _check_snapshot_size(len(members), sum(info.file_size for info in members))
    names = tuple(info.filename.partition("/")[2] for info in members)
    _check_snapshot_names(names)
    catalog = None
    documents = []
    record_count = 0
    field_count = 0
    for name, info in zip(names, members, strict=True):
        content = _read_zip_member(archive, info)
        # Count CR, LF and CRLF exactly as the source parser does.
        record_count += (
            content.count(b"\r")
            + content.count(b"\n")
            - content.count(b"\r\n")
            + bool(content and not content.endswith((b"\r", b"\n")))
        )
        field_count += content.count(b"\t")
        if record_count > _MAX_RECORDS or field_count > _MAX_FIELDS:
            raise FavoritesUsbTransferError(
                "Favorites transfer snapshot exceeds its review limits."
            )
        if name == _CATALOG:
            catalog = content
        else:
            documents.append(FavoritesStorageDocument(name, content))

    if catalog is None:
        raise FavoritesUsbTransferError("Favorites transfer snapshot has no catalog.")
    return FavoritesStorageSnapshot(catalog, tuple(documents))


def _decode_transfer(
    data: bytes,
) -> tuple[_Manifest, FavoritesStorageSnapshot, FavoritesStorageSnapshot]:
    count = _zip_member_count(data)
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            members = archive.infolist()
            if (
                len(members) != count
                or len({info.header_offset for info in members}) != count
                or members[0].filename != _MANIFEST
                or members[0].file_size > _MAX_MANIFEST_BYTES
            ):
                raise FavoritesUsbTransferError("Favorites transfer has an invalid member list.")
            baseline_members: list[zipfile.ZipInfo] = []
            intended_members: list[zipfile.ZipInfo] = []
            for info in members:
                _check_zip_member(info)
            for info in members[1:]:
                if info.filename.startswith("baseline/"):
                    baseline_members.append(info)
                elif info.filename.startswith("intended/"):
                    intended_members.append(info)
                else:
                    raise FavoritesUsbTransferError("Favorites transfer has an unexpected member.")
            manifest = _read_manifest(_read_zip_member(archive, members[0]))
            baseline = _read_snapshot(archive, baseline_members)
            intended = _read_snapshot(archive, intended_members)
    except (zipfile.BadZipFile, NotImplementedError, UnicodeError, EOFError, struct.error):
        raise FavoritesUsbTransferError("Favorites transfer ZIP is malformed.") from None

    if (
        favorites_storage_snapshot_sha256(baseline) != manifest.baseline_sha256
        or favorites_storage_snapshot_sha256(intended) != manifest.intended_sha256
    ):
        raise FavoritesUsbTransferError("Favorites transfer snapshot digest does not match.")
    return manifest, baseline, intended


def _preview_rename(
    current: FavoritesStorageSnapshot,
    intended: FavoritesStorageSnapshot,
) -> tuple[str, int, str, str, FavoritesWritePlan]:
    if current.catalog_bytes != intended.catalog_bytes or tuple(
        doc.filename for doc in current.documents
    ) != tuple(doc.filename for doc in intended.documents):
        raise FavoritesUsbTransferError(
            "A Favorites transfer must preserve the catalog and document order."
        )
    plan = plan_favorites_write(current, intended)
    if plan.is_blocked or not plan.baseline_validation.is_valid:
        raise FavoritesUsbTransferError("Favorites transfer is blocked by the exact write review.")
    changes = [
        item
        for item in plan.comparison.items
        if isinstance(item, FavoritesComparisonSource) and item.changed
    ]
    if len(changes) != 1:
        raise FavoritesUsbTransferError(
            "A Favorites transfer must change exactly one HPD document."
        )
    source = changes[0]
    if len(source.record_changes) != 1:
        raise FavoritesUsbTransferError("A Favorites transfer must change exactly one HPD record.")
    change = source.record_changes[0]
    index = change.baseline_source_index
    old, new = change.baseline_record, change.candidate_record
    if (
        index is None
        or change.candidate_source_index != index
        or old is None
        or new is None
        or source.baseline_document is None
        or source.candidate_document is None
        or source.baseline_document.source.records.count(old) != 1
        or source.candidate_document.source.records.count(new) != 1
    ):
        raise FavoritesUsbTransferError("Favorites transfer has an ambiguous record position.")
    if (
        old.command != "C-Freq"
        or new.command != "C-Freq"
        or old.fields[:2] != ("", "")
        or favorites_channel_value(old) is None
        or len(new.fields) < 3
        or old.fields[2] == new.fields[2]
        or not old.fields[2].isprintable()
    ):
        raise FavoritesUsbTransferError(
            "A Favorites transfer must rename one supported conventional channel."
        )
    target = select_favorites_record_target(
        current,
        index,
        document_index=source.baseline_document.document_index,
    )
    if rename_favorites_record(current, target, new.fields[2]) != intended:
        raise FavoritesUsbTransferError(
            "A Favorites transfer must preserve every byte outside the Name Tag."
        )
    return source.baseline_document.filename, index, old.fields[2], new.fields[2], plan


def _decode_sds100_transfer(
    data: bytes,
    compatibility: FavoritesProfileCompatibility,
) -> tuple[_Manifest, FavoritesStorageSnapshot, FavoritesStorageSnapshot]:
    if type(data) is not bytes:
        raise TypeError("Favorites transfer requires archive bytes.")
    if compatibility is not FavoritesProfileCompatibility.SDS100:
        raise FavoritesUsbTransferError(
            "Favorites transfer preview requires explicit SDS100 compatibility."
        )
    return _decode_transfer(data)


def _describe_transfer(
    data: bytes,
    manifest: _Manifest,
    baseline: FavoritesStorageSnapshot,
    intended: FavoritesStorageSnapshot,
) -> tuple[FavoritesUsbTransferPreview, FavoritesWritePlan]:
    try:
        filename, source_index, previous_name, intended_name, plan = _preview_rename(
            baseline, intended,
        )
    except FavoritesUsbTransferError:
        raise
    except ValueError:
        raise FavoritesUsbTransferError(
            "Favorites transfer source records fail exact rename review."
        ) from None
    preview = FavoritesUsbTransferPreview(
        manifest.profile_id,
        manifest.baseline_revision,
        manifest.intended_revision,
        hashlib.sha256(data).hexdigest(),
        filename,
        source_index,
        previous_name,
        intended_name,
    )
    return preview, plan


def preview_favorites_usb_transfer(
    data: bytes,
    current: FavoritesStorageSnapshot,
    *,
    compatibility: FavoritesProfileCompatibility,
) -> FavoritesUsbTransferPreview:
    """Preview a transfer against supplied bytes, without finding or accessing devices."""

    if type(data) is not bytes or not isinstance(current, FavoritesStorageSnapshot):
        raise TypeError("Favorites transfer preview requires archive bytes and a current snapshot.")
    manifest, baseline, intended = _decode_sds100_transfer(data, compatibility)
    if baseline != current:
        raise FavoritesUsbTransferError(
            "Current Favorites do not exactly match the transfer baseline."
        )
    preview, _ = _describe_transfer(data, manifest, baseline, intended)
    return preview


def review_favorites_usb_transfer(
    data: bytes,
    path: Path,
    *,
    compatibility: FavoritesProfileCompatibility,
    mountinfo_path: Path = DEFAULT_LINUX_MOUNTINFO_PATH,
    sys_dev_block_directory: Path = DEFAULT_LINUX_SYS_DEV_BLOCK_DIRECTORY,
) -> tuple[FavoritesUsbTransferPreview, FavoritesUsbWritePreflight]:
    """Match a reviewed transfer to an explicitly selected mounted USB target."""

    from .favorites_write_usb import preflight_favorites_usb_write

    manifest, baseline, intended = _decode_sds100_transfer(data, compatibility)
    preview, plan = _describe_transfer(data, manifest, baseline, intended)
    preflight = preflight_favorites_usb_write(
        plan, path, mountinfo_path, sys_dev_block_directory=sys_dev_block_directory,
    )
    return preview, preflight


def _saved_snapshot_members(
    saved: FavoritesProfileRevision,
) -> tuple[tuple[str, bytes], ...]:
    snapshot = saved.snapshot
    count = len(snapshot.documents)
    size = len(snapshot.catalog_bytes) + sum(
        len(document.content) for document in snapshot.documents
    )
    _check_snapshot_size(count + 1, size)
    members = ((_CATALOG, snapshot.catalog_bytes),) + tuple(
        (document.filename, document.content) for document in snapshot.documents
    )
    _check_snapshot_names(name for name, _ in members)
    if (
        saved.summary.document_count != count
        or saved.summary.snapshot_bytes != size
        or saved.summary.snapshot_sha256 != _profile_snapshot_digest(snapshot)
    ):
        raise FavoritesUsbTransferError("Saved Favorites revision does not match its snapshot.")
    return members


def _write_transfer_member(archive: zipfile.ZipFile, name: str, content: bytes) -> None:
    member = zipfile.ZipInfo(name, date_time=_ZIP_TIMESTAMP)
    member.create_system = 3
    member.create_version = member.extract_version = 20
    member.external_attr = (stat.S_IFREG | 0o600) << 16
    archive.writestr(member, content, compress_type=zipfile.ZIP_STORED)


def build_favorites_usb_transfer(
    baseline: FavoritesProfileRevision,
    intended: FavoritesProfileRevision,
) -> bytes:
    """Build a deterministic inert archive from two supplied saved revisions."""

    if not isinstance(baseline, FavoritesProfileRevision) or not isinstance(
        intended, FavoritesProfileRevision
    ):
        raise TypeError("Favorites transfer requires two saved profile revisions.")
    older, newer = baseline.summary, intended.summary
    if (
        older.compatibility is not FavoritesProfileCompatibility.SDS100
        or newer.compatibility is not FavoritesProfileCompatibility.SDS100
    ):
        raise FavoritesUsbTransferError("Both Favorites revisions must be saved for SDS100.")
    if (
        type(older.profile_id) is not str
        or not _PROFILE_ID.fullmatch(older.profile_id)
        or newer.profile_id != older.profile_id
        or not _adjacent_revisions(older.revision, newer.revision)
    ):
        raise FavoritesUsbTransferError("Choose adjacent revisions of the same Favorites profile.")

    baseline_members = _saved_snapshot_members(baseline)
    intended_members = _saved_snapshot_members(intended)
    manifest = _manifest_json(
        {
            "format": _FORMAT,
            "version": 1,
            "compatibility": FavoritesProfileCompatibility.SDS100.value,
            "profile_id": older.profile_id,
            "baseline_revision": older.revision,
            "intended_revision": newer.revision,
            "baseline_sha256": favorites_storage_snapshot_sha256(baseline.snapshot),
            "intended_sha256": favorites_storage_snapshot_sha256(intended.snapshot),
        }
    )
    output = io.BytesIO()
    with zipfile.ZipFile(output, mode="w", allowZip64=False) as archive:
        _write_transfer_member(archive, _MANIFEST, manifest)
        for group, members in (("baseline", baseline_members), ("intended", intended_members)):
            for name, content in members:
                _write_transfer_member(archive, f"{group}/{name}", content)

    data = output.getvalue()
    preview_favorites_usb_transfer(data, baseline.snapshot, compatibility=older.compatibility)
    return data
