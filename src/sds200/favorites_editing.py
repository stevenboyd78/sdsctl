"""Pure renderer-neutral Favorites record editing."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

from .favorites_file import (
    FavoritesSourceFile,
    FavoritesSourceRecord,
)
from .favorites_schema import (
    FavoritesSchemaSeverity,
    validate_favorites_workspace,
)
from .favorites_storage import (
    FavoritesStorageDocument,
    FavoritesStorageSnapshot,
    project_favorites_storage_snapshot,
)
from .favorites_workspace import FavoritesWorkspace


class FavoritesRecordSourceKind(StrEnum):
    """Identify the exact source file containing one editable record."""

    CATALOG = "catalog"
    HPD = "hpd"


class FavoritesRecordEditError(ValueError):
    """Report an unsafe, stale, or unsupported Favorites record edit."""


@dataclass(frozen=True, slots=True)
class FavoritesRecordTarget:
    """Address one exact source record with stale-target evidence."""

    source_kind: FavoritesRecordSourceKind
    source_index: int
    record: FavoritesSourceRecord
    document_index: int | None = None
    filename: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(
            self.source_kind,
            FavoritesRecordSourceKind,
        ):
            raise TypeError(
                "Favorites record target source kind must be "
                "FavoritesRecordSourceKind."
            )

        if (
            type(self.source_index) is not int
            or self.source_index < 0
        ):
            raise ValueError(
                "Favorites record target source index must be "
                "a non-negative integer."
            )

        if not isinstance(
            self.record,
            FavoritesSourceRecord,
        ):
            raise TypeError(
                "Favorites record target record must be "
                "FavoritesSourceRecord."
            )

        if self.source_kind is FavoritesRecordSourceKind.CATALOG:
            if self.document_index is not None:
                raise ValueError(
                    "Favorites catalog record target must not have "
                    "a document index."
                )

            if self.filename is not None:
                raise ValueError(
                    "Favorites catalog record target must not have "
                    "an HPD filename."
                )

            return

        if (
            type(self.document_index) is not int
            or self.document_index < 0
        ):
            raise ValueError(
                "Favorites HPD record target document index must be "
                "a non-negative integer."
            )

        if type(self.filename) is not str or not self.filename:
            raise ValueError(
                "Favorites HPD record target filename must be "
                "a non-empty string."
            )


# Uniden SDS100/200 File Specification v1.08 documents Avoid after Name Tag.
# An observed extended TGID shape can shift both Avoid and the tuning value.
_CHANNEL_AVOID_FIELD_INDEX = 3
_CHANNEL_VALUE_FIELD_INDEX = 4
# The v1.08 C-Freq table puts saved modulation immediately after frequency.
_CHANNEL_MODULATION_FIELD_INDEX = 5
_CONVENTIONAL_AUDIO_OPTION_FIELD_INDEX = 6
# The v1.08 and v2.00 Uniden Sub Audio tables list these exact saved CTCSS values.
_CONVENTIONAL_CTCSS_TONES = (
    "67.0", "69.3", "71.9", "74.4", "77.0", "79.7", "82.5", "85.4", "88.5",
    "91.5", "94.8", "97.4", "100.0", "103.5", "107.2", "110.9", "114.8", "118.8",
    "123.0", "127.3", "131.8", "136.5", "141.3", "146.2", "151.4", "156.7", "159.8",
    "162.2", "165.5", "167.9", "171.3", "173.8", "177.3", "179.9", "183.5", "186.2",
    "189.9", "192.8", "196.6", "199.5", "203.5", "206.5", "210.7", "218.1", "225.7",
    "229.1", "233.6", "241.8", "250.3", "254.1",
)
# The same tables give these three-character unlocked DCS spellings.
_CONVENTIONAL_DCS_CODES = (
    "006", "007", "015", "017", "021", "023", "025", "026", "031", "032", "036",
    "043", "047", "050", "051", "053", "054", "065", "071", "072", "073", "074",
    "114", "115", "116", "122", "125", "131", "132", "134", "141", "143", "145",
    "152", "155", "156", "162", "165", "172", "174", "205", "212", "214", "223",
    "225", "226", "243", "244", "245", "246", "251", "252", "255", "261", "263",
    "265", "266", "271", "274", "306", "311", "315", "325", "331", "332", "343",
    "346", "351", "356", "364", "365", "371", "411", "412", "413", "423", "431",
    "432", "445", "446", "452", "454", "455", "462", "464", "465", "466", "503",
    "506", "516", "523", "526", "532", "546", "565", "606", "612", "624", "627",
    "631", "632", "654", "662", "664", "703", "712", "723", "731", "732", "734",
    "743", "754",
)
_CONVENTIONAL_AUDIO_OPTION_TOKENS = {
    "all": "",
    "tone-search": "TONE=Srch",
    **{f"ctcss-{tone}": f"TONE=C{tone}" for tone in _CONVENTIONAL_CTCSS_TONES},
    **{f"dcs-{code}": f"TONE=D{code}" for code in _CONVENTIONAL_DCS_CODES},
}
_CONVENTIONAL_AUDIO_OPTIONS_BY_TOKEN = {
    token: choice for choice, token in _CONVENTIONAL_AUDIO_OPTION_TOKENS.items()
}
_CONVENTIONAL_CHANNEL_MODULATION_VALUES = frozenset({"AUTO", "AM", "NFM", "FM"})
# HPD FuncTagId uses the file specification's Service Type Table, not remote command IDs.
_CHANNEL_SERVICE_TYPE_FIELD_INDICES = {"C-Freq": 7, "TGID": 6}
FAVORITES_CHANNEL_SERVICE_TYPES = MappingProxyType({
    "1": "Multi-Dispatch",
    "2": "Law Dispatch",
    "3": "Fire Dispatch",
    "4": "EMS Dispatch",
    "6": "Multi-Tac",
    "7": "Law Tac",
    "8": "Fire-Tac",
    "9": "EMS-Tac",
    "11": "Interop",
    "12": "Hospital",
    "13": "Ham",
    "14": "Public Works",
    "15": "Aircraft",
    "16": "Federal",
    "17": "Business",
    "20": "Railroad",
    "21": "Other",
    "22": "Multi-Talk",
    "23": "Law Talk",
    "24": "Fire-Talk",
    "25": "EMS-Talk",
    "26": "Transportation",
    "29": "Emergency Ops",
    "30": "Military",
    "31": "Media",
    "32": "Schools",
    "33": "Security",
    "34": "Utilities",
    "37": "Corrections",
    "208": "Custom 1",
    "209": "Custom 2",
    "210": "Custom 3",
    "211": "Custom 4",
    "212": "Custom 5",
    "213": "Custom 6",
    "214": "Custom 7",
    "215": "Custom 8",
    "216": "Racing Officials",
    "217": "Racing Teams",
})
# The v1.08 C-Freq table places Attenuator between FuncTagId and Delay.
_CHANNEL_ATTENUATION_FIELD_INDEX = 8
_CHANNEL_DELAY_FIELD_INDEX = 9
_TGID_DELAY_FIELD_INDEX = 7
_CHANNEL_VOLUME_OFFSET_FIELD_INDEX = 10
_TGID_VOLUME_OFFSET_FIELD_INDEX = 8
_CHANNEL_ALERT_TONE_FIELD_INDEX = 11
_CHANNEL_ALERT_VOLUME_FIELD_INDEX = 12
_CHANNEL_ALERT_COLOR_FIELD_INDEX = 13
_CHANNEL_ALERT_PATTERN_FIELD_INDEX = 14
_TGID_ALERT_TONE_FIELD_INDEX = 9
_TGID_ALERT_VOLUME_FIELD_INDEX = 10
_TGID_ALERT_COLOR_FIELD_INDEX = 11
_TGID_ALERT_PATTERN_FIELD_INDEX = 12
_CHANNEL_ALERT_TONE = re.compile(r"Off|[1-9]")
_CHANNEL_ALERT_VOLUME = re.compile(r"Auto|[1-9]|1[0-5]")
_CHANNEL_ALERT_COLORS = frozenset(
    {"Off", "Blue", "Red", "Magenta", "Green", "Cyan", "Yellow", "White"},
)
_CHANNEL_ALERT_PATTERNS = frozenset({"On", "Slow Blink", "Fast Blink"})
_CHANNEL_VOLUME_OFFSET_VALUES = frozenset({"-3", "-2", "-1", "0", "1", "2", "3"})
_P25_TALKGROUP_DELAY_VALUES = frozenset({"0", "1", "2", "3", "4", "5", "10", "30"})
_CONVENTIONAL_CHANNEL_DELAY_VALUES = _P25_TALKGROUP_DELAY_VALUES | {"-10", "-5"}
_CHANNEL_FIELD_COUNTS = {"C-Freq": 18, "TGID": 17}
# Priority follows Number tag in both rows and precedes TDMA Slot in TGID.
_CHANNEL_PRIORITY_FIELD_INDICES = {"C-Freq": 16, "TGID": 14}
_CHANNEL_NUMBER_TAG = re.compile(r"Off|[0-9]{1,3}")
_TGID_TDMA_SLOT_FIELD_INDEX = 15
_TGID_TDMA_SLOTS = frozenset({"1", "2", "Any"})
_CHANNEL_TOGGLE_VALUES = frozenset({"Off", "On"})
_DECIMAL_CHANNEL_VALUE = re.compile(r"0|[1-9][0-9]{0,9}")
_P25_TALKGROUP_ID = re.compile(r"[1-9][0-9]{0,4}")
_FREQUENCY_MHZ = re.compile(r"[0-9]{1,4}(?:\.[0-9]{1,6})?")
_MAX_TALKGROUP_DECIMAL = 2**31 - 1

_CHANNEL_COPY_DEPARTMENT_COUNTS = {"C-Group": 11, "T-Group": 10}
# Uniden v1.08 lists these fields in order after the channel's tuning value.
_CHANNEL_COPY_FIELD_LABELS = {
    "C-Freq": (
        "Modulation", "Audio option", "Service type ID", "Attenuator", "Delay",
        "Volume offset", "Alert tone", "Alert volume", "Alert color", "Alert pattern",
        "Number tag", "Priority channel",
    ),
    "TGID": (
        "Audio type", "Service type ID", "Delay", "Volume offset", "Alert tone",
        "Alert volume", "Alert color", "Alert pattern", "Number tag", "Priority channel",
        "TDMA slot",
    ),
}


_NAME_FIELD_INDEX = {
    "F-List": 0,
    "Conventional": 2,
    "Trunk": 2,
    "UnitIds": 2,
    "Site": 2,
    "C-Group": 2,
    "T-Group": 2,
    "C-Freq": 2,
    "TGID": 2,
}

_DELETABLE_HPD_COMMANDS = frozenset(
    {
        "C-Freq",
        "TGID",
        "T-Freq",
        "BandPlan_Mot",
        "BandPlan_P25",
    }
)

_CREATABLE_HPD_COMMANDS = _DELETABLE_HPD_COMMANDS

_CREATE_AFTER_COMMANDS = {
    "C-Freq": frozenset(
        {
            "C-Group",
            "C-Freq",
        }
    ),
    "TGID": frozenset(
        {
            "T-Group",
            "TGID",
        }
    ),
    "T-Freq": frozenset(
        {
            "Site",
            "T-Freq",
            "BandPlan_Mot",
            "BandPlan_P25",
        }
    ),
    "BandPlan_Mot": frozenset(
        {
            "Site",
            "T-Freq",
            "BandPlan_Mot",
            "BandPlan_P25",
        }
    ),
    "BandPlan_P25": frozenset(
        {
            "Site",
            "T-Freq",
            "BandPlan_Mot",
            "BandPlan_P25",
        }
    ),
}


def _require_snapshot(
    snapshot: FavoritesStorageSnapshot,
) -> None:
    if not isinstance(
        snapshot,
        FavoritesStorageSnapshot,
    ):
        raise TypeError(
            "Favorites record editing requires "
            "FavoritesStorageSnapshot."
        )


def _require_unambiguous_catalog_entry(
    workspace: FavoritesWorkspace,
    source_index: int,
) -> None:
    entry = next(
        (
            candidate
            for candidate in workspace.catalog.entries
            if candidate.source_index == source_index
        ),
        None,
    )

    if entry is None:
        return

    if entry.filename in workspace.duplicate_catalog_filenames:
        raise FavoritesRecordEditError(
            "Favorites record target belongs to a duplicate catalog "
            "filename and is ambiguous for mutation."
        )

    if entry.filename in workspace.duplicate_document_filenames:
        raise FavoritesRecordEditError(
            "Favorites record target resolves to duplicate HPD "
            "documents and is ambiguous for mutation."
        )

    if entry in workspace.missing_entries:
        raise FavoritesRecordEditError(
            "Favorites record target mapped HPD document is missing."
        )

    if entry in workspace.ambiguous_entries:
        raise FavoritesRecordEditError(
            "Favorites record target mapped HPD document is ambiguous."
        )


def _require_unambiguous_document(
    workspace: FavoritesWorkspace,
    document_index: int,
) -> None:
    document = workspace.documents[document_index]
    filename = document.filename

    if filename in workspace.duplicate_document_filenames:
        raise FavoritesRecordEditError(
            "Favorites record target belongs to duplicate HPD "
            "documents and is ambiguous for mutation."
        )

    if filename in workspace.duplicate_catalog_filenames:
        raise FavoritesRecordEditError(
            "Favorites record target is referenced by duplicate "
            "catalog filenames and is ambiguous for mutation."
        )

    bindings = tuple(
        binding
        for binding in workspace.bindings
        if binding.document is document
    )

    if not bindings:
        raise FavoritesRecordEditError(
            "Favorites record target HPD document is not bound to "
            "a catalog entry."
        )

    if len(bindings) != 1:
        raise FavoritesRecordEditError(
            "Favorites record target HPD document has ambiguous "
            "catalog ownership."
        )


def _select_target(
    snapshot: FavoritesStorageSnapshot,
    source_index: int,
    *,
    document_index: int | None,
) -> tuple[FavoritesRecordTarget, FavoritesSourceFile]:
    _require_snapshot(snapshot)

    if (
        type(source_index) is not int
        or source_index < 0
    ):
        raise ValueError(
            "Favorites record source index must be "
            "a non-negative integer."
        )

    workspace = project_favorites_storage_snapshot(
        snapshot
    )

    if document_index is None:
        source = workspace.catalog.source

        if source_index >= len(source.records):
            raise FavoritesRecordEditError(
                "Favorites catalog source position does not exist."
            )

        _require_unambiguous_catalog_entry(
            workspace,
            source_index,
        )

        return (
            FavoritesRecordTarget(
                source_kind=FavoritesRecordSourceKind.CATALOG,
                source_index=source_index,
                record=source.records[source_index],
            ),
            source,
        )

    if (
        type(document_index) is not int
        or document_index < 0
    ):
        raise ValueError(
            "Favorites record document index must be "
            "a non-negative integer."
        )

    if document_index >= len(workspace.documents):
        raise FavoritesRecordEditError(
            "Favorites HPD document position does not exist."
        )

    _require_unambiguous_document(
        workspace,
        document_index,
    )

    document = workspace.documents[document_index]
    source = document.hierarchy.source

    if source_index >= len(source.records):
        raise FavoritesRecordEditError(
            "Favorites HPD source position does not exist."
        )

    return (
        FavoritesRecordTarget(
            source_kind=FavoritesRecordSourceKind.HPD,
            document_index=document_index,
            filename=document.filename,
            source_index=source_index,
            record=source.records[source_index],
        ),
        source,
    )


def select_favorites_record_target(
    snapshot: FavoritesStorageSnapshot,
    source_index: int,
    *,
    document_index: int | None = None,
) -> FavoritesRecordTarget:
    """Capture one exact unambiguous record position for a later pure edit."""

    target, _ = _select_target(
        snapshot,
        source_index,
        document_index=document_index,
    )
    return target


def _require_current_target(
    snapshot: FavoritesStorageSnapshot,
    target: FavoritesRecordTarget,
) -> FavoritesSourceFile:
    _require_snapshot(snapshot)

    if not isinstance(
        target,
        FavoritesRecordTarget,
    ):
        raise TypeError(
            "Favorites record editing target must be "
            "FavoritesRecordTarget."
        )

    current, source = _select_target(
        snapshot,
        target.source_index,
        document_index=target.document_index,
    )

    if current.source_kind is not target.source_kind:
        raise FavoritesRecordEditError(
            "Favorites record target source kind changed."
        )

    if current.filename != target.filename:
        raise FavoritesRecordEditError(
            "Favorites record target document no longer matches "
            "its exact filename provenance."
        )

    if current.record != target.record:
        raise FavoritesRecordEditError(
            "Favorites record target no longer matches the exact "
            "source record at its recorded position."
        )

    return source


def _snapshot_with_source(
    snapshot: FavoritesStorageSnapshot,
    target: FavoritesRecordTarget,
    source: FavoritesSourceFile,
) -> FavoritesStorageSnapshot:
    if target.source_kind is FavoritesRecordSourceKind.CATALOG:
        return FavoritesStorageSnapshot(
            catalog_bytes=source.to_bytes(),
            documents=snapshot.documents,
        )

    assert target.document_index is not None

    original = snapshot.documents[
        target.document_index
    ]
    documents = list(snapshot.documents)
    documents[target.document_index] = (
        FavoritesStorageDocument(
            filename=original.filename,
            content=source.to_bytes(),
        )
    )

    return FavoritesStorageSnapshot(
        catalog_bytes=snapshot.catalog_bytes,
        documents=tuple(documents),
    )


def _validate_name(
    name: str,
) -> bytes:
    if type(name) is not str:
        raise TypeError(
            "Favorites record name must be a string."
        )

    if (
        len(name) > 64
        or any(
            not 0x20 <= ord(character) <= 0x7E
            for character in name
        )
    ):
        raise FavoritesRecordEditError(
            "Favorites record name must contain only printable "
            "ASCII characters 0x20-0x7E and must not exceed "
            "64 characters."
        )

    return name.encode("ascii")


def _record_with_name(
    record: FavoritesSourceRecord,
    name: str,
) -> FavoritesSourceRecord:
    field_index = _NAME_FIELD_INDEX.get(
        record.command
    )

    if field_index is None:
        raise FavoritesRecordEditError(
            f"Favorites {record.command!r} record does not have "
            "a supported editable name field."
        )

    if field_index >= len(record.fields):
        raise FavoritesRecordEditError(
            f"Favorites {record.command!r} record does not contain "
            "its supported name field."
        )

    encoded_name = _validate_name(name)
    parts = record.content.split(b"\t")
    parts[field_index + 1] = encoded_name

    return FavoritesSourceRecord(
        content=b"\t".join(parts),
        line_ending=record.line_ending,
    )


def _replace_favorites_record_field(
    snapshot: FavoritesStorageSnapshot,
    target: FavoritesRecordTarget,
    field_index: int,
    value: str,
) -> FavoritesStorageSnapshot:
    """Replace one exact positional field without exposing a public index editor."""

    source = _require_current_target(
        snapshot,
        target,
    )

    if type(field_index) is not int or field_index < 0:
        raise ValueError(
            "Favorites record field index must be a non-negative integer."
        )
    if field_index >= len(target.record.fields):
        raise FavoritesRecordEditError(
            "Favorites record field index is outside the exact target record."
        )
    if type(value) is not str:
        raise TypeError("Favorites record field value must be a string.")

    try:
        encoded_value = value.encode("ascii")
    except UnicodeEncodeError:
        raise FavoritesRecordEditError(
            "Favorites record field value must contain only ASCII characters."
        ) from None

    if any(separator in encoded_value for separator in (b"\t", b"\r", b"\n")):
        raise FavoritesRecordEditError(
            "Favorites record field value must not contain a field or line separator."
        )

    parts = target.record.content.split(b"\t")
    parts[field_index + 1] = encoded_value
    replacement = FavoritesSourceRecord(
        content=b"\t".join(parts),
        line_ending=target.record.line_ending,
    )

    records = list(source.records)
    records[target.source_index] = replacement

    intended = _snapshot_with_source(
        snapshot,
        target,
        FavoritesSourceFile(records=tuple(records)),
    )
    project_favorites_storage_snapshot(intended)
    return intended


def favorites_channel_avoid(record: FavoritesSourceRecord) -> str | None:
    """Return the saved Avoid setting for one documented channel shape."""

    if record.field_count != _CHANNEL_FIELD_COUNTS.get(record.command):
        return None
    value = record.fields[_CHANNEL_AVOID_FIELD_INDEX]
    return value if value in _CHANNEL_TOGGLE_VALUES else None


def replace_favorites_channel_avoid(
    snapshot: FavoritesStorageSnapshot,
    target: FavoritesRecordTarget,
    value: str,
) -> tuple[FavoritesStorageSnapshot, str, str]:
    """Apply one saved Avoid setting and preserve all other source bytes."""

    before = favorites_channel_avoid(target.record)
    if target.source_kind is not FavoritesRecordSourceKind.HPD or before is None:
        raise FavoritesRecordEditError("This channel does not have a supported Avoid setting.")
    if value not in _CHANNEL_TOGGLE_VALUES or value == before:
        raise FavoritesRecordEditError("Choose a different Avoid setting.")
    intended = _replace_favorites_record_field(
        snapshot, target, _CHANNEL_AVOID_FIELD_INDEX, value,
    )
    return intended, before, value


def _is_standard_conventional_channel(record: FavoritesSourceRecord) -> bool:
    return (
        record.command == "C-Freq"
        and record.field_count == _CHANNEL_FIELD_COUNTS["C-Freq"]
        and record.fields[:2] == ("", "")
    )


def favorites_channel_attenuation(record: FavoritesSourceRecord) -> str | None:
    """Return saved attenuation for a standard, positionally owned C-Freq row."""

    if not _is_standard_conventional_channel(record):
        return None
    value = record.fields[_CHANNEL_ATTENUATION_FIELD_INDEX]
    return value if value in _CHANNEL_TOGGLE_VALUES else None


def replace_favorites_channel_attenuation(
    snapshot: FavoritesStorageSnapshot,
    target: FavoritesRecordTarget,
    value: str,
) -> tuple[FavoritesStorageSnapshot, str, str]:
    """Apply one saved attenuator setting while preserving all other source bytes."""

    before = favorites_channel_attenuation(target.record)
    if target.source_kind is not FavoritesRecordSourceKind.HPD or before is None:
        raise FavoritesRecordEditError(
            "This channel does not have a supported attenuation setting."
        )
    if type(value) is not str or value not in _CHANNEL_TOGGLE_VALUES or value == before:
        raise FavoritesRecordEditError("Choose a different attenuation setting.")
    intended = _replace_favorites_record_field(
        snapshot, target, _CHANNEL_ATTENUATION_FIELD_INDEX, value,
    )
    return intended, before, value


def _channel_delay_field(
    record: FavoritesSourceRecord, *, owned_p25: bool,
) -> tuple[int, frozenset[str]] | None:
    if _is_standard_conventional_channel(record):
        return _CHANNEL_DELAY_FIELD_INDEX, _CONVENTIONAL_CHANNEL_DELAY_VALUES
    if owned_p25 and favorites_p25_tdma_slot(record) is not None:
        return _TGID_DELAY_FIELD_INDEX, _P25_TALKGROUP_DELAY_VALUES
    return None


def favorites_channel_delay(
    record: FavoritesSourceRecord, *, owned_p25: bool = False,
) -> str | None:
    """Return the saved delay for a standard conventional or owned P25 record."""

    setting = _channel_delay_field(record, owned_p25=owned_p25)
    if setting is None:
        return None
    field, choices = setting
    value = record.fields[field]
    return value if value in choices else None


def replace_favorites_channel_delay(
    snapshot: FavoritesStorageSnapshot,
    target: FavoritesRecordTarget,
    value: str,
    *,
    owned_p25: bool = False,
) -> tuple[FavoritesStorageSnapshot, str, str]:
    """Apply one saved delay without rewriting any other source bytes."""

    setting = _channel_delay_field(target.record, owned_p25=owned_p25)
    if target.source_kind is not FavoritesRecordSourceKind.HPD or setting is None:
        raise FavoritesRecordEditError("This channel does not have a supported delay setting.")
    field, choices = setting
    before = target.record.fields[field]
    if before not in choices:
        raise FavoritesRecordEditError("This channel does not have a supported delay setting.")
    if type(value) is not str or value not in choices or value == before:
        raise FavoritesRecordEditError("Choose a different supported delay in seconds.")
    intended = _replace_favorites_record_field(snapshot, target, field, value)
    return intended, before, value


def _format_frequency_mhz(hertz: int) -> str:
    whole, fractional = divmod(hertz, 1_000_000)
    return f"{whole}.{fractional:06d}".rstrip("0").rstrip(".")


def _conventional_frequency_hertz(value: str) -> int:
    if _FREQUENCY_MHZ.fullmatch(value) is None:
        raise FavoritesRecordEditError("Enter MHz with up to six decimal places.")
    whole, _, fractional = value.partition(".")
    hertz = int(whole) * 1_000_000 + int(fractional.ljust(6, "0"))
    if hertz == 0:
        raise FavoritesRecordEditError("Enter a frequency greater than zero.")
    return hertz


def new_favorites_conventional_channel(
    *, name: str, value: str, service_type: str, line_ending: bytes,
) -> FavoritesSourceRecord:
    """Build one unbound C-Freq with reviewed editor preset settings."""

    encoded_name = _validate_name(name)
    if not name.strip():
        raise FavoritesRecordEditError("Enter a nonempty channel name.")
    hertz = _conventional_frequency_hertz(value)
    if type(service_type) is not str or service_type not in FAVORITES_CHANNEL_SERVICE_TYPES:
        raise FavoritesRecordEditError("Choose a named service type.")
    return FavoritesSourceRecord(
        b"\t".join((
            b"C-Freq", b"", b"", encoded_name, b"Off", str(hertz).encode("ascii"), b"AUTO",
            b"", service_type.encode("ascii"), b"Off", b"2", b"0",
            b"Off", b"Auto", b"Off", b"On", b"Off", b"Off",
        )),
        line_ending,
    )


def new_favorites_p25_talkgroup(
    *, name: str, value: str, service_type: str, line_ending: bytes,
) -> FavoritesSourceRecord:
    """Build an ordinary unbound P25 talkgroup with an explicit editor preset."""

    encoded_name = _validate_name(name)
    if not name.strip():
        raise FavoritesRecordEditError("Enter a nonempty channel name.")
    # P25 reserves 0 and the all-call address 65535.
    if _P25_TALKGROUP_ID.fullmatch(value) is None or int(value) > 65534:
        raise FavoritesRecordEditError("Enter a decimal P25 talkgroup ID from 1 through 65534.")
    if type(service_type) is not str or service_type not in FAVORITES_CHANNEL_SERVICE_TYPES:
        raise FavoritesRecordEditError("Choose a named service type.")
    return FavoritesSourceRecord(
        b"\t".join((
            b"TGID", b"", b"", encoded_name, b"Off", value.encode("ascii"), b"DIGITAL",
            service_type.encode("ascii"), b"2", b"0", b"Off", b"Auto",
            b"Off", b"On", b"Off", b"Off", b"Any",
        )),
        line_ending,
    )


def favorites_channel_value(record: FavoritesSourceRecord) -> str | None:
    """Return the editable MHz or decimal ID value for a reviewed record shape."""

    if record.field_count != _CHANNEL_FIELD_COUNTS.get(record.command):
        return None
    raw_value = record.fields[_CHANNEL_VALUE_FIELD_INDEX]
    if _DECIMAL_CHANNEL_VALUE.fullmatch(raw_value) is None:
        return None
    if record.command == "TGID":
        return raw_value if int(raw_value) <= _MAX_TALKGROUP_DECIMAL else None
    hertz = int(raw_value)
    if hertz == 0:
        return None
    return _format_frequency_mhz(hertz)


def favorites_channel_modulation(record: FavoritesSourceRecord) -> str | None:
    """Return the saved modulation for a standard, unbound C-Freq row."""

    if not _is_standard_conventional_channel(record) or favorites_channel_value(record) is None:
        return None
    value = record.fields[_CHANNEL_MODULATION_FIELD_INDEX]
    return value if value in _CONVENTIONAL_CHANNEL_MODULATION_VALUES else None


def replace_favorites_channel_modulation(
    snapshot: FavoritesStorageSnapshot,
    target: FavoritesRecordTarget,
    value: str,
) -> tuple[FavoritesStorageSnapshot, str, str]:
    """Replace only the saved modulation field of the exact channel record."""

    before = favorites_channel_modulation(target.record)
    if target.source_kind is not FavoritesRecordSourceKind.HPD or before is None:
        raise FavoritesRecordEditError("This channel does not have a supported modulation setting.")
    if (
        type(value) is not str
        or value not in _CONVENTIONAL_CHANNEL_MODULATION_VALUES
        or value == before
    ):
        raise FavoritesRecordEditError("Choose a different supported modulation setting.")
    intended = _replace_favorites_record_field(
        snapshot, target, _CHANNEL_MODULATION_FIELD_INDEX, value,
    )
    return intended, before, value


def favorites_channel_audio_option(record: FavoritesSourceRecord) -> str | None:
    """Return one of the supported saved NFM Audio Option choices."""
    if favorites_channel_modulation(record) != "NFM":
        return None
    token = record.fields[_CONVENTIONAL_AUDIO_OPTION_FIELD_INDEX]
    return _CONVENTIONAL_AUDIO_OPTIONS_BY_TOKEN.get(token)


def replace_favorites_channel_audio_option(
    snapshot: FavoritesStorageSnapshot,
    target: FavoritesRecordTarget,
    value: str,
) -> tuple[FavoritesStorageSnapshot, str, str]:
    """Replace one exact Audio Option token and preserve the remaining HPD bytes."""
    before = favorites_channel_audio_option(target.record)
    if target.source_kind is not FavoritesRecordSourceKind.HPD or before is None:
        raise FavoritesRecordEditError("This channel has no supported Audio Option setting.")
    if type(value) is not str or value not in _CONVENTIONAL_AUDIO_OPTION_TOKENS or value == before:
        raise FavoritesRecordEditError("Choose a different supported Audio Option.")
    intended = _replace_favorites_record_field(
        snapshot, target, _CONVENTIONAL_AUDIO_OPTION_FIELD_INDEX,
        _CONVENTIONAL_AUDIO_OPTION_TOKENS[value],
    )
    return intended, before, value


def _channel_volume_offset_field(record: FavoritesSourceRecord, *, owned_p25: bool) -> int | None:
    if _is_standard_conventional_channel(record) and favorites_channel_value(record) is not None:
        return _CHANNEL_VOLUME_OFFSET_FIELD_INDEX
    if owned_p25 and favorites_p25_tdma_slot(record) is not None:
        return _TGID_VOLUME_OFFSET_FIELD_INDEX
    return None


def favorites_channel_volume_offset(
    record: FavoritesSourceRecord, *, owned_p25: bool = False,
) -> str | None:
    """Return the saved volume offset for a standard conventional or owned P25 record."""

    field = _channel_volume_offset_field(record, owned_p25=owned_p25)
    if field is None:
        return None
    value = record.fields[field]
    return value if value in _CHANNEL_VOLUME_OFFSET_VALUES else None


def replace_favorites_channel_volume_offset(
    snapshot: FavoritesStorageSnapshot,
    target: FavoritesRecordTarget,
    value: str,
    *,
    owned_p25: bool = False,
) -> tuple[FavoritesStorageSnapshot, str, str]:
    """Replace only the saved volume offset of the exact channel record."""

    field = _channel_volume_offset_field(target.record, owned_p25=owned_p25)
    if target.source_kind is not FavoritesRecordSourceKind.HPD or field is None:
        raise FavoritesRecordEditError("This channel does not have a supported volume offset.")
    before = target.record.fields[field]
    if before not in _CHANNEL_VOLUME_OFFSET_VALUES:
        raise FavoritesRecordEditError("This channel does not have a supported volume offset.")
    if type(value) is not str or value not in _CHANNEL_VOLUME_OFFSET_VALUES or value == before:
        raise FavoritesRecordEditError("Choose a different supported volume offset.")
    intended = _replace_favorites_record_field(snapshot, target, field, value)
    return intended, before, value


def _saved_channel_alert_tone(
    record: FavoritesSourceRecord, *, owned_p25: bool,
) -> tuple[int, str] | None:
    if _is_standard_conventional_channel(record) and favorites_channel_value(record) is not None:
        tone_field = _CHANNEL_ALERT_TONE_FIELD_INDEX
        volume_field = _CHANNEL_ALERT_VOLUME_FIELD_INDEX
    elif owned_p25 and favorites_p25_tdma_slot(record) is not None:
        tone_field = _TGID_ALERT_TONE_FIELD_INDEX
        volume_field = _TGID_ALERT_VOLUME_FIELD_INDEX
    else:
        return None
    tone = record.fields[tone_field]
    if (
        _CHANNEL_ALERT_TONE.fullmatch(tone) is None
        or _CHANNEL_ALERT_VOLUME.fullmatch(record.fields[volume_field]) is None
    ):
        return None
    return tone_field, tone


def favorites_channel_alert_tone(
    record: FavoritesSourceRecord, *, owned_p25: bool = False,
) -> str | None:
    """Return the saved activation alert tone for a standard conventional or owned P25 record."""

    saved = _saved_channel_alert_tone(record, owned_p25=owned_p25)
    return None if saved is None else saved[1]


def replace_favorites_channel_alert_tone(
    snapshot: FavoritesStorageSnapshot,
    target: FavoritesRecordTarget,
    value: str,
    *,
    owned_p25: bool = False,
) -> tuple[FavoritesStorageSnapshot, str, str]:
    """Replace the saved activation alert tone while retaining other record bytes."""

    saved = _saved_channel_alert_tone(target.record, owned_p25=owned_p25)
    if target.source_kind is not FavoritesRecordSourceKind.HPD or saved is None:
        raise FavoritesRecordEditError("This channel does not have a supported alert tone.")
    field, before = saved
    if type(value) is not str or _CHANNEL_ALERT_TONE.fullmatch(value) is None or value == before:
        raise FavoritesRecordEditError("Choose a different supported alert tone.")
    intended = _replace_favorites_record_field(snapshot, target, field, value)
    return intended, before, value


def _saved_channel_alert_volume(
    record: FavoritesSourceRecord, *, owned_p25: bool,
) -> tuple[int, str] | None:
    if _saved_channel_alert_tone(record, owned_p25=owned_p25) is None:
        return None
    field = (
        _TGID_ALERT_VOLUME_FIELD_INDEX
        if record.command == "TGID" else _CHANNEL_ALERT_VOLUME_FIELD_INDEX
    )
    return field, record.fields[field]


def favorites_channel_alert_volume(
    record: FavoritesSourceRecord, *, owned_p25: bool = False,
) -> str | None:
    """Return the saved alert volume for a standard conventional or owned P25 record."""

    saved = _saved_channel_alert_volume(record, owned_p25=owned_p25)
    return None if saved is None else saved[1]


def replace_favorites_channel_alert_volume(
    snapshot: FavoritesStorageSnapshot,
    target: FavoritesRecordTarget,
    value: str,
    *,
    owned_p25: bool = False,
) -> tuple[FavoritesStorageSnapshot, str, str]:
    """Replace the saved activation alert volume while keeping all other bytes."""

    saved = _saved_channel_alert_volume(target.record, owned_p25=owned_p25)
    if target.source_kind is not FavoritesRecordSourceKind.HPD or saved is None:
        raise FavoritesRecordEditError("This channel does not have a supported alert volume.")
    field, before = saved
    if type(value) is not str or _CHANNEL_ALERT_VOLUME.fullmatch(value) is None or value == before:
        raise FavoritesRecordEditError("Choose a different supported alert volume.")
    intended = _replace_favorites_record_field(snapshot, target, field, value)
    return intended, before, value


def _saved_channel_alert_light_fields(
    record: FavoritesSourceRecord, *, owned_p25: bool,
) -> tuple[int, int] | None:
    if _is_standard_conventional_channel(record) and favorites_channel_value(record) is not None:
        color_field = _CHANNEL_ALERT_COLOR_FIELD_INDEX
        pattern_field = _CHANNEL_ALERT_PATTERN_FIELD_INDEX
    elif owned_p25 and favorites_p25_tdma_slot(record) is not None:
        color_field = _TGID_ALERT_COLOR_FIELD_INDEX
        pattern_field = _TGID_ALERT_PATTERN_FIELD_INDEX
    else:
        return None
    if (
        record.fields[color_field] not in _CHANNEL_ALERT_COLORS
        or record.fields[pattern_field] not in _CHANNEL_ALERT_PATTERNS
    ):
        return None
    return color_field, pattern_field


def favorites_channel_alert_color(
    record: FavoritesSourceRecord, *, owned_p25: bool = False,
) -> str | None:
    """Return an editable alert light setting when the saved pattern is recognized."""

    fields = _saved_channel_alert_light_fields(record, owned_p25=owned_p25)
    return None if fields is None else record.fields[fields[0]]


def replace_favorites_channel_alert_color(
    snapshot: FavoritesStorageSnapshot,
    target: FavoritesRecordTarget,
    value: str,
    *,
    owned_p25: bool = False,
) -> tuple[FavoritesStorageSnapshot, str, str]:
    """Replace one saved alert light setting while preserving the pattern."""

    fields = _saved_channel_alert_light_fields(target.record, owned_p25=owned_p25)
    if target.source_kind is not FavoritesRecordSourceKind.HPD or fields is None:
        raise FavoritesRecordEditError("This channel does not have a supported alert color.")
    color_field, _ = fields
    before = target.record.fields[color_field]
    if type(value) is not str or value not in _CHANNEL_ALERT_COLORS or value == before:
        raise FavoritesRecordEditError("Choose a different supported alert color.")
    intended = _replace_favorites_record_field(snapshot, target, color_field, value)
    return intended, before, value


def favorites_channel_alert_pattern(
    record: FavoritesSourceRecord, *, owned_p25: bool = False,
) -> str | None:
    """Return the editable pattern for a supported named alert light."""

    fields = _saved_channel_alert_light_fields(record, owned_p25=owned_p25)
    if fields is None:
        return None
    color_field, pattern_field = fields
    return None if record.fields[color_field] == "Off" else record.fields[pattern_field]


def replace_favorites_channel_alert_pattern(
    snapshot: FavoritesStorageSnapshot,
    target: FavoritesRecordTarget,
    value: str,
    *,
    owned_p25: bool = False,
) -> tuple[FavoritesStorageSnapshot, str, str]:
    """Replace one saved alert pattern while preserving its named color."""

    record = target.record
    fields = _saved_channel_alert_light_fields(record, owned_p25=owned_p25)
    if target.source_kind is not FavoritesRecordSourceKind.HPD or fields is None:
        raise FavoritesRecordEditError("This channel does not have a supported alert pattern.")
    color_field, pattern_field = fields
    if record.fields[color_field] == "Off":
        raise FavoritesRecordEditError("This channel does not have a supported alert pattern.")
    before = record.fields[pattern_field]
    if type(value) is not str or value not in _CHANNEL_ALERT_PATTERNS or value == before:
        raise FavoritesRecordEditError("Choose a different supported alert pattern.")
    intended = _replace_favorites_record_field(snapshot, target, pattern_field, value)
    return intended, before, value


def favorites_channel_service_type(record: FavoritesSourceRecord) -> str | None:
    """Return a named HPD Service Type ID on a standard, unbound channel."""

    field_index = _CHANNEL_SERVICE_TYPE_FIELD_INDICES.get(record.command)
    if field_index is None or favorites_channel_value(record) is None:
        return None
    if record.fields[:2] != ("", ""):
        return None
    value = record.fields[field_index]
    return value if value in FAVORITES_CHANNEL_SERVICE_TYPES else None


def replace_favorites_channel_service_type(
    snapshot: FavoritesStorageSnapshot,
    target: FavoritesRecordTarget,
    value: str,
) -> tuple[FavoritesStorageSnapshot, str, str]:
    """Replace one named Service Type ID while preserving the other HPD bytes."""

    before = favorites_channel_service_type(target.record)
    if target.source_kind is not FavoritesRecordSourceKind.HPD or before is None:
        raise FavoritesRecordEditError("This channel does not have a supported service type.")
    if type(value) is not str or value not in FAVORITES_CHANNEL_SERVICE_TYPES or value == before:
        raise FavoritesRecordEditError("Choose a different supported service type.")
    intended = _replace_favorites_record_field(
        snapshot, target, _CHANNEL_SERVICE_TYPE_FIELD_INDICES[target.record.command], value,
    )
    return intended, before, value


def favorites_channel_number_tag(record: FavoritesSourceRecord) -> str | None:
    """Return the saved navigation tag for an unbound, standard channel row."""

    priority_index = _CHANNEL_PRIORITY_FIELD_INDICES.get(record.command)
    if priority_index is None or favorites_channel_value(record) is None:
        return None
    fields = record.fields
    if fields[:2] != ("", ""):
        return None
    if record.command == "TGID" and fields[-1] not in _TGID_TDMA_SLOTS:
        return None
    value = fields[priority_index - 1]
    return value if _CHANNEL_NUMBER_TAG.fullmatch(value) is not None else None


def replace_favorites_channel_number_tag(
    snapshot: FavoritesStorageSnapshot,
    target: FavoritesRecordTarget,
    value: str,
) -> tuple[FavoritesStorageSnapshot, str, str]:
    """Replace the navigation tag while retaining the exact other HPD fields."""

    before = favorites_channel_number_tag(target.record)
    if target.source_kind is not FavoritesRecordSourceKind.HPD or before is None:
        raise FavoritesRecordEditError("This channel does not have a supported number tag.")
    if type(value) is not str or _CHANNEL_NUMBER_TAG.fullmatch(value) is None or value == before:
        raise FavoritesRecordEditError("Choose a different number tag from 0 to 999 or enter Off.")
    intended = _replace_favorites_record_field(
        snapshot, target, _CHANNEL_PRIORITY_FIELD_INDICES[target.record.command] - 1, value,
    )
    return intended, before, value


def favorites_channel_priority(record: FavoritesSourceRecord) -> str | None:
    """Return saved Priority for one unbound, standard channel row."""

    if favorites_channel_number_tag(record) is None:
        return None
    value = record.fields[_CHANNEL_PRIORITY_FIELD_INDICES[record.command]]
    return value if value in _CHANNEL_TOGGLE_VALUES else None


def favorites_p25_tdma_slot(record: FavoritesSourceRecord) -> str | None:
    """Return an editable slot on an ordinary unbound digital TGID row."""

    fields = record.fields
    if (
        record.command != "TGID" or record.field_count != _CHANNEL_FIELD_COUNTS["TGID"]
        or not record.line_ending or fields[:2] != ("", "")
        or _P25_TALKGROUP_ID.fullmatch(fields[4]) is None or int(fields[4]) >= 65535
        or fields[5] != "DIGITAL"
    ):
        return None
    value = fields[_TGID_TDMA_SLOT_FIELD_INDEX]
    return value if value in _TGID_TDMA_SLOTS else None


def replace_favorites_p25_tdma_slot(
    snapshot: FavoritesStorageSnapshot,
    target: FavoritesRecordTarget,
    value: str,
) -> tuple[FavoritesStorageSnapshot, str, str]:
    """Replace the saved slot while retaining every other HPD field."""

    before = favorites_p25_tdma_slot(target.record)
    if target.source_kind is not FavoritesRecordSourceKind.HPD or before is None:
        raise FavoritesRecordEditError("This talkgroup does not have a supported TDMA slot.")
    if type(value) is not str or value not in _TGID_TDMA_SLOTS or value == before:
        raise FavoritesRecordEditError("Choose a different TDMA slot: Any, 1, or 2.")
    intended = _replace_favorites_record_field(snapshot, target, _TGID_TDMA_SLOT_FIELD_INDEX, value)
    return intended, before, value


def replace_favorites_channel_priority(
    snapshot: FavoritesStorageSnapshot,
    target: FavoritesRecordTarget,
    value: str,
) -> tuple[FavoritesStorageSnapshot, str, str]:
    """Replace only the Priority flag of the exact saved channel record."""

    before = favorites_channel_priority(target.record)
    if target.source_kind is not FavoritesRecordSourceKind.HPD or before is None:
        raise FavoritesRecordEditError("This channel does not have a supported Priority setting.")
    if type(value) is not str or value not in _CHANNEL_TOGGLE_VALUES or value == before:
        raise FavoritesRecordEditError("Choose a different Priority setting.")
    intended = _replace_favorites_record_field(
        snapshot, target, _CHANNEL_PRIORITY_FIELD_INDICES[target.record.command], value,
    )
    return intended, before, value


def can_copy_into_favorites_department(record: FavoritesSourceRecord) -> bool:
    """Recognize a standard, positionally owned department anchor."""

    return (
        record.field_count == _CHANNEL_COPY_DEPARTMENT_COUNTS.get(record.command)
        and record.fields[:2] == ("", "")
        and bool(record.line_ending)
    )


def favorites_channel_copy_settings(
    record: FavoritesSourceRecord,
) -> tuple[tuple[str, str], ...] | None:
    """Return inherited settings only for a reviewable, positionally owned donor."""

    avoid = favorites_channel_avoid(record)
    if (
        avoid is None
        or favorites_channel_value(record) is None
        or record.fields[:2] != ("", "")
        or not record.line_ending
    ):
        return None
    fields = record.fields[_CHANNEL_VALUE_FIELD_INDEX + 1:]
    if any(len(value) > 64 or re.fullmatch(r"[ -~]*", value) is None for value in fields):
        return None
    return (
        ("Avoid", avoid),
        *zip(_CHANNEL_COPY_FIELD_LABELS[record.command], fields, strict=True),
    )


def replace_favorites_channel_value(
    snapshot: FavoritesStorageSnapshot,
    target: FavoritesRecordTarget,
    value: str,
    *,
    allow_unchanged: bool = False,
) -> tuple[FavoritesStorageSnapshot, str, str]:
    """Apply an exact conventional frequency or decimal talkgroup ID edit."""

    before = favorites_channel_value(target.record)
    if target.source_kind is not FavoritesRecordSourceKind.HPD or before is None:
        raise FavoritesRecordEditError("This channel does not have a supported tuning value.")
    if target.record.command == "C-Freq":
        replacement = str(_conventional_frequency_hertz(value))
    else:
        if _DECIMAL_CHANNEL_VALUE.fullmatch(value) is None or int(value) > _MAX_TALKGROUP_DECIMAL:
            raise FavoritesRecordEditError(
                "Enter a decimal talkgroup ID from 0 through 2147483647."
            )
        replacement = value
    if replacement == target.record.fields[_CHANNEL_VALUE_FIELD_INDEX]:
        if not allow_unchanged:
            raise FavoritesRecordEditError("Enter a different channel value.")
        _require_current_target(snapshot, target)
        return snapshot, before, before

    intended = _replace_favorites_record_field(
        snapshot, target, _CHANNEL_VALUE_FIELD_INDEX, replacement,
    )
    if target.record.command == "TGID":
        return intended, before, replacement
    return intended, before, _format_frequency_mhz(int(replacement))


def rename_favorites_record(
    snapshot: FavoritesStorageSnapshot,
    target: FavoritesRecordTarget,
    name: str,
) -> FavoritesStorageSnapshot:
    """Replace one evidence-backed name field and preserve all other bytes."""

    source = _require_current_target(
        snapshot,
        target,
    )
    replacement = _record_with_name(
        target.record,
        name,
    )

    records = list(source.records)
    records[target.source_index] = replacement

    intended = _snapshot_with_source(
        snapshot,
        target,
        FavoritesSourceFile(
            records=tuple(records)
        ),
    )

    project_favorites_storage_snapshot(
        intended
    )
    return intended


def delete_favorites_record(
    snapshot: FavoritesStorageSnapshot,
    target: FavoritesRecordTarget,
) -> FavoritesStorageSnapshot:
    """Delete one supported HPD leaf record by exact source provenance."""

    source = _require_current_target(
        snapshot,
        target,
    )

    if target.source_kind is not FavoritesRecordSourceKind.HPD:
        raise FavoritesRecordEditError(
            "Catalog record deletion is not supported by the "
            "record-editing layer."
        )

    if target.record.command not in _DELETABLE_HPD_COMMANDS:
        raise FavoritesRecordEditError(
            f"Favorites {target.record.command!r} deletion is not "
            "supported because it can change hierarchy ownership "
            "or unresolved record semantics."
        )

    records = list(source.records)
    del records[target.source_index]

    intended = _snapshot_with_source(
        snapshot,
        target,
        FavoritesSourceFile(
            records=tuple(records)
        ),
    )

    project_favorites_storage_snapshot(
        intended
    )
    return intended



def create_favorites_record_after(
    snapshot: FavoritesStorageSnapshot,
    anchor: FavoritesRecordTarget,
    template: FavoritesSourceRecord,
    *,
    name: str | None = None,
) -> FavoritesStorageSnapshot:
    """Create one supported HPD leaf record from an exact supplied template."""

    source = _require_current_target(
        snapshot,
        anchor,
    )

    if anchor.source_kind is not FavoritesRecordSourceKind.HPD:
        raise FavoritesRecordEditError(
            "Favorites record creation requires an HPD anchor."
        )

    if not isinstance(
        template,
        FavoritesSourceRecord,
    ):
        raise TypeError(
            "Favorites record creation template must be "
            "FavoritesSourceRecord."
        )

    if template.command not in _CREATABLE_HPD_COMMANDS:
        raise FavoritesRecordEditError(
            f"Favorites {template.command!r} creation is not supported "
            "without evidence-backed leaf-record semantics."
        )

    allowed_anchors = _CREATE_AFTER_COMMANDS[
        template.command
    ]

    if anchor.record.command not in allowed_anchors:
        raise FavoritesRecordEditError(
            f"Favorites {template.command!r} record cannot be created "
            f"after {anchor.record.command!r} without changing or "
            "guessing hierarchy ownership."
        )

    if anchor.record.line_ending == b"":
        raise FavoritesRecordEditError(
            "Favorites record creation cannot insert after a source "
            "record that omits its final line ending without rewriting "
            "that untouched anchor."
        )

    insertion_index = anchor.source_index + 1

    if (
        insertion_index < len(source.records)
        and template.line_ending == b""
    ):
        raise FavoritesRecordEditError(
            "Favorites record creation template must include a line "
            "ending when inserted before existing source records."
        )

    replacement = template

    if name is not None:
        replacement = _record_with_name(
            template,
            name,
        )

    records = list(source.records)
    records.insert(
        insertion_index,
        replacement,
    )

    intended = _snapshot_with_source(
        snapshot,
        anchor,
        FavoritesSourceFile(
            records=tuple(records)
        ),
    )

    workspace = project_favorites_storage_snapshot(
        intended
    )
    validation = validate_favorites_workspace(
        workspace
    )

    created_errors = tuple(
        diagnostic
        for diagnostic in validation.diagnostics
        if (
            diagnostic.severity
            is FavoritesSchemaSeverity.ERROR
            and diagnostic.document_index == anchor.document_index
            and diagnostic.source_index == insertion_index
        )
    )

    if created_errors:
        messages = "; ".join(
            diagnostic.message
            for diagnostic in created_errors
        )
        raise FavoritesRecordEditError(
            "Favorites created record is not schema-valid: "
            f"{messages}"
        )

    return intended


__all__ = [
    "FavoritesRecordEditError",
    "FavoritesRecordSourceKind",
    "FavoritesRecordTarget",
    "create_favorites_record_after",
    "delete_favorites_record",
    "rename_favorites_record",
    "select_favorites_record_target",
]
