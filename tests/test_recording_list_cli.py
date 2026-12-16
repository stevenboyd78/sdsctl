from __future__ import annotations

import json
from pathlib import Path

import pytest

from sds200 import cli

from .test_recording_retention_cli import write_metadata, write_wav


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
