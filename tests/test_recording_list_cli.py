from __future__ import annotations

import json
from pathlib import Path

import pytest

from sds200 import cli

from .test_recording_retention_cli import write_metadata, write_wav


def _write_scanner_labels(audio: Path, **boundaries: dict[str, object]) -> Path:
    sidecar = write_metadata(audio)
    payload = json.loads(sidecar.read_text(encoding="utf-8"))
    for name, state in boundaries.items():
        payload["boundaries"].setdefault(name, {})["state"] = state
    sidecar.write_text(json.dumps(payload), encoding="utf-8")
    return sidecar


def test_recordings_list_reports_matching_relative_paths_without_changing_files(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    first = tmp_path / "Große Lage" / "dispatch.wav"
    second = tmp_path / "dispatch.wav"
    other = tmp_path / "weather.wav"
    for path in (first, second, other):
        write_wav(path)
    sidecar = write_metadata(first)
    retained = {
        path: (path.stat().st_ino, path.stat().st_mtime_ns, path.read_bytes())
        for path in (first, second, other, sidecar)
    }

    assert cli.main(["recordings", "list", str(tmp_path), "--match", "GROSSE", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["total_entries"] == 3
    assert payload["issues"] == []
    assert [entry["audio"] for entry in payload["entries"]] == ["Große Lage/dispatch.wav"]
    assert payload["entries"][0]["metadata_status"] == "valid"

    assert cli.main(["recordings", "list", str(tmp_path), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert [entry["audio"] for entry in payload["entries"]] == [
        "dispatch.wav",
        "Große Lage/dispatch.wav",
        "weather.wav",
    ]

    assert (
        cli.main(["recordings", "list", str(tmp_path), "--match", "DISPATCH", "--json"])
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert [entry["audio"] for entry in payload["entries"]] == [
        "dispatch.wav",
        "Große Lage/dispatch.wav",
    ]
    for path, before in retained.items():
        assert (path.stat().st_ino, path.stat().st_mtime_ns, path.read_bytes()) == before
    assert {path for path in tmp_path.rglob("*") if path.is_file()} == set(retained)


def test_recordings_list_searches_scanner_labels_at_both_boundaries(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    first = tmp_path / "morning" / "0001.wav"
    second = tmp_path / "evening" / "0002.wav"
    for audio in (first, second):
        write_wav(audio)
    first_sidecar = _write_scanner_labels(first, started={"system": "Große Lage"})
    second_sidecar = _write_scanner_labels(second, stopped={"channel": "Große Lage"})
    paths = (first, second, first_sidecar, second_sidecar)
    retained = {
        path: (path.stat().st_ino, path.stat().st_mtime_ns, path.read_bytes()) for path in paths
    }
    args = ["recordings", "list", str(tmp_path), "--scanner-match", "GROSSE", "--json"]

    assert cli.main(args) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["total_entries"] == 2
    assert [entry["audio"] for entry in report["entries"]] == [
        "evening/0002.wav",
        "morning/0001.wav",
    ]
    assert all("scanner_labels" not in entry for entry in report["entries"])

    assert cli.main([*args, "--match", "morning"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert [entry["audio"] for entry in report["entries"]] == ["morning/0001.wav"]
    assert cli.main(["recordings", "list", str(tmp_path), "--match", "GROSSE", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["entries"] == []
    assert {
        path: (path.stat().st_ino, path.stat().st_mtime_ns, path.read_bytes()) for path in paths
    } == retained


def test_scanner_label_search_uses_only_paired_sidecars_and_known_fields(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = tmp_path / "inventory"
    root.mkdir()
    for name in ("legacy", "unknown", "mismatched", "outside"):
        write_wav(root / f"{name}.wav")
    write_metadata(root / "legacy.wav")
    _write_scanner_labels(
        root / "unknown.wav",
        started={"other": "Central Dispatch", "site": ["Central Dispatch"]},
    )
    mismatch = _write_scanner_labels(
        root / "mismatched.wav", started={"site": "Central Dispatch"}
    )
    payload = json.loads(mismatch.read_text(encoding="utf-8"))
    payload["recording"]["file"] = "different.wav"
    mismatch.write_text(json.dumps(payload), encoding="utf-8")
    _write_scanner_labels(root / "orphan.wav", started={"department": "Central Dispatch"})
    outside = _write_scanner_labels(
        tmp_path / "outside.wav", started={"channel": "Central Dispatch"}
    )
    (root / "outside.wav.json").symlink_to(outside)

    assert cli.main(["recordings", "list", str(root), "--scanner-match", "central", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["total_entries"] == 5
    assert report["entries"] == []


def test_scanner_label_search_rejects_blank_text_before_inventory_scan(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(["recordings", "list", str(tmp_path / "missing"), "--scanner-match", "  "]) == 2
    assert "--scanner-match requires nonblank text." in capsys.readouterr().err


def test_recordings_list_reports_no_matches(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    write_wav(tmp_path / "dispatch.wav")

    assert cli.main(["recordings", "list", str(tmp_path), "--match", "weather"]) == 0
    assert capsys.readouterr().out.strip() == "0 of 1 recording entries."


def test_recordings_list_escapes_control_characters_on_the_terminal(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    write_wav(tmp_path / "dispatch\n\x1b[31m.wav")

    assert cli.main(["recordings", "list", str(tmp_path)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 2
    assert r"dispatch\n\x1b[31m.wav" in lines[1]
    assert "compatible" in lines[1]


def test_recordings_list_rejects_connection_selectors(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(["--host", "192.0.2.25", "recordings", "list", str(tmp_path)]) == 2
    assert "Connection selectors are not used with recordings." in capsys.readouterr().err
