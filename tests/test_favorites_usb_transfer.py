from __future__ import annotations

import hashlib
import io
import json
import stat
import struct
import warnings
import zipfile
from dataclasses import replace
from pathlib import Path

import pytest

from sds200 import favorites_usb_transfer
from sds200.favorites_profile_store import (
    FavoritesProfileCompatibility,
    FavoritesProfileRevision,
    FavoritesProfileStore,
)
from sds200.favorites_storage import FavoritesStorageDocument, FavoritesStorageSnapshot
from sds200.favorites_storage_evidence import favorites_storage_snapshot_sha256
from sds200.favorites_usb_transfer import (
    FavoritesUsbTransferError,
    FavoritesUsbTransferPreview,
    build_favorites_usb_transfer,
    preview_favorites_usb_transfer,
)

_FIXTURES = Path(__file__).parent / "fixtures" / "favorites"
_PROFILE_ID = "synthetic-profile-revision-01"
_CATALOG = "f_list.cfg"
_HPD = "f_000001.hpd"
_SDS100 = FavoritesProfileCompatibility.SDS100


@pytest.fixture
def baseline() -> FavoritesStorageSnapshot:
    return FavoritesStorageSnapshot(
        (_FIXTURES / "synthetic-f_list.cfg").read_bytes(),
        (FavoritesStorageDocument(_HPD, (_FIXTURES / "synthetic-favorites.hpd").read_bytes()),),
    )


def _replace_hpd(
    snapshot: FavoritesStorageSnapshot,
    old: bytes,
    new: bytes,
) -> FavoritesStorageSnapshot:
    first, *rest = snapshot.documents
    assert old in first.content
    return replace(
        snapshot,
        documents=(replace(first, content=first.content.replace(old, new, 1)), *rest),
    )


def _renamed(snapshot: FavoritesStorageSnapshot) -> FavoritesStorageSnapshot:
    return _replace_hpd(snapshot, b"Synthetic Channel", b"Renamed Dispatch")


def _manifest(
    baseline: FavoritesStorageSnapshot,
    intended: FavoritesStorageSnapshot,
    **changes: object,
) -> bytes:
    values = {
        "format": "sdsctl.favorites-usb-transfer",
        "version": 1,
        "profile_id": _PROFILE_ID,
        "compatibility": "sds100",
        "baseline_revision": 4,
        "intended_revision": 5,
        "baseline_sha256": favorites_storage_snapshot_sha256(baseline),
        "intended_sha256": favorites_storage_snapshot_sha256(intended),
        **changes,
    }
    return (json.dumps(values, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")


def _members(
    baseline: FavoritesStorageSnapshot,
    intended: FavoritesStorageSnapshot,
    *,
    manifest: bytes | None = None,
) -> list[tuple[str | zipfile.ZipInfo, bytes]]:
    entries: list[tuple[str | zipfile.ZipInfo, bytes]] = [
        ("manifest.json", _manifest(baseline, intended) if manifest is None else manifest),
    ]
    for group, snapshot in (("baseline", baseline), ("intended", intended)):
        entries.append((f"{group}/{_CATALOG}", snapshot.catalog_bytes))
        entries.extend((f"{group}/{doc.filename}", doc.content) for doc in snapshot.documents)
    return entries


def _archive(
    entries: list[tuple[str | zipfile.ZipInfo, bytes]],
    *,
    compression: int = zipfile.ZIP_STORED,
) -> bytes:
    file = io.BytesIO()
    with zipfile.ZipFile(file, mode="w", compression=compression, allowZip64=False) as archive:
        for name, content in entries:
            archive.writestr(name, content)
    return file.getvalue()


def test_transfer_previews_the_exact_local_rename(
    baseline: FavoritesStorageSnapshot,
) -> None:
    # Unrecognized data survives alongside the recognized channel and its CRLF.
    doc = baseline.documents[0]
    baseline = replace(
        baseline,
        documents=(replace(doc, content=doc.content + b"FutureField\tPreserved\r\n"),),
    )
    intended = _renamed(baseline)
    archive = _archive(_members(baseline, intended))

    result = preview_favorites_usb_transfer(archive, baseline, compatibility=_SDS100)

    assert result == FavoritesUsbTransferPreview(
        _PROFILE_ID,
        4,
        5,
        hashlib.sha256(archive).hexdigest(),
        _HPD,
        5,
        "Synthetic Channel",
        "Renamed Dispatch",
    )
    assert b"Synthetic Channel\t" in baseline.documents[0].content
    assert intended.documents[0].content.replace(b"Renamed Dispatch", b"Synthetic Channel", 1) == (
        baseline.documents[0].content
    )
    assert intended.documents[0].content.endswith(b"FutureField\tPreserved\r\n")


@pytest.mark.parametrize("changed", ["catalog", "channel", "name", "extra-document"])
def test_transfer_rejects_any_drift_from_the_current_exact_snapshot(
    baseline: FavoritesStorageSnapshot,
    changed: str,
) -> None:
    intended = _renamed(baseline)
    if changed == "catalog":
        current = replace(baseline, catalog_bytes=baseline.catalog_bytes + b"\r\n")
    elif changed == "extra-document":
        current = replace(
            baseline,
            documents=(*baseline.documents, FavoritesStorageDocument("other.hpd", b"")),
        )
    elif changed == "channel":
        current = _replace_hpd(baseline, b"155000000", b"155001000")
    else:
        current = intended
    with pytest.raises(FavoritesUsbTransferError, match="exactly match the transfer baseline"):
        preview_favorites_usb_transfer(
            _archive(_members(baseline, intended)), current, compatibility=_SDS100
        )


@pytest.mark.parametrize(
    ("old", "new", "detail"),
    [
        (b"155000000", b"155001000", "preserve every byte"),
        (b"Off\t155000000", b"On\t155000000", "preserve every byte"),
        (b"Synthetic Department", b"Renamed Department", "exactly one HPD record"),
    ],
)
def test_transfer_rejects_an_extra_change_beside_the_rename(
    baseline: FavoritesStorageSnapshot,
    old: bytes,
    new: bytes,
    detail: str,
) -> None:
    intended = _replace_hpd(_renamed(baseline), old, new)
    with pytest.raises(FavoritesUsbTransferError, match=detail):
        preview_favorites_usb_transfer(
            _archive(_members(baseline, intended)), baseline, compatibility=_SDS100
        )


def test_transfer_rejects_a_rename_with_a_different_line_ending(
    baseline: FavoritesStorageSnapshot,
) -> None:
    intended = _renamed(baseline)
    channel = intended.documents[0].content.split(b"\r\n")[5]
    intended = _replace_hpd(intended, channel + b"\r\n", channel + b"\n")
    with pytest.raises(FavoritesUsbTransferError, match="preserve every byte"):
        preview_favorites_usb_transfer(
            _archive(_members(baseline, intended)), baseline, compatibility=_SDS100
        )


def test_transfer_rejects_a_noop_or_changed_catalog(baseline: FavoritesStorageSnapshot) -> None:
    changed_catalog = replace(
        _renamed(baseline),
        catalog_bytes=baseline.catalog_bytes.replace(b"Synthetic Favorites", b"Other Favorites", 1),
    )
    for intended, expected in (
        (baseline, "exactly one HPD document"),
        (changed_catalog, "preserve the catalog"),
    ):
        with pytest.raises(FavoritesUsbTransferError, match=expected):
            preview_favorites_usb_transfer(
                _archive(_members(baseline, intended)),
                baseline,
                compatibility=_SDS100,
            )


def test_transfer_rejects_an_ambiguous_catalog(baseline: FavoritesStorageSnapshot) -> None:
    row = next(
        line
        for line in baseline.catalog_bytes.splitlines(keepends=True)
        if line.startswith(b"F-List\t")
    )
    baseline = replace(baseline, catalog_bytes=baseline.catalog_bytes + row)
    with pytest.raises(FavoritesUsbTransferError, match="blocked by the exact write review"):
        preview_favorites_usb_transfer(
            _archive(_members(baseline, _renamed(baseline))),
            baseline,
            compatibility=_SDS100,
        )


def test_transfer_rejects_reordered_documents(baseline: FavoritesStorageSnapshot) -> None:
    baseline = replace(
        baseline,
        documents=(*baseline.documents, FavoritesStorageDocument("other.hpd", b"")),
    )
    intended = _renamed(baseline)
    intended = replace(intended, documents=tuple(reversed(intended.documents)))
    with pytest.raises(FavoritesUsbTransferError, match="preserve the catalog and document order"):
        preview_favorites_usb_transfer(
            _archive(_members(baseline, intended)),
            baseline,
            compatibility=_SDS100,
        )


@pytest.mark.parametrize(
    ("old", "new"),
    [(b"Synthetic Department", b"New Department"), (b"Synthetic Dispatch", b"New Talkgroup")],
)
def test_transfer_rejects_other_record_kinds(
    baseline: FavoritesStorageSnapshot,
    old: bytes,
    new: bytes,
) -> None:
    intended = _replace_hpd(baseline, old, new)
    with pytest.raises(FavoritesUsbTransferError, match="supported conventional channel"):
        preview_favorites_usb_transfer(
            _archive(_members(baseline, intended)), baseline, compatibility=_SDS100
        )


def test_transfer_rejects_a_duplicate_exact_channel(
    baseline: FavoritesStorageSnapshot,
) -> None:
    channel = baseline.documents[0].content.split(b"\r\n")[5]
    baseline = _replace_hpd(baseline, channel + b"\r\n", (channel + b"\r\n") * 2)
    intended = _renamed(baseline)
    with pytest.raises(FavoritesUsbTransferError, match="ambiguous record position"):
        preview_favorites_usb_transfer(
            _archive(_members(baseline, intended)), baseline, compatibility=_SDS100
        )


@pytest.mark.parametrize(
    "model", (FavoritesProfileCompatibility.SHARED, FavoritesProfileCompatibility.SDS200)
)
def test_transfer_requires_an_explicit_sds100_comparison(
    baseline: FavoritesStorageSnapshot,
    model: FavoritesProfileCompatibility,
) -> None:
    with pytest.raises(FavoritesUsbTransferError, match="explicit SDS100"):
        preview_favorites_usb_transfer(
            _archive(_members(baseline, _renamed(baseline))), baseline, compatibility=model
        )


@pytest.mark.parametrize(
    "invalid",
    [
        {"version": 2},
        {"version": True},
        {"format": "other-transfer"},
        {"intended_revision": 6},
        {"baseline_revision": -1},
        {"compatibility": "shared"},
        {"profile_id": "../../elsewhere"},
        {"mount_directory": "/invalid"},
        {"baseline_sha256": "A" * 64},
    ],
)
def test_transfer_rejects_metadata_outside_the_exact_schema(
    baseline: FavoritesStorageSnapshot,
    invalid: dict[str, object],
) -> None:
    intended = _renamed(baseline)
    archive = _archive(
        _members(baseline, intended, manifest=_manifest(baseline, intended, **invalid))
    )
    with pytest.raises(FavoritesUsbTransferError, match="manifest is invalid"):
        preview_favorites_usb_transfer(archive, baseline, compatibility=_SDS100)


def test_transfer_rejects_duplicate_manifest_fields(baseline: FavoritesStorageSnapshot) -> None:
    intended = _renamed(baseline)
    manifest = _manifest(baseline, intended).replace(b'"version":1', b'"version":1,"version":1')
    with pytest.raises(FavoritesUsbTransferError, match="manifest is invalid"):
        preview_favorites_usb_transfer(
            _archive(_members(baseline, intended, manifest=manifest)),
            baseline,
            compatibility=_SDS100,
        )


def test_transfer_checks_both_snapshot_digests(baseline: FavoritesStorageSnapshot) -> None:
    intended = _renamed(baseline)
    for field in ("baseline_sha256", "intended_sha256"):
        manifest = _manifest(baseline, intended, **{field: "0" * 64})
        with pytest.raises(FavoritesUsbTransferError, match="digest does not match"):
            preview_favorites_usb_transfer(
                _archive(_members(baseline, intended, manifest=manifest)),
                baseline,
                compatibility=_SDS100,
            )


@pytest.mark.parametrize(
    "name",
    [
        "baseline/../evil.hpd",
        "intended/CON.hpd",
        "intended/a\\b.hpd",
        "intended/a\u202eb.hpd",
        "intended/" + "x" * 252 + ".hpd",
        "new/file.hpd",
        "baseline/second.cfg",
    ],
)
def test_transfer_rejects_unsafe_or_unexpected_archive_names(
    baseline: FavoritesStorageSnapshot,
    name: str,
) -> None:
    entries = _members(baseline, _renamed(baseline)) + [(name, b"")]
    with pytest.raises(
        FavoritesUsbTransferError, match="invalid or duplicate filename|unexpected member"
    ):
        preview_favorites_usb_transfer(_archive(entries), baseline, compatibility=_SDS100)


@pytest.mark.parametrize(
    "names",
    [
        (_HPD, _HPD.upper().replace(".HPD", ".hpd")),
        ("\u00e9.hpd", "e\u0301.hpd"),
        (_HPD, _HPD),
    ],
)
def test_transfer_rejects_duplicate_and_canonically_colliding_names(
    baseline: FavoritesStorageSnapshot,
    names: tuple[str, str],
) -> None:
    entries = _members(baseline, _renamed(baseline))
    entries[2] = (f"baseline/{names[0]}", baseline.documents[0].content)
    entries.append((f"baseline/{names[1]}", b""))
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", "Duplicate name:", UserWarning)
        archive = _archive(entries)
    with pytest.raises(FavoritesUsbTransferError, match="invalid or duplicate filename"):
        preview_favorites_usb_transfer(archive, baseline, compatibility=_SDS100)


def test_transfer_rejects_zip_symlinks_and_compression(
    baseline: FavoritesStorageSnapshot,
) -> None:
    entries = _members(baseline, _renamed(baseline))
    symlink = zipfile.ZipInfo("baseline/link.hpd")
    symlink.create_system = 3
    symlink.external_attr = (stat.S_IFLNK | 0o777) << 16
    archives = (
        _archive(entries + [(symlink, b"./f_000001.hpd")]),
        _archive(entries, compression=zipfile.ZIP_DEFLATED),
    )
    for archive in archives:
        with pytest.raises(FavoritesUsbTransferError, match="unsupported ZIP member"):
            preview_favorites_usb_transfer(archive, baseline, compatibility=_SDS100)


def test_transfer_bounds_the_zip_directory_before_opening(
    baseline: FavoritesStorageSnapshot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    archive = bytearray(_archive(_members(baseline, _renamed(baseline))))
    struct.pack_into("<HH", archive, len(archive) - 14, 600, 600)

    def fail_to_open(data: io.BytesIO) -> None:
        pytest.fail("oversized ZIP directory must be rejected before ZipFile runs")

    monkeypatch.setattr(zipfile, "ZipFile", fail_to_open)
    with pytest.raises(FavoritesUsbTransferError, match="unsupported ZIP directory"):
        preview_favorites_usb_transfer(bytes(archive), baseline, compatibility=_SDS100)


def test_transfer_rejects_bounds_excess_before_parsing(
    baseline: FavoritesStorageSnapshot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    intended = _renamed(baseline)
    archive = _archive(_members(baseline, intended))
    monkeypatch.setattr(favorites_usb_transfer, "FAVORITES_PROFILE_DEFAULT_MAX_SNAPSHOT_BYTES", 64)
    with pytest.raises(FavoritesUsbTransferError, match="snapshot exceeds its limits"):
        preview_favorites_usb_transfer(archive, baseline, compatibility=_SDS100)
    monkeypatch.setattr(
        favorites_usb_transfer, "FAVORITES_PROFILE_DEFAULT_MAX_SNAPSHOT_BYTES", 16 * 1024 * 1024
    )
    monkeypatch.setattr(favorites_usb_transfer, "_MAX_RECORDS", 5)
    with pytest.raises(FavoritesUsbTransferError, match="snapshot exceeds its review limits"):
        preview_favorites_usb_transfer(archive, baseline, compatibility=_SDS100)


def test_transfer_rejects_corrupt_payload_and_trailing_data(
    baseline: FavoritesStorageSnapshot,
) -> None:
    archive = _archive(_members(baseline, _renamed(baseline)))
    with pytest.raises(FavoritesUsbTransferError, match="ZIP is malformed"):
        preview_favorites_usb_transfer(
            archive.replace(b"Renamed Dispatch", b"Changed Dispatch", 1),
            baseline,
            compatibility=_SDS100,
        )
    with pytest.raises(FavoritesUsbTransferError, match="unsupported ZIP directory"):
        preview_favorites_usb_transfer(archive + b"trailing", baseline, compatibility=_SDS100)


def _save_pair(
    path: Path,
    baseline: FavoritesStorageSnapshot,
    intended: FavoritesStorageSnapshot,
) -> tuple[FavoritesProfileRevision, FavoritesProfileRevision]:
    with FavoritesProfileStore(path, token_factory=lambda: _PROFILE_ID) as store:
        profile = store.create_profile("Synthetic Profile", _SDS100, baseline)
        profile_id = profile.summary.profile_id
        store.save_revision(profile_id, expected_revision=1, snapshot=intended)
        return (
            store.get_profile(profile_id, revision=1),
            store.get_profile(profile_id, revision=2),
        )


@pytest.fixture
def saved_pair(
    tmp_path: Path,
    baseline: FavoritesStorageSnapshot,
) -> tuple[FavoritesProfileRevision, FavoritesProfileRevision]:
    return _save_pair(tmp_path / "profiles", baseline, _renamed(baseline))


def test_builder_round_trips_stored_pair_and_is_deterministic(
    saved_pair: tuple[FavoritesProfileRevision, FavoritesProfileRevision],
) -> None:
    baseline, intended = saved_pair
    data = build_favorites_usb_transfer(baseline, intended)
    different_metadata = replace(
        intended,
        summary=replace(intended.summary, name="Another display name", updated_at_ns=200),
    )

    assert data == build_favorites_usb_transfer(baseline, intended)
    assert data == build_favorites_usb_transfer(baseline, different_metadata)
    assert preview_favorites_usb_transfer(data, baseline.snapshot, compatibility=_SDS100) == (
        FavoritesUsbTransferPreview(
            _PROFILE_ID,
            1,
            2,
            hashlib.sha256(data).hexdigest(),
            _HPD,
            5,
            "Synthetic Channel",
            "Renamed Dispatch",
        )
    )
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        expected = _members(
            baseline.snapshot,
            intended.snapshot,
            manifest=_manifest(
                baseline.snapshot,
                intended.snapshot,
                baseline_revision=1,
                intended_revision=2,
            ),
        )
        assert archive.comment == b""
        assert archive.namelist() == [name for name, _ in expected]
        for info, (_, content) in zip(archive.infolist(), expected, strict=True):
            assert archive.read(info) == content
            assert info.date_time == (1980, 1, 1, 0, 0, 0)
            assert info.create_system == 3
            assert info.create_version == info.extract_version == 20
            assert (info.external_attr >> 16) == stat.S_IFREG | 0o600
            assert info.compress_type == zipfile.ZIP_STORED
            assert info.comment == info.extra == b""


@pytest.mark.parametrize(
    ("side", "compatibility"),
    [(0, FavoritesProfileCompatibility.SHARED), (1, FavoritesProfileCompatibility.SDS200)],
)
def test_builder_rejects_non_sds100_saved_revisions(
    saved_pair: tuple[FavoritesProfileRevision, FavoritesProfileRevision],
    side: int,
    compatibility: FavoritesProfileCompatibility,
) -> None:
    revisions = list(saved_pair)
    saved = revisions[side]
    revisions[side] = replace(saved, summary=replace(saved.summary, compatibility=compatibility))

    with pytest.raises(FavoritesUsbTransferError, match="Both Favorites revisions.*SDS100"):
        build_favorites_usb_transfer(revisions[0], revisions[1])


@pytest.mark.parametrize(
    "override",
    [
        {"profile_id": "separate-synthetic-profile"},
        {"revision": 1},
        {"revision": 3},
        {"revision": True},
    ],
)
def test_builder_rejects_different_profiles_or_nonadjacent_revisions(
    saved_pair: tuple[FavoritesProfileRevision, FavoritesProfileRevision],
    override: dict[str, str | int],
) -> None:
    baseline, intended = saved_pair
    intended = replace(intended, summary=replace(intended.summary, **override))  # type: ignore[arg-type]

    with pytest.raises(FavoritesUsbTransferError, match="adjacent revisions of the same Favorites"):
        build_favorites_usb_transfer(baseline, intended)


@pytest.mark.parametrize(
    "metadata",
    [
        {"snapshot_sha256": "0" * 64},
        {"document_count": 2},
        {"snapshot_bytes": 1},
    ],
)
def test_builder_rejects_mismatched_saved_summary(
    saved_pair: tuple[FavoritesProfileRevision, FavoritesProfileRevision],
    metadata: dict[str, str | int],
) -> None:
    baseline, intended = saved_pair
    intended = replace(intended, summary=replace(intended.summary, **metadata))  # type: ignore[arg-type]

    with pytest.raises(FavoritesUsbTransferError, match="does not match its snapshot"):
        build_favorites_usb_transfer(baseline, intended)


def test_builder_rejects_size_before_zip_creation(
    saved_pair: tuple[FavoritesProfileRevision, FavoritesProfileRevision],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_to_open(*args: object, **kwargs: object) -> None:
        pytest.fail("oversized snapshot must be rejected before creating an archive")

    monkeypatch.setattr(favorites_usb_transfer, "FAVORITES_PROFILE_DEFAULT_MAX_SNAPSHOT_BYTES", 1)
    monkeypatch.setattr(zipfile, "ZipFile", fail_to_open)
    with pytest.raises(FavoritesUsbTransferError, match="snapshot exceeds its limits"):
        build_favorites_usb_transfer(*saved_pair)


def test_builder_rejects_unsafe_snapshot_names(
    tmp_path: Path,
    baseline: FavoritesStorageSnapshot,
) -> None:
    baseline = replace(
        baseline,
        documents=(*baseline.documents, FavoritesStorageDocument("CON.hpd", b"")),
    )
    pair = _save_pair(tmp_path / "profiles", baseline, _renamed(baseline))
    with pytest.raises(FavoritesUsbTransferError, match="invalid or duplicate filename"):
        build_favorites_usb_transfer(*pair)


def test_builder_will_not_produce_a_transfer_outside_the_exact_rename_contract(
    tmp_path: Path,
    baseline: FavoritesStorageSnapshot,
) -> None:
    intended = _replace_hpd(_renamed(baseline), b"155000000", b"155001000")
    pair = _save_pair(tmp_path / "profiles", baseline, intended)
    with pytest.raises(FavoritesUsbTransferError, match="preserve every byte"):
        build_favorites_usb_transfer(*pair)
