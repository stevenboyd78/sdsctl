from __future__ import annotations

from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from sds200 import (
    FavoritesRecordEditError,
    FavoritesRecordSourceKind,
    FavoritesRecordTarget,
    FavoritesSourceRecord,
    FavoritesStorageDocument,
    FavoritesStorageSnapshot,
    create_favorites_record_after,
    delete_favorites_record,
    plan_favorites_write,
    rename_favorites_record,
    select_favorites_record_target,
)
from sds200.favorites_editing import (
    favorites_channel_alert_color,
    favorites_channel_alert_pattern,
    favorites_channel_alert_tone,
    favorites_channel_alert_volume,
    favorites_channel_attenuation,
    favorites_channel_avoid,
    favorites_channel_delay,
    favorites_channel_modulation,
    favorites_channel_number_tag,
    favorites_channel_priority,
    favorites_channel_service_type,
    favorites_channel_volume_offset,
    replace_favorites_channel_alert_color,
    replace_favorites_channel_alert_pattern,
    replace_favorites_channel_alert_tone,
    replace_favorites_channel_alert_volume,
    replace_favorites_channel_attenuation,
    replace_favorites_channel_avoid,
    replace_favorites_channel_delay,
    replace_favorites_channel_modulation,
    replace_favorites_channel_number_tag,
    replace_favorites_channel_priority,
    replace_favorites_channel_service_type,
    replace_favorites_channel_volume_offset,
)

_FIXTURE_ROOT = Path(__file__).parent / "fixtures" / "favorites"
_CATALOG = (_FIXTURE_ROOT / "synthetic-f_list.cfg").read_bytes()
_HPD = (_FIXTURE_ROOT / "synthetic-favorites.hpd").read_bytes()


def _snapshot(
    *,
    catalog: bytes = _CATALOG,
    documents: tuple[tuple[str, bytes], ...] = (
        (
            "f_000001.hpd",
            _HPD,
        ),
    ),
) -> FavoritesStorageSnapshot:
    return FavoritesStorageSnapshot(
        catalog_bytes=catalog,
        documents=tuple(
            FavoritesStorageDocument(
                filename=filename,
                content=content,
            )
            for filename, content in documents
        ),
    )


def _f_list(
    name: str,
    filename: str,
    *,
    trailing_extension: bool = False,
) -> bytes:
    fields = [
        name,
        filename,
        *("Off" for _ in range(114)),
    ]

    if trailing_extension:
        fields.append("")

    return (
        "F-List\t"
        + "\t".join(fields)
        + "\r\n"
    ).encode("ascii")


def _minimal_hpd(
    *records: bytes,
) -> bytes:
    return b"".join(
        (
            b"TargetModel\tBCDx36HP\r\n",
            b"FormatVersion\t1.00\r\n",
            *records,
        )
    )


def test_record_source_kind_values_are_stable() -> None:
    assert tuple(
        item.value
        for item in FavoritesRecordSourceKind
    ) == (
        "catalog",
        "hpd",
    )


def test_select_catalog_target_retains_exact_record() -> None:
    snapshot = _snapshot()

    target = select_favorites_record_target(
        snapshot,
        2,
    )

    assert target.source_kind is FavoritesRecordSourceKind.CATALOG
    assert target.source_index == 2
    assert target.document_index is None
    assert target.filename is None
    assert target.record.raw_bytes == (
        snapshot.catalog_bytes.splitlines(
            keepends=True
        )[2]
    )


def test_select_hpd_target_retains_exact_document_provenance() -> None:
    snapshot = _snapshot()

    target = select_favorites_record_target(
        snapshot,
        5,
        document_index=0,
    )

    assert target.source_kind is FavoritesRecordSourceKind.HPD
    assert target.document_index == 0
    assert target.filename == "f_000001.hpd"
    assert target.source_index == 5
    assert target.record.command == "C-Freq"


def test_record_target_is_frozen_and_slot_backed() -> None:
    target = select_favorites_record_target(
        _snapshot(),
        2,
    )

    assert target.__dataclass_params__.frozen is True
    assert not hasattr(target, "__dict__")

    with pytest.raises(FrozenInstanceError):
        target.source_index = 8  # type: ignore[misc]


@pytest.mark.parametrize(
    ("source_index", "document_index", "match"),
    (
        (-1, None, "source index"),
        (True, None, "source index"),
        (0, -1, "document index"),
        (0, True, "document index"),
    ),
)
def test_selection_rejects_invalid_indexes(
    source_index: int,
    document_index: int | None,
    match: str,
) -> None:
    with pytest.raises(
        ValueError,
        match=match,
    ):
        select_favorites_record_target(
            _snapshot(),
            source_index,
            document_index=document_index,
        )


def test_selection_rejects_missing_catalog_mapping() -> None:
    snapshot = _snapshot(
        catalog=(
            b"TargetModel\tBCDx36HP\r\n"
            b"FormatVersion\t1.00\r\n"
            + _f_list(
                "Missing",
                "missing.hpd",
            )
        ),
        documents=(),
    )

    with pytest.raises(
        FavoritesRecordEditError,
        match="mapped HPD document is missing",
    ):
        select_favorites_record_target(
            snapshot,
            2,
        )


def test_selection_rejects_orphan_hpd_document() -> None:
    snapshot = _snapshot(
        catalog=(
            b"TargetModel\tBCDx36HP\r\n"
            b"FormatVersion\t1.00\r\n"
        ),
        documents=(
            (
                "orphan.hpd",
                _minimal_hpd(
                    b"Future\tvalue\r\n"
                ),
            ),
        ),
    )

    with pytest.raises(
        FavoritesRecordEditError,
        match="not bound to a catalog entry",
    ):
        select_favorites_record_target(
            snapshot,
            2,
            document_index=0,
        )


def test_selection_rejects_duplicate_hpd_documents() -> None:
    catalog = (
        b"TargetModel\tBCDx36HP\r\n"
        b"FormatVersion\t1.00\r\n"
        + _f_list(
            "Duplicate",
            "dup.hpd",
        )
    )
    content = _minimal_hpd()

    snapshot = _snapshot(
        catalog=catalog,
        documents=(
            ("dup.hpd", content),
            ("dup.hpd", content),
        ),
    )

    with pytest.raises(
        FavoritesRecordEditError,
        match="duplicate HPD documents",
    ):
        select_favorites_record_target(
            snapshot,
            0,
            document_index=0,
        )


def test_selection_rejects_duplicate_catalog_ownership() -> None:
    catalog = (
        b"TargetModel\tBCDx36HP\r\n"
        b"FormatVersion\t1.00\r\n"
        + _f_list(
            "First",
            "dup.hpd",
        )
        + _f_list(
            "Second",
            "dup.hpd",
        )
    )

    snapshot = _snapshot(
        catalog=catalog,
        documents=(
            (
                "dup.hpd",
                _minimal_hpd(),
            ),
        ),
    )

    with pytest.raises(
        FavoritesRecordEditError,
        match="duplicate catalog",
    ):
        select_favorites_record_target(
            snapshot,
            2,
        )

    with pytest.raises(
        FavoritesRecordEditError,
        match="duplicate catalog",
    ):
        select_favorites_record_target(
            snapshot,
            0,
            document_index=0,
        )


def test_rename_catalog_entry_preserves_trailing_extension() -> None:
    catalog = (
        b"TargetModel\tBCDx36HP\r\n"
        b"FormatVersion\t1.00\r\n"
        + _f_list(
            "Original",
            "one.hpd",
            trailing_extension=True,
        )
    )
    snapshot = _snapshot(
        catalog=catalog,
        documents=(
            (
                "one.hpd",
                _minimal_hpd(),
            ),
        ),
    )
    target = select_favorites_record_target(
        snapshot,
        2,
    )

    assert target.record.field_count == 118
    assert target.record.fields[-1] == ""

    intended = rename_favorites_record(
        snapshot,
        target,
        "Renamed",
    )
    renamed = select_favorites_record_target(
        intended,
        2,
    ).record

    assert renamed.field_count == 118
    assert renamed.fields[0] == "Renamed"
    assert renamed.fields[1:] == target.record.fields[1:]
    assert renamed.line_ending == b"\r\n"


def test_rename_extended_tgid_preserves_unknown_position() -> None:
    snapshot = _snapshot()
    target = select_favorites_record_target(
        snapshot,
        15,
        document_index=0,
    )

    assert target.record.command == "TGID"
    assert target.record.field_count == 18
    assert target.record.fields[3] == "Extension"

    intended = rename_favorites_record(
        snapshot,
        target,
        "Renamed Talkgroup",
    )
    renamed = select_favorites_record_target(
        intended,
        15,
        document_index=0,
    ).record

    assert renamed.field_count == 18
    assert renamed.fields[2] == "Renamed Talkgroup"
    assert renamed.fields[3:] == target.record.fields[3:]
    assert renamed.line_ending == target.record.line_ending


def test_rename_extended_c_freq_preserves_unknown_position() -> None:
    extended = (
        b"C-Freq\t\t\tInput Frequency\tOff\t147740000"
        b"\t147740000\t\t13\tOff\t2\t0\tOff\tAuto"
        b"\tOff\tOn\tOn\tOff\tOff\r\n"
    )
    hpd = _minimal_hpd(
        b"Conventional\t\t\tSystem\r\n",
        b"C-Group\t\t\tDepartment\r\n",
        extended,
    )
    catalog = (
        b"TargetModel\tBCDx36HP\r\n"
        b"FormatVersion\t1.00\r\n"
        + _f_list(
            "Extended",
            "extended.hpd",
        )
    )
    snapshot = _snapshot(
        catalog=catalog,
        documents=(
            ("extended.hpd", hpd),
        ),
    )
    target = select_favorites_record_target(
        snapshot,
        4,
        document_index=0,
    )

    assert target.record.field_count == 19

    intended = rename_favorites_record(
        snapshot,
        target,
        "Renamed Frequency",
    )
    renamed = select_favorites_record_target(
        intended,
        4,
        document_index=0,
    ).record

    assert renamed.field_count == 19
    assert renamed.fields[2] == "Renamed Frequency"
    assert renamed.fields[3:] == target.record.fields[3:]


@pytest.mark.parametrize(
    "name",
    (
        "x" * 65,
        "bad\tname",
        "bad\nname",
        "Café",
    ),
)
def test_rename_rejects_unsupported_name_values(
    name: str,
) -> None:
    snapshot = _snapshot()
    target = select_favorites_record_target(
        snapshot,
        5,
        document_index=0,
    )

    with pytest.raises(
        FavoritesRecordEditError,
        match="printable ASCII",
    ):
        rename_favorites_record(
            snapshot,
            target,
            name,
        )


def test_rename_rejects_record_without_supported_name_field() -> None:
    snapshot = _snapshot()
    target = select_favorites_record_target(
        snapshot,
        9,
        document_index=0,
    )

    assert target.record.command == "T-Freq"

    with pytest.raises(
        FavoritesRecordEditError,
        match="does not have a supported editable name field",
    ):
        rename_favorites_record(
            snapshot,
            target,
            "Name",
        )


def test_target_rejects_stale_exact_record() -> None:
    snapshot = _snapshot()
    target = select_favorites_record_target(
        snapshot,
        5,
        document_index=0,
    )

    changed = _snapshot(
        documents=(
            (
                "f_000001.hpd",
                snapshot.documents[0].content.replace(
                    b"Synthetic Channel",
                    b"Changed Channel",
                    1,
                ),
            ),
        ),
    )

    with pytest.raises(
        FavoritesRecordEditError,
        match="no longer matches the exact source record",
    ):
        rename_favorites_record(
            changed,
            target,
            "Another Name",
        )


def test_target_rejects_document_reordering() -> None:
    first = _minimal_hpd(
        b"Conventional\t\t\tSystem One\r\n"
    )
    second = _minimal_hpd(
        b"Conventional\t\t\tSystem Two\r\n"
    )
    catalog = (
        b"TargetModel\tBCDx36HP\r\n"
        b"FormatVersion\t1.00\r\n"
        + _f_list("One", "one.hpd")
        + _f_list("Two", "two.hpd")
    )
    snapshot = _snapshot(
        catalog=catalog,
        documents=(
            ("one.hpd", first),
            ("two.hpd", second),
        ),
    )
    target = select_favorites_record_target(
        snapshot,
        2,
        document_index=0,
    )
    reordered = _snapshot(
        catalog=catalog,
        documents=(
            ("two.hpd", second),
            ("one.hpd", first),
        ),
    )

    with pytest.raises(
        FavoritesRecordEditError,
        match="exact filename provenance",
    ):
        rename_favorites_record(
            reordered,
            target,
            "Renamed",
        )


def test_unrecognized_saved_avoid_value_remains_opaque() -> None:
    hpd = _HPD.replace(
        b"Synthetic Channel\tOff\t155000000", b"Synthetic Channel\tFutureMode\t155000000", 1,
    )
    original = _snapshot(documents=(("f_000001.hpd", hpd),))
    target = select_favorites_record_target(original, 5, document_index=0)
    assert target.record.field_count == 18
    assert favorites_channel_avoid(target.record) is None
    with pytest.raises(FavoritesRecordEditError, match="supported Avoid setting"):
        replace_favorites_channel_avoid(original, target, "On")
    assert original.documents[0].content == hpd


@pytest.mark.parametrize(("before", "after"), [("Off", "On"), ("On", "Off")])
def test_replace_attenuation_preserves_exact_other_bytes(before: str, after: str) -> None:
    original_field = b"\tNFM\t\t2\tOff\t2\t"
    before_field = f"\tNFM\t\t2\t{before}\t2\t".encode("ascii")
    after_field = f"\tNFM\t\t2\t{after}\t2\t".encode("ascii")
    hpd = _HPD.replace(original_field, before_field, 1)
    original = _snapshot(documents=(("f_000001.hpd", hpd),))
    target = select_favorites_record_target(original, 5, document_index=0)

    assert favorites_channel_attenuation(target.record) == before
    intended, saved_before, saved_after = replace_favorites_channel_attenuation(
        original, target, after,
    )
    assert (saved_before, saved_after) == (before, after)
    assert intended.catalog_bytes == original.catalog_bytes
    assert intended.documents[0].content == _HPD.replace(original_field, after_field, 1)
    assert original.documents[0].content == hpd


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (b"\tNFM\t\t2\tOff\t2\t", b"\tNFM\t\t2\tFutureMode\t2\t"),
        (b"\tNFM\t\t2\tOff\t2\t", b"\tNFM\t\t2\t\t2\t"),
        (b"\tNFM\t\t2\tOff\t2\t", b"\tNFM\t\t2\tOff\tFutureField\t2\t"),
        (b"\tNFM\t\t2\tOff\t2\t", b"\tNFM\t\t2\tOff\t"),
        (b"C-Freq\t\t\t", b"C-Freq\tC-FreqId=1\t\t"),
        (b"C-Freq\t\t\t", b"C-Freq\t\tC-GroupId=1\t"),
    ],
)
def test_unsupported_conventional_attenuation_remains_opaque(old: bytes, new: bytes) -> None:
    hpd = _HPD.replace(old, new, 1)
    original = _snapshot(documents=(("f_000001.hpd", hpd),))
    target = select_favorites_record_target(original, 5, document_index=0)
    assert favorites_channel_attenuation(target.record) is None
    with pytest.raises(FavoritesRecordEditError, match="supported attenuation setting"):
        replace_favorites_channel_attenuation(original, target, "On")
    assert original.documents[0].content == hpd


_DELAY_FIELD = b"\tNFM\t\t2\tOff\t2\t"


def _delay_field(value: str) -> bytes:
    return f"\tNFM\t\t2\tOff\t{value}\t".encode("ascii")


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("2", "-10"), ("-10", "-5"), ("-5", "0"), ("0", "1"), ("1", "3"),
        ("3", "4"), ("4", "5"), ("5", "10"), ("10", "30"), ("30", "2"),
    ],
)
def test_replace_delay_preserves_exact_other_bytes(before: str, after: str) -> None:
    hpd = _HPD.replace(_DELAY_FIELD, _delay_field(before), 1)
    original = _snapshot(documents=(("f_000001.hpd", hpd),))
    target = select_favorites_record_target(original, 5, document_index=0)

    assert favorites_channel_delay(target.record) == before
    intended, saved_before, saved_after = replace_favorites_channel_delay(original, target, after)

    assert (saved_before, saved_after) == (before, after)
    assert intended.catalog_bytes == original.catalog_bytes
    assert intended.documents[0].content == _HPD.replace(_DELAY_FIELD, _delay_field(after), 1)
    assert original.documents[0].content == hpd


@pytest.mark.parametrize("value", ["", "+2", "-0", "02", "2.0", " 2", "2 ", "-2", "6", "Off"])
def test_unrecognized_delay_token_is_opaque_and_cannot_be_written(value: str) -> None:
    hpd = _HPD.replace(_DELAY_FIELD, _delay_field(value), 1)
    original = _snapshot(documents=(("f_000001.hpd", hpd),))
    unsupported = select_favorites_record_target(original, 5, document_index=0)
    assert unsupported.record.field_count == 18
    assert favorites_channel_delay(unsupported.record) is None
    with pytest.raises(FavoritesRecordEditError, match="supported delay setting"):
        replace_favorites_channel_delay(original, unsupported, "0")
    assert original.documents[0].content == hpd

    standard = _snapshot()
    target = select_favorites_record_target(standard, 5, document_index=0)
    with pytest.raises(FavoritesRecordEditError, match="different supported delay"):
        replace_favorites_channel_delay(standard, target, value)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (_DELAY_FIELD, b"\tNFM\t\t2\tOff\t2\tFutureField\t"),
        (_DELAY_FIELD, b"\tNFM\t\t2\tOff\t"),
        (b"C-Freq\t\t\t", b"C-Freq\tC-FreqId=1\t\t"),
        (b"C-Freq\t\t\t", b"C-Freq\t\tC-GroupId=1\t"),
    ],
)
def test_delay_rejects_other_conventional_row_shapes(old: bytes, new: bytes) -> None:
    original = _snapshot(documents=(("f_000001.hpd", _HPD.replace(old, new, 1)),))
    target = select_favorites_record_target(original, 5, document_index=0)
    assert favorites_channel_delay(target.record) is None
    with pytest.raises(FavoritesRecordEditError, match="supported delay setting"):
        replace_favorites_channel_delay(original, target, "-5")


@pytest.mark.parametrize(
    ("index", "old_ending", "new_ending"),
    [
        (5, b"\tOff\tOn\tOff\tOff\r\n", b"\tOff\tOn\tOff\tOn\r\n"),
        (14, b"\tOn\tOff\tOff\tAny\r\n", b"\tOn\tOff\tOn\tAny\r\n"),
    ],
)
def test_priority_rewrites_only_the_documented_setting(
    index: int, old_ending: bytes, new_ending: bytes,
) -> None:
    rows = _HPD.splitlines(keepends=True)
    assert rows[index].endswith(old_ending)
    revised_row = rows[index].removesuffix(old_ending) + new_ending
    expected = _HPD.replace(rows[index], revised_row, 1)
    original = _snapshot()
    target = select_favorites_record_target(original, index, document_index=0)
    assert favorites_channel_priority(target.record) == "Off"

    intended, before, after = replace_favorites_channel_priority(original, target, "On")
    assert (before, after) == ("Off", "On")
    assert intended.catalog_bytes == original.catalog_bytes
    assert intended.documents[0].content == expected
    assert original.documents[0].content == _HPD

    with pytest.raises(FavoritesRecordEditError, match="no longer matches"):
        replace_favorites_channel_priority(intended, target, "On")
    updated = select_favorites_record_target(intended, index, document_index=0)
    assert favorites_channel_priority(updated.record) == "On"
    rolled_back, before, after = replace_favorites_channel_priority(intended, updated, "Off")
    assert (before, after) == ("On", "Off")
    assert rolled_back == original


@pytest.mark.parametrize(
    ("index", "old", "new"),
    [
        (5, b"\tOff\tOn\tOff\tOff\r\n", b"\tOff\tOn\tOff\tUnknown\r\n"),
        (5, b"\tOff\tOn\tOff\tOff\r\n", b"\tOff\tOn\tUnknown\tOff\r\n"),
        (5, b"\tOff\tOn\tOff\tOff\r\n", b"\tOff\tOn\tOff\tOff\tFuture\r\n"),
        (5, b"C-Freq\t\t\t", b"C-Freq\tC-FreqId=1\t\t"),
        (14, b"TGID\t\t\t", b"TGID\t\tT-GroupId=1\t"),
        (14, b"\tOn\tOff\tOff\tAny\r\n", b"\tOn\tOff\tOff\tUnknown\r\n"),
        (14, b"\tOn\tOff\tOff\tAny\r\n", b"\tOn\tOff\t0\tAny\r\n"),
        (14, b"\t1000\t", b"\t0x1000\t"),
        (14, b"\tOn\tOff\tOff\tAny\r\n", b"\tOn\tOff\tOff\r\n"),
        (15, b"Extension", b"Extension"),
    ],
)
def test_priority_ignores_bound_unknown_or_variant_rows(index: int, old: bytes, new: bytes) -> None:
    rows = _HPD.splitlines(keepends=True)
    assert old in rows[index]
    hpd = _HPD.replace(rows[index], rows[index].replace(old, new, 1), 1)
    original = _snapshot(documents=(("f_000001.hpd", hpd),))
    target = select_favorites_record_target(original, index, document_index=0)
    assert favorites_channel_priority(target.record) is None
    with pytest.raises(FavoritesRecordEditError, match="supported Priority setting"):
        replace_favorites_channel_priority(original, target, "On")
    assert original.documents[0].content == hpd


@pytest.mark.parametrize(
    ("before", "after"),
    [("NFM", "AUTO"), ("AUTO", "AM"), ("AM", "FM"), ("FM", "NFM")],
)
def test_modulation_preserves_exact_frequency_and_other_fields(before: str, after: str) -> None:
    anchor = b"\t155000000\tNFM\t\t2\t"
    before_slice = f"\t155000000\t{before}\tTone=1035\t2\t".encode("ascii")
    after_slice = f"\t155000000\t{after}\tTone=1035\t2\t".encode("ascii")
    hpd = _HPD.replace(anchor, before_slice, 1)
    original = _snapshot(documents=(("f_000001.hpd", hpd),))
    target = select_favorites_record_target(original, 5, document_index=0)
    assert favorites_channel_modulation(target.record) == before

    intended, saved_before, saved_after = replace_favorites_channel_modulation(
        original, target, after,
    )
    assert (saved_before, saved_after) == (before, after)
    assert intended.catalog_bytes == original.catalog_bytes
    assert intended.documents[0].content == _HPD.replace(anchor, after_slice, 1)
    assert original.documents[0].content == hpd
    with pytest.raises(FavoritesRecordEditError, match="no longer matches"):
        replace_favorites_channel_modulation(intended, target, after)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (b"\t155000000\tNFM\t", b"\t155000000\tAuto\t"),
        (b"\t155000000\tNFM\t", b"\t155000000\tWFM\t"),
        (b"\t155000000\tNFM\t", b"\t155000000\tFMB\t"),
        (b"\t155000000\tNFM\t", b"\t155000000\t\t"),
        (b"\t155000000\tNFM\t", b"\tNotHz\tNFM\t"),
        (b"\t155000000\tNFM\t", b"\t155000000\tNFM\tExtension\t"),
        (b"\t155000000\tNFM\t", b"\t155000000\t"),
        (b"C-Freq\t\t\t", b"C-Freq\tC-FreqId=1\t\t"),
        (b"C-Freq\t\t\t", b"C-Freq\t\tC-GroupId=1\t"),
    ],
)
def test_modulation_ignores_bound_unknown_or_variant_rows(old: bytes, new: bytes) -> None:
    hpd = _HPD.replace(old, new, 1)
    original = _snapshot(documents=(("f_000001.hpd", hpd),))
    target = select_favorites_record_target(original, 5, document_index=0)
    assert favorites_channel_modulation(target.record) is None
    with pytest.raises(FavoritesRecordEditError, match="supported modulation setting"):
        replace_favorites_channel_modulation(original, target, "FM")
    assert original.documents[0].content == hpd


_VOLUME_OFFSET_FIELD = b"\tNFM\t\t2\tOff\t2\t0\tOff\t"


def _volume_offset_field(token: str) -> bytes:
    return f"\tNFM\t\t2\tOff\t2\t{token}\tOff\t".encode("ascii")


@pytest.mark.parametrize(
    ("before", "after"),
    [("0", "-3"), ("-3", "-2"), ("-2", "-1"), ("-1", "1"), ("1", "2"), ("2", "3"), ("3", "0")],
)
def test_volume_offset_preserves_exact_channel_bytes(before: str, after: str) -> None:
    hpd = _HPD.replace(_VOLUME_OFFSET_FIELD, _volume_offset_field(before), 1)
    original = _snapshot(documents=(("f_000001.hpd", hpd),))
    target = select_favorites_record_target(original, 5, document_index=0)
    assert favorites_channel_volume_offset(target.record) == before

    intended, saved_before, saved_after = replace_favorites_channel_volume_offset(
        original, target, after,
    )
    assert (saved_before, saved_after) == (before, after)
    assert intended.catalog_bytes == original.catalog_bytes
    assert intended.documents[0].content == _HPD.replace(
        _VOLUME_OFFSET_FIELD, _volume_offset_field(after), 1,
    )
    assert original.documents[0].content == hpd
    with pytest.raises(FavoritesRecordEditError, match="no longer matches"):
        replace_favorites_channel_volume_offset(intended, target, after)


@pytest.mark.parametrize("token", ["+2", "-0", "02", " 2", "2.0", "-4", "4", ""])
def test_volume_offset_never_normalizes_unsupported_tokens(token: str) -> None:
    existing = _HPD.replace(_VOLUME_OFFSET_FIELD, _volume_offset_field(token), 1)
    snapshot = _snapshot(documents=(("f_000001.hpd", existing),))
    target = select_favorites_record_target(snapshot, 5, document_index=0)
    assert favorites_channel_volume_offset(target.record) is None
    with pytest.raises(FavoritesRecordEditError, match="supported volume offset"):
        replace_favorites_channel_volume_offset(snapshot, target, "2")

    standard = _snapshot()
    target = select_favorites_record_target(standard, 5, document_index=0)
    with pytest.raises(FavoritesRecordEditError, match="different supported volume offset"):
        replace_favorites_channel_volume_offset(standard, target, token)
    assert snapshot.documents[0].content == existing


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (_VOLUME_OFFSET_FIELD, _VOLUME_OFFSET_FIELD + b"Extension\t"),
        (_VOLUME_OFFSET_FIELD, b"\tNFM\t\t2\tOff\t2\tOff\t"),
        (b"\t155000000\t", b"\tNotHz\t"),
        (b"C-Freq\t\t\t", b"C-Freq\tC-FreqId=1\t\t"),
        (b"C-Freq\t\t\t", b"C-Freq\t\tC-GroupId=1\t"),
    ],
)
def test_volume_offset_ignores_unproven_conventional_rows(old: bytes, new: bytes) -> None:
    existing = _HPD.replace(old, new, 1)
    snapshot = _snapshot(documents=(("f_000001.hpd", existing),))
    target = select_favorites_record_target(snapshot, 5, document_index=0)
    assert favorites_channel_volume_offset(target.record) is None
    with pytest.raises(FavoritesRecordEditError, match="supported volume offset"):
        replace_favorites_channel_volume_offset(snapshot, target, "-1")
    assert snapshot.documents[0].content == existing


@pytest.mark.parametrize("value", ["-3", "3"])
def test_p25_volume_offset_requires_owner_and_preserves_exact_bytes(value: str) -> None:
    original = _snapshot()
    target = select_favorites_record_target(original, 14, document_index=0)
    assert favorites_channel_volume_offset(target.record) is None
    assert favorites_channel_volume_offset(target.record, owned_p25=True) == "0"
    with pytest.raises(FavoritesRecordEditError, match="supported volume offset"):
        replace_favorites_channel_volume_offset(original, target, value)

    changed, before, after = replace_favorites_channel_volume_offset(
        original, target, value, owned_p25=True,
    )
    assert (before, after) == ("0", value)
    assert changed.catalog_bytes == original.catalog_bytes
    assert changed.documents[0].content == _HPD.replace(
        b"\t1000\tDIGITAL\t2\t2\t0\tOff\t",
        f"\t1000\tDIGITAL\t2\t2\t{value}\tOff\t".encode("ascii"), 1,
    )
    edited = select_favorites_record_target(changed, 14, document_index=0)
    restored, _, _ = replace_favorites_channel_volume_offset(
        changed, edited, "0", owned_p25=True,
    )
    assert restored == original
    with pytest.raises(FavoritesRecordEditError, match="no longer matches"):
        replace_favorites_channel_volume_offset(changed, target, "-2", owned_p25=True)


def test_p25_unknown_volume_offset_is_preserved() -> None:
    hpd = _HPD.replace(
        b"\t1000\tDIGITAL\t2\t2\t0\tOff\t", b"\t1000\tDIGITAL\t2\t2\t+2\tOff\t", 1,
    )
    snapshot = _snapshot(documents=(("f_000001.hpd", hpd),))
    target = select_favorites_record_target(snapshot, 14, document_index=0)
    assert favorites_channel_volume_offset(target.record, owned_p25=True) is None
    with pytest.raises(FavoritesRecordEditError, match="supported volume offset"):
        replace_favorites_channel_volume_offset(snapshot, target, "2", owned_p25=True)
    assert snapshot.documents[0].content == hpd


_ALERT_TONE_FIELD = b"\tNFM\t\t2\tOff\t2\t0\tOff\tAuto\t"


@pytest.mark.parametrize(
    ("before", "after", "volume"),
    [
        ("Off", "1", "Auto"), ("1", "2", "5"), ("2", "3", "1"), ("3", "4", "9"),
        ("4", "5", "10"), ("5", "6", "11"), ("6", "7", "12"), ("7", "8", "13"),
        ("8", "9", "14"), ("9", "Off", "15"),
    ],
)
def test_alert_tone_preserves_exact_alert_volume_and_other_bytes(
    before: str, after: str, volume: str,
) -> None:
    prefix = b"\tNFM\tTone=1035\t2\tOff\t2\t0\t"
    before_field = prefix + f"{before}\t{volume}\t".encode("ascii")
    after_field = prefix + f"{after}\t{volume}\t".encode("ascii")
    hpd = _HPD.replace(_ALERT_TONE_FIELD, before_field, 1)
    original = _snapshot(documents=(("f_000001.hpd", hpd),))
    target = select_favorites_record_target(original, 5, document_index=0)
    assert favorites_channel_alert_tone(target.record) == before

    intended, saved_before, saved_after = replace_favorites_channel_alert_tone(
        original, target, after,
    )
    assert (saved_before, saved_after) == (before, after)
    assert intended.catalog_bytes == original.catalog_bytes
    assert intended.documents[0].content == _HPD.replace(_ALERT_TONE_FIELD, after_field, 1)
    assert original.documents[0].content == hpd
    with pytest.raises(FavoritesRecordEditError, match="no longer matches"):
        replace_favorites_channel_alert_tone(intended, target, after)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (_ALERT_TONE_FIELD, _ALERT_TONE_FIELD.replace(b"\tOff\tAuto\t", b"\t0\tAuto\t")),
        (_ALERT_TONE_FIELD, _ALERT_TONE_FIELD.replace(b"\tOff\tAuto\t", b"\t01\tAuto\t")),
        (_ALERT_TONE_FIELD, _ALERT_TONE_FIELD.replace(b"\tAuto\t", b"\tAUTO\t")),
        (_ALERT_TONE_FIELD, _ALERT_TONE_FIELD.replace(b"\tAuto\t", b"\t16\t")),
        (_ALERT_TONE_FIELD, _ALERT_TONE_FIELD + b"Future\t"),
        (_ALERT_TONE_FIELD, _ALERT_TONE_FIELD.replace(b"\tAuto\t", b"\t")),
        (b"C-Freq\t\t\t", b"C-Freq\tC-FreqId=1\t\t"),
        (b"C-Freq\t\t\t", b"C-Freq\t\tC-GroupId=1\t"),
    ],
)
def test_alert_tone_ignores_unproven_conventional_rows(old: bytes, new: bytes) -> None:
    hpd = _HPD.replace(old, new, 1)
    original = _snapshot(documents=(("f_000001.hpd", hpd),))
    target = select_favorites_record_target(original, 5, document_index=0)
    assert favorites_channel_alert_tone(target.record) is None
    with pytest.raises(FavoritesRecordEditError, match="supported alert tone"):
        replace_favorites_channel_alert_tone(original, target, "1")
    assert original.documents[0].content == hpd


@pytest.mark.parametrize(("before", "after", "volume"), [("Off", "8", "Auto"), ("9", "Off", "7")])
def test_p25_alert_tone_requires_owner_and_preserves_saved_volume(
    before: str, after: str, volume: str,
) -> None:
    original_fields = b"\t1000\tDIGITAL\t2\t2\t0\tOff\tAuto\tOff\tOn\t"
    prefix = b"\t1000\tDIGITAL\t2\t2\t-2\t"
    before_fields = prefix + f"{before}\t{volume}\tBlue\tSlow Blink\t".encode("ascii")
    after_fields = prefix + f"{after}\t{volume}\tBlue\tSlow Blink\t".encode("ascii")
    hpd = _HPD.replace(original_fields, before_fields, 1)
    original = _snapshot(documents=(("f_000001.hpd", hpd),))
    target = select_favorites_record_target(original, 14, document_index=0)
    assert favorites_channel_alert_tone(target.record) is None
    assert favorites_channel_alert_tone(target.record, owned_p25=True) == before
    with pytest.raises(FavoritesRecordEditError, match="supported alert tone"):
        replace_favorites_channel_alert_tone(original, target, after)

    changed, saved_before, saved_after = replace_favorites_channel_alert_tone(
        original, target, after, owned_p25=True,
    )
    assert (saved_before, saved_after) == (before, after)
    assert changed.catalog_bytes == original.catalog_bytes
    assert changed.documents[0].content == _HPD.replace(original_fields, after_fields, 1)
    edited = select_favorites_record_target(changed, 14, document_index=0)
    restored, _, _ = replace_favorites_channel_alert_tone(changed, edited, before, owned_p25=True)
    assert restored == original
    with pytest.raises(FavoritesRecordEditError, match="no longer matches"):
        replace_favorites_channel_alert_tone(changed, target, after, owned_p25=True)


@pytest.mark.parametrize(("tone", "volume"), [("01", "Auto"), ("Off", "16"), ("Off", "auto")])
def test_p25_unrecognized_alert_pair_remains_opaque(tone: str, volume: str) -> None:
    existing = _HPD.replace(
        b"\t1000\tDIGITAL\t2\t2\t0\tOff\tAuto\t",
        f"\t1000\tDIGITAL\t2\t2\t0\t{tone}\t{volume}\t".encode("ascii"), 1,
    )
    original = _snapshot(documents=(("f_000001.hpd", existing),))
    target = select_favorites_record_target(original, 14, document_index=0)
    assert favorites_channel_alert_tone(target.record, owned_p25=True) is None
    with pytest.raises(FavoritesRecordEditError, match="supported alert tone"):
        replace_favorites_channel_alert_tone(original, target, "1", owned_p25=True)
    assert original.documents[0].content == existing


@pytest.mark.parametrize("after", ("Auto", *(str(level) for level in range(1, 16))))
def test_alert_volume_changes_only_its_saved_field(after: str) -> None:
    before = "7" if after == "Auto" else "Auto"
    # The analog tone, activation alert, light settings and all other fields must carry over.
    prefix = b"\tNFM\tTONE=C103.5\t2\tOff\t2\t0\t8\t"
    before_fields = prefix + before.encode("ascii") + b"\t"
    after_fields = prefix + after.encode("ascii") + b"\t"
    hpd = _HPD.replace(_ALERT_TONE_FIELD, before_fields, 1)
    original = _snapshot(documents=(("f_000001.hpd", hpd),))
    target = select_favorites_record_target(original, 5, document_index=0)
    assert favorites_channel_alert_volume(target.record) == before

    intended, saved_before, saved_after = replace_favorites_channel_alert_volume(
        original, target, after,
    )

    assert (saved_before, saved_after) == (before, after)
    assert intended.catalog_bytes == original.catalog_bytes
    assert intended.documents[0].content == _HPD.replace(_ALERT_TONE_FIELD, after_fields, 1)
    assert original.documents[0].content == hpd
    revised_target = select_favorites_record_target(intended, 5, document_index=0)
    assert favorites_channel_alert_volume(revised_target.record) == after
    assert favorites_channel_alert_tone(revised_target.record) == "8"
    with pytest.raises(FavoritesRecordEditError, match="no longer matches"):
        replace_favorites_channel_alert_volume(intended, target, after)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (b"\tOff\tAuto\t", b"\tOff\tAUTO\t"),
        (b"\tOff\tAuto\t", b"\tOff\t0\t"),
        (b"\tOff\tAuto\t", b"\tOff\t01\t"),
        (b"\tOff\tAuto\t", b"\tOff\t16\t"),
        (b"\tOff\tAuto\t", b"\tOff\t\t"),
        (b"\tOff\tAuto\t", b"\tUnknown\tAuto\t"),
        (_ALERT_TONE_FIELD, _ALERT_TONE_FIELD + b"Future\t"),
        (b"C-Freq\t\t\t", b"C-Freq\tC-FreqId=1\t\t"),
        (b"C-Freq\t\t\t", b"C-Freq\t\tC-GroupId=1\t"),
    ],
)
def test_alert_volume_ignores_unproven_conventional_rows(old: bytes, new: bytes) -> None:
    hpd = _HPD.replace(old, new, 1)
    original = _snapshot(documents=(("f_000001.hpd", hpd),))
    target = select_favorites_record_target(original, 5, document_index=0)
    assert favorites_channel_alert_volume(target.record) is None
    with pytest.raises(FavoritesRecordEditError, match="supported alert volume"):
        replace_favorites_channel_alert_volume(original, target, "15")
    assert original.documents[0].content == hpd


@pytest.mark.parametrize(("tone", "before", "after"), [("Off", "Auto", "15"), ("8", "7", "Auto")])
def test_p25_alert_volume_requires_owner_and_preserves_saved_tone(
    tone: str, before: str, after: str,
) -> None:
    original_fields = b"\t1000\tDIGITAL\t2\t2\t0\tOff\tAuto\tOff\tOn\t"
    prefix = f"\t1000\tDIGITAL\t2\t2\t-2\t{tone}\t".encode("ascii")
    before_fields = prefix + f"{before}\tBlue\tSlow Blink\t".encode("ascii")
    after_fields = prefix + f"{after}\tBlue\tSlow Blink\t".encode("ascii")
    hpd = _HPD.replace(original_fields, before_fields, 1)
    original = _snapshot(documents=(("f_000001.hpd", hpd),))
    target = select_favorites_record_target(original, 14, document_index=0)
    assert favorites_channel_alert_volume(target.record) is None
    assert favorites_channel_alert_volume(target.record, owned_p25=True) == before
    with pytest.raises(FavoritesRecordEditError, match="supported alert volume"):
        replace_favorites_channel_alert_volume(original, target, after)

    changed, saved_before, saved_after = replace_favorites_channel_alert_volume(
        original, target, after, owned_p25=True,
    )
    assert (saved_before, saved_after) == (before, after)
    assert changed.catalog_bytes == original.catalog_bytes
    assert changed.documents[0].content == _HPD.replace(original_fields, after_fields, 1)
    edited = select_favorites_record_target(changed, 14, document_index=0)
    restored, _, _ = replace_favorites_channel_alert_volume(changed, edited, before, owned_p25=True)
    assert restored == original
    with pytest.raises(FavoritesRecordEditError, match="no longer matches"):
        replace_favorites_channel_alert_volume(changed, target, after, owned_p25=True)


@pytest.mark.parametrize(("tone", "volume"), [("01", "Auto"), ("Off", "16"), ("Off", "auto")])
def test_p25_unrecognized_alert_pair_cannot_change_volume(tone: str, volume: str) -> None:
    existing = _HPD.replace(
        b"\t1000\tDIGITAL\t2\t2\t0\tOff\tAuto\t",
        f"\t1000\tDIGITAL\t2\t2\t0\t{tone}\t{volume}\t".encode("ascii"), 1,
    )
    original = _snapshot(documents=(("f_000001.hpd", existing),))
    target = select_favorites_record_target(original, 14, document_index=0)
    assert favorites_channel_alert_volume(target.record, owned_p25=True) is None
    with pytest.raises(FavoritesRecordEditError, match="supported alert volume"):
        replace_favorites_channel_alert_volume(original, target, "1", owned_p25=True)
    assert original.documents[0].content == existing


@pytest.mark.parametrize("pattern", (b"On", b"Slow Blink", b"Fast Blink"))
@pytest.mark.parametrize(
    "after", ("Off", "Blue", "Red", "Magenta", "Green", "Cyan", "Yellow", "White"),
)
def test_alert_color_updates_only_its_field(pattern: bytes, after: str) -> None:
    before = "Blue" if after == "Cyan" else "Cyan"
    stock_light = b"\tOff\tAuto\tOff\tOn\t"
    prefix = b"\t8\t7\t"
    tail = b"\t" + pattern + b"\t"
    hpd = _HPD.replace(stock_light, prefix + before.encode("ascii") + tail, 1)
    original = _snapshot(documents=(("f_000001.hpd", hpd),))
    target = select_favorites_record_target(original, 5, document_index=0)
    assert favorites_channel_alert_color(target.record) == before

    intended, old_color, new_color = replace_favorites_channel_alert_color(original, target, after)

    assert (old_color, new_color) == (before, after)
    assert intended.catalog_bytes == original.catalog_bytes
    assert intended.documents[0].content == _HPD.replace(
        stock_light, prefix + after.encode("ascii") + tail, 1,
    )
    assert original.documents[0].content == hpd
    with pytest.raises(FavoritesRecordEditError, match="no longer matches"):
        replace_favorites_channel_alert_color(intended, target, after)


@pytest.mark.parametrize("pattern", ("On", "Slow Blink", "Fast Blink"))
def test_alert_light_can_be_enabled_and_disabled_without_changing_the_pattern(pattern: str) -> None:
    pattern_bytes = pattern.encode("ascii")
    source = _HPD.replace(b"\tOff\tAuto\tOff\tOn\t", b"\t8\t7\tOff\t" + pattern_bytes + b"\t", 1)
    original = _snapshot(documents=(("f_000001.hpd", source),))
    target = select_favorites_record_target(original, 5, document_index=0)
    assert favorites_channel_alert_color(target.record) == "Off"
    assert favorites_channel_alert_pattern(target.record) is None

    enabled, before, after = replace_favorites_channel_alert_color(original, target, "Blue")
    current = select_favorites_record_target(enabled, 5, document_index=0)
    assert (before, after) == ("Off", "Blue")
    assert favorites_channel_alert_pattern(current.record) == pattern
    assert enabled.documents[0].content == source.replace(
        b"\t8\t7\tOff\t", b"\t8\t7\tBlue\t", 1,
    )

    restored, before, after = replace_favorites_channel_alert_color(enabled, current, "Off")
    assert (before, after) == ("Blue", "Off")
    assert restored == original


@pytest.mark.parametrize(
    ("old", "new"),
    (
        (b"\tCyan\tFast Blink\t", b"\tOff\tFuture\t"),
        (b"\tCyan\t", b"\tcYAn\t"),
        (b"\tCyan\t", b"\t\t"),
        (b"\tFast Blink\t", b"\tFuture\t"),
        (b"\tFast Blink\t", b"\t"),
        (b"\tFast Blink\t", b"\tFast Blink\tFuture\t"),
        (b"C-Freq\t\t\t", b"C-Freq\tC-FreqId=1\t\t"),
        (b"C-Freq\t\t\t", b"C-Freq\t\tC-GroupId=1\t"),
    ),
)
def test_alert_color_preserves_unqualified_rows(old: bytes, new: bytes) -> None:
    hpd = _HPD.replace(b"\tOff\tAuto\tOff\tOn\t", b"\tOff\tAuto\tCyan\tFast Blink\t", 1)
    hpd = hpd.replace(old, new, 1)
    original = _snapshot(documents=(("f_000001.hpd", hpd),))
    target = select_favorites_record_target(original, 5, document_index=0)
    assert favorites_channel_alert_color(target.record) is None
    with pytest.raises(FavoritesRecordEditError, match="supported alert color"):
        replace_favorites_channel_alert_color(original, target, "Red")
    assert original.documents[0].content == hpd


@pytest.mark.parametrize(
    ("before", "after"),
    (
        ("On", "Slow Blink"), ("On", "Fast Blink"), ("Slow Blink", "On"),
        ("Slow Blink", "Fast Blink"), ("Fast Blink", "On"), ("Fast Blink", "Slow Blink"),
    ),
)
def test_alert_pattern_updates_only_its_field(before: str, after: str) -> None:
    original_setting = b"\tOff\tAuto\tOff\tOn\t"
    before_setting = b"\t8\t7\tCyan\t" + before.encode("ascii") + b"\t"
    after_setting = b"\t8\t7\tCyan\t" + after.encode("ascii") + b"\t"
    hpd = _HPD.replace(original_setting, before_setting, 1)
    original = _snapshot(documents=(("f_000001.hpd", hpd),))
    target = select_favorites_record_target(original, 5, document_index=0)
    assert favorites_channel_alert_pattern(target.record) == before

    intended, old_pattern, new_pattern = replace_favorites_channel_alert_pattern(
        original, target, after,
    )

    assert (old_pattern, new_pattern) == (before, after)
    assert intended.catalog_bytes == original.catalog_bytes
    assert intended.documents[0].content == _HPD.replace(original_setting, after_setting, 1)
    assert original.documents[0].content == hpd
    with pytest.raises(FavoritesRecordEditError, match="no longer matches"):
        replace_favorites_channel_alert_pattern(intended, target, after)


@pytest.mark.parametrize(
    ("old", "new"),
    (
        (b"\tCyan\t", b"\tOff\t"),
        (b"\tCyan\t", b"\tUnknown\t"),
        (b"\tCyan\t", b"\t\t"),
        (b"\tFast Blink\t", b"\tFuture\t"),
        (b"\tFast Blink\t", b"\t\t"),
        (b"\tFast Blink\t", b"\t"),
        (b"\tFast Blink\t", b"\tFast Blink\tFuture\t"),
        (b"C-Freq\t\t\t", b"C-Freq\tC-FreqId=1\t\t"),
        (b"C-Freq\t\t\t", b"C-Freq\t\tC-GroupId=1\t"),
        (b"\t155000000\t", b"\t0\t"),
    ),
)
def test_alert_pattern_preserves_unqualified_rows(old: bytes, new: bytes) -> None:
    hpd = _HPD.replace(b"\tOff\tAuto\tOff\tOn\t", b"\t8\t7\tCyan\tFast Blink\t", 1)
    hpd = hpd.replace(old, new, 1)
    original = _snapshot(documents=(("f_000001.hpd", hpd),))
    target = select_favorites_record_target(original, 5, document_index=0)
    assert favorites_channel_alert_pattern(target.record) is None
    with pytest.raises(FavoritesRecordEditError, match="supported alert pattern"):
        replace_favorites_channel_alert_pattern(original, target, "Slow Blink")
    assert original.documents[0].content == hpd


@pytest.mark.parametrize(
    ("index", "old", "new", "after"),
    [
        (5, b"\tNFM\t\t2\tOff\t", b"\tNFM\t\t208\tOff\t", "208"),
        (14, b"\tDIGITAL\t2\t2\t", b"\tDIGITAL\t217\t2\t", "217"),
    ],
)
def test_service_type_rewrites_only_the_documented_hpd_field(
    index: int, old: bytes, new: bytes, after: str,
) -> None:
    row = _HPD.splitlines(keepends=True)[index]
    assert old in row
    original = _snapshot()
    target = select_favorites_record_target(original, index, document_index=0)
    assert favorites_channel_service_type(target.record) == "2"
    intended, previous, selected = replace_favorites_channel_service_type(original, target, after)
    assert (previous, selected) == ("2", after)
    assert intended.catalog_bytes == original.catalog_bytes
    assert intended.documents[0].content == _HPD.replace(row, row.replace(old, new, 1), 1)
    assert original.documents[0].content == _HPD
    with pytest.raises(FavoritesRecordEditError, match="no longer matches"):
        replace_favorites_channel_service_type(intended, target, "4")


@pytest.mark.parametrize(
    ("index", "old", "new"),
    [
        (5, b"C-Freq\t\t\t", b"C-Freq\tChannelId=7\t\t"),
        (14, b"TGID\t\t\t", b"TGID\t\tT-GroupId=1\t"),
        (5, b"\tNFM\t\t2\t", b"\tNFM\t\t5\t"),
        (14, b"\tDIGITAL\t2\t", b"\tDIGITAL\t218\t"),
        (14, b"\tDIGITAL\t2\t", b"\tDIGITAL\tFuture 81\t"),
        (14, b"\tDIGITAL\t2\t", b"\tDIGITAL\t02\t"),
        (14, b"\tAny\r\n", b"\tAny\tFuture\r\n"),
    ],
)
def test_service_type_leaves_unsupported_rows_untouched(
    index: int, old: bytes, new: bytes,
) -> None:
    row = _HPD.splitlines(keepends=True)[index]
    assert old in row
    hpd = _HPD.replace(row, row.replace(old, new, 1), 1)
    original = _snapshot(documents=(("f_000001.hpd", hpd),))
    target = select_favorites_record_target(original, index, document_index=0)
    assert favorites_channel_service_type(target.record) is None
    with pytest.raises(FavoritesRecordEditError, match="supported service type"):
        replace_favorites_channel_service_type(original, target, "3")
    assert original.documents[0].content == hpd


@pytest.mark.parametrize(("record_index", "field_index"), [(5, 16), (14, 14)])
def test_number_tag_changes_only_the_saved_shortcut(record_index: int, field_index: int) -> None:
    snapshot = _snapshot()
    target = select_favorites_record_target(snapshot, record_index, document_index=0)
    assert favorites_channel_number_tag(target.record) == "Off"

    for value in ("0", "099", "999"):
        intended, before, after = replace_favorites_channel_number_tag(snapshot, target, value)
        expected = _HPD.splitlines(keepends=True)
        fields = expected[record_index].split(b"\t")
        fields[field_index] = value.encode("ascii")
        expected[record_index] = b"\t".join(fields)
        assert (before, after) == ("Off", value)
        assert intended.documents[0].content == b"".join(expected)
        assert intended.catalog_bytes == snapshot.catalog_bytes
        if value == "999":
            with pytest.raises(FavoritesRecordEditError, match="no longer matches"):
                replace_favorites_channel_number_tag(intended, target, "5")
            current = select_favorites_record_target(intended, record_index, document_index=0)
            restored, _, _ = replace_favorites_channel_number_tag(intended, current, "Off")
            assert restored == snapshot
    assert snapshot.documents[0].content == _HPD


@pytest.mark.parametrize("value", ["Off", "", "1000", "-1", "1.0", " 1", "１"])
def test_number_tag_refuses_invalid_values_and_no_ops(value: str) -> None:
    snapshot = _snapshot()
    target = select_favorites_record_target(snapshot, 5, document_index=0)
    with pytest.raises(FavoritesRecordEditError, match="different number tag"):
        replace_favorites_channel_number_tag(snapshot, target, value)
    assert snapshot.documents[0].content == _HPD


def test_number_tag_preserves_unknown_and_shifted_rows() -> None:
    lines = _HPD.splitlines(keepends=True)
    fields = lines[5].split(b"\t")
    fields[16] = b"Future"
    lines[5] = b"\t".join(fields)
    original = b"".join(lines)
    snapshot = _snapshot(documents=(("f_000001.hpd", original),))
    for index in (5, 15):
        target = select_favorites_record_target(snapshot, index, document_index=0)
        assert favorites_channel_number_tag(target.record) is None
        with pytest.raises(FavoritesRecordEditError, match="supported number tag"):
            replace_favorites_channel_number_tag(snapshot, target, "4")
    assert snapshot.documents[0].content == original


def test_delete_conventional_channel_preserves_other_bytes() -> None:
    snapshot = _snapshot()
    target = select_favorites_record_target(
        snapshot,
        5,
        document_index=0,
    )

    intended = delete_favorites_record(
        snapshot,
        target,
    )

    before = snapshot.documents[0].content.splitlines(
        keepends=True
    )
    after = intended.documents[0].content.splitlines(
        keepends=True
    )

    assert after == (
        before[:5]
        + before[6:]
    )
    assert snapshot.documents[0].content == _HPD


def test_delete_extended_tgid_is_exact_leaf_removal() -> None:
    snapshot = _snapshot()
    target = select_favorites_record_target(
        snapshot,
        15,
        document_index=0,
    )

    assert target.record.command == "TGID"
    assert target.record.field_count == 18

    intended = delete_favorites_record(
        snapshot,
        target,
    )

    assert target.record.raw_bytes not in intended.documents[0].content
    assert b"FutureCommand\talpha\t\tomega\r\n" in (
        intended.documents[0].content
    )


@pytest.mark.parametrize(
    "source_index",
    (
        2,
        4,
        6,
        8,
        13,
        16,
        17,
        18,
    ),
)
def test_delete_rejects_parent_or_unresolved_records(
    source_index: int,
) -> None:
    snapshot = _snapshot()
    target = select_favorites_record_target(
        snapshot,
        source_index,
        document_index=0,
    )

    with pytest.raises(
        FavoritesRecordEditError,
        match="hierarchy ownership|unresolved record semantics",
    ):
        delete_favorites_record(
            snapshot,
            target,
        )


def test_delete_rejects_catalog_record() -> None:
    snapshot = _snapshot()
    target = select_favorites_record_target(
        snapshot,
        2,
    )

    with pytest.raises(
        FavoritesRecordEditError,
        match="Catalog record deletion is not supported",
    ):
        delete_favorites_record(
            snapshot,
            target,
        )


def test_edited_snapshot_flows_through_write_planning() -> None:
    snapshot = _snapshot()
    target = select_favorites_record_target(
        snapshot,
        5,
        document_index=0,
    )
    intended = rename_favorites_record(
        snapshot,
        target,
        "Planned Channel",
    )

    plan = plan_favorites_write(
        snapshot,
        intended,
    )

    assert plan.baseline_snapshot is snapshot
    assert plan.intended_snapshot is intended
    assert plan.has_changes is True
    assert plan.is_noop is False
    assert plan.is_blocked is False
    assert plan.intended_validation.is_valid is True


@pytest.mark.parametrize(
    "argument",
    (
        "snapshot",
        "target",
    ),
)
def test_rename_requires_exact_model_types(
    argument: str,
) -> None:
    snapshot = _snapshot()
    target = select_favorites_record_target(
        snapshot,
        2,
    )

    with pytest.raises(TypeError):
        if argument == "snapshot":
            rename_favorites_record(  # type: ignore[arg-type]
                object(),
                target,
                "Name",
            )
        else:
            rename_favorites_record(  # type: ignore[arg-type]
                snapshot,
                object(),
                "Name",
            )


def test_target_constructor_rejects_mismatched_catalog_provenance() -> None:
    record = FavoritesSourceRecord(
        content=b"F-List\tName\tf_000001.hpd",
        line_ending=b"\r\n",
    )

    with pytest.raises(
        ValueError,
        match="must not have a document index",
    ):
        FavoritesRecordTarget(
            source_kind=FavoritesRecordSourceKind.CATALOG,
            source_index=0,
            record=record,
            document_index=0,
        )


def test_target_constructor_rejects_missing_hpd_provenance() -> None:
    record = FavoritesSourceRecord(
        content=b"C-Freq\t\t\tName",
        line_ending=b"\r\n",
    )

    with pytest.raises(
        ValueError,
        match="document index",
    ):
        FavoritesRecordTarget(
            source_kind=FavoritesRecordSourceKind.HPD,
            source_index=0,
            record=record,
        )


def test_create_c_freq_after_group_is_exact_deterministic_insertion() -> None:
    snapshot = _snapshot()
    anchor = select_favorites_record_target(
        snapshot,
        4,
        document_index=0,
    )
    template = select_favorites_record_target(
        snapshot,
        5,
        document_index=0,
    ).record

    intended = create_favorites_record_after(
        snapshot,
        anchor,
        template,
        name="Created Channel",
    )

    before = snapshot.documents[0].content.splitlines(
        keepends=True
    )
    after = intended.documents[0].content.splitlines(
        keepends=True
    )

    assert after[:5] == before[:5]
    assert after[6:] == before[5:]
    assert after[5].startswith(
        b"C-Freq\t\t\tCreated Channel\t"
    )
    assert snapshot.documents[0].content == _HPD

    plan = plan_favorites_write(
        snapshot,
        intended,
    )

    assert plan.has_changes is True
    assert plan.is_blocked is False


def test_create_extended_tgid_preserves_unknown_position() -> None:
    snapshot = _snapshot()
    anchor = select_favorites_record_target(
        snapshot,
        14,
        document_index=0,
    )
    template = select_favorites_record_target(
        snapshot,
        15,
        document_index=0,
    ).record

    intended = create_favorites_record_after(
        snapshot,
        anchor,
        template,
        name="Created Extended TGID",
    )
    created = select_favorites_record_target(
        intended,
        15,
        document_index=0,
    ).record

    assert created.field_count == 18
    assert created.fields[2] == "Created Extended TGID"
    assert created.fields[3:] == template.fields[3:]


def test_create_t_freq_after_site_preserves_exact_template() -> None:
    snapshot = _snapshot()
    anchor = select_favorites_record_target(
        snapshot,
        8,
        document_index=0,
    )
    template = select_favorites_record_target(
        snapshot,
        9,
        document_index=0,
    ).record

    intended = create_favorites_record_after(
        snapshot,
        anchor,
        template,
    )
    created = select_favorites_record_target(
        intended,
        9,
        document_index=0,
    ).record

    assert created == template
    assert created.raw_bytes == template.raw_bytes


def test_create_allows_reviewable_extended_shape_warning() -> None:
    extended = FavoritesSourceRecord(
        content=(
            b"C-Freq\t\t\tExtended Created\tOff\t147740000"
            b"\t147740000\t\t13\tOff\t2\t0\tOff\tAuto"
            b"\tOff\tOn\tOn\tOff\tOff"
        ),
        line_ending=b"\r\n",
    )
    snapshot = _snapshot()
    anchor = select_favorites_record_target(
        snapshot,
        4,
        document_index=0,
    )

    assert extended.field_count == 19

    intended = create_favorites_record_after(
        snapshot,
        anchor,
        extended,
    )
    plan = plan_favorites_write(
        snapshot,
        intended,
    )

    assert plan.intended_validation.is_valid is True
    assert plan.is_blocked is False
    assert any(
        diagnostic.command == "C-Freq"
        and diagnostic.source_index == 5
        for diagnostic in plan.intended_validation.diagnostics
    )


def test_create_rejects_unsafe_hierarchy_anchor() -> None:
    snapshot = _snapshot()
    anchor = select_favorites_record_target(
        snapshot,
        6,
        document_index=0,
    )
    template = select_favorites_record_target(
        snapshot,
        5,
        document_index=0,
    ).record

    with pytest.raises(
        FavoritesRecordEditError,
        match="without changing or guessing hierarchy ownership",
    ):
        create_favorites_record_after(
            snapshot,
            anchor,
            template,
        )


def test_create_rejects_parent_template() -> None:
    snapshot = _snapshot()
    anchor = select_favorites_record_target(
        snapshot,
        5,
        document_index=0,
    )
    template = select_favorites_record_target(
        snapshot,
        2,
        document_index=0,
    ).record

    with pytest.raises(
        FavoritesRecordEditError,
        match="without evidence-backed leaf-record semantics",
    ):
        create_favorites_record_after(
            snapshot,
            anchor,
            template,
        )


def test_create_rejects_schema_error_in_new_record() -> None:
    snapshot = _snapshot()
    anchor = select_favorites_record_target(
        snapshot,
        4,
        document_index=0,
    )
    short = FavoritesSourceRecord(
        content=b"C-Freq\t\t\tShort",
        line_ending=b"\r\n",
    )

    with pytest.raises(
        FavoritesRecordEditError,
        match="created record is not schema-valid",
    ):
        create_favorites_record_after(
            snapshot,
            anchor,
            short,
        )


def test_create_rejects_missing_final_newline_anchor_without_rewrite() -> None:
    catalog = (
        b"TargetModel\tBCDx36HP\r\n"
        b"FormatVersion\t1.00\r\n"
        + _f_list(
            "No newline",
            "nonewline.hpd",
        )
    )
    hpd = (
        b"TargetModel\tBCDx36HP\r\n"
        b"FormatVersion\t1.00\r\n"
        b"Conventional\t\t\tSystem\r\n"
        b"C-Group\t\t\tDepartment"
    )
    snapshot = _snapshot(
        catalog=catalog,
        documents=(
            (
                "nonewline.hpd",
                hpd,
            ),
        ),
    )
    anchor = select_favorites_record_target(
        snapshot,
        3,
        document_index=0,
    )
    template = select_favorites_record_target(
        _snapshot(),
        5,
        document_index=0,
    ).record

    with pytest.raises(
        FavoritesRecordEditError,
        match="omits its final line ending",
    ):
        create_favorites_record_after(
            snapshot,
            anchor,
            template,
        )

    assert snapshot.documents[0].content == hpd


def test_create_requires_template_line_ending_before_existing_record() -> None:
    snapshot = _snapshot()
    anchor = select_favorites_record_target(
        snapshot,
        4,
        document_index=0,
    )
    template = FavoritesSourceRecord(
        content=(
            b"C-Freq\t\t\tCreated\tOff\t155000000\tNFM\t\t2"
            b"\tOff\t2\t0\tOff\tAuto\tOff\tOn\tOff\tOff"
        ),
        line_ending=b"",
    )

    with pytest.raises(
        FavoritesRecordEditError,
        match="template must include a line ending",
    ):
        create_favorites_record_after(
            snapshot,
            anchor,
            template,
        )


def test_create_requires_exact_template_type() -> None:
    snapshot = _snapshot()
    anchor = select_favorites_record_target(
        snapshot,
        4,
        document_index=0,
    )

    with pytest.raises(
        TypeError,
        match="template must be FavoritesSourceRecord",
    ):
        create_favorites_record_after(  # type: ignore[arg-type]
            snapshot,
            anchor,
            object(),
        )


@pytest.mark.parametrize("pattern", ("On", "Slow Blink", "Fast Blink"))
@pytest.mark.parametrize(
    "color", ("Off", "Blue", "Red", "Magenta", "Green", "Cyan", "Yellow", "White"),
)
def test_p25_alert_light_edits_preserve_exact_pair_bytes(color: str, pattern: str) -> None:
    lines = _HPD.splitlines(keepends=True)
    index = next(i for i, line in enumerate(lines) if line.startswith(b"TGID\t"))
    fields = lines[index].split(b"\t")
    assert len(fields) == 17 and fields[10:14] == [b"Off", b"Auto", b"Off", b"On"]
    fields[9:14] = [b"-2", b"8", b"7", color.encode("ascii"), pattern.encode("ascii")]

    def exact_snapshot(row: list[bytes]) -> FavoritesStorageSnapshot:
        hpd = b"".join((*lines[:index], b"\t".join(row), *lines[index + 1:]))
        return _snapshot(documents=(("f_000001.hpd", hpd), ("f_000002.hpd", _HPD)))

    original = exact_snapshot(fields)
    target = select_favorites_record_target(original, index, document_index=0)
    assert favorites_channel_alert_color(target.record) is None
    assert favorites_channel_alert_pattern(target.record) is None
    assert favorites_channel_alert_color(target.record, owned_p25=True) == color
    assert favorites_channel_alert_pattern(target.record, owned_p25=True) == (
        None if color == "Off" else pattern
    )

    new_color = "Blue" if color == "Off" else "Off"
    changed, before, after = replace_favorites_channel_alert_color(
        original, target, new_color, owned_p25=True,
    )
    expected_fields = fields.copy()
    expected_fields[12] = new_color.encode("ascii")
    assert (before, after) == (color, new_color)
    assert changed == exact_snapshot(expected_fields)
    next_target = select_favorites_record_target(changed, index, document_index=0)
    assert replace_favorites_channel_alert_color(
        changed, next_target, color, owned_p25=True,
    )[0] == original
    with pytest.raises(FavoritesRecordEditError, match="no longer matches"):
        replace_favorites_channel_alert_color(changed, target, new_color, owned_p25=True)

    lit, lit_target = (changed, next_target) if color == "Off" else (original, target)
    new_pattern = "Slow Blink" if pattern == "On" else "On"
    changed_pattern, before, after = replace_favorites_channel_alert_pattern(
        lit, lit_target, new_pattern, owned_p25=True,
    )
    expected_fields = fields.copy()
    if color == "Off":
        expected_fields[12] = b"Blue"
    expected_fields[13] = new_pattern.encode("ascii")
    assert (before, after) == (pattern, new_pattern)
    assert changed_pattern == exact_snapshot(expected_fields)
    next_target = select_favorites_record_target(changed_pattern, index, document_index=0)
    assert replace_favorites_channel_alert_pattern(
        changed_pattern, next_target, pattern, owned_p25=True,
    )[0] == lit
    with pytest.raises(FavoritesRecordEditError, match="no longer matches"):
        replace_favorites_channel_alert_pattern(
            changed_pattern, lit_target, new_pattern, owned_p25=True,
        )
